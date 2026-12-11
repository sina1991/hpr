from datetime import date
from hashlib import sha256
from pathlib import Path
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from hpr.historical import create_historical_app, day_stamp
from hpr.research_pipeline.historical_data import STAGE, ENGINE, verified_snapshot, job_dir
from hpr.research_pipeline.store import PipelineError

PREFIX="/research-pipeline/api"
ALICE={"x-hpr-user":"alice"}
BOB={"x-hpr-user":"bob"}
START=date(2024,1,15)  # Monday
END=date(2024,1,18)
HOLD=date(2024,1,12)   # Friday

def candle(day):
    return (day_stamp(day),2000.,2001.,1999.,2000.5,None,0)

def spec(**changes):
    return dict({"symbol":"XAUUSD","source":"dukascopy","start":START.isoformat(),"end_exclusive":END.isoformat()},**changes)

@pytest.fixture
def env(tmp_path,monkeypatch):
    monkeypatch.setenv("HPR_REQUIRE_ACCOUNT","1")
    app=create_historical_app(tmp_path,"/hpr-historical-data")
    client=TestClient(app)
    job=client.post(PREFIX+"/jobs",json={"name":"Historical test"},headers=ALICE).json()["id"]
    return tmp_path,app,client,job

def path(job,action):
    return PREFIX+"/jobs/"+job+"/historical/"+action

def stage(client,job):
    return client.get(PREFIX+"/jobs/"+job,headers=ALICE).json()["stages"][0]

def wait(client,job,run):
    for _ in range(500):
        st=stage(client,job)
        row=next(r for r in st["runs"] if r["id"]==run)
        if row["status"]!="running":
            return row,st
        time.sleep(.01)
    pytest.fail("worker did not finish")

def start(client,job,body):
    response=client.post(path(job,"start"),json=body,headers=ALICE)
    assert response.status_code==200,response.text
    return response.json()

def test_cache_partial_duplicate_snapshot_holdout_and_handoff(env,monkeypatch):
    root,app,client,job=env
    history=app.state.historical_pipeline.histories["XAUUSD","dukascopy"]
    history.save([candle(START)],[(START.isoformat(),1)])
    asked=[]
    def fetch(client,symbol,d):
        asked.append(d)
        return [] if d.weekday()>=5 else [candle(d)]
    monkeypatch.setattr("hpr.historical.fetch_day",fetch)
    body=spec(holdout_start=HOLD.isoformat(),holdout_end_exclusive=START.isoformat())
    preview=client.post(path(job,"preview"),json=body,headers=ALICE).json()
    assert preview["research"]["cached_days"]==1
    assert len(preview["research"]["missing_days"])==2
    req=start(client,job,body)
    run,st=wait(client,job,req["run"]["id"])
    assert run["status"]=="completed"
    assert run["progress"]["reused_days"]==1
    assert len(asked)==5 and START not in asked
    p=st["outgoing"][0]
    assert p["decision"]=="passed" and p["status"]=="ready_to_send"
    parts=p["payload"]["partitions"]
    assert parts["research"]["count"]==3 and parts["holdout"]["count"]==1
    research=verified_snapshot(root,job,parts["research"])
    holdout=verified_snapshot(root,job,parts["holdout"])
    assert research!=holdout and len(research.splitlines())==3
    assert start(client,job,body)["duplicate"]
    assert len(asked)==5
    # Second job reuses the same cache, independent package.
    other=client.post(PREFIX+"/jobs",json={"name":"Second"},headers=ALICE).json()["id"]
    monkeypatch.setattr("hpr.research_pipeline.historical_data.httpx.Client",lambda *a,**kw:pytest.fail("complete cache must not open HTTP client"))
    second=start(client,other,body)
    run2,st2=wait(client,other,second["run"]["id"])
    assert run2["status"]=="completed" and run2["progress"]["reused_days"]==6
    assert len(asked)==5 and st2["outgoing"][0]["id"]!=p["id"]
    assert client.post(PREFIX+"/jobs/"+job+"/handoff",json={"package_id":p["id"],"destination":"strategy_configuration"},headers=ALICE).status_code==200
    assert client.get(PREFIX+"/jobs/"+job,headers=ALICE).json()["stages"][1]["incoming"][0]["id"]==p["id"]

def test_429_failed_resume_only_missing_day_and_provider_cooldown(env,monkeypatch):
    root,app,client,job=env
    manager=app.state.historical_pipeline
    monkeypatch.setattr(manager,"wait",lambda seconds:None)
    asked=[]
    def fetch(client,symbol,d):
        asked.append(d)
        if d!=START:
            req=httpx.Request("GET","https://datafeed.dukascopy.com/example")
            raise httpx.HTTPStatusError("limit",request=req,response=httpx.Response(429,request=req,headers={"Retry-After":"120"}))
        return [candle(d)]
    monkeypatch.setattr("hpr.historical.fetch_day",fetch)
    first=start(client,job,spec())
    run,st=wait(client,job,first["run"]["id"])
    assert run["status"]=="failed" and run["progress"]["http_status"]==429 and run["progress"]["retry_attempt"]==5
    assert run["progress"]["done"]==1 and manager.retry_at("dukascopy")>time.time()
    assert not st["outgoing"]
    assert asked.count(START)==1
    monkeypatch.setattr("hpr.historical.fetch_day",lambda client,symbol,d:[candle(d)])
    assert client.post(path(job,run["id"]+"/resume"),headers=BOB).status_code==404
    resumed=client.post(path(job,run["id"]+"/resume"),headers=ALICE).json()
    assert resumed["attempt"]==2
    run,st=wait(client,job,run["id"])
    assert run["status"]=="completed" and run["progress"]["reused_days"]==1

