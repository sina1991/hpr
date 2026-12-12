"""Research-only robustness and immutable final nomination."""
import csv
import io
import time
import threading
import pytest
from test_pipeline_oos import setup_oos,run as oos_run,done as oos_done
from test_pipeline_execution import env,state,handoff,PREFIX,ALICE,BOB
from hpr.research_pipeline import robustness as module
from hpr.research_pipeline.historical_data import job_dir
from hpr.historical import BACKTEST_SLOT

SETTINGS=dict(stress=[dict(spread_ticks=1,slippage_ticks=0,commission_usd=0)],min_cost_retention_pct=0,max_stress_dd_pct=100000,
              min_neighbor_pass_pct=0,min_neighbor_retention_pct=0,train_days=2,test_days=2,min_folds=1,min_fold_trades=1,min_fold_pass_pct=0,
              mc_paths=20,mc_min_trades=1,mc_min_positive_pct=0,mc_max_p95_dd_pct=100000)
def setup(env):
    root,app,client,job=env
    dataset,ex,_=setup_oos(env)
    oos_run(client,job,min_trades=1,min_pf=0,max_drawdown_pct=100000)
    out=oos_done(client,job)["outgoing"][0]
    assert out["decision"]=="passed"
    assert handoff(client,job,out["id"],"robustness").status_code==200
    return dataset,ex,out

def url(job,tail):return PREFIX+"/jobs/"+job+"/robustness/"+tail

def start(client,job,**changes):
    r=client.post(url(job,"start"),json=dict(SETTINGS,**changes),headers=ALICE)
    assert r.status_code==200,r.text
    return r.json()

def done(client,job,status="completed"):
    for _ in range(1000):
        s=state(client,job)["stages"][6]
        if s["runs"][0]["status"]==status:return s
        assert s["runs"][0]["status"]=="running",s
        time.sleep(.02)
    raise AssertionError("Timeout")

def test_all_diagnostics_and_locked_nomination(env):
    root,app,client,job=env
    assert client.post(url(job,"start"),json={},headers=ALICE).status_code==409
    dataset,ex,oos=setup(env)
    # Whole Research and reserved Holdout are unavailable. Only separate Training/OOS read.
    for d in dataset["payload"]["partitions"].values():
        f=job_dir(root,job,"snapshots")/(d["sha256"]+".jsonl");f.chmod(0o600);f.write_bytes(b"corrupt")
    p=client.get(url(job,"preview"),headers=ALICE).json()
    assert p["candidate_count"]==len(oos["payload"]["advance_ids"])
    run=start(client,job)["run"]["id"]
    out=done(client,job)["outgoing"][0];v=out["payload"]
    assert out["decision"]=="passed",v
    assert v["holdout_status"]=="not_run"
    assert start(client,job)["duplicate"]
    assert client.post(url(job,"start"),json=dict(SETTINGS,mc_seed=99),headers=ALICE).status_code==409
    assert client.get(url(job,run+"/results"),headers=BOB).status_code==404
    response=client.get(url(job,run+"/export?format=json"),headers=ALICE)
    assert response.status_code==200,response.text
    rows=response.json()["rows"]
    assert [r["id"] for r in rows]==oos["payload"]["advance_ids"]
    assert v["nominated_id"]==min((r for r in rows if r["advance"]),key=module.nomination)["id"]
    for r in rows:
        base=client.get(PREFIX+"/jobs/"+job+"/oos/"+oos["run_id"]+"/details/"+str(r["id"]),headers=ALICE).json()
        assert r["baseline"]==base["oos"]["metrics"] and r["parameters"]==base["parameters"]
        assert set(r["tests"])==set(module.MODULES)
        for neighbor in r["tests"]["sensitivity"]["neighbors"]:
            assert [k for k in r["parameters"] if r["parameters"][k]!=neighbor["parameters"][k]]==[neighbor["axis"]]
        for mode,group in r["tests"]["walk_forward"]["modes"].items():
            assert group["count"]>=1
            prev=None
            for fold in group["folds"]:
                assert p["training"]["start_utc"]<=fold["train_start"]<fold["test_start"]<fold["test_end_exclusive"]<=p["oos"]["end_exclusive_utc"]
                if prev:assert fold["test_start"]==prev["test_end_exclusive"]
                prev=fold
        assert r["tests"]["monte_carlo"]["paths"]==20
        assert client.get(url(job,run+"/details/"+str(r["id"])),headers=ALICE).json()==r
    assert len(list(csv.DictReader(io.StringIO(client.get(url(job,run+"/export?format=csv"),headers=ALICE).text))))==len(rows)
    assert client.get(url(job,run+"/results?view=passed"),headers=ALICE).json()["count"]==len(v["advance_ids"])
    assert handoff(client,job,out["id"],"final_validation").status_code==200
    with app.state.research_pipeline.tx() as db:db.execute("UPDATE robustness_results SET sha256='bad' WHERE run_id=?",(run,))
    assert handoff(client,job,out["id"],"final_validation").status_code==409

