import json

import pytest

import test_pipeline_optimization as training
from test_pipeline_execution import env, OWNER
from test_pipeline_oos import setup_oos, run, done
from hpr.backtest.engine import Candle
from hpr.backtest.trend import Trend, TrendGrid, allows
from hpr.backtest import optimization as engine
from hpr.research_pipeline.forward_paper import Portfolio, initial
from hpr.research_pipeline.strategy_configuration import StrategyInput, scenarios
from hpr.research_pipeline.catalog import inspect_grid


def bar(i, price):
    return Candle(i*60, price, price+.1, price-.1, price)


def rule(method, frame="M1"):
    return next(TrendGrid(methods=[method],frames=[frame],periods=[2],
                          slopes=[1],alignment=[2,3]).variants())


@pytest.mark.parametrize("method",list("BCDE"))
@pytest.mark.parametrize("sign,label",[(1,"bull"),(-1,"bear")])
def test_direction(method,sign,label):
    r = rule(method)
    trend = Trend(r)
    states = [trend.step(bar(i,100+sign*i)) for i in range(5)]
    assert states[0]=="insufficient" and states[-1]==label
    assert allows(r,label,states[-1])
    assert not allows(r,"bear" if sign==1 else "bull",states[-1])
    assert trend.step(bar(6,100))=="insufficient"


def test_incomplete_higher_frame_and_policy():
    r = rule("B","M5")
    trend = Trend(r)
    values = [trend.step(bar(i,100+i)) for i in range(10)]
    assert values==["insufficient"]*9+["bull"]
    assert [trend.step(bar(i,50)) for i in range(10,14)]==["bull"]*4
    assert trend.step(bar(14,50))=="bear"
    trend = Trend(r)
    assert all(trend.step(bar(i,100))=="insufficient" for i in range(2,14))
    assert trend.step(bar(14,100))=="neutral"
    for state in ("neutral","insufficient"):
        assert not allows(r,"bull",state)
        assert allows(dict(r, **{state:"allow"}),"bear",state)


def test_expand_and_cap():
    grid = dict(methods=list("ABCDE"))
    cfg = dict(training.SMALL,trend_filter=grid)
    assert inspect_grid(cfg)["valid"]==2*83
    assert inspect_grid(dict(trend_filter=grid))["blocked"]
    assert inspect_grid(dict(cfg,trend_filter=dict(grid,periods=[2,2])))["blocked"]
    params=list(scenarios(StrategyInput(**cfg).normalized()))
    assert len({json.dumps(x,sort_keys=True) for x in params})==166
    assert len({json.dumps({k:v for k,v in x.items() if k!="trend"}) for x in params})==2
    assert TrendGrid(**grid,frames=["M1","M5","M15","M30","H1"]).total==411


def test_paper_resume_and_exit_parity():
    cfg=engine.OptimizationConfig(start=0,end=59*60,**training.SMALL,
                                  trend_filter=dict(methods=["A","D"],periods=[2],slopes=[1]))
    bars=[bar(i,100+i%12*.3) for i in range(60)]
    base,filtered=list(cfg.scenarios())[:2]
    # Use directional bodies for the breakout fixture.
    bars=[Candle(b.time,b.close-.15,b.high,b.close-.2,b.close) for b in bars]
    signals=engine.qualify(engine.candidates(bars,5,cfg.pip_size),cfg,base)
    assert signals
    result=engine.evaluate(bars,cfg,filtered,signals,detail=True)
    pf=Portfolio(cfg,filtered,initial(cfg.capital))
    for b in bars[:22]:
        pf.step(b)
    resumed=Portfolio(cfg,filtered,json.loads(json.dumps(pf.checkpoint()["state"])))
    for b in bars[22:]:
        pf.step(b)
        resumed.step(b)
    pf.settle()
    resumed.settle()
    assert resumed.checkpoint()["state"]==pf.checkpoint()["state"]
    assert result["metrics"]["net_profit"]==pytest.approx(pf.s["realized"])
    assert result["metrics"]["trades"]>0
    assert engine.evaluate(bars,cfg,base,signals,detail=True)["trades"]==result["trades"]
    blocked=dict(filtered,trend=dict(filtered["trend"],periods=[200]))
    out=engine.evaluate(bars,cfg,blocked,signals)
    assert out["metrics"]["trend_rejected"]==len(signals) and not out["metrics"]["orders"]


def test_training_selection_oos(env, monkeypatch):
    monkeypatch.setattr(training,"SMALL",dict(training.SMALL,trend_filter=dict(
        methods=list("ABCDE"),periods=[5],slopes=[1],alignment=[2,5])))
    root,app,client,job=env
    _,ex,candidate=setup_oos(env,scope="exhaustive")
    assert ex["payload"]["grid"]["execution_combinations"]==20
    assert candidate["payload"]["candidate_count"]==20
    run(client,job,min_trades=1,min_pf=0,max_drawdown_pct=100000)
    out=done(client,job)["outgoing"][0]
    rows=list(app.state.out_of_sample.rows(OWNER,job,out["run_id"]))
    assert {r[1]["parameters"]["trend"]["method"] for r in rows}==set("ABCDE")
    assert all("trend_rejected" in r[1]["oos"]["metrics"] for r in rows)


def test_shared_replay_gate_all_ids():
    from hpr.backtest.replay import run_spike, STRATEGIES
    from hpr.strategy_settings import StrategySettings
    s=StrategySettings()
    bars=[Candle(1707696000+i*60,100.,102.,99.,101.+(i%3)*.1,10) for i in range(75)]
    for key in STRATEGIES:
        result=run_spike(bars,s.execution_config(),s.detector_config(),key,
                         trend_filter={"methods":["B"],"periods":[200]})
        assert not result["order_history"] and result["data"]["trend"]["method"]=="B"
    assert run_spike(bars,s.execution_config(),s.detector_config(),"range_breakout",
                     trend_filter={"methods":["B"],"periods":[200]})["data"]["trend_rejected"]==0


def test_frozen_filter_through_robustness_holdout_and_paper(env,monkeypatch):
    import test_pipeline_forward_paper as paper
    monkeypatch.setattr(training,"SMALL",dict(training.SMALL,trend_filter=dict(
        methods=["D"],periods=[5],slopes=[1])))
    root,app,client,job=env
    final=paper.setup(env)
    paper.seed(app)
    paper.start(client,job)
    output=paper.done(client,job)["outgoing"][0]
    params=output["payload"]["nominated_parameters"]
    assert params==final["payload"]["nominated_parameters"]
    assert params["trend"]==rule_for_five()
    app.state.forward_paper.verify_package(OWNER,job,output)


def rule_for_five():
    return dict(method="D",periods=[5],slope=1,frame="M1",neutral="block",insufficient="block")
