"""Strategy Configuration is a specification stage, not a strategy evaluation."""
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
import time

import pytest
from fastapi.testclient import TestClient

from hpr.historical import create_historical_app, day_stamp
from hpr.backtest.optimization import OptimizationConfig, MAX_SCENARIOS
from hpr.research_pipeline.historical_data import job_dir
from hpr.research_pipeline.strategy_configuration import StrategyInput, ENGINE, STAGE, scenarios
from hpr.research_pipeline.store import digest

PREFIX="/research-pipeline/api"
ALICE={"x-hpr-user":"alice"}
BOB={"x-hpr-user":"bob"}
OWNER=sha256(b"alice").hexdigest()

def url(job,action):
    return PREFIX+"/jobs/"+job+"/strategy/"+action

def create_job(client,headers=ALICE):
    return client.post(PREFIX+"/jobs",json={"name":"Strategy research"},headers=headers).json()["id"]

def state(client,job):
    return client.get(PREFIX+"/jobs/"+job,headers=ALICE).json()

def send(client,job,package,target,headers=ALICE):
    return client.post(PREFIX+"/jobs/"+job+"/handoff",json={"package_id":package,"destination":target},headers=headers)

@pytest.fixture
def env(tmp_path,monkeypatch):
    monkeypatch.setenv("HPR_REQUIRE_ACCOUNT","1")
    app=create_historical_app(tmp_path,"/hpr-historical-data")
    client=TestClient(app)
    return tmp_path,app,client,create_job(client)

def create_dataset(app,client,job,holdout=True,send_it=True):
    history=app.state.historical_pipeline.histories["XAUUSD","dukascopy"]
    start=date(2024,1,15)
    for i in range(-3,3):
        day=start+timedelta(days=i)
        rows=[(day_stamp(day)+60*j,2000.,2001.,1999.,2000.5,None,0) for j in range(30)] if day.weekday()<5 else []
        history.save(rows,[(day.isoformat(),len(rows))])
    config=dict(symbol="XAUUSD",source="dukascopy",start="2024-01-15",end_exclusive="2024-01-18")
    if holdout:config.update(holdout_start="2024-01-12",holdout_end_exclusive="2024-01-15")
    request=client.post(PREFIX+"/jobs/"+job+"/historical/start",json=config,headers=ALICE)
    assert request.status_code==200,request.text
    for _ in range(500):
        st=state(client,job)["stages"][0]
        if st["outgoing"]:break
        assert st["runs"][0]["status"]=="running",st
        time.sleep(.01)
    else:pytest.fail("Dataset not created")
    package=st["outgoing"][0]
    assert package["decision"]=="passed"
    if send_it:assert send(client,job,package["id"],STAGE).status_code==200
    return package

def test_defaults_and_engine_compatible_grid():
    model=StrategyInput()
    assert model.total==1584
    normalized=model.normalized()
    assert set(normalized["rr"])=={.25,.5,.75,1,1.25,1.5,2,2.5,3,4,5}
    assert len(list(scenarios(normalized)))==1584
    assert len({digest(s) for s in scenarios(normalized)})==1584
    legacy=OptimizationConfig(start=0,end=60,**{k:v for k,v in normalized.items() if k!="strategy"})
    assert legacy.total==1584
    assert [{k:v for k,v in s.items() if k not in {"sizing_mode","risk_percent"}} for s in legacy.scenarios()]==list(scenarios(normalized))
    assert StrategyInput.model_validate(normalized).normalized()==normalized

def test_default_preview_save_duplicate_and_locked_handoff(env):
    root,app,client,job=env
    dataset=create_dataset(app,client,job)
    r=client.get(PREFIX+"/strategy/defaults",headers=ALICE)
    assert r.status_code==200 and r.json()["config"]["range_bars"]==[5,6,10,20]
    assert client.get(PREFIX+"/strategy/defaults").status_code==401
    preview=client.post(url(job,"preview"),json={},headers=ALICE)
    assert preview.status_code==200,preview.text
    specification=preview.json()["specification"]
    assert specification["grid"]["combination_count"]==1584
    assert len(preview.json()["sample"])==5
    assert specification["dataset"]["package_id"]==dataset["id"]
    assert specification["dataset"]["holdout_reserved"] is True
    assert "holdout" not in specification["dataset"]
    assert not state(client,job)["stages"][1]["runs"]
    saved=client.post(url(job,"start"),json={},headers=ALICE).json()
    assert saved["duplicate"] is False and saved["run"]["status"]=="completed"
    stage=state(client,job)["stages"][1]
    p=stage["outgoing"][0]
    assert p["type"]=="strategy_spec" and p["status"]=="ready_to_send" and p["decision"]=="not_evaluated"
    assert p["payload"]==specification and p["inputs"]==[{"id":dataset["id"],"sha256":dataset["sha256"]}]
    assert p["payload"]["evaluation"]=="not_run"
    # Order of values is not scientifically significant; same normalized request is reused.
    reordered=dict(specification["config"])
    reordered["rr"]=list(reversed(reordered["rr"]))
    duplicate=client.post(url(job,"start"),json=reordered,headers=ALICE).json()
    assert duplicate["duplicate"] is True and duplicate["run"]["id"]==saved["run"]["id"]
    assert len(state(client,job)["stages"][1]["outgoing"])==1
    alternative=client.post(url(job,"start"),json={"rr":[2]},headers=ALICE).json()
    assert alternative["duplicate"] is False
    assert alternative["run"]["progress"]["combinations"]==144
    assert send(client,job,p["id"],"optimization").status_code==409
    assert send(client,job,p["id"],"backtest_quality").status_code==200
    assert state(client,job)["stages"][2]["incoming"][0]["id"]==p["id"]
    assert client.post(url(job,"start"),json={"rr":[3]},headers=ALICE).status_code==409
    assert client.post(url(job,"start"),json={},headers=ALICE).json()["duplicate"] is True

