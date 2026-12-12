from contextlib import closing
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from hpr.backtest.advanced_patterns import (
    BOLLINGER_REENTRY, EMA_CHANNEL, FAILED_OUTSIDE, FLAG, PRIOR_DAY_BREAKOUT, PRIOR_DAY_REJECTION,
    SECOND_PULLBACK, THREE_BAR, TRENDLINE, VWAP_RECLAIM, PriorDayPattern, VWAPReclaim,
)
from hpr.backtest.engine import Candle
from hpr.dashboard import create_app
from hpr.storage import Store


CASES = {
    SECOND_PULLBACK: (
        [(60,83,57,79),(79,80,65,68),(68,86,67,81),(81,82,70,73),(73,90,72,88),(88,110,86,104)],
        1, 69,
    ),
    THREE_BAR: (
        [(90,94,77,80),(80,83,64,69),(69,73,54,57),(57,64,51,60),(60,76,58,75),(75,96,72,94)],
        1, 50,
    ),
    VWAP_RECLAIM: (
        [(77,84,71,74),(74,81,62,65),(65,70,53,56),(56,66,54,63),(63,79,61,75),(75,101,72,94)],
        1, 53,
    ),
    PRIOR_DAY_BREAKOUT: (
        [(48,69,35,54),(54,63,51,59),(59,68,55,64),(64,78,62,75),(75,101,72,96)],
        1, 34,
    ),
    PRIOR_DAY_REJECTION: (
        [(54,83,40,61),(61,75,59,70),(70,81,66,77),(77,92,69,74),(74,77,51,55)],
        -1, 93,
    ),
    EMA_CHANNEL: (
        [(60,71,57,60)] * 20 + [(65,83,62,80),(80,107,77,103)],
        1, 56,
    ),
    BOLLINGER_REENTRY: (
        [(72,75,68,72)] * 20 + [(72,73,46,49),(49,65,47,62),(62,86,60,81)],
        1, 45,
    ),
    TRENDLINE: (
        [(61,74,60,65),(65,93,62,75),(75,80,68,72),(72,82,69,78),(78,79,65,69),
         (69,75,63,67),(67,83,66,80),(80,107,76,104)],
        1, 62,
    ),
    FLAG: (
        [(55,93,53,89),(89,92,79,83),(83,87,75,78),(78,82,70,74),(74,92,72,89),(89,116,85,110)],
        1, 69,
    ),
    FAILED_OUTSIDE: (
        [(60,69,54,64),(64,77,46,73),(73,85,69,82),(82,84,62,66),(66,69,44,48)],
        -1, 86,
    ),
}


def price(ticks):
    return 4200 + ticks / 100


def series(strategy, rows, reverse=False):
    if reverse:
        rows = [(200-o, 200-l, 200-h, 200-c) for o,h,l,c in rows]
    day_pattern = strategy in (PRIOR_DAY_BREAKOUT, PRIOR_DAY_REJECTION)
    return [Candle(i * 60 + (86400 - 60 if day_pattern and i else 0),
                   *(price(ticks) for ticks in row),
                   tick_volume=(200, 150, 80, 120, 160, 100)[i] if strategy == VWAP_RECLAIM else 100)
            for i, row in enumerate(rows)]


def store_bars(path, bars):
    with closing(Store(path).connect()) as db, db:
        db.executemany("INSERT INTO candles VALUES(?,?,?,?,?,?,0)",
                       [(b.time, b.open, b.high, b.low, b.close, b.tick_volume) for b in bars])
        last = bars[-1]
        db.executemany("INSERT INTO price_samples VALUES(?,?,?,?,?)",
                       [(last.time + offset, last.time, last.close, 1, "Biquote")
                        for offset in range(0, 60, 10)])


