from contextlib import closing
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from hpr.backtest.engine import Candle
from hpr.backtest.moving_average_pullback import MovingAveragePullbackDetector
from hpr.dashboard import create_app
from hpr.storage import Store


OHLC = [(1.10024,) * 4] * 20 + [
    (1.10033, 1.10048, 1.10031, 1.10045),
    (1.10045, 1.10059, 1.10042, 1.10055),
    (1.10055, 1.10070, 1.10051, 1.10064),
    (1.10064, 1.10076, 1.10060, 1.10069),
    (1.10069, 1.10072, 1.10036, 1.10048),
    (1.10048, 1.10086, 1.10046, 1.10078),
    (1.10078, 1.10105, 1.10075, 1.10101),
]


def candles(short=False):
    return [Candle(i * 60, *(row if not short else
            (2.2 - row[0], 2.2 - row[2], 2.2 - row[1], 2.2 - row[3])))
            for i, row in enumerate(OHLC)]


@pytest.mark.parametrize("short", [False, True])
def test_moving_average_pullback_api_and_replay(short, tmp_path):
    bars = candles(short)
    path = tmp_path / "market.sqlite"
    with closing(Store(path).connect()) as db, db:
        db.executemany("INSERT INTO candles VALUES(?,?,?,?,?,NULL,0)",
                       [(b.time, b.open, b.high, b.low, b.close) for b in bars])
        db.executemany("INSERT INTO price_samples VALUES(?,?,?,?,?)",
                       [(bars[-1].time + offset, bars[-1].time, bars[-1].close, 1, "Biquote")
                        for offset in range(0, 60, 10)])

    client = TestClient(create_app(path))
    trader = {"X-HPR-User": "trader@example.test"}
    preset = "/research/strategy-settings/moving_average_pullback"
    trader["X-HPR-Profile"] = client.get(preset, headers=trader).headers["X-HPR-Profile"]
    assert client.put(preset, json={"tick_size": .00001}, headers=trader).status_code == 200
    assert client.get(preset).json()["tick_size"] == .01
    exported = client.get(preset + "/export", headers=trader).json()
    assert client.post(preset + "/import", json=exported, headers=trader).status_code == 200

    args = "start=0&end=1620&strategies=moving_average_pullback&use_saved=true"
    response = client.get("/research/run?mode=hybrid&" + args, headers=trader)
    assert response.status_code == 200
    report = response.json()
    trade, = report["results"][0]["trades"]
    assert trade["signal_time"] == trade["entry_time"] == bars[-1].time
    assert trade["entry_price"] == pytest.approx(bars[-1].open)
    assert trade["sl"] == pytest.approx(2.2 - 1.10035 if short else 1.10035)
    assert trade["tp"] == pytest.approx(2.2 - 1.10164 if short else 1.10164)

    source = "/research/chart?strategy=moving_average_pullback&limit=30"
    event, = client.get(source, headers=trader).json()["events"]
    assert event["pullback_time"] == bars[-3].time
    assert event["third_time"] == bars[-2].time
    assert event["direction"] == ("bear" if short else "bull")
    assert report["scan"]["events"][0]["pullback_ema"] == event["pullback_ema"]
    assert client.post("/research/replay?mode=samples&" + args, headers=trader).status_code == 400
    key = client.post("/research/replay?mode=hybrid&" + args, headers=trader).json()["session"]
    for _ in range(16):
        state = client.post(f"/research/replay/{key}/step?advance_seconds=120", headers=trader).json()
    replay_trade, = state["open_trades"]
    assert replay_trade["entry_price"] == trade["entry_price"]
    assert replay_trade["tp"] == trade["tp"]
    assert 'id="tab-moving_average_pullback"' in client.get("/").text
    assert client.get("/research/assets/moving-average-pullback.png").headers["content-type"] == "image/png"


@pytest.mark.parametrize("gap", [False, True])
def test_pullback_requires_confirmation_on_next_contiguous_candle(gap):
    bars = candles()
    detector = MovingAveragePullbackDetector()
    for bar in bars[:-2]:
        assert detector.on_bar(bar) is None
    confirmation = bars[-2]
    if gap:
        assert detector.on_bar(replace(confirmation, time=confirmation.time + 60)) is None
        assert detector.discontinuities == 1
        return
    assert detector.on_bar(replace(confirmation, close=bars[-3].high)) is None
    assert detector.on_bar(bars[-1]) is None