@pytest.mark.parametrize("bad",[
    {"range_bars":[]},{"range_bars":[1]},{"range_bars":[121]},{"range_bars":[5.5]},
    {"range_bars":[5,5]},{"min_range_pips":301,"max_range_pips":[300]},
    {"max_range_pips":[0]},{"breakout_pips":[-1]},{"body_ratio":[1.1]},
    {"rr":[0]},{"rr":[1,1.0]},{"rr":["2"]},{"sl_buffer_ticks":101},
    {"sl_mode":"fixed"},{"direction":"long"},{"confirmation_bars":2},
    {"trend_filter":True},{"break_even":True},{"max_duration":5},
    {"risk_percent":[1]},{"strategy":"unknown"},
    {"range_bars":list(range(2,32)),"max_range_pips":list(range(1,31)),"rr":[1,2]},
])
def test_invalid_specs_are_rejected_without_run(env,bad):
    root,app,client,job=env
    assert client.post(url(job,"preview"),json=bad,headers=ALICE).status_code==422
    assert client.post(url(job,"start"),json=bad,headers=ALICE).status_code==422
    assert state(client,job)["stages"][1]["runs"]==[]

def test_lineage_owner_and_input_required(env):
    root,app,client,job=env
    assert client.post(url(job,"preview"),json={},headers=ALICE).status_code==409
    dataset=create_dataset(app,client,job,send_it=False)
    assert client.post(url(job,"start"),json={},headers=ALICE).status_code==409
    assert send(client,job,dataset["id"],STAGE).status_code==200
    assert client.post(url(job,"preview"),json={},headers=BOB).status_code==404
    assert client.post(url(job,"start"),json={},headers=BOB).status_code==404
    assert client.post(url(job,"start"),json={}).status_code==401
    other=create_job(client,BOB)
    assert client.post(url(other,"start"),json={},headers=BOB).status_code==409

def test_only_research_snapshot_is_read_and_corruption_blocks_send(env,monkeypatch):
    root,app,client,job=env
    dataset=create_dataset(app,client,job)
    parts=dataset["payload"]["partitions"]
    from hpr.research_pipeline import strategy_configuration as module
    real=module.verified_snapshot
    checked=[]
    def verify(root,job,descriptor):
        assert descriptor["partition"]=="research"
        checked.append(descriptor["sha256"])
        return real(root,job,descriptor)
    monkeypatch.setattr(module,"verified_snapshot",verify)
    # Corrupted holdout is not read at stage 3; final validation must detect it separately.
    holdout=job_dir(root,job,"snapshots")/(parts["holdout"]["sha256"]+".jsonl")
    holdout.chmod(0o600);holdout.write_bytes(b"corrupt")
    assert client.post(url(job,"preview"),json={},headers=ALICE).status_code==200
    assert client.post(url(job,"start"),json={},headers=ALICE).status_code==200
    p=state(client,job)["stages"][1]["outgoing"][0]
    assert checked==[parts["research"]["sha256"]]*2
    research=job_dir(root,job,"snapshots")/(parts["research"]["sha256"]+".jsonl")
    research.chmod(0o600);research.write_bytes(b"corrupt")
    assert client.post(url(job,"preview"),json={},headers=ALICE).status_code==409
    assert send(client,job,p["id"],"backtest_quality").status_code==409

def test_interrupted_configuration_resume(env):
    root,app,client,job=env
    create_dataset(app,client,job,holdout=False)
    store=app.state.research_pipeline
    config=StrategyInput(rr=[2]).normalized()
    r=store.reserve(OWNER,job,STAGE,config,ENGINE)["run"]
    store.recover_interrupted()
    route=url(job,r["id"]+"/resume")
    assert client.post(route,headers=BOB).status_code==404
    resumed=client.post(route,headers=ALICE)
    assert resumed.status_code==200,resumed.text
    assert resumed.json()["attempt"]==2 and resumed.json()["status"]=="completed"
    assert state(client,job)["stages"][1]["outgoing"][0]["payload"]["grid"]["combination_count"]==144
    assert client.post(route,headers=ALICE).status_code==409