@pytest.mark.parametrize("strategy", CASES)
@pytest.mark.parametrize("reverse", [False, True])
def test_advanced_pattern_entry_matches_hybrid_replay_and_chart(strategy, reverse, tmp_path):
    rows, direction, stop_tick = CASES[strategy]
    bars = series(strategy, rows, reverse)
    if reverse:
        direction, stop_tick = -direction, 200 - stop_tick
    entry_bar = bars[-1]
    path = tmp_path / "market.sqlite"
    store_bars(path, bars)

    client = TestClient(create_app(path))
    trader = {"X-HPR-User": "advanced@example.test"}
    preset = f"/research/strategy-settings/{strategy}"
    trader["X-HPR-Profile"] = client.get(preset, headers=trader).headers["X-HPR-Profile"]
    assert client.put(preset, json={"tick_size": .01, "reward": 2, "quantity": 2}, headers=trader).status_code == 200
    assert client.get(preset, headers={"X-HPR-User": "another@example.test"}).json()["quantity"] == 1
    exported = client.get(preset + "/export", headers=trader).json()
    assert client.post(preset + "/import", json=exported, headers=trader).status_code == 200

    args = f"start=0&end={entry_bar.time+60}&strategies={strategy}&use_saved=true"
    response = client.get("/research/run?mode=hybrid&" + args, headers=trader)
    assert response.status_code == 200
    report, = response.json()["results"]
    trade, = report["trades"]
    assert trade["direction"] == direction
    assert trade["signal_time"] == trade["entry_time"] == entry_bar.time
    assert trade["entry_price"] == entry_bar.open
    assert trade["sl"] == pytest.approx(price(stop_tick))
    assert trade["tp"] == pytest.approx(entry_bar.open + 2 * (entry_bar.open - price(stop_tick)))

    event, = client.get(f"/research/chart?limit=30&strategy={strategy}", headers=trader).json()["events"]
    assert event["kind"] == strategy
    assert event["third_time"] == bars[-2].time
    assert client.post("/research/replay?mode=samples&" + args, headers=trader).status_code == 400
    key = client.post("/research/replay?mode=hybrid&" + args, headers=trader).json()["session"]
    for _ in range(len(bars) + 2):
        state = client.post(f"/research/replay/{key}/step?advance_seconds=120", headers=trader).json()
    replay_trade, = state["open_trades"]
    assert replay_trade["entry_price"] == trade["entry_price"]
    assert replay_trade["sl"] == trade["sl"]
    assert replay_trade["tp"] == trade["tp"]
    if strategy == VWAP_RECLAIM:
        assert report["data"]["vwap"]["volume_basis"] == "tick_volume"
        if not reverse:
            assert event["reference_end_price"] == pytest.approx(4200.693333333, abs=1e-8)
        assert state["coverage"]["vwap"]["session_complete_so_far"]
    assert f'id="tab-{strategy}"' in client.get("/").text
    assert client.get(f"/research/assets/{strategy.replace('_', '-')}.png").headers["content-type"] == "image/png"


@pytest.mark.parametrize("invalid", ["missing_volume", "missing_start", "gap", "zero_volume"])
def test_vwap_disables_incomplete_session(invalid, tmp_path):
    bars = series(VWAP_RECLAIM, CASES[VWAP_RECLAIM][0])
    if invalid == "missing_volume":
        bars[0] = replace(bars[0], tick_volume=None)
    elif invalid == "missing_start":
        bars = bars[1:]
    elif invalid == "gap":
        del bars[2]
    else:
        bars = [replace(bar, tick_volume=0) for bar in bars]
    path = tmp_path / "market.sqlite"
    store_bars(path, bars)
    client = TestClient(create_app(path))
    result = client.get(f"/research/chart?limit=30&strategy={VWAP_RECLAIM}").json()
    assert result["events"] == []
    assert not result["vwap"]["session_complete_so_far"]
    response = client.get(f"/research/run?start=0&end=360&strategies={VWAP_RECLAIM}")
    trade_report, = response.json()["results"]
    assert trade_report["trades"] == []
    assert not trade_report["data"]["vwap"]["session_complete_so_far"]


def test_vwap_uses_tick_weights_and_resets_at_configured_utc_minute():
    detector = VWAPReclaim(1)
    assert detector.on_bar(Candle(0, 10, 10, 10, 10, 100)) is None
    detector.on_bar(Candle(60, 20, 20, 20, 20, 1))
    detector.on_bar(Candle(120, 40, 40, 40, 40, 3))
    assert detector.vwap == 35
    detector.on_bar(Candle(86460, 60, 60, 60, 60, 1))
    assert detector.vwap == 60


def test_prior_day_does_not_use_truncated_first_day_or_reenter_same_day():
    detector = PriorDayPattern(PRIOR_DAY_BREAKOUT)
    assert detector.on_bar(Candle(60, 10, 12, 8, 11)) is None
    assert detector.on_bar(Candle(86400, 13, 14, 12, 13)) is None
    assert detector.on_bar(Candle(172800, 15, 16, 14, 15)) is not None
    assert detector.on_bar(Candle(172860, 15, 18, 15, 18)) is None
