"""Stage 4 quality/partition/lineage acceptance; no optimization is executed."""
from datetime import date,timedelta
from hashlib import sha256
from pathlib import Path
import time

import pytest
from fastapi.testclient import TestClient

from hpr.historical import create_historical_app,day_stamp
from hpr.backtest.optimization import OptimizationConfig,position_size
from hpr.research_pipeline.execution import ExecutionInput,STAGE,ENGINE,partition_quality
from hpr.research_pipeline.historical_data import job_dir,verified_snapshot
from hpr.research_pipeline.store import PipelineError
from hpr.backtest.engine import Candle

PREFIX="/research-pipeline/api"
ALICE={"x-hpr-user":"alice"}
BOB={"x-hpr-user":"bob"}
OWNER=sha256(b"alice").hexdigest()
START=date(2024,1,15);END=date(2024,1,25)

def route(job,action):return PREFIX+"/jobs/"+job+"/execution/"+action
def state(client,job):return client.get(PREFIX+"/jobs/"+job,headers=ALICE).json()
def handoff(client,job,package,target,headers=ALICE):
    return client.post(PREFIX+"/jobs/"+job+"/handoff",json={"package_id":package,"destination":target},headers=headers)

@pytest.fixture
def env(tmp_path,monkeypatch):
    monkeypatch.setenv("HPR_REQUIRE_ACCOUNT","1")
    app=create_historical_app(tmp_path,"/hpr-historical-data")
    client=TestClient(app)
    job=client.post(PREFIX+"/jobs",json={"name":"Execution test"},headers=ALICE).json()["id"]
    return tmp_path,app,client,job

def prepare(app,client,job,sparse=False,symbol="XAUUSD",holdout=True,strategy_config=None,pattern=False,seed_cache=True):
    history=app.state.historical_pipeline.histories[symbol,"dukascopy"]
    for i in range(-3,10):
        day=START+timedelta(days=i)
        count=30 if sparse else 1440
        price=2000. if symbol=="XAUUSD" else 1.1
        rows=[(day_stamp(day)+60*j,price,price+.0001,price-.0001,price,None,0) for j in range(count)] if day.weekday()<5 else []
        if pattern:
            rows=[(t,price,price+.8,price-.1,price+.7,None,0) if j%12==6 else (t,price,price+.1,price-.1,price,None,0) for j,(t,*_) in enumerate(rows)]
        if pattern=="winning":
            rows=[(t,price+.2,price+1.4,price+.15,price+.7,None,0) if j%12==7 else row
                  for j,row in enumerate(rows) for t in [row[0]]]
        if seed_cache:history.save(rows,[(day.isoformat(),len(rows))])
    data={"symbol":symbol,"source":"dukascopy","start":START.isoformat(),"end_exclusive":END.isoformat()}
    if holdout:data.update(holdout_start="2024-01-12",holdout_end_exclusive=START.isoformat())
    response=client.post(PREFIX+"/jobs/"+job+"/historical/start",json=data,headers=ALICE)
    assert response.status_code==200,response.text
    for _ in range(500):
        stage=state(client,job)["stages"][0]
        if stage["outgoing"]:break
        assert stage["runs"][0]["status"]=="running",stage
        time.sleep(.01)
    else:pytest.fail("Dataset not ready")
    dataset=stage["outgoing"][0]
    assert dataset["decision"]=="passed"
    assert handoff(client,job,dataset["id"],"strategy_configuration").status_code==200
    response=client.post(PREFIX+"/jobs/"+job+"/strategy/start",json=strategy_config or {},headers=ALICE)
    assert response.status_code==200,response.text
    strategy=state(client,job)["stages"][1]["outgoing"][0]
    assert handoff(client,job,strategy["id"],STAGE).status_code==200
    return dataset,strategy

def defaults(client,job):
    r=client.get(route(job,"defaults"),headers=ALICE)
    assert r.status_code==200,r.text
    return r.json()["config"]

