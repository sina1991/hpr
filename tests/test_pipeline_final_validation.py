"""Final holdout: no candidate substitution, provenance and owner-wide atomic claims."""
import csv
import io
import time
import threading
import pytest
from test_pipeline_execution import env,state,handoff,PREFIX,ALICE,BOB,OWNER
from test_pipeline_optimization import setup as opt_setup,start as opt_start,wait as opt_done
from test_pipeline_selection import run as sel_run,done as sel_done
from test_pipeline_oos import run as oos_run,done as oos_done
from test_pipeline_robustness import start as rob_start,done as rob_done
from hpr.research_pipeline import final_validation as module
from hpr.research_pipeline.historical_data import job_dir
from hpr.historical import BACKTEST_SLOT

SETTINGS=dict(confirm_unseen=True,min_trades=1,min_pf=0,max_drawdown_pct=100000,min_retention_pct=0)
def setup(env,holdout=True,quality=True,seed_cache=True):
    root,app,client,job=env
    ds,ex=opt_setup(env,"winning",config_overrides={"min_weekdays":1} if quality else {},holdout=holdout,seed_cache=seed_cache)
    opt_start(client,job);p=opt_done(client,job)["outgoing"][0]
    assert handoff(client,job,p["id"],"scenario_selection").status_code==200
    sel_run(client,job,methods=["profit","drawdown"],scope="filtered",min_trades=1,min_pf=0,max_drawdown_pct=100000,profitable_only=False)
    p=sel_done(client,job)["outgoing"][0]
    assert handoff(client,job,p["id"],"oos").status_code==200
    oos_run(client,job,min_trades=1,min_pf=0,max_drawdown_pct=100000)
    p=oos_done(client,job)["outgoing"][0]
    assert handoff(client,job,p["id"],"robustness").status_code==200
    rob_start(client,job);p=rob_done(client,job)["outgoing"][0]
    assert p["decision"]=="passed"
    assert handoff(client,job,p["id"],"final_validation").status_code==200
    return ds,ex,p

def url(job,tail):return PREFIX+"/jobs/"+job+"/final-validation/"+tail

def start(client,job,**changes):
    r=client.post(url(job,"start"),json=dict(SETTINGS,**changes),headers=ALICE)
    assert r.status_code==200,r.text
    return r.json()

def done(client,job,status="completed"):
    for _ in range(1000):
        s=state(client,job)["stages"][7]
        if s["runs"][0]["status"]==status:return s
        assert s["runs"][0]["status"]=="running",s
        time.sleep(.02)
    raise AssertionError("Timeout")