def test_invalid_ranges_account_and_csv_privacy(env):
    root,app,client,job=env
    assert client.post(path(job,"start"),json=spec(holdout_start=START.isoformat(),holdout_end_exclusive=END.isoformat()),headers=ALICE).status_code==409
    assert client.post(path(job,"start"),json=spec(start="2024-01-18"),headers=ALICE).status_code==409
    assert client.post(path(job,"start"),json=spec(),headers=BOB).status_code==404
    assert client.get(PREFIX+"/historical/defaults").status_code==401
    raw="timestamp,open,high,low,close\n2024-01-15T00:00:00Z,2000,2001,1999,2000.5\n2024-01-16T00:00:00Z,2000,2001,1999,2000.5\n2024-01-17T00:00:00Z,2000,2001,1999,2000.5\n".encode()
    headers={**ALICE,"Content-Type":"text/csv"}
    rep=client.post(path(job,"upload"),content=raw,headers=headers)
    assert rep.status_code==200,rep.text
    h=rep.json()["sha256"]
    assert h==sha256(raw).hexdigest()
    assert client.post(path(job,"upload"),content=raw,headers={**BOB,"Content-Type":"text/csv"}).status_code==404
    other=client.post(PREFIX+"/jobs",json={"name":"Other"},headers=BOB).json()["id"]
    body=spec(source="csv",csv_sha=h,confirmed=True)
    assert client.post(path(other,"start"),json=body,headers=BOB).status_code==409
    result=start(client,job,body)
    run,st=wait(client,job,result["run"]["id"])
    assert run["status"]=="completed" and st["outgoing"][0]["decision"]=="passed"
    assert app.state.historical_pipeline.histories["XAUUSD","csv"].store.count()==0
    p=st["outgoing"][0]
    f=job_dir(root,job,"snapshots")/(p["payload"]["partitions"]["research"]["sha256"]+".jsonl")
    f.chmod(0o600);f.write_bytes(b"corrupt")
    with pytest.raises(PipelineError,match="checksum"):
        verified_snapshot(root,job,p["payload"]["partitions"]["research"])
    assert client.post(PREFIX+"/jobs/"+job+"/handoff",json={"package_id":p["id"],"destination":"strategy_configuration"},headers=ALICE).status_code==409

def test_empty_weekday_blocks_handoff_and_forexsb_boundary(env,monkeypatch):
    root,app,client,job=env
    monkeypatch.setattr("hpr.historical.fetch_forexsb",lambda client,symbol,start,end:[candle(date(2024,1,16)),candle(date(2024,1,17))])
    first=start(client,job,spec(source="forexsb"))
    run,st=wait(client,job,first["run"]["id"])
    assert run["status"]=="completed"
    p=st["outgoing"][0]
    assert p["decision"]=="insufficient_data" and p["destination"]=="final_report"
    assert p["payload"]["partitions"]["research"]["weekday_empty_days"]==["2024-01-15"]
    assert client.post(PREFIX+"/jobs/"+job+"/handoff",json={"package_id":p["id"],"destination":"strategy_configuration"},headers=ALICE).status_code==409
    history=app.state.historical_pipeline.histories["XAUUSD","forexsb"]
    from hpr.research_pipeline.historical_data import cache_state
    assert cache_state(history,START,END)["missing_days"]==["2024-01-15"]

def test_cache_count_corruption_preserved_and_restart(env,monkeypatch):
    root,app,client,job=env
    manager=app.state.historical_pipeline
    history=manager.histories["XAUUSD","dukascopy"]
    history.save([candle(START)],[(START.isoformat(),2)])
    monkeypatch.setattr("hpr.historical.fetch_day",lambda *a:pytest.fail("corrupt cache must not download"))
    first=start(client,job,spec())
    row,st=wait(client,job,first["run"]["id"])
    assert row["status"]=="failed" and "count mismatch" in row["error"] and not st["outgoing"]
    # Simulate persisted running request interrupted by restart.
    owner=sha256(b"alice").hexdigest()
    from hpr.research_pipeline.historical_data import normalize
    r=manager.store.reserve(owner,job,STAGE,normalize("EURUSD","dukascopy",START,END),ENGINE)["run"]
    restarted=create_historical_app(root)
    assert restarted.state.research_pipeline.run(owner,job,r["id"])["status"]=="paused"