def test_pass_preview_freeze_partition_and_handoff(env,monkeypatch):
    root,app,client,job=env
    dataset,strategy=prepare(app,client,job)
    spec=defaults(client,job)
    assert spec["capital"]==10000 and spec["risk_percent"]==[1]
    assert spec["sizing_modes"]==["initial_risk","equity_risk"]
    assert spec["oos_start"]=="2024-01-21T00:00"
    # Stage 4 must never execute optimize nor read holdout.
    import hpr.research_pipeline.execution as module
    real=module.verified_snapshot
    checked=[]
    def verify(root,job,desc):
        assert desc["partition"]!="holdout"
        checked.append(desc["partition"])
        return real(root,job,desc)
    monkeypatch.setattr(module,"verified_snapshot",verify)
    monkeypatch.setattr("hpr.backtest.optimization.evaluate",lambda *a,**k:pytest.fail("backtest executed"))
    p=client.post(route(job,"preview"),json=spec,headers=ALICE)
    assert p.status_code==200,p.text
    preview=p.json()
    assert preview["quality_decision"]=="passed"
    assert preview["grid"]["execution_combinations"]==3168
    assert preview["strategy_package_id"]==strategy["id"]
    assert preview["dataset"]["package_id"]==dataset["id"]
    assert preview["quality"]["training"]["count"]==5*1440
    assert preview["quality"]["oos"]["count"]==3*1440
    assert preview["training_config"]["validation_start"] is None
    assert preview["oos_config"]["validation_start"] is None
    assert preview["training_config"]["end"]+60==preview["oos_config"]["start"]
    assert not state(client,job)["stages"][2]["runs"]
    assert len(list(job_dir(root,job,"snapshots").glob("*.jsonl")))==2
    r=client.post(route(job,"start"),json=spec,headers=ALICE)
    assert r.status_code==200,r.text
    assert r.json()["run"]["status"]=="completed"
    package=state(client,job)["stages"][2]["outgoing"][0]
    assert package["type"]=="execution_spec" and package["decision"]=="passed"
    assert package["payload"]==preview and package["inputs"]==[{"id":strategy["id"],"sha256":strategy["sha256"]}]
    parts=preview["partitions"]
    training=verified_snapshot(root,job,parts["training"]);oos=verified_snapshot(root,job,parts["oos"])
    assert training+oos==verified_snapshot(root,job,dataset["payload"]["partitions"]["research"])
    assert sha256(training).hexdigest()==parts["training"]["sha256"]
    assert OptimizationConfig.model_validate(preview["training_config"]).total==3168
    changed=dict(spec,sizing_modes=list(reversed(spec["sizing_modes"])),fixed_lots=5)
    duplicate=client.post(route(job,"start"),json=changed,headers=ALICE)
    assert duplicate.json()["duplicate"] is True
    assert handoff(client,job,package["id"],"optimization").status_code==200
    assert state(client,job)["stages"][3]["incoming"][0]["id"]==package["id"]
    assert client.post(route(job,"start"),json=dict(spec,capital=20000),headers=ALICE).status_code==409
    assert "holdout" not in checked

def test_quality_failure_only_final_report(env):
    root,app,client,job=env
    prepare(app,client,job,sparse=True)
    spec=defaults(client,job)
    p=client.post(route(job,"preview"),json=spec,headers=ALICE).json()
    assert p["quality_decision"]=="insufficient_data"
    assert "weekday_coverage_or_gap" in p["quality"]["training"]["issues"]
    assert "minimum_candles" in p["quality"]["oos"]["issues"]
    assert client.post(route(job,"start"),json=spec,headers=ALICE).status_code==200
    package=state(client,job)["stages"][2]["outgoing"][0]
    assert package["decision"]=="insufficient_data"
    assert package["destination"]=="final_report"
    assert handoff(client,job,package["id"],"optimization").status_code==409
    assert handoff(client,job,package["id"],"final_report").status_code==200

def test_sizing_modes_cost_quantity_and_limit(env):
    _,app,client,job=env
    prepare(app,client,job,symbol="EURUSD",holdout=False)
    spec=defaults(client,job)
    assert spec["contract_size"]==100000 and spec["pip_size"]==.0001 and spec["tick_size"]==.00001
    spec.update(sizing_modes=["fixed_volume","initial_risk","equity_risk"],risk_percent=[.5,1],fixed_lots=.02,spread=.0002,slippage=.00001,commission=1)
    p=client.post(route(job,"preview"),json=spec,headers=ALICE)
    assert p.status_code==200,p.text
    payload=p.json()
    assert payload["grid"]["execution_combinations"]==1584*5
    cfg=OptimizationConfig.model_validate(payload["training_config"])
    assert cfg.quantity==2000
    fixed=position_size(cfg,{"sizing_mode":"fixed_volume"},10000,1.1,1.09,1)
    assert fixed["lots"]==.02
    initial=position_size(cfg,{"sizing_mode":"initial_risk","risk_percent":1},12000,1.1,1.09,1)
    equity=position_size(cfg,{"sizing_mode":"equity_risk","risk_percent":1},12000,1.1,1.09,1)
    assert initial["risk_target"]==100 and equity["risk_target"]==120
    assert initial["planned_stop_loss"]<=100 and equity["planned_stop_loss"]<=120
    assert client.post(route(job,"preview"),json=dict(spec,risk_percent=list(range(1,21))),headers=ALICE).status_code==409
    assert client.post(route(job,"preview"),json=dict(spec,spread=10),headers=ALICE).status_code==409