def test_one_frozen_candidate_and_report(env,monkeypatch):
    root,app,client,job=env
    assert client.post(url(job,"start"),json=SETTINGS,headers=ALICE).status_code==409
    ds,ex,rob=setup(env);v=rob["payload"];hold=ds["payload"]["partitions"]["holdout"]
    reads=[];original=module.read_holdout
    def read(root,job,d):
        reads.append(d["sha256"]);return original(root,job,d)
    monkeypatch.setattr(module,"read_holdout",read)
    preview=client.get(url(job,"preview"),headers=ALICE).json()
    assert preview["holdout_status"]=="available" and not reads
    assert preview["nominated_id"]==v["nominated_id"]
    assert client.post(url(job,"start"),json={},headers=ALICE).status_code==409
    assert client.post(url(job,"start"),json=dict(SETTINGS,nominated_id=99),headers=ALICE).status_code==422
    # Whole Research file is not accessed, only verification of locked Training/OOS manifests.
    d=ds["payload"]["partitions"]["research"];f=job_dir(root,job,"snapshots")/(d["sha256"]+".jsonl");f.chmod(0o600);f.write_bytes(b"corrupt")
    actual=module.engine.evaluate;calls=[]
    def engine(bars,cfg,params,signals,**kw):
        assert cfg.start==module.date_bound(hold["start"]) and cfg.end==module.date_bound(hold["end_exclusive"])-60
        assert cfg.model_dump(exclude={"start","end"})==module.engine.OptimizationConfig.model_validate(v["oos_config"]).model_dump(exclude={"start","end"})
        assert params==v["nominated_parameters"]
        assert all(cfg.start<=b.time<=cfg.end for b in bars)
        assert cfg.validation_start is None
        calls.append(params)
        return actual(bars,cfg,params,signals,**kw)
    monkeypatch.setattr(module.engine,"evaluate",engine)
    run=start(client,job)["run"]["id"];out=done(client,job)["outgoing"][0]
    assert out["decision"]=="passed",out["payload"]
    result=out["payload"]
    assert calls==[v["nominated_parameters"]] and reads==[hold["sha256"]]
    assert result["holdout_status"]=="evaluated" and result["independence"]["scope"]=="same_account_local_registry"
    assert start(client,job)["duplicate"]
    assert client.post(url(job,"start"),json=dict(SETTINGS,min_trades=2),headers=ALICE).status_code==409
    assert client.get(url(job,run+"/result"),headers=BOB).status_code==404
    report=client.get(url(job,run+"/export?format=json"),headers=ALICE).json()["report"]
    assert report["equity_curve"][0]["equity"]==preview["config"]["capital"]
    assert report["metrics"]==result["holdout_metrics"]
    assert report["metrics"]["trades"]==len(report["trades"])>0
    assert report["equity_curve"][-1]["equity"]==report["metrics"]["final_equity"]
    trades=client.get(url(job,run+"/trades?limit=1"),headers=ALICE).json()
    assert trades["rows"]==report["trades"][:1] and trades["count"]==len(report["trades"])
    csv_rows=list(csv.DictReader(io.StringIO(client.get(url(job,run+"/export?format=csv"),headers=ALICE).text)))
    assert csv_rows[0]["row_type"]=="summary" and len(csv_rows)==len(report["trades"])+1
    assert handoff(client,job,out["id"],"forward_paper").status_code==200
    assert len(calls)==1
    f=job_dir(root,job,"final-validation")/(result["artifact"]["sha256"]+".json");f.chmod(0o600);f.write_bytes(b"bad")
    assert handoff(client,job,out["id"],"forward_paper").status_code==409

def test_negative_never_substitute(env,monkeypatch):
    _,app,client,job=env;_,_,rob=setup(env)
    actual=module.engine.evaluate;calls=[]
    def wrapped(*a,**kw):calls.append(a[2]);return actual(*a,**kw)
    monkeypatch.setattr(module.engine,"evaluate",wrapped)
    start(client,job,min_trades=10000000)
    out=done(client,job)["outgoing"][0]
    assert out["decision"]=="failed" and "trades" in out["payload"]["failure_reasons"]
    assert calls==[rob["payload"]["nominated_parameters"]]
    assert handoff(client,job,out["id"],"forward_paper").status_code==409
    assert handoff(client,job,out["id"],"final_report").status_code==200

def test_quality_failure_no_replay(env,monkeypatch):
    _,app,client,job=env;setup(env,quality=False)
    monkeypatch.setattr(module.engine,"evaluate",lambda *a,**k:pytest.fail("Insufficient holdout evaluated"))
    start(client,job);out=done(client,job)["outgoing"][0]
    assert out["decision"]=="insufficient_data" and out["payload"]["holdout_metrics"] is None
    assert "minimum_weekdays" in out["payload"]["failure_reasons"]
    assert handoff(client,job,out["id"],"final_report").status_code==200

def test_prior_claim_blocks_other_job_and_prior_research(env):
    root,app,client,job=env;ds,_,_=setup(env)
    run=start(client,job)["run"]["id"];done(client,job)
    job2=client.post(PREFIX+"/jobs",json={"name":"Repeat"},headers=ALICE).json()["id"]
    setup((root,app,client,job2),seed_cache=False)
    assert client.get(url(job2,"preview"),headers=ALICE).json()["holdout_status"]=="holdout_previously_claimed"
    assert client.post(url(job2,"start"),json=SETTINGS,headers=ALICE).status_code==409
    assert not state(client,job2)["stages"][7]["runs"]
    fv=app.state.final_validation
    with app.state.research_pipeline.tx() as db:
        assert db.execute("SELECT COUNT(*) FROM holdout_claims").fetchone()[0]==1
        assert fv.conflict(db,OWNER,ds,ds["payload"]["partitions"]["holdout"],run) is None
        assert fv.conflict(db,"other-account",ds,ds["payload"]["partitions"]["holdout"]) is None

