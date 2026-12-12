from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import sqlite3

import pytest
from fastapi.testclient import TestClient

from hpr.historical import create_historical_app
from hpr.research_pipeline.stages import STAGES
from hpr.research_pipeline.store import PipelineStore, PipelineError, NotFound


@pytest.fixture
def pipeline(tmp_path):
    store = PipelineStore(tmp_path / "pipeline.sqlite3")
    return store, store.create_job("alice", "Gold research")["id"]


def start(store, job, stage, parameters=None):
    return store.reserve("alice", job, stage, parameters or {}, "engine-1")["run"]


def complete(store, job, stage, decision="passed", parameters=None):
    run = start(store, job, stage, parameters)
    return store.finish("alice", job, run["id"], run["attempt"], {"example": True}, decision)


def test_duplicate_race_and_attempt_lease(pipeline):
    store, job = pipeline
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: store.reserve("alice", job, "historical_data", {"b": 2, "a": 1}, "v1"), range(12)))
    assert sum(not r["duplicate"] for r in results) == 1
    run = results[0]["run"]
    assert store.reserve("alice", job, "historical_data", {"a": 1, "b": 2}, "v1")["duplicate"]
    assert not store.reserve("alice", job, "historical_data", {"a": 1, "b": 2}, "v2")["duplicate"]
    store.checkpoint("alice", job, run["id"], 1, {"days": 12})
    store.recover_interrupted()
    again = store.reserve("alice", job, "historical_data", {"a": 1, "b": 2}, "v1")
    assert again["run"]["status"] == "paused"
    resumed = store.resume("alice", job, run["id"])
    assert resumed["attempt"] == 2 and resumed["progress"] == {"days": 12}
    with pytest.raises(PipelineError):
        store.finish("alice", job, run["id"], 1, {}, "passed")
    package = store.finish("alice", job, run["id"], 2, {}, "passed")
    assert again["run"]["id"] == package["run_id"]
    assert store.reserve("alice", job, "historical_data", {"a": 1, "b": 2}, "v1")["run"]["status"] == "completed"


def test_full_lineage_lock_and_account_scope(pipeline):
    store, job = pipeline
    with pytest.raises(PipelineError, match="input"):
        start(store, job, "optimization")
    for idx, stage in enumerate(STAGES):
        package = complete(store, job, stage.id)
        assert package["type"] == stage.output
        if idx < len(STAGES) - 1:
            target = STAGES[idx+1].id
            assert store.send("alice", job, package["id"], target)["duplicate"] is False
            assert store.send("alice", job, package["id"], target)["duplicate"] is True
            assert store.overview("alice", job)["stages"][idx+1]["incoming"][0]["id"] == package["id"]
            with pytest.raises(PipelineError, match="locked"):
                start(store, job, stage.id, {"changed": True})
        with pytest.raises(NotFound):
            store.package("bob", job, package["id"])
    assert store.jobs("bob") == []
    with pytest.raises(NotFound):
        store.overview("bob", job)
    assert store.overview("alice", job)["stages"][-1]["outgoing"][0]["status"] == "completed"


def test_failure_routes_to_report_and_rejects_wrong_job(pipeline):
    store, job = pipeline
    package = complete(store, job, "historical_data", "insufficient_data")
    with pytest.raises(PipelineError):
        store.send("alice", job, package["id"], "strategy_configuration")
    other = store.create_job("alice", "Other")["id"]
    with pytest.raises(NotFound):
        store.send("alice", other, package["id"], "final_report")
    store.send("alice", job, package["id"], "final_report")
    assert complete(store, job, "final_report")["type"] == "research_report"


def test_alternative_and_final_validation_lock(pipeline):
    store, job = pipeline
    for stage, target in zip(STAGES, STAGES[1:]):
        if stage.id == "final_validation":
            run = start(store, job, stage.id, {"holdout":"locked"})
            with pytest.raises(PipelineError, match="Final validation"):
                start(store, job, stage.id, {"holdout":"new"})
            store.interrupt("alice", job, run["id"], 1, "failed", "interrupted")
            assert store.resume("alice", job, run["id"])["attempt"] == 2
            break
        package = complete(store, job, stage.id)
        if stage.id in ("oos","robustness","forward_paper"):
            with pytest.raises(PipelineError,match="is locked"):
                complete(store, job, stage.id, parameters={"alternative": True})
            store.send("alice", job, package["id"], target.id)
        else:
            alt = complete(store, job, stage.id, parameters={"alternative": True})
            store.send("alice", job, package["id"], target.id)
            with pytest.raises(PipelineError):
                store.send("alice", job, alt["id"], target.id)


def test_pass_required_and_hash_integrity(pipeline):
    store, job = pipeline
    package = complete(store, job, "historical_data", "not_evaluated")
    with pytest.raises(PipelineError):
        store.send("alice", job, package["id"], "strategy_configuration")
    package = complete(store, job, "historical_data", parameters={"quality": True})
    store.send("alice", job, package["id"], "strategy_configuration")
    with sqlite3.connect(store.path) as db:
        db.execute("UPDATE packages SET payload='{}' WHERE id=?", (package["id"],))
    with pytest.raises(PipelineError, match="integrity"):
        start(store, job, "strategy_configuration")
    with pytest.raises(PipelineError):
        store.reserve("alice", job, "historical_data", {"nan": float("nan")}, "v1")


def test_api_prefix_and_auth(tmp_path, monkeypatch):
    monkeypatch.setenv("HPR_REQUIRE_ACCOUNT", "1")
    app = create_historical_app(tmp_path, "/hpr-historical-data")
    client = TestClient(app)
    prefix = "/research-pipeline"
    alice = {"x-hpr-user":"alice"}
    bob = {"x-hpr-user":"bob"}
    assert client.get(prefix+"/").status_code == 401
    page = client.get(prefix+"/", headers=alice)
    assert page.status_code == 200 and '<base href="/hpr-historical-data/">' in page.text
    assert len(client.get(prefix+"/api/stages",headers=alice).json()) == 10
    assert client.get(prefix+"/stages/unknown",headers=alice).status_code == 404
    assert client.get(prefix+"/assets/page.js",headers=alice).status_code == 200
    assert client.get("/eurusd/").text.count('/hpr-historical-data/research-pipeline/') == 1
    job = client.post(prefix+"/api/jobs",json={"name":"Test"}, headers=alice).json()["id"]
    assert client.get(prefix+"/api/jobs/"+job,headers=bob).status_code == 404
    assert client.get(prefix+"/api/jobs",headers=bob).json() == []
    store = app.state.research_pipeline
    owner = sha256(b"alice").hexdigest()
    run = store.reserve(owner,job,"historical_data",{},"v1")["run"]
    package = store.finish(owner,job,run["id"],1,{"count":123},"passed")
    handoff = {"package_id":package["id"], "destination":"strategy_configuration"}
    url = prefix+"/api/jobs/"+job+"/handoff"
    assert client.post(url,json=handoff,headers=bob).status_code == 404
    assert client.post(url,json=handoff,headers=alice).json()["duplicate"] is False
    assert client.post(url,json=handoff,headers=alice).json()["duplicate"] is True
    assert client.get(prefix+"/api/jobs/"+job,headers=alice).json()["stages"][1]["incoming"][0]["payload"] == {"count":123}
    assert client.get("/historical/status").status_code == 200
