from contextlib import closing
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from hpr.backtest.breakout_retest import BreakoutRetestDetector
from hpr.backtest.engine import Candle
from hpr.dashboard import create_app
from hpr.storage import Store


OHLC = [
    (1.10035, 1.10052, 1.10030, 1.10048),
    (1.10048, 1.10060, 1.10044, 1.10052),
    (1.10052, 1.10058, 1.10038, 1.10048),
    (1.10048, 1.10086, 1.10045, 1.10079),
    (1.10079, 1.10088, 1.10059, 1.10072),
    (1.10075, 1.10076, 1.10068, 1.10075),
]


def candles(short=False):
    return [Candle(i * 60, *(row if not short else
            (2.2 - row[0], 2.2 - row[2], 2.2 - row[1], 2.2 - row[3])))
            for i, row in enumerate(OHLC)]


@pytest.mark.parametrize("short", [False, True])
def test_breakout_retest_api_and_replay(short, tmp_path):
    bars = candles(short)
    path = tmp_path / "market.sqlite"
    with closing(Store(path).connect()) as db, db:
        db.executemany("INSERT INTO candles VALUES(?,?,?,?,?,NULL,0)",
                       [(b.time, b.open, b.high, b.low, b.close) for b in bars])
        db.executemany("INSERT INTO price_samples VALUES(?,?,?,?,?)",
                       [(300 + offset, 300, bars[-1].close + .00002, 1, "Biquote")
                        for offset in range(0, 60, 10)])

    client = TestClient(create_app(path))
    trader = {"X-HPR-User": "trader@example.test"}
    preset = "/research/strategy-settings/breakout_retest"
    values = {"range_bars": 3, "retest_bars": 5, "tick_size": .00001}
    trader["X-HPR-Profile"] = client.get(preset, headers=trader).headers["X-HPR-Profile"]
    assert client.put(preset, json=values, headers=trader).status_code == 200
    assert client.get(preset).json()["range_bars"] == 6
    exported = client.get(preset + "/export", headers=trader).json()
    assert client.post(preset + "/import", json=exported, headers=trader).status_code == 200

    args = "start=0&end=360&strategies=breakout_retest&use_saved=true"
    response = client.get("/research/run?mode=hybrid&" + args, headers=trader)
    assert response.status_code == 200
    report = response.json()
    trade = report["results"][0]["trades"][0]
    assert trade["signal_time"] == trade["entry_time"] == 300
    assert trade["entry_price"] == pytest.approx(bars[-1].open)
    assert trade["sl"] == pytest.approx(2.2 - 1.10058 if short else 1.10058)
    assert trade["tp"] == pytest.approx(2.2 - 1.10109 if short else 1.10109)

    event, = client.get("/research/chart?strategy=breakout_retest", headers=trader).json()["events"]
    assert (event["breakout_time"], event["third_time"], event["confirmed_at"]) == (180, 240, 300)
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
    assert 'id="tab-breakout_retest"' in client.get("/").text
    assert client.get("/research/assets/breakout-retest.png").headers["content-type"] == "image/png"


@pytest.mark.parametrize("failure", ["gap", "invalidated", "expired"])
def test_failed_retest_does_not_confirm_stale_breakout(failure):
    bars = candles()
    detector = BreakoutRetestDetector(3, 1)
    for bar in bars[:4]:
        assert detector.on_bar(bar) is None
    retest = bars[4]
    if failure == "gap":
        assert detector.on_bar(replace(retest, time=300)) is None
        return
    failed = replace(retest, close=1.10059) if failure == "invalidated" else replace(retest, low=1.10065)
    assert detector.on_bar(failed) is None
    assert detector.on_bar(replace(retest, time=300)) is None
