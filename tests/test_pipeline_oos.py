"""Frozen out-of-sample evaluation; no selection on OOS and no holdout access."""
import csv
import io
import threading
import time

import pytest
from test_pipeline_selection import ready, run as select_run, done as select_done
from test_pipeline_execution import env,state,handoff,PREFIX,ALICE,BOB
from hpr.research_pipeline import oos as module
from hpr.research_pipeline.historical_data import job_dir
from hpr.backtest import optimization as engine

def setup_oos(env,pattern="winning",**overrides):
    root,app,client,job=env
    dataset,execution,opt=ready(env,pattern)
    config=dict(methods=["profit","drawdown","pareto"],scope="filtered",min_trades=1,min_pf=0,max_drawdown_pct=100000,profitable_only=False)
    config.update(overrides)
    select_run(client,job,**config)
    candidate=select_done(client,job)["outgoing"][0]
    assert candidate["decision"]=="passed"
    assert handoff(client,job,candidate["id"],"oos").status_code==200
    return dataset,execution,candidate

def url(job,tail):return PREFIX+"/jobs/"+job+"/oos/"+tail

def run(client,job,**settings):
    response=client.post(url(job,"start"),json=settings,headers=ALICE)
    assert response.status_code==200,response.text
    return response.json()

def done(client,job,status="completed"):
    for _ in range(1000):
        s=state(client,job)["stages"][5]
        if s["runs"][0]["status"]==status:return s
        assert s["runs"][0]["status"]=="running",s
        time.sleep(.02)
    raise AssertionError("Timeout")

def act(client,job,run,a):
    return client.post(url(job,run+"/action"),json={"action":a},headers=ALICE)

def test_frozen_real_oos_methods_export_handoff(env,monkeypatch):
    root,app,client,job=env
    assert client.post(url(job,"start"),json={},headers=ALICE).status_code==409
    dataset,ex,candidate=setup_oos(env)
    # OOS reads only committed training ancestry metadata/manifest + OOS snapshot.
    for d in dataset["payload"]["partitions"].values():
        f=job_dir(root,job,"snapshots")/(d["sha256"]+".jsonl");f.chmod(0o600);f.write_bytes(b"corrupt")
    p=client.get(url(job,"preview"),headers=ALICE).json()
    assert p["training"]["end_exclusive_utc"]==p["oos"]["start_utc"]
    original=engine.evaluate;calls=[]
    def evaluate(bars,cfg,params,signals,**kw):
        assert cfg.model_dump()==ex["payload"]["oos_config"]
        assert all(cfg.start<=b.time<=cfg.end for b in bars)
        assert cfg.validation_start is None
        calls.append(params.copy())
        return original(bars,cfg,params,signals,**kw)
    monkeypatch.setattr(engine,"evaluate",evaluate)
    settings=dict(min_trades=1,min_pf=0,max_drawdown_pct=100000)
    r=run(client,job,**settings)["run"]["id"]
    s=done(client,job);out=s["outgoing"][0];v=out["payload"]
    assert out["decision"]=="passed",v["summary"]
    assert v["results"]["count"]==candidate["payload"]["candidate_count"]==len(calls)==4
    assert v["summary"]["advance"]==len(v["advance_ids"])>0
    assert v["holdout_status"]=="not_run"
    assert run(client,job,**settings)["duplicate"]
    assert client.post(url(job,"start"),json=dict(settings,min_trades=2),headers=ALICE).status_code==409
    assert client.get(url(job,r+"/results"),headers=BOB).status_code==404
    response=client.get(url(job,r+"/export?format=json"),headers=ALICE);assert response.status_code==200,response.text
    report=response.json();rows=report["rows"]
    assert [row["parameters"] for row in rows]==calls
    cfg=engine.OptimizationConfig.model_validate(p["config"])
    bars=module.read_oos(root,job,p["oos"])
    for row in rows:
        metric=original(bars,cfg,row["parameters"],engine.qualify(engine.candidates(bars,row["parameters"]["range_bars"],cfg.pip_size),cfg,row["parameters"]))["metrics"]
        assert all(row["oos"]["metrics"][k]==x for k,x in metric.items())
        assert row["oos"]["equity_curve"][0]["equity"]==cfg.capital
        assert row["oos"]["equity_curve"][-1]["equity"]==metric["final_equity"]
        assert client.get(url(job,r+"/details/"+str(row["id"])),headers=ALICE).json()==row
    assert v["summary"]["methods"]["profit"]["initial_risk"]["total"]==2
    assert client.get(url(job,r+"/results?mode=initial_risk"),headers=ALICE).json()["count"]==2
    assert client.get(url(job,r+"/results?method=profit&mode=initial_risk"),headers=ALICE).json()["count"]==2
    assert len(list(csv.DictReader(io.StringIO(client.get(url(job,r+"/export?format=csv"),headers=ALICE).text))))==4
    assert handoff(client,job,out["id"],"robustness").status_code==200
    with app.state.research_pipeline.tx() as db:
        db.execute("UPDATE oos_results SET sha256='bad' WHERE run_id=? AND scenario=1",(r,))
    assert handoff(client,job,out["id"],"robustness").status_code==409

