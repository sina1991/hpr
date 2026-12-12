"""Chronological paper engine, durable daily checkpoint, prospective vs replay."""
from datetime import date,timedelta,datetime,timezone
import time
import threading
import pytest
from test_pipeline_execution import env,state,handoff,PREFIX,ALICE,BOB
from test_pipeline_final_validation import setup as final_setup,start as final_start,done as final_done
from hpr.research_pipeline import forward_paper as module
from hpr.backtest.engine import Candle
from hpr.historical import day_stamp

START=date(2024,1,25)
SETTINGS=dict(mode="replay",start=START.isoformat(),end_exclusive="2024-01-29",min_trades=1,min_pf=0,max_drawdown_pct=100000,confirm_paper=True)

def rows(day):
    if day.weekday()>=5:return []
    price=2000.
    return [(day_stamp(day)+60*j,price,price+.8,price-.1,price+.7,None,0) if j%12==6 else (day_stamp(day)+60*j,price+.2,price+1.4,price+.15,price+.7,None,0) if j%12==7 else (day_stamp(day)+60*j,price,price+.1,price-.1,price,None,0) for j in range(1440)]

def seed(app,start=START,end=date(2024,1,29)):
    history=app.state.historical_pipeline.histories["XAUUSD","dukascopy"]
    for i in range((end-start).days):
        day=start+timedelta(days=i);v=rows(day);history.save(v,[(day.isoformat(),len(v))])

def setup(env):
    root,app,client,job=env;final_setup(env)
    final_start(client,job);p=final_done(client,job)["outgoing"][0]
    assert p["decision"]=="passed"
    assert handoff(client,job,p["id"],"forward_paper").status_code==200
    return p

def url(job,tail):return PREFIX+"/jobs/"+job+"/paper/"+tail
def start(client,job,**changes):
    r=client.post(url(job,"start"),json=dict(SETTINGS,**changes),headers=ALICE)
    assert r.status_code==200,r.text
    return r.json()

def done(client,job,status="completed"):
    for _ in range(1000):
        s=state(client,job)["stages"][8]
        if s["runs"][0]["status"]==status:return s
        assert s["runs"][0]["status"]=="running",s
        time.sleep(.02)
    raise AssertionError("Timeout")

def test_replay_real_engine_checkpoint_and_reports(env):
    root,app,client,job=env
    assert client.post(url(job,"start"),json=SETTINGS,headers=ALICE).status_code==409
    final=setup(env);seed(app)
    p=client.get(url(job,"preview"),headers=ALICE).json()
    assert p["earliest"]==START.isoformat() and p["defaults"]["mode"]=="prospective"
    assert client.post(url(job,"start"),json=dict(SETTINGS,start="2024-01-24"),headers=ALICE).status_code==409
    assert client.post(url(job,"start"),json=dict(SETTINGS,mode="prospective"),headers=ALICE).status_code==409
    run=start(client,job)["run"]["id"];out=done(client,job)["outgoing"][0];v=out["payload"]
    assert out["decision"]=="passed",v
    assert v["evidence"]=="retrospective_forward_replay" and v["simulation_only"]
    assert v["processed_days"]==4 and v["quality"]["count"]==2880
    assert v["nominated_parameters"]==final["payload"]["nominated_parameters"]
    assert start(client,job)["duplicate"]
    assert client.post(url(job,"start"),json=dict(SETTINGS,min_trades=2),headers=ALICE).status_code==409
    assert client.get(url(job,run+"/result"),headers=BOB).status_code==404
    report=client.get(url(job,run+"/export?format=json"),headers=ALICE).json()["report"]
    bars=[Candle(*r[:6]) for i in range(4) for r in rows(START+timedelta(days=i))]
    cfg=module.engine.OptimizationConfig.model_validate(v["config"]);params=v["nominated_parameters"]
    direct=module.engine.evaluate(bars,cfg,params,module.engine.qualify(module.engine.candidates(bars,params["range_bars"],cfg.pip_size),cfg,params),detail=True)
    assert report["trades"]==direct["trades"]
    for k in ("net_profit","max_drawdown_pct","trades","profit_factor","final_equity","orders","signals"):
        assert report["metrics"][k]==pytest.approx(direct["metrics"][k]) if direct["metrics"][k] is not None else report["metrics"][k] is None
    assert report["equity_curve"][0]["equity"]==cfg.capital
    assert report["state"]["position"] is None and report["state"]["pending"] is None
    assert len(report["receipts"])==4 and all(x["origin"]=="cache" for x in report["receipts"])
    assert client.get(url(job,run+"/ledger/signals?limit=1"),headers=ALICE).json()["rows"]==report["signals"][:1]
    assert client.get(url(job,run+"/export?format=csv"),headers=ALICE).status_code==200
    assert handoff(client,job,out["id"],"final_report").status_code==200
    with app.state.research_pipeline.tx() as db:db.execute("UPDATE paper_days SET sha256='bad' WHERE run_id=?",(run,))
    assert handoff(client,job,out["id"],"final_report").status_code==409

