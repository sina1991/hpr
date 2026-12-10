from contextlib import closing
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from hpr.backtest.confirmation_patterns import (
    DONCHIAN_ATR, DOUBLE_TOP_BOTTOM, OUTSIDE_BAR, STRUCTURE_RETEST,
    DonchianATRBreakout, DoubleTopBottom, OutsideBarReversal, StructureRetest,
)
from hpr.backtest.engine import Candle
from hpr.dashboard import create_app
from hpr.storage import Store


CHANNEL = [(50+i%4, 59+i%5, 43+i%3, 52+i%5) for i in range(20)]
CHANNEL[12] = (52, 66, 45, 56)

CASES = {
    DOUBLE_TOP_BOTTOM: ([(55,69,51,65),(65,97,62,90),(90,94,68,72),(72,76,61,65),
                         (65,96,64,88),(88,91,67,72),(72,75,52,55),(55,59,25,30)], -1, 98),
    DONCHIAN_ATR: (CHANNEL + [(56,86,52,78),(78,98,74,93)], 1, 42),
    OUTSIDE_BAR: ([(95,99,81,84),(84,91,72,76),(76,82,61,65),(65,73,54,60),
                   (60,78,50,76),(76,93,74,90)], 1, 49),
    STRUCTURE_RETEST: ([(52,65,48,62),(62,76,57,72),(72,88,68,83),(83,86,67,71),
                        (71,80,65,73),(73,104,72,100),(100,103,87,95),(95,113,92,109)], 1, 86),
}


def price(ticks):
    return 4200 + ticks / 100


def series(rows, reverse=False):
    if reverse:
        rows = [(200-o, 200-l, 200-h, 200-c) for o,h,l,c in rows]
    return [Candle(i * 60, *(price(ticks) for ticks in row)) for i, row in enumerate(rows)]


@pytest.mark.parametrize("strategy", CASES)
@pytest.mark.parametrize("reverse", [False, True])
def test_confirmation_entry_matches_hybrid_replay_and_chart(strategy, reverse, tmp_path):
    rows, direction, stop_tick = CASES[strategy]
    bars = series(rows, reverse)
    if reverse:
        direction, stop_tick = -direction, 200 - stop_tick
    if strategy == STRUCTURE_RETEST:
        bars[-1] = replace(bars[-1], high=price(112)) if not reverse else replace(bars[-1], low=price(88))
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

def test_double_pattern_needs_neckline_close_and_price_tolerance():
    bars = series(CASES[DOUBLE_TOP_BOTTOM][0])
    detector = DoubleTopBottom(.03, 40)
    for bar in bars[:6]:
        assert detector.on_bar(bar) is None
    assert detector.on_bar(replace(bars[6], close=bars[3].low)) is None
    assert detector.on_bar(bars[7]).swing_price == bars[3].low

    detector = DoubleTopBottom(.005, 40)
    assert all(detector.on_bar(bar) is None for bar in bars)


def test_donchian_filter_needs_warmup_and_rejects_small_breakout():
    bars = series(CASES[DONCHIAN_ATR][0])
    detector = DonchianATRBreakout(20, 1.5)
    for bar in bars[:20]:
        assert detector.on_bar(bar) is None
    assert detector.on_bar(replace(bars[20], high=price(72), close=price(69))) is None


def test_outside_bar_rejects_close_in_middle():
    bars = series(CASES[OUTSIDE_BAR][0])
    detector = OutsideBarReversal(.75)
    for bar in bars[:4]:
        assert detector.on_bar(bar) is None
    assert detector.on_bar(replace(bars[4], close=price(64))) is None


def test_structure_retest_needs_confirmed_swing_and_resets_on_gap():
    bars = series(CASES[STRUCTURE_RETEST][0])
    detector = StructureRetest(120, 5)
    for bar in bars[:4]:
        assert detector.on_bar(bar) is None
    assert detector.high is None
    assert detector.on_bar(bars[4]) is None
    assert detector.high.time == bars[2].time
    assert detector.on_bar(bars[5]) is None
    assert detector.on_bar(replace(bars[6], time=bars[7].time)) is None
    assert detector.pending is None
