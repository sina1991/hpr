"""Training selection integration and deterministic ranking semantics."""
import csv
import io
import time
import threading
import pytest
from test_pipeline_optimization import env,setup,start,wait
from test_pipeline_execution import state,handoff,PREFIX,ALICE,BOB
from hpr.research_pipeline import selection as sel
from hpr.research_pipeline.historical_data import job_dir
from hpr.backtest import optimization as engine

def ready(env,pattern=True):
    root,app,client,job=env
    dataset,spec=setup(env,pattern)
    start(client,job)
    p=wait(client,job)["outgoing"][0]
    assert handoff(client,job,p["id"],"scenario_selection").status_code==200
    return dataset,spec,p

def url(job,tail):return PREFIX+"/jobs/"+job+"/selection/"+tail

def run(client,job,**body):
    r=client.post(url(job,"start"),json=body,headers=ALICE)
    assert r.status_code==200,r.text
    return r.json()

def done(client,job,status="completed"):
    for _ in range(1000):
        s=state(client,job)["stages"][4]
        if s["runs"][0]["status"]==status:return s
        assert s["runs"][0]["status"]=="running",s
        time.sleep(.02)
    raise AssertionError("Timeout")

def act(client,job,r,a):return client.post(url(job,r+"/action"),json={"action":a},headers=ALICE)

def test_all_methods_cost_isolation_export_handoff(env,monkeypatch):
    root,app,client,job=env
    dataset,spec,p=ready(env)
    # No access to other partitions, even with cost stress.
    for d in [spec["payload"]["partitions"]["oos"],*dataset["payload"]["partitions"].values()]:
        f=job_dir(root,job,"snapshots")/(d["sha256"]+".jsonl");f.chmod(0o600);f.write_bytes(b"corrupt")
    actual=engine.evaluate;calls=[]
    def evaluate(bars,cfg,params,signals,**kw):
        assert cfg.validation_start is None
        assert cfg.start==spec["payload"]["training_config"]["start"]
        assert cfg.end==spec["payload"]["training_config"]["end"]
        calls.append((cfg,params))
        return actual(bars,cfg,params,signals,**kw)
    monkeypatch.setattr(engine,"evaluate",evaluate)
    body=dict(min_trades=1,min_pf=0,max_drawdown_pct=100000,profitable_only=False,top_n=1)
    r=run(client,job,**body)["run"]["id"]
    s=done(client,job);out=s["outgoing"][0];v=out["payload"]
    assert out["decision"]=="passed" and v["eligible_count"]==4 and v["candidate_count"]>0
    assert len(calls)==4
    assert all(c.commission==1 for c,_ in calls)
    assert run(client,job,**body)["duplicate"]
    assert client.get(url(job,r+"/results"),headers=BOB).status_code==404
    response=client.get(url(job,r+"/export?format=json"),headers=ALICE);assert response.status_code==200,response.text
    report=response.json()["report"]
    assert set(report["rankings"])==set(sel.METHODS)
    assert all(row["cost"]["profiles"] for row in report["rows"].values())
    assert all(row["neighbor"]["count"]==1 for row in report["rows"].values())
    assert len(report["candidates"])==v["candidate_count"]
    assert client.get(url(job,r+"/results?method=cost&mode=initial_risk"),headers=ALICE).json()["count"]==2
    assert len(list(csv.DictReader(io.StringIO(client.get(url(job,r+"/export?format=csv"),headers=ALICE).text))))>4
    f=job_dir(root,job,"selection")/(v["artifact"]["sha256"]+".json")
    assert handoff(client,job,out["id"],"oos").status_code==200
    f.chmod(0o600);f.write_bytes(b"corrupt")
    assert handoff(client,job,out["id"],"oos").status_code==409

def test_no_qualified_and_duplicate(env):
    _,app,client,job=env
    assert client.post(url(job,"start"),json={},headers=ALICE).status_code==409
    ready(env,False)
    r=run(client,job,scope="exhaustive")["run"]["id"]
    s=done(client,job);p=s["outgoing"][0]
    assert p["decision"]=="no_qualified_strategy"
    assert p["payload"]["candidate_count"]==0
    assert run(client,job,scope="exhaustive")["duplicate"]
    assert handoff(client,job,p["id"],"oos").status_code==409
    assert handoff(client,job,p["id"],"final_report").status_code==200

@pytest.mark.parametrize("body",[{"methods":[]},{"methods":["profit","profit"]},{"weights":{"oos":1}},{"stress":[{"spread_ticks":0,"slippage_ticks":0,"commission_usd":0}]},{"stress":[]},{"oos":True}])
def test_invalid_settings(body):
    with pytest.raises(ValueError):sel.SelectionInput.model_validate(body)

def test_ranking_ties_neighbors_scope_and_null():
    def row(rr,profit,dd,pf,trades=10):
        metrics={k:None for k in sel.METRICS.values()}
        metrics.update(net_profit=profit,max_drawdown_pct=dd,profit_factor=pf,trades=trades,gross_profit=max(profit,1),gross_loss=0 if pf is None else 1)
        return dict(parameters=dict(range_bars=5,max_range_pips=200,breakout_pips=0,body_ratio=.5,rr=rr,sizing_mode="initial_risk",risk_percent=1),metrics=metrics)
    rows={1:row(1,10,5,2),2:row(2,20,10,None),3:row(3,10,5,2),4:row(4,-10,20,.5)}
    s=sel.SelectionInput(methods=["profit","drawdown","profit_factor","pareto","neighbors","balanced","consensus"],min_trades=1,top_n=1)
    r=sel.select(rows,s,{})
    assert r["rankings"]["profit"]["initial_risk"]==[[2,20],[1,10],[3,10]]
    assert r["rankings"]["profit_factor"]["initial_risk"][0]==[2,None]
    assert [i for i,_ in r["rankings"]["pareto"]["initial_risk"]]==[2,1,3]
    assert r["rows"]["3"]["neighbor"]["score"]==5
    assert r["rejected"]=={"profit":1}
    r=sel.select(rows,sel.SelectionInput(methods=["profit"],min_trades=1,scope="exhaustive"),{})
    assert r["candidates"][-1]["qualified"] is False
    assert r["candidates"][-1]["rejection"]=="profit"

def test_pause_resume_cost_checkpoint(env,monkeypatch):
    _,app,client,job=env;ready(env)
    entered=threading.Event();release=threading.Event();calls=[]
    orig=engine.evaluate
    def blocking(*args,**kw):
        calls.append(args[2])
        if len(calls)==2:
            entered.set();assert release.wait(10)
        return orig(*args,**kw)
    monkeypatch.setattr(engine,"evaluate",blocking)
    r=run(client,job,methods=["cost"],min_trades=1,min_pf=0,max_drawdown_pct=100000,profitable_only=False)["run"]["id"]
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
