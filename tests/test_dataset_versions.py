"""Version approval, immutable binding, isolation and real consumer compatibility."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from hashlib import sha256

import pytest
from fastapi.testclient import TestClient

from hpr.historical import create_historical_app, day_stamp
from hpr.research_pipeline.historical_data import job_dir, verified_snapshot
from hpr.research_pipeline.store import PipelineError, PipelineStore
from hpr.research_pipeline.strategy_configuration import StrategyInput
from test_pipeline_historical import wait

API = "/research-pipeline/api"
HEADERS = {"x-hpr-user": "alice"}
OWNER = sha256(b"alice").hexdigest()


@pytest.fixture
def version_env(tmp_path, monkeypatch):
    monkeypatch.setenv("HPR_REQUIRE_ACCOUNT", "1")
    app = create_historical_app(tmp_path, "/hpr-historical-data")
    client = TestClient(app)
    manager = app.state.historical_pipeline
    history = manager.histories["XAUUSD", "dukascopy"]
    begin = date(2024, 2, 5)
    for i in range(19):
        day = begin + timedelta(days=i)
        rows = [(day_stamp(day)+60*j, 2000., 2001., 1999., 2000.5, None, 0) for j in range(1440)] if day.weekday()<5 else []
        history.save(rows, [(day.isoformat(), len(rows))])
    def new_job():
        return client.post(API+"/jobs", json={"name":"Version test"}, headers=HEADERS).json()["id"]
    def propose(split="2024-02-19"):
        job = new_job()
        body = dict(symbol="XAUUSD", source="dukascopy", start="2024-02-12", end_exclusive="2024-02-24",
                    oos_start=split, holdout_start="2024-02-05", holdout_end_exclusive="2024-02-10")
        response = client.post(f"{API}/jobs/{job}/historical/start", json=body, headers=HEADERS)
        assert response.status_code == 200, response.text
        row, stage = wait(client, job, response.json()["run"]["id"])
        assert row["status"] == "completed", row
        package = stage["outgoing"][0]
        assert package["decision"] == "passed", package
        response = client.post(f"{API}/jobs/{job}/historical/versions/{package['id']}/propose", headers=HEADERS)
        assert response.status_code == 200, response.text
        return response.json(), package
    v, p = propose()
    return tmp_path, app, client, manager, new_job, propose, v, p


def activate(client, v, previous=None, **changes):
    body = dict(expected_sha256=v["sha256"], confirmed=True, expected_active=previous)
    body.update(changes)
    return client.post(f"{API}/historical/versions/{v['id']}/activate", json=body, headers=HEADERS)


def bind(client, job, v, **changes):
    body = dict(expected_sha256=v["sha256"], confirmed=True)
    body.update(changes)
    return client.post(f"{API}/jobs/{job}/historical/versions/{v['id']}/start", json=body, headers=HEADERS)


def test_proposal_activation_is_explicit_scoped_and_compare_and_swap(version_env):
    root, app, client, manager, new_job, propose, v, p = version_env
    catalog = client.get(API+"/historical/versions", headers=HEADERS).json()
    assert len(catalog["versions"]) == 1 and catalog["active"] == []
    assert set(v["manifest"]["dataset"]["quality_reports"]) == {"training", "oos", "holdout"}
    assert activate(client, v, confirmed=False).status_code == 409
    assert activate(client, v, expected_sha256="0"*64).status_code == 409
    assert bind(client, new_job(), v).status_code == 409
    assert activate(client, v).status_code == 200
    assert activate(client, v).json()["duplicate"]
    bob = {"x-hpr-user":"bob"}
    assert client.get(API+"/historical/versions", headers=bob).json() == dict(versions=[], active=[])
    assert client.post(f"{API}/historical/versions/{v['id']}/activate", headers=bob,
                       json=dict(expected_sha256=v["sha256"], confirmed=True)).status_code == 404
    newer, _ = propose("2024-02-20")
    assert activate(client, newer).status_code == 409
    assert activate(client, newer, v["id"]).status_code == 200
    assert activate(client, v).status_code == 409


def test_binding_survives_active_change_restart_and_cache_mutation(version_env, monkeypatch):
    root, app, client, manager, new_job, propose, v, p = version_env
    assert activate(client, v).status_code == 200
    job = new_job()
    # Simulate interruption after transactional pin, before copying any file.
    monkeypatch.setattr(manager, "enqueue", lambda *args: None)
    started = bind(client, job, v).json()
    run = started["run"]
    assert bind(client, job, v).json()["duplicate"]
    assert bind(client, job, v, confirmed=False).status_code == 409
    # Build the next proposal synchronously while this worker is deliberately stopped.
    original = p["payload"]
    source_job = new_job()
    spec = app.state.research_pipeline.run(OWNER, p["job_id"], p["run_id"])["parameters"]
    result = manager.start(OWNER, source_job, dict(spec, revision="test-cache-revision"))
    history = manager.histories["XAUUSD", "dukascopy"]
    day = date(2024, 2, 12)
    # Simulate an out-of-band provider cache repair; the public save API correctly refuses conflicts.
    from contextlib import closing
    with closing(history.store.connect()) as db, db:
        db.execute("UPDATE candles SET open=2100,high=2101,low=2099,close=2100.5 WHERE time>=? AND time<?",
                   (day_stamp(day),day_stamp(day)+86400))
    manager.run(OWNER, source_job, result["run"])
    newer_package = app.state.research_pipeline.overview(OWNER, source_job)["stages"][0]["outgoing"][0]
    newer = manager.versions.propose(OWNER, source_job, newer_package["id"])
    assert activate(client, newer, v["id"]).status_code == 200
    recovered = PipelineStore(app.state.research_pipeline.path)
    recovered.recover_interrupted()
    assert recovered.run(OWNER, job, run["id"])["status"] == "paused"
    resumed = recovered.resume(OWNER, job, run["id"])
    manager.run(OWNER, job, resumed)
    row, stage = wait(client, job, run["id"])
    assert row["status"] == "completed"
    bound = stage["outgoing"][0]
    assert bound["payload"] == dict(original, data_version=dict(id=v["id"], sha256=v["sha256"]))
    for part in original["partitions"].values():
        assert verified_snapshot(root, job, part) == verified_snapshot(root, p["job_id"], part)
    assert bind(client, job, newer).status_code == 409
    assert client.post(f"{API}/jobs/{job}/historical/start", headers=HEADERS,
                       json=dict(start="2024-02-12",end_exclusive="2024-02-24")).status_code == 409
    assert manager.versions.catalog(OWNER)["active"][0]["version_id"] == newer["id"]
    assert app.state.research_pipeline.package(OWNER, p["job_id"], p["id"])["sha256"] == p["sha256"]


def test_bound_consumers_keep_lineage_and_do_not_open_holdout(version_env, monkeypatch):
    root, app, client, manager, new_job, propose, v, p = version_env
    activate(client, v)
    job = new_job()
    response = bind(client, job, v)
    row, stage = wait(client, job, response.json()["run"]["id"])
    bound = stage["outgoing"][0]
    assert app.state.research_pipeline.send(OWNER, job, bound["id"], "strategy_configuration")
    from hpr.research_pipeline import strategy_configuration as strategy
    reads = []
    def research_only(root, job, descriptor):
        assert descriptor["partition"] != "holdout"
        reads.append(descriptor["sha256"])
        return verified_snapshot(root, job, descriptor)
    monkeypatch.setattr(strategy, "verified_snapshot", research_only)
    result = app.state.strategy_configuration.start(OWNER, job, StrategyInput().normalized())
    output = app.state.research_pipeline.overview(OWNER, job)["stages"][1]["outgoing"][0]
    assert reads and output["payload"]["dataset"]["data_version"]["id"] == v["id"]
    app.state.strategy_configuration.verify_package(OWNER, job, output)
    assert result["run"]["status"] == "completed"


def test_corruption_blocks_activation_and_resume(version_env, monkeypatch):
    root, app, client, manager, new_job, propose, v, p = version_env
    activate(client, v)
    monkeypatch.setattr(manager,"enqueue",lambda *args:None)
    job = new_job()
    run = bind(client, job, v).json()["run"]
    descriptor = p["payload"]["partitions"]["research"]
    path = job_dir(root, p["job_id"], "snapshots") / (descriptor["sha256"]+".jsonl")
    path.chmod(0o600)
    path.write_bytes(b"corrupt")
    assert activate(client, v).status_code == 409
    manager.run(OWNER, job, run)
    row, stage = wait(client, job, run["id"])
    assert row["status"] == "failed" and stage["outgoing"] == []


def test_concurrent_duplicate_pin_and_nonempty_job_rejected(version_env, monkeypatch):
    root, app, client, manager, new_job, propose, v, p = version_env
    activate(client,v)
    monkeypatch.setattr(manager,"enqueue",lambda *args:None)
    job = new_job()
    def pin(_):
        return manager.start_version(OWNER,job,v["id"],v["sha256"],True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(pin,range(2)))
    assert sorted(r["duplicate"] for r in results) == [False, True]
    assert len({r["run"]["id"] for r in results}) == 1
    assert bind(client,p["job_id"],v).status_code == 409


def test_legacy_or_failed_dataset_cannot_be_proposed(version_env):
    root, app, client, manager, new_job, propose, v, p = version_env
    store = app.state.research_pipeline
    for payload, decision in [(dict(p["payload"], quality_plan=None),"passed"), (p["payload"],"insufficient_data")]:
        job = new_job()
        run = store.reserve(OWNER,job,"historical_data",{},"historical-data-1")["run"]
        packet = store.finish(OWNER,job,run["id"],run["attempt"],payload,decision)
        with pytest.raises(PipelineError,match="requires passed"):
            manager.versions.propose(OWNER,job,packet["id"])


def test_shared_versions_and_approval_audit(tmp_path, monkeypatch):
    monkeypatch.setenv("HPR_PIPELINE_SHARED", "1")
    root, app, client, manager, new_job, propose, v, p = version_env.__wrapped__(tmp_path, monkeypatch)
    bob = {"x-hpr-user":"bob"}
    catalog = client.get(API+"/historical/versions", headers=bob).json()
    assert catalog["versions"][0]["id"] == v["id"]
    response = client.post(f"{API}/historical/versions/{v['id']}/activate", headers=bob,
                           json=dict(expected_sha256=v["sha256"],confirmed=True))
    assert response.status_code == 200
    audit = app.state.research_pipeline.audit(OWNER,p["job_id"])
    assert any(r["action"]=="dataset:activate" and r["actor"]==sha256(b"bob").hexdigest() for r in audit)


def test_bound_range_metadata_preserves_holdout_guards(version_env):
    root, app, client, manager, new_job, propose, v, p = version_env
    activate(client,v)
    job = new_job()
    run = bind(client,job,v).json()["run"]
    row, stage = wait(client,job,run["id"])
    bound = stage["outgoing"][0]
    assert row["parameters"]["ranges"]["research"] == dict(start="2024-02-12",end_exclusive="2024-02-24")
    validation = app.state.final_validation
    hold = bound["payload"]["partitions"]["holdout"]
    assert validation.status(OWNER,job,bound,hold) == "available"
    # The pinned research range is still visible to independent cross-job leakage checks.
    with app.state.research_pipeline.tx() as db:
        assert validation.conflict(db,OWNER,bound,bound["payload"]["partitions"]["research"]) == "holdout_overlaps_prior_research"


def test_original_and_pinned_snapshot_have_identical_real_engine_results(version_env):
    import time
    from hpr.research_pipeline.execution import ExecutionInput
    root, app, client, manager, new_job, propose, version, original = version_env
    activate(client,version)
    job = new_job()
    run = bind(client,job,version).json()["run"]
    _, stage = wait(client,job,run["id"])
    bound = stage["outgoing"][0]
    store=app.state.research_pipeline
    results=[]
    for packet in (original,bound):
        jid=packet["job_id"]
        store.send(OWNER,jid,packet["id"],"strategy_configuration")
        cfg=StrategyInput(range_bars=[5],max_range_pips=[500],breakout_pips=[0],body_ratio=[.5],rr=[2]).normalized()
        app.state.strategy_configuration.start(OWNER,jid,cfg)
        strategy=store.overview(OWNER,jid)["stages"][1]["outgoing"][0]
        store.send(OWNER,jid,strategy["id"],"backtest_quality")
        default=app.state.execution_configuration.defaults(OWNER,jid)
        assert default["quality_locked"]
        app.state.execution_configuration.start(OWNER,jid,ExecutionInput(**default["config"]).normalized())
        execution=store.overview(OWNER,jid)["stages"][2]["outgoing"][0]
        assert execution["decision"]=="passed"
        store.send(OWNER,jid,execution["id"],"optimization")
        optimizer=app.state.training_optimization
        run=optimizer.start(OWNER,jid)["run"]
        for _ in range(500):
            row=store.run(OWNER,jid,run["id"])
            if row["status"]!="running":
                break
            time.sleep(.01)
        assert row["status"]=="completed",row
        results.append([r[1] for r in optimizer.rows(OWNER,jid,run["id"])])
    assert len(results[0])==2 and results[0]==results[1]
