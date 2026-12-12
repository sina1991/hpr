from contextlib import closing
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from hpr.backtest.candle_patterns import (
    COMPRESSION, INSIDE_BAR, OPENING_RANGE, SWING_SWEEP, CompressionBreakout,
    InsideBarBreakout, OpeningRangeBreakout, SwingSweepReversal,
)
from hpr.backtest.engine import Candle
from hpr.dashboard import create_app
from hpr.storage import Store


CASES = {
    INSIDE_BAR: ([(53,67,48,62),(62,76,45,68),(68,72,57,65),(65,86,63,82),(82,104,79,98)],
                 1, 44),
    SWING_SWEEP: ([(62,73,55,65),(65,84,60,78),(78,98,72,88),(88,93,70,75),
                   (75,83,67,72),(72,105,69,85),(85,90,54,60)], -1, 106),
    OPENING_RANGE: ([(55,68,45,57)] * 14 + [(69,76,66,73),(73,84,70,81),(81,101,78,97)],
                    1, 44),
    COMPRESSION: ([(76,84,66,72),(72,92,55,76),(76,87,61,79),(79,85,69,76),
                   (76,108,74,101),(101,128,97,124)], 1, 54),
}


def price(ticks):
    return 4200 + ticks / 100


def series(rows, reverse=False):
    if reverse:
        rows = [(200-o, 200-l, 200-h, 200-c) for o,h,l,c in rows]
    return [Candle(i * 60, *(price(ticks) for ticks in row)) for i, row in enumerate(rows)]


@pytest.mark.parametrize("strategy", CASES)
@pytest.mark.parametrize("reverse", [False, True])
def test_pattern_entry_matches_hybrid_replay_and_chart(strategy, reverse, tmp_path):
    rows, direction, stop_tick = CASES[strategy]
    bars = series(rows, reverse)
    if reverse:
        direction, stop_tick = -direction, 200 - stop_tick
    entry_bar = bars[-1]
    path = tmp_path / "market.sqlite"
    with closing(Store(path).connect()) as db, db:
        db.executemany("INSERT INTO candles VALUES(?,?,?,?,?,NULL,0)",
                       [(b.time, b.open, b.high, b.low, b.close) for b in bars])
        db.executemany("INSERT INTO price_samples VALUES(?,?,?,?,?)",
                       [(entry_bar.time + offset, entry_bar.time, entry_bar.close, 1, "Biquote")
                        for offset in range(0, 60, 10)])

    client = TestClient(create_app(path))
    trader = {"X-HPR-User": "pattern@example.test"}
    preset = f"/research/strategy-settings/{strategy}"
    trader["X-HPR-Profile"] = client.get(preset, headers=trader).headers["X-HPR-Profile"]
    assert client.put(preset, json={"tick_size": .01, "reward": 2, "quantity": 2}, headers=trader).status_code == 200
    assert client.get(preset, headers={"X-HPR-User": "another@example.test"}).json()["quantity"] == 1
    exported = client.get(preset + "/export", headers=trader).json()
    assert client.post(preset + "/import", json=exported, headers=trader).status_code == 200

    args = f"start=0&end={entry_bar.time+60}&strategies={strategy}&use_saved=true"
    response = client.get("/research/run?mode=hybrid&" + args, headers=trader)
    assert response.status_code == 200
    order, = response.json()["results"][0]["trades"]
    assert order["direction"] == direction
    assert order["signal_time"] == order["entry_time"] == entry_bar.time
    assert order["entry_price"] == entry_bar.open
    assert order["sl"] == pytest.approx(price(stop_tick))
    assert order["tp"] == pytest.approx(entry_bar.open + 2 * (entry_bar.open - price(stop_tick)))

    event, = client.get(f"/research/chart?limit=30&strategy={strategy}", headers=trader).json()["events"]
    assert event["kind"] == strategy
    assert event["third_time"] == bars[-2].time
    assert client.post("/research/replay?mode=samples&" + args, headers=trader).status_code == 400
    key = client.post("/research/replay?mode=hybrid&" + args, headers=trader).json()["session"]
    for _ in bars:
        state = client.post(f"/research/replay/{key}/step?advance_seconds=120", headers=trader).json()
    replay_order, = state["open_trades"]
    assert replay_order["entry_price"] == order["entry_price"]
    assert replay_order["sl"] == order["sl"]
    assert f'id="tab-{strategy}"' in client.get("/").text
    assert client.get(f"/research/assets/{strategy.replace('_', '-')}.png").headers["content-type"] == "image/png"


def test_opening_range_requires_all_opening_candles_and_fires_once():
    bars = series(CASES[OPENING_RANGE][0])
    detector = OpeningRangeBreakout(0, 15)
    for bar in bars[:15]:
        assert detector.on_bar(bar) is None
    assert detector.on_bar(bars[15]).kind == OPENING_RANGE
    assert detector.on_bar(bars[16]) is None

    detector = OpeningRangeBreakout(0, 15)
    for bar in bars[:7] + bars[8:]:
        assert detector.on_bar(bar) is None

    detector = OpeningRangeBreakout(1439, 15)
    shifted = [replace(bar, time=bar.time + 1439 * 60) for bar in bars]
    for bar in shifted[:15]:
        assert detector.on_bar(bar) is None
    assert detector.on_bar(shifted[15]).range_start == 1439 * 60


def test_inside_bar_expires_and_compression_requires_strictly_shrinking_ranges():
    bars = series(CASES[INSIDE_BAR][0])
    detector = InsideBarBreakout(1)
    for bar in bars[:3]:
        assert detector.on_bar(bar) is None
    assert detector.on_bar(replace(bars[3], close=bars[1].high)) is None
    assert detector.on_bar(bars[4]) is None
    bars = series([(0,40,0,20),(20,50,10,35),(35,45,25,40),(40,65,35,60)])
    detector = CompressionBreakout()
    for bar in bars:
        assert detector.on_bar(bar) is None


def test_swing_needs_two_right_bars_and_expires():
    bars = series(CASES[SWING_SWEEP][0])
    detector = SwingSweepReversal(3)
    for bar in bars[:4]:
        assert detector.on_bar(bar) is None
    assert detector.high is None
    assert detector.on_bar(bars[4]) is None
    assert detector.high.time == bars[2].time
    assert detector.on_bar(replace(bars[5], high=price(90))) is None
    assert detector.high is not None
    assert detector.on_bar(replace(bars[5], time=bars[6].time)) is None
    assert detector.high is None