def test_overlap_prior_research_even_other_source(env):
    _,app,client,job=env;setup(env)
    other=app.state.research_pipeline.create_job(OWNER,"Earlier research")["id"]
    app.state.research_pipeline.reserve(OWNER,other,"historical_data",{"symbol":"XAUUSD","source":"csv","ranges":{"research":{"start":"2024-01-11","end_exclusive":"2024-01-13"}}},"historical-data-1")
    assert client.get(url(job,"preview"),headers=ALICE).json()["holdout_status"]=="holdout_overlaps_prior_research"
    assert client.post(url(job,"start"),json=SETTINGS,headers=ALICE).status_code==409

def test_missing_holdout_no_claim(env):
    _,app,client,job=env;setup(env,holdout=False)
    p=client.get(url(job,"preview"),headers=ALICE).json()
    assert p["holdout_status"]=="holdout_not_reserved" and p["holdout"] is None
    assert client.post(url(job,"start"),json=SETTINGS,headers=ALICE).status_code==409
    assert not state(client,job)["stages"][7]["runs"]

def test_corrupt_holdout_claim_survives_failure_resume(env):
    root,app,client,job=env;ds,_,_=setup(env)
    d=ds["payload"]["partitions"]["holdout"];f=job_dir(root,job,"snapshots")/(d["sha256"]+".jsonl");raw=f.read_bytes();f.chmod(0o600);f.write_bytes(b"bad")
    run=start(client,job)["run"]["id"];s=done(client,job,"failed")
    assert "checksum" in s["runs"][0]["error"].lower() and not s["outgoing"]
    assert start(client,job)["duplicate"]
    f.write_bytes(raw);f.chmod(0o400)
    for _ in range(100):
        r=client.post(url(job,run+"/action"),json={"action":"resume"},headers=ALICE)
        if r.status_code==200:break
        time.sleep(.02)
    assert r.status_code==200
    assert done(client,job)["outgoing"][0]["decision"]=="passed"
    with app.state.research_pipeline.tx() as db:assert db.execute("SELECT COUNT(*) FROM holdout_claims").fetchone()[0]==1

def test_pause_resume_same_claim_and_no_alternative(env,monkeypatch):
    _,app,client,job=env;setup(env)
    entered=threading.Event();release=threading.Event();calls=[]
    actual=module.engine.evaluate
    def blocking(*a,**kw):
        calls.append(a[2])
        if len(calls)==1:
            entered.set();assert release.wait(10)
        return actual(*a,**kw)
    monkeypatch.setattr(module.engine,"evaluate",blocking)
    run=start(client,job)["run"]["id"]
    try:
        assert entered.wait(10)
        assert client.post(url(job,run+"/action"),json={"action":"pause"},headers=ALICE).status_code==200
        assert done(client,job,"paused")["outgoing"]==[]
        assert client.post(url(job,"start"),json=dict(SETTINGS,min_pf=2),headers=ALICE).status_code==409
    finally:release.set()
    for _ in range(500):
        r=client.post(url(job,run+"/action"),json={"action":"resume"},headers=ALICE)
        if r.status_code==200:break
        time.sleep(.02)
    assert r.status_code==200
    s=done(client,job);assert s["runs"][0]["attempt"]==2 and s["outgoing"][0]["decision"]=="passed"
    assert len(calls)==2 and calls[0]==calls[1]
    with app.state.research_pipeline.tx() as db:assert db.execute("SELECT COUNT(*) FROM holdout_claims").fetchone()[0]==1
