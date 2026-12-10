from contextlib import closing
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from hpr.backtest.failed_breakout import FailedBreakoutDetector
from hpr.backtest.engine import Candle
from hpr.dashboard import create_app
from hpr.storage import Store


OHLC = [
    (1.10035, 1.10052, 1.10030, 1.10048),
    (1.10048, 1.10060, 1.10043, 1.10054),
    (1.10054, 1.10058, 1.10040, 1.10049),
    (1.10049, 1.10074, 1.10045, 1.10068),
    (1.10068, 1.10072, 1.10050, 1.10057),
    (1.10057, 1.10061, 1.10035, 1.10041),
]


def candles(reverse=False):
    return [Candle(i * 60, *(row if not reverse else
            (2.2 - row[0], 2.2 - row[2], 2.2 - row[1], 2.2 - row[3])))
            for i, row in enumerate(OHLC)]


@pytest.mark.parametrize("reverse", [False, True])
def test_failed_breakout_api_and_replay(reverse, tmp_path):
    bars = candles(reverse)
    path = tmp_path / "market.sqlite"
    with closing(Store(path).connect()) as db, db:
        db.executemany("INSERT INTO candles VALUES(?,?,?,?,?,NULL,0)",
                       [(b.time, b.open, b.high, b.low, b.close) for b in bars])
        db.executemany("INSERT INTO price_samples VALUES(?,?,?,?,?)",
                       [(300 + offset, 300, bars[-1].close + .00002, 1, "Biquote")
                        for offset in range(0, 60, 10)])

    client = TestClient(create_app(path))
    trader = {"X-HPR-User": "trader@example.test"}
    preset = "/research/strategy-settings/failed_breakout"
    values = {"range_bars": 3, "failure_bars": 3, "tick_size": .00001}
    trader["X-HPR-Profile"] = client.get(preset, headers=trader).headers["X-HPR-Profile"]
    assert client.put(preset, json=values, headers=trader).status_code == 200
    assert client.get(preset).json()["range_bars"] == 6
    exported = client.get(preset + "/export", headers=trader).json()
    assert client.post(preset + "/import", json=exported, headers=trader).status_code == 200

    args = "start=0&end=360&strategies=failed_breakout&use_saved=true"
    response = client.get("/research/run?mode=hybrid&" + args, headers=trader)
    assert response.status_code == 200
    report = response.json()
    trade = report["results"][0]["trades"][0]
    assert trade["signal_time"] == trade["entry_time"] == 300
    assert trade["entry_price"] == pytest.approx(bars[-1].open)
    assert trade["sl"] == pytest.approx(2.2 - 1.10075 if reverse else 1.10075)
    assert trade["tp"] == pytest.approx(2.2 - 1.10021 if reverse else 1.10021)

    event, = client.get("/research/chart?strategy=failed_breakout", headers=trader).json()["events"]
    assert (event["breakout_time"], event["third_time"], event["confirmed_at"]) == (180, 240, 300)
    assert event["direction"] == ("bull" if reverse else "bear")
    assert report["scan"]["events"][0]["kind"] == event["kind"]
    assert client.post("/research/replay?mode=samples&" + args, headers=trader).status_code == 400
    key = client.post("/research/replay?mode=hybrid&" + args, headers=trader).json()["session"]
    replay = client.post(f"/research/replay/{key}/step?advance_seconds=120", headers=trader)
    assert replay.status_code == 200
    for _ in range(15):
        state = client.post(f"/research/replay/{key}/step", headers=trader).json()
    replay_trade, = state["open_trades"]
    assert replay_trade["entry_price"] == trade["entry_price"]
    assert replay_trade["tp"] == trade["tp"]
    assert 'id="tab-failed_breakout"' in client.get("/").text
    assert client.get("/research/assets/failed-breakout.png").headers["content-type"] == "image/png"



@pytest.mark.parametrize("scenario", ["expiry", "gap", "through_range", "boundary"])
def test_failed_breakout_requires_close_inside_in_time(scenario):
    bars = candles()
    detector = FailedBreakoutDetector(3, 1)
    for bar in bars[:4]:
        assert detector.on_bar(bar) is None
    bar = bars[4]
    if scenario == "gap":
        assert detector.on_bar(replace(bar, time=300)) is None
        return
    close = {"expiry": 1.10068, "through_range": 1.10025, "boundary": 1.10060}[scenario]
    assert detector.on_bar(replace(bar, close=close, low=min(bar.low, close))) is None
    event = detector.on_bar(bars[5])
    if scenario == "through_range":
        # The old bullish breakout ended. The new bearish breakout can fail independently.
        assert event.direction == "bull"
        assert event.breakout_time == bar.time
    else:
        assert event is None


def test_failed_breakout_includes_intervening_wick_in_stop_reference():
    bars = candles()
    detector = FailedBreakoutDetector(3, 2)
    for bar in bars[:4]:
        assert detector.on_bar(bar) is None
    assert detector.on_bar(replace(bars[4], high=1.10095, close=1.10065)) is None
    event = detector.on_bar(bars[5])
    assert event.confirmed_at == 360
    assert event.stop_reference == 1.10095