def test_negative_oos_and_predeclared_gate(env):
    _,app,client,job=env
    setup_oos(env)
    r=run(client,job,min_trades=10000000)["run"]["id"]
    s=done(client,job);out=s["outgoing"][0]
    assert out["decision"]=="no_qualified_strategy"
    assert out["payload"]["summary"]["failure_reasons"]["trades"]==4
    assert out["payload"]["advance_ids"]==[]
    assert handoff(client,job,out["id"],"robustness").status_code==409
    assert handoff(client,job,out["id"],"final_report").status_code==200

def test_corrupt_oos_blocks_execution(env,monkeypatch):
    root,app,client,job=env;_,ex,_=setup_oos(env)
    d=ex["payload"]["partitions"]["oos"]
    f=job_dir(root,job,"snapshots")/(d["sha256"]+".jsonl");f.chmod(0o600);f.write_bytes(b"bad")
    monkeypatch.setattr(engine,"evaluate",lambda *a,**kw:pytest.fail("Invalid OOS evaluated"))
    run(client,job)
    assert "checksum" in done(client,job,"failed")["runs"][0]["error"].lower()
    assert not state(client,job)["stages"][5]["outgoing"]

def test_pause_resume_checkpoint(env,monkeypatch):
    _,app,client,job=env;setup_oos(env)
    entered=threading.Event();release=threading.Event();calls=[]
    original=engine.evaluate
    def blocking(*args,**kw):
        calls.append(args[2])
        if len(calls)==2:
            entered.set();assert release.wait(10)
        return original(*args,**kw)
    monkeypatch.setattr(engine,"evaluate",blocking)
    r=run(client,job,min_trades=1,min_pf=0,max_drawdown_pct=100000)["run"]["id"]
    try:
        assert entered.wait(10)
        assert act(client,job,r,"pause").status_code==200
        assert done(client,job,"paused")["runs"][0]["progress"]["done"]==1
        assert act(client,job,r,"stop").status_code==200
        assert act(client,job,r,"resume").status_code==409
    finally:release.set()
    for _ in range(500):
        response=act(client,job,r,"resume")
        if response.status_code==200:break
        time.sleep(.02)
    else:raise AssertionError(response.text)
    assert done(client,job)["runs"][0]["attempt"]==2
    assert len(calls)==5 and calls[1]==calls[2] and calls.count(calls[0])==1

def test_exploratory_and_zero_trades():
    m=dict(trades=0,net_profit=0,profit_factor=None,gross_profit=0,gross_loss=0,max_drawdown_pct=0)
    assert module.failure_reasons(m,module.OOSInput())==["trades","profit","pf_undefined"]
    summary=module.Summary()
    summary.add(dict(candidate=dict(id=1,qualified=False,methods=[]),oos=dict(metrics=dict(m,net_profit=10,trades=1)),
                     oos_pass=True,advance=False,failure_reasons=[],comparison={}))
    assert summary.result()["exploratory_oos_pass"]==1 and summary.result()["advance"]==0

@pytest.mark.parametrize("body",[{"min_trades":0},{"min_pf":-1},{"max_drawdown_pct":-1},{"risk_percent":2},{"oos_start":0}])
def test_invalid_settings(body):
    with pytest.raises(ValueError):module.OOSInput.model_validate(body)
