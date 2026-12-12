from hpr.backtest.engine import Candle
from hpr.backtest.replay import run_eurusd_chain


def bar(time, close=1.0806):
    return Candle(time, 1.0800, 1.0820, 1.0780, close)


def test_six_targets_start_a_new_cycle_and_require_a_new_signal():
    bars = [bar(time) for time in (0, 60, 120, 180)]
    prices = [(60 + i, round(1.0800 + i / 10000, 5)) for i in range(7)]
    points = {0: [(0, 1.08)], 60: prices, 120: [(120, 1.08)], 180: [(180, 1.08)]}
    result = run_eurusd_chain(bars, points)
    assert [(trade["step"], trade["pnl"]) for trade in result["trades"]] == [
        (step, 16.66) for step in range(1, 7)
    ]
    assert result["balance"] == 30099.96
    assert (result["cycle"], result["stage"], result["step"]) == (2, 1, 1)
    assert result["position"]["signal"] == 120
    assert result["position"]["entry_time"] == 180


def test_stops_progress_to_next_stage_and_restart_after_third_stop():
    bars = [bar(time, 1.0794 if time == 120 else 1.0806) for time in range(0, 360, 60)]
    samples = {
        0: [(0, 1.08)], 60: [(60, 1.08), (61, 1.0795)],
        120: [(120, 1.08)], 180: [(180, 1.08), (181, 1.08025)],
        240: [(240, 1.08)], 300: [(300, 1.08), (301, 1.0797)],
    }
    result = run_eurusd_chain(bars, samples)
    assert [(trade["stage"], trade["side"], trade["pnl"]) for trade in result["trades"]] == [
        (1, "BUY", -83.30), (2, "SELL", -76.65), (3, "BUY", -130.50)
    ]
    assert result["balance"] == 29709.55
    assert (result["cycle"], result["stage"], result["step"]) == (2, 1, 1)
    assert not result["awaiting_entry"]


def test_missing_minute_does_not_invent_an_exit_from_ohlc():
    result = run_eurusd_chain([bar(0), bar(60), bar(120)],
                              {0: [(0, 1.08)], 60: [(60, 1.08)]})
    assert result["position"]["entry_time"] == 60
    assert result["status"] == "coverage_gap"
    assert result["trades"] == []