@pytest.mark.parametrize("changes",[
 {"oos_start":"2024-01-15T00:00"},{"oos_start":"2024-01-25T00:00"},{"oos_start":"2024-01-21T00:00Z"},
 {"end_exclusive":"2024-05-01"},{"sizing_modes":[]},{"sizing_modes":["equity_risk","equity_risk"]},
 {"risk_percent":[0]},{"risk_percent":[1,1]},{"capital":0},{"pip_size":.001,"tick_size":.01},
 {"pip_size":.015,"tick_size":.01},{"lot_step":.03},{"min_lot":2,"max_lot":1},{"sizing_modes":["fixed_volume"],"fixed_lots":.001},
 {"spread":-1},{"commission":-1},{"min_daily_coverage_pct":49},{"max_daily_gap_minutes":721},{"min_weekdays":0},
 {"min_eligible_windows":0},{"tick_size":1e-300},{"holdout":True},
])
def test_invalid_input_no_run(env,changes):
    _,app,client,job=env
    body=dict(start=START.isoformat(),end_exclusive=END.isoformat(),oos_start="2024-01-21T00:00")
    body.update(changes)
    assert client.post(route(job,"preview"),json=body,headers=ALICE).status_code==422
    assert client.post(route(job,"start"),json=body,headers=ALICE).status_code==422
    assert state(client,job)["stages"][2]["runs"]==[]

def test_lineage_access_and_corruption_resume(env):
    root,app,client,job=env
    assert client.get(route(job,"defaults"),headers=ALICE).status_code==409
    dataset,strategy=prepare(app,client,job)
    assert client.get(route(job,"defaults"),headers=BOB).status_code==404
    assert client.get(route(job,"defaults")).status_code==401
    spec=defaults(client,job)
    assert client.post(route(job,"start"),json=spec,headers=BOB).status_code==404
    assert client.post(route(job,"preview"),json=dict(spec,start="2024-01-14"),headers=ALICE).status_code==409
    # Corrupted reserved holdout is not accessed in stage 4.
    holdout=job_dir(root,job,"snapshots")/(dataset["payload"]["partitions"]["holdout"]["sha256"]+".jsonl")
    holdout.chmod(0o600);holdout.write_bytes(b"corrupt")
    store=app.state.research_pipeline
    run=store.reserve(OWNER,job,STAGE,ExecutionInput.model_validate(spec).normalized(),ENGINE)["run"]
    store.recover_interrupted()
    route_resume=route(job,run["id"]+"/resume")
    assert client.post(route_resume,headers=BOB).status_code==404
    resumed=client.post(route_resume,headers=ALICE)
    assert resumed.status_code==200,resumed.text
    assert resumed.json()["attempt"]==2
    p=state(client,job)["stages"][2]["outgoing"][0]
    training=job_dir(root,job,"snapshots")/(p["payload"]["partitions"]["training"]["sha256"]+".jsonl")
    training.chmod(0o600);training.write_bytes(b"corrupt")
    assert handoff(client,job,p["id"],"optimization").status_code==409

def test_quality_partial_day_and_gaps():
    a=day_stamp(START)
    cfg=ExecutionInput(start=START.isoformat(),end_exclusive=END.isoformat(),oos_start="2024-01-21T00:00",min_candles=1,min_weekdays=1,min_eligible_windows=1).normalized()
    bars=[Candle(a+i*60,2,2,2,2) for i in range(60)]
    q=partition_quality(bars,a,a+3600,cfg,20)
    assert q["decision"]=="passed" and q["eligible_contiguous_windows"]==39
    q=partition_quality(bars[:20]+bars[40:],a,a+3600,cfg,20)
    assert q["decision"]=="insufficient_data" and q["longest_contiguous_bars"]==20
    assert q["internal_missing_minutes"]==20