def test_prospective_scheduled_day_and_receipts(env,monkeypatch):
    _,app,client,job=env;setup(env);paper=app.state.forward_paper
    start_day=date(2026,12,14);clock=[day_stamp(start_day)-3600];observed=[]
    monkeypatch.setattr(paper,"now",lambda:clock[0])
    def wait(n):clock[0]+=max(n,3600)
    monkeypatch.setattr(paper,"wait",wait)
    def acquire(p,s,day,progress):
        assert s.mode=="prospective" and clock[0]>=day_stamp(day)+module.DAY+module.DELAY
        observed.append(day);return rows(day),"provider"
    monkeypatch.setattr(paper,"acquire",acquire)
    run=start(client,job,mode="prospective",start=start_day.isoformat(),end_exclusive=(start_day+timedelta(days=1)).isoformat())["run"]["id"]
    out=done(client,job)["outgoing"][0];v=out["payload"]
    assert out["decision"]=="passed",v
    assert observed==[start_day] and v["evidence"]=="prospective_delayed_daily_m1"
    assert v["claim"]["registered_at"]<day_stamp(start_day)
    assert client.get(url(job,run+"/export"),headers=ALICE).status_code==200
    assert start(client,job,mode="prospective",start=start_day.isoformat(),end_exclusive=(start_day+timedelta(days=1)).isoformat())["duplicate"]

def test_pause_resume_checkpoint_and_stop(env,monkeypatch):
    _,app,client,job=env;setup(env);seed(app);paper=app.state.forward_paper
    actual=paper.acquire;entered=threading.Event();release=threading.Event();seen=[]
    def acquire(p,s,day,progress):
        seen.append(day)
        if day==START+timedelta(days=1) and seen.count(day)==1:
            entered.set();assert release.wait(10)
        return actual(p,s,day,progress)
    monkeypatch.setattr(paper,"acquire",acquire)
    run=start(client,job)["run"]["id"]
    try:
        assert entered.wait(10)
        assert client.post(url(job,run+"/action"),json={"action":"pause"},headers=ALICE).status_code==200
        assert done(client,job,"paused")["runs"][0]["progress"]["done"]==1
        assert client.get(url(job,run+"/result"),headers=ALICE).json()["trade_count"]>0
    finally:release.set()
    assert client.post(url(job,run+"/action"),json={"action":"stop"},headers=ALICE).status_code==200
    out=done(client,job)["outgoing"][0]
    assert out["decision"]=="failed" and out["payload"]["stopped"]
    assert out["payload"]["processed_days"]==1 and out["payload"]["failure_reasons"]==["stopped_by_user"]
    assert handoff(client,job,out["id"],"final_report").status_code==200

def test_resume_preserves_days(env,monkeypatch):
    _,app,client,job=env;setup(env);seed(app);paper=app.state.forward_paper
    actual=paper.acquire;seen=[]
    def acquire(p,s,day,progress):
        seen.append(day)
        if day==START+timedelta(days=1) and seen.count(day)==1:raise module.PipelineError("fixture interrupted")
        return actual(p,s,day,progress)
    monkeypatch.setattr(paper,"acquire",acquire)
    run=start(client,job)["run"]["id"];done(client,job,"failed")
    assert client.post(url(job,run+"/action"),json={"action":"resume"},headers=ALICE).status_code==200
    out=done(client,job)["outgoing"][0];assert out["decision"]=="passed"
    assert seen.count(START)==1 and seen.count(START+timedelta(days=1))==2

def test_no_data_and_overlap(env,monkeypatch):
    _,app,client,job=env;setup(env);paper=app.state.forward_paper
    monkeypatch.setattr(paper,"acquire",lambda *a,**k:([],"provider"))
    run=start(client,job)["run"]["id"]
    out=done(client,job)["outgoing"][0];assert out["decision"]=="insufficient_data"
    assert out["payload"]["metrics"]["trades"]==0
    assert handoff(client,job,out["id"],"final_report").status_code==200

def test_checkpoint_preserves_pending_order_and_gap_expiry():
    a=day_stamp(START);midnight=a+86400
    cfg=module.engine.OptimizationConfig(start=a,end=midnight+86400-60,range_bars=[5],max_range_pips=[200],breakout_pips=[0],body_ratio=[.5],rr=[1],sizing_modes=["initial_risk"])
    params=next(cfg.scenarios())
    candles=[Candle(midnight-360+i*60,2000,2000.1,1999.9,2000) for i in range(5)]
    candles.append(Candle(midnight-60,2000,2000.8,1999.9,2000.7))
    pf=module.Portfolio(cfg,params,module.initial(cfg.capital))
    for b in candles:pf.step(b)
    state=pf.checkpoint()["state"]
    assert state["pending"]["signal_time"]==midnight and state["position"] is None
    next_bar=Candle(midnight,2000.2,2001.4,2000.15,2000.7)
    resumed=module.Portfolio(cfg,params,state);resumed.step(next_bar);out=resumed.checkpoint()
    assert len(out["trades"])==1 and out["trades"][0]["entry_time"]==midnight
    delayed=module.Portfolio(cfg,params,state);delayed.step(Candle(midnight+60,2000.2,2001.4,2000.15,2000.7));out=delayed.checkpoint()
    assert not out["trades"] and out["orders"][0]["status"]=="expired" and out["state"]["gaps"]==1

def test_paper_claim_blocks_prior_historical_request(env):
    _,app,client,job=env;setup(env)
    store=app.state.research_pipeline
    from test_pipeline_execution import OWNER
    other=store.create_job(OWNER,"Earlier paper overlap")["id"]
    store.reserve(OWNER,other,"historical_data",{"symbol":"XAUUSD","source":"csv","ranges":{"research":{"start":"2024-01-26","end_exclusive":"2024-01-27"}}},"historical-data-1")
    r=client.post(url(job,"start"),json=SETTINGS,headers=ALICE)
    assert r.status_code==409 and "overlaps" in r.text and not state(client,job)["stages"][8]["runs"]
