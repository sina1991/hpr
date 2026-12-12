"""Authenticated collaboration and approval of complete historical periods."""
from datetime import date, timedelta
from hashlib import sha256
import time

from fastapi.testclient import TestClient

from hpr.historical import create_historical_app, day_stamp
from hpr.research_pipeline import api, historical_data
from test_pipeline_execution import ALICE, BOB, PREFIX, handoff


def test_shared_csv_job_and_locked_preflight(tmp_path, monkeypatch):
    monkeypatch.setenv("HPR_REQUIRE_ACCOUNT", "1")
    monkeypatch.setenv("HPR_PIPELINE_SHARED", "1")
    monkeypatch.setattr(api, "utc_today", lambda: date(2026, 12, 12))
    monkeypatch.setattr(historical_data, "utc_today", lambda: date(2026, 12, 12))
    client = TestClient(create_historical_app(tmp_path))
    defaults = client.get(PREFIX+"/historical/defaults", headers=ALICE).json()
    assert (defaults["start"], defaults["end_exclusive"]) == ("2026-09-01", "2026-12-01")
    response = client.post(PREFIX+"/jobs", headers=ALICE, json={"name":"Test 5"})
    job = response.json()["id"]
    root = PREFIX+"/jobs/"+job
    assert client.get(root).status_code == 401
    assert client.get(PREFIX+"/jobs",headers=BOB).json()[0]["id"] == job
    assert client.get(root,headers=BOB).json()["job"]["created_by"] == sha256(b"alice").hexdigest()
    first = date(2024,1,15)
    csv = ["timestamp,open,high,low,close"]
    for offset in range(10):
        day = first+timedelta(days=offset)
        if day.weekday() < 5:
            missing = 255 if day == date(2024,1,22) else 0
            csv.extend(f"{day_stamp(day)+i*60},2000,2001,1999,2000" for i in range(missing,1440))
    uploaded = client.post(root+"/historical/upload",headers={**ALICE,"Content-Type":"text/csv"},content="\n".join(csv))
    assert uploaded.status_code == 200, uploaded.text
    data = dict(symbol="XAUUSD",source="csv",start="2024-01-15",end_exclusive="2024-01-25",
                oos_start="2024-01-22",confirmed=True,csv_sha=uploaded.json()["sha256"])
    assert client.post(root+"/historical/start", headers=BOB, json=dict(data,end_exclusive="2026-12-12")).status_code == 409

    def request(params):
        response = client.post(root+"/historical/start", headers=BOB, json=params)
        assert response.status_code == 200, response.text
        run = response.json()["run"]["id"]
        for _ in range(300):
            stage = client.get(root,headers=ALICE).json()["stages"][0]
            package = next((p for p in stage["outgoing"] if p["run_id"] == run), None)
            if package:
                return package
            time.sleep(.02)
        raise AssertionError(stage)

    failed = request(data)
    assert failed["decision"] == "insufficient_data"
    failed_day = failed["payload"]["quality_reports"]["oos"]["daily"][0]
    assert failed_day["largest_missing_minutes"] == 255 and failed_day["gap_start_utc"] == "2024-01-22T00:00"
    assert handoff(client,job,failed["id"],"final_report",headers=BOB).status_code == 409
    params = dict(data,max_daily_gap_minutes=255)
    ready = request(params)
    assert ready["decision"] == "passed"
    assert client.post(root+"/historical/start",headers=ALICE,json=params).json()["duplicate"]
    assert handoff(client,job,ready["id"],"strategy_configuration",headers=BOB).status_code == 200
    response = client.post(root+"/strategy/start",headers=BOB,json={})
    assert response.status_code == 200, response.text
    strategy = client.get(root,headers=ALICE).json()["stages"][1]["outgoing"][0]
    assert handoff(client,job,strategy["id"],"backtest_quality").status_code == 200
    config = client.get(root+"/execution/defaults",headers=BOB).json()
    assert config["quality_locked"] is True
    assert config["config"]["oos_start"] == "2024-01-22T00:00"
    assert config["config"]["max_daily_gap_minutes"] == 255
    assert client.post(root+"/execution/start",headers=BOB,json=dict(config["config"],max_daily_gap_minutes=300)).status_code == 409
    accepted = client.post(root+"/execution/start",headers=BOB,json=config["config"])
    assert accepted.status_code == 200, accepted.text
    result = client.get(root,headers=ALICE).json()["stages"][2]["outgoing"][0]
    assert result["decision"] == "passed"
    audit = client.get(root+"/audit",headers=ALICE).json()
    assert any(e["action"] == "send:strategy_configuration" and e["actor"] == sha256(b"bob").hexdigest() for e in audit)


def test_shared_stage_has_single_active_reservation(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    from hpr.research_pipeline.store import PipelineError, PipelineStore

    store = PipelineStore(tmp_path/"shared.sqlite3", shared=True)
    job = store.create_job("alice", "Shared")["id"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = [task.result() for task in (
            pool.submit(store.reserve, "alice", job, "historical_data", {"params": 1}, "v1"),
            pool.submit(store.reserve, "bob", job, "historical_data", {"params": 1}, "v1"),
        )]
    assert a["run"]["id"] == b["run"]["id"]
    assert a["duplicate"] != b["duplicate"]
    try:
        store.reserve("bob", job, "historical_data", {"params": 2}, "v1")
    except PipelineError as e:
        assert "running request" in str(e)
    else:
        raise AssertionError("A different request started on the same stage")


def test_package_archive_is_personal_and_preserves_lineage(tmp_path, monkeypatch):
    monkeypatch.setenv("HPR_REQUIRE_ACCOUNT", "1")
    monkeypatch.setenv("HPR_PIPELINE_SHARED", "1")
    app = create_historical_app(tmp_path)
    client = TestClient(app)
    job = client.post(PREFIX+"/jobs", headers=ALICE, json={"name":"Archive"}).json()["id"]
    root = PREFIX+"/jobs/"+job
    store = app.state.research_pipeline
    actor = sha256(b"alice").hexdigest()
    run = store.reserve(actor, job, "historical_data", {}, "fixture")["run"]
    package = store.finish(actor, job, run["id"], 1, {"count": 123}, "passed")
    path = root+"/packages/"+package["id"]+"/archive"
    assert client.post(path, json={"archived":True}).status_code == 401
    assert client.post(path, headers=ALICE, json={"archived":True}).json() == {"archived":True}
    def archived(client, headers):
        return client.get(root, headers=headers).json()["stages"][0]["outgoing"][0]["archived"]
    assert archived(client, ALICE) is True
    assert archived(client, BOB) is False
    assert handoff(client, job, package["id"], "strategy_configuration", headers=BOB).status_code == 200
    assert client.get(root, headers=ALICE).json()["stages"][1]["incoming"][0]["sha256"] == package["sha256"]
    restarted = TestClient(create_historical_app(tmp_path))
    assert archived(restarted, ALICE) is True
    assert restarted.post(path, headers=ALICE, json={"archived":False}).json() == {"archived":False}
    assert archived(restarted, ALICE) is False
