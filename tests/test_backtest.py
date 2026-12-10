import sqlite3
import pytest
from hpr.backtest import Candle, Config, run
from hpr.backtest.reader import read_bars
from hpr.backtest.strategies import MovingAverage, Breakout
from hpr.storage import Store

class Targets:
    def __init__(self,*targets):
        self.targets=iter(targets)
    def on_bar(self,bar):
        return next(self.targets)

def bar(t,p,close=None):
    c=p if close is None else close
    return Candle(t,p,max(p,c),min(p,c),c)

def test_next_open_and_costs():
    r=run([bar(0,100),bar(60,110,120),bar(120,130)],Targets(1,0,0),
          Config(capital=1000,quantity=2,spread=2,slippage=1,commission=3))
    t=r['trades'][0]
    assert (t['entry_price'],t['exit_price'],t['entry_time'])==(112,128,60)
    assert r['metrics']['net_profit']==26
    assert r['equity_curve'][-1]['equity']==1026

def test_short_final_liquidation_and_gap():
    r=run([bar(0,100),bar(180,90,80)],Targets(-1,1))
    assert r['metrics']['net_profit']==10
    assert r['data']['absent_minutes']==2
    assert r['trades'][0]['reason']=='end_of_data'
    assert r['trades'][0]['side']=='short'

def test_drawdown_and_reversal():
    r=run([bar(0,100),bar(60,100,80),bar(120,80,70)],Targets(1,-1,0))
    assert r['metrics']['max_drawdown']==20
    assert r['metrics']['net_profit']==-10
    assert r['metrics']['trades']==2

def test_invalid():
    with pytest.raises(ValueError): run([],Targets())
    with pytest.raises(ValueError): run([bar(0,100),bar(0,100)],Targets(0,0))
    with pytest.raises(ValueError): run([bar(0,100)],Targets(True))
    with pytest.raises(ValueError): Config(spread=-1)

def test_readonly_full_range(tmp_path):
    path=tmp_path/'db.sqlite'
    store=Store(path)
    with store.connect() as db:
        db.executemany('INSERT INTO candles VALUES(?,?,?,?,?,?,?)',
            ((i*60,100,100,100,100,None,int(i==10001)) for i in range(10002)))
    assert len(read_bars(path))==10001
    assert len(read_bars(path,60,120))==2
    assert store.count()==10002
    missing=tmp_path/'missing.sqlite'
    with pytest.raises(sqlite3.Error): read_bars(missing)
    assert not missing.exists()

def test_strategy_examples():
    bars=[bar(i*60,100+i) for i in range(5)]
    for s in (MovingAverage(1,2),Breakout(2)):
        r=run(bars,s)
        assert r['metrics']['trades']==1
        assert r['metrics']['net_profit']>0

def test_last_signal_not_executed():
    assert run([bar(0,100)],Targets(1))['metrics']['trades']==0

def test_paper_replay_retains_position():
    r=run([bar(0,100),bar(60,110,120)],Targets(1,1),liquidate=False)
    assert r['metrics']['trades']==0
    assert r['open_position']['entry_price']==110
    assert r['metrics']['final_equity']==10010
    assert r['pending_target']==1
