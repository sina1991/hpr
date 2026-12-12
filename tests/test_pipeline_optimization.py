"""Stage 5 integration: real engine, isolation, durable resume, exports and handoff."""
import csv
import io
import threading
import time

from test_pipeline_execution import env,prepare,defaults,state,handoff,PREFIX,ALICE,BOB,OWNER,route
from hpr.research_pipeline import optimization as opt
from hpr.research_pipeline.historical_data import job_dir
from hpr.historical import BACKTEST_SLOT

SMALL=dict(range_bars=[5],max_range_pips=[200],breakout_pips=[0],body_ratio=[.5],rr=[1,2])

def setup(env,pattern=True,*,config_overrides=None,holdout=True,seed_cache=True):
    root,app,client,job=env
    dataset,_=prepare(app,client,job,strategy_config=SMALL,pattern=pattern,holdout=holdout,seed_cache=seed_cache)
    config=defaults(client,job)
    config.update(config_overrides or {})
    assert client.post(route(job,"start"),json=config,headers=ALICE).status_code==200
    spec=state(client,job)["stages"][2]["outgoing"][0]
    assert handoff(client,job,spec["id"],"optimization").status_code==200
    return dataset,spec

def path(job,tail):return PREFIX+"/jobs/"+job+"/optimization/"+tail

def start(client,job):
    r=client.post(path(job,"start"),json={},headers=ALICE)
    assert r.status_code==200,r.text
    return r.json()

def wait(client,job,status="completed"):
    for _ in range(1000):
        s=state(client,job)["stages"][3]
        if s["runs"][0]["status"]==status:return s
        assert s["runs"][0]["status"] in ("running",status),s
        time.sleep(.02)
    raise AssertionError("Timeout")

def action(client,job,run,a):
    return client.post(path(job,run+"/action"),json={"action":a},headers=ALICE)

def test_exhaustive_real_results_isolation_exports(env,monkeypatch):
    root,app,client,job=env
    assert client.post(path(job,"start"),json={},headers=ALICE).status_code==409
    dataset,spec=setup(env)
    # Corrupt all other partitions after the approved execution handoff.
    for d in [spec["payload"]["partitions"]["oos"],*dataset["payload"]["partitions"].values()]:
        f=job_dir(root,job,"snapshots")/(d["sha256"]+".jsonl");f.chmod(0o600);f.write_bytes(b"corrupt")
    read=opt.verified_snapshot;seen=[]
    def only_training(root,job,d):
        assert d["partition"]=="training";seen.append(d["partition"]);return read(root,job,d)
    monkeypatch.setattr(opt,"verified_snapshot",only_training)
    r=start(client,job);run=r["run"]["id"]
    s=wait(client,job);p=s["outgoing"][0]
    assert s["runs"][0]["progress"]["done"]==4
    assert p["payload"]["results"]["count"]==4 and p["payload"]["oos_status"]=="not_run"
    assert p["decision"]=="not_evaluated"
    assert seen==["training"]
    assert start(client,job)["duplicate"]
    assert client.post(path(job,"start"),json={"oos":True},headers=ALICE).status_code==422
    assert client.get(path(job,run+"/results"),headers=BOB).status_code==404
    assert client.get(path(job,run+"/results"),headers=ALICE).json()["count"]==4
    data=client.get(path(job,run+"/export?format=json"),headers=ALICE).json()
    assert len(data["results"])==4
    cfg=opt.engine.OptimizationConfig.model_validate(spec["payload"]["training_config"])
    bars=opt.training_bars(root,job,spec["payload"]["partitions"]["training"])
    for row,scenario in zip(data["results"],cfg.scenarios()):
        direct=opt.engine.evaluate(bars,cfg,scenario,opt.engine.qualify(opt.engine.candidates(bars,scenario["range_bars"],cfg.pip_size),cfg,scenario))
        assert row["parameters"]==scenario
        assert row["metrics"]["trades"]>0
        assert all(row["metrics"][k]==v for k,v in direct["metrics"].items())
        assert row["equity_curve"][-1]["equity"]==row["metrics"]["final_equity"]
        assert len(row["equity_curve"])==6
        assert client.get(path(job,run+"/details/"+str(row["id"])),headers=ALICE).json()==row
    csv_result=client.get(path(job,run+"/export?format=csv"),headers=ALICE)
    assert len(list(csv.DictReader(io.StringIO(csv_result.text))))==4
    assert handoff(client,job,p["id"],"scenario_selection").status_code==200
    assert state(client,job)["stages"][4]["incoming"][0]["id"]==p["id"]
    with app.state.research_pipeline.tx() as db:
        db.execute("UPDATE optimization_results SET sha256='bad' WHERE run_id=? AND scenario=1",(run,))
    assert handoff(client,job,p["id"],"scenario_selection").status_code==409

def test_pause_resume_stop_checkpoint(env,monkeypatch):
    root,app,client,job=env
    setup(env,False)
    entered=threading.Event();release=threading.Event();calls=[]
    original=opt.engine.evaluate
    def blocking(*args,**kwargs):
        calls.append(args[2])
        if len(calls)==2:
            entered.set();assert release.wait(10)
        return original(*args,**kwargs)
    monkeypatch.setattr(opt.engine,"evaluate",blocking)
    run=start(client,job)["run"]["id"]
    try:
        assert entered.wait(10)
        assert action(client,job,run,"pause").status_code==200
        assert wait(client,job,"paused")["runs"][0]["progress"]["done"]==1
        assert not state(client,job)["stages"][3]["outgoing"]
        assert action(client,job,run,"stop").status_code==200
        assert action(client,job,run,"resume").status_code==409
    finally:release.set()
    for _ in range(500):
        r=action(client,job,run,"resume")
        if r.status_code==200:break
        time.sleep(.02)
    else:raise AssertionError(r.text)
    s=wait(client,job)
    assert s["runs"][0]["attempt"]==2
    assert s["runs"][0]["progress"]["done"]==4
    assert len(calls)==5 and calls[1]==calls[2] and calls.count(calls[0])==1
    assert s["outgoing"][0]["payload"]["summary"]["no_trades"]==4

def test_busy_restart_and_corrupt_training(env):
    root,app,client,job=env
    _,spec=setup(env,False)
    assert BACKTEST_SLOT.acquire(timeout=5)
    try:
        r=start(client,job);run=r["run"]["id"]
        assert r["run"]["status"]=="paused"
        assert start(client,job)["duplicate"]
    finally:BACKTEST_SLOT.release()
    # Simulate crash with a reserved running attempt (no worker).
    app.state.research_pipeline.resume(OWNER,job,run)
    app.state.research_pipeline.recover_interrupted()
    p=spec["payload"]["partitions"]["training"]
    f=job_dir(root,job,"snapshots")/(p["sha256"]+".jsonl");f.chmod(0o600);f.write_bytes(b"bad")
    assert action(client,job,run,"resume").status_code==200
    s=wait(client,job,"failed")
    assert s["runs"][0]["attempt"]==3 and not s["outgoing"]