def test_negative_and_final_report(env):
    _,app,client,job=env;setup(env)
    start(client,job,min_neighbor_count=10)
    out=done(client,job)["outgoing"][0]
    assert out["decision"]=="no_qualified_strategy"
    assert out["payload"]["nominated_id"] is None
    assert handoff(client,job,out["id"],"final_validation").status_code==409
    assert handoff(client,job,out["id"],"final_report").status_code==200

def test_corrupt_training_blocks(env):
    root,app,client,job=env;_,ex,_=setup(env)
    d=ex["payload"]["partitions"]["training"]
    f=job_dir(root,job,"snapshots")/(d["sha256"]+".jsonl");f.chmod(0o600);f.write_bytes(b"bad")
    start(client,job)
    assert not done(client,job,"failed")["outgoing"]

def test_monte_carlo_and_folds():
    s=module.RobustnessInput(mc_paths=20,mc_min_trades=1,train_days=2,test_days=1)
    a=module.monte_carlo([10,20,30],100,s,1)
    assert a==module.monte_carlo([10,20,30],100,s,1)
    assert a["positive_pct"]==100 and a["p95_drawdown_pct"]==a["ruin_pct"]==0 and a["passed"]
    assert module.monte_carlo([-200],100,s,1)["ruin_pct"]==100
    assert module.monte_carlo([],100,s,1)["status"]=="insufficient_trades"
    assert list(module.folds(0,4*86400,s,"rolling"))==[(0,172800,259200),(86400,259200,345600)]
    assert list(module.folds(0,4*86400,s,"anchored"))==[(0,172800,259200),(0,259200,345600)]
    with pytest.raises(ValueError):module.RobustnessInput(stress=[dict(spread_ticks=0,slippage_ticks=0,commission_usd=0)])

def test_pause_resume(env,monkeypatch):
    _,app,client,job=env;setup(env)
    entered=threading.Event();release=threading.Event();calls=[]
    original=module.evaluate_candidate
    def blocking(*args,**kw):
        calls.append(args[0]["candidate"]["id"])
        if len(calls)==2:
            entered.set();assert release.wait(10)
        return original(*args,**kw)
    monkeypatch.setattr(module,"evaluate_candidate",blocking)
    run=start(client,job)["run"]["id"]
    try:
        assert entered.wait(10)
        assert client.post(url(job,run+"/action"),json={"action":"pause"},headers=ALICE).status_code==200
        assert done(client,job,"paused")["runs"][0]["progress"]["done"]==1
    finally:release.set()
    for _ in range(500):
        if BACKTEST_SLOT.acquire(blocking=False):BACKTEST_SLOT.release();break
        time.sleep(.02)
    assert client.post(url(job,run+"/action"),json={"action":"resume"},headers=ALICE).status_code==200
    assert done(client,job)["outgoing"]
    assert calls.count(calls[0])==1 and calls.count(calls[1])==2
