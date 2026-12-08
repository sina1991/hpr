import pytest
from hpr.backtest.engine import Candle
from hpr.backtest.spike import SpikeDetector, SpikeConfig, scan

def bull():
    return [Candle(0,100,102,99,101), Candle(60,101,110,100,110),
            Candle(120,109,112,108,111)]

def bear():
    return [Candle(b.time,220-b.open,220-b.low,220-b.high,220-b.close) for b in bull()]

@pytest.mark.parametrize("bars,direction,low,high",[(bull(),"bull",102,108),(bear(),"bear",112,118)])
def test_confirmation(bars,direction,low,high):
    d=SpikeDetector()
    assert d.on_bar(bars[0]) is None
    assert d.on_bar(bars[1]) is None
    e=d.on_bar(bars[2])
    assert (e.direction,e.gap_low,e.gap_high,e.confirmed_at,e.qualified)==(direction,low,high,180,True)

def test_overlap_and_equal():
    for low in (101,102):
        assert scan(bull()[:2]+[Candle(120,109,112,low,111)])["gaps"]==0

def test_gap_without_spike():
    bars=bull()
    bars[1]=Candle(60,105,110,100,105)
    r=scan(bars)
    assert r["gaps"]==1 and r["qualified_spikes"]==0

def test_discontinuity():
    bars=bull()
    bars[2]=Candle(180,109,112,108,111)
    r=scan(bars)
    assert r["gaps"]==0 and r["discontinuities"]==1

def test_threshold_and_duplicate():
    assert scan(bull(),SpikeConfig(min_gap=7))["qualified_spikes"]==0
    with pytest.raises(ValueError): scan([bull()[0]]*2)
    with pytest.raises(ValueError): SpikeConfig(min_body_ratio=1.1)

def test_replay_equivalent():
    d=SpikeDetector()
    events=[e for b in bull() if (e:=d.on_bar(b)) is not None]
    assert len(events)==scan(bull())["gaps"]

def test_entry_modes():
    from hpr.backtest.spike_strategy import SpikeStrategy, EntryConfig
    from hpr.backtest.engine import run
    bars=bull()+[Candle(180,111,112,107,109),Candle(240,109,115,109,114)]
    immediate=run(bars,SpikeStrategy())
    pullback=run(bars,SpikeStrategy(EntryConfig("pullback")))
    assert immediate["trades"][0]["entry_time"]==180
    assert pullback["trades"][0]["entry_time"]==240

def test_pending_invalidated_by_gap():
    from hpr.backtest.spike_strategy import SpikeStrategy, EntryConfig
    strategy=SpikeStrategy(EntryConfig("pullback"))
    for b in bull():
        assert strategy.on_bar(b)==0
    assert strategy.on_bar(Candle(240,111,112,107,109))==0
    assert strategy.pending is None

def test_close_confirmed_exit():
    from hpr.backtest.spike_strategy import SpikeStrategy
    strategy=SpikeStrategy()
    assert [strategy.on_bar(b) for b in bull()]==[0,0,1]
    assert strategy.on_bar(Candle(180,111,112,100,101))==0
