from contextlib import closing

from fastapi.testclient import TestClient
import pytest

from hpr.backtest.engine import Candle, Config
from hpr.backtest.range_breakout import RangeBreakoutDetector
from hpr.backtest.replay import run_spike
from hpr.backtest.spike import SpikeConfig
from hpr.dashboard import create_app
from hpr.storage import Store


OHLC = [
    (3779.55, 3780.35, 3779.00, 3780.10),
    (3780.10, 3781.00, 3779.86, 3780.68),
    (3780.68, 3780.89, 3779.47, 3779.82),
    (3779.82, 3780.53, 3779.43, 3780.29),
    (3780.29, 3780.60, 3779.20, 3779.63),
    (3779.63, 3780.95, 3779.57, 3780.78),
    (3780.78, 3781.48, 3780.53, 3781.35),
    (3781.40, 3782.05, 3781.20, 3781.83),
]


def candles(short=False):
    rows = [(7560-o, 7560-low, 7560-high, 7560-c)
            for o, high, low, c in OHLC] if short else OHLC
    return [Candle(i*60, *row) for i, row in enumerate(rows)]


@pytest.mark.parametrize("short,entry,stop,target", [
    (False, 3781.40, 3779.00, 3786.20),
    (True, 3778.60, 3781.00, 3773.80),
])
def test_range_breakout_matches_illustrated_prices(short, entry, stop, target):
    bars = candles(short)
    result = run_spike(bars, Config(), SpikeConfig(), "range_breakout", liquidate=False)
    trade = result["open_position"]
    assert trade["entry_time"] == 420
    assert trade["entry_price"] == pytest.approx(entry)
    assert trade["sl"] == pytest.approx(stop)
    assert trade["tp"] == pytest.approx(target)

    without_next_open = run_spike(bars[:-1], Config(), SpikeConfig(), "range_breakout")
    assert without_next_open["trades"] == []
    assert without_next_open["open_position"] is None
    assert len(without_next_open["pending_orders"]) == 1

    gap = Candle(480, bars[-1].open, bars[-1].high, bars[-1].low, bars[-1].close)
    missing_next_open = run_spike([*bars[:-1], gap], Config(), SpikeConfig(), "range_breakout")
    assert missing_next_open["trades"] == []
    assert missing_next_open["order_history"][0]["status"] == "expired"


def test_confirmation_needs_close_beyond_the_range_and_contiguous_bars():
    bars = candles()
    detector = RangeBreakoutDetector(6)
    for bar in bars[:6]:
        assert detector.on_bar(bar) is None
    assert detector.on_bar(Candle(360, 3780.78, 3781.48, 3780.53, 3781.00)) is None
    assert detector.on_bar(Candle(480, 3781.00, 3782.00, 3780.80, 3781.96)) is None
    assert detector.discontinuities == 1


def test_range_breakout_settings_dashboard_and_hybrid_replay(tmp_path):
    path = tmp_path / "market.sqlite"
    with closing(Store(path).connect()) as db, db:
        db.executemany("INSERT INTO candles VALUES(?,?,?,?,?,NULL,0)",
                       [(b.time,b.open,b.high,b.low,b.close) for b in candles()])
        # A first 10-second quote differs from the real open.
        db.executemany("INSERT INTO price_samples VALUES(?,?,?,?,?)",
                       [(420+offset,420,3781.60,1,"Biquote") for offset in range(0,60,10)])

    client = TestClient(create_app(path, root_path="/hprtest"))
    preset = "/research/strategy-settings/range_breakout"
    assert client.get(preset).json()["range_bars"] == 6
    assert client.put(preset,json={"range_bars": 1}).status_code == 422
    assert client.put(preset,json={"min_gap": 1}).status_code == 422
    saved = client.put(preset,json={"range_bars": 6, "reward": 3}).json()
    assert client.post(preset+"/import",json=client.get(preset+"/export").json()).json() == saved

    args = "start=0&end=480&strategies=range_breakout&use_saved=true"
    response = client.get("/research/run?mode=hybrid&" + args)
    assert response.status_code == 200
    trade = response.json()["results"][0]["trades"][0]
    assert trade["entry_price"] == pytest.approx(3781.40)
    assert trade["tp"] == pytest.approx(3788.60)
    assert response.json()["scan"]["events"][0]["kind"] == "range_breakout"
    assert client.post("/research/replay?mode=samples&" + args).status_code == 400
    key = client.post("/research/replay?mode=hybrid&" + args).json()["session"]
    for _ in range(8):
        result = client.post(f"/research/replay/{key}/step").json()
    assert result["open_trades"][0]["entry_price"] == pytest.approx(3781.40)
    assert result["events"][0]["qualified_strategies"] == ["range_breakout"]
    assert client.get("/research/chart?strategy=range_breakout").json()["events"][0]["range_low"] == 3779

    page = client.get("/").text
    assert 'id="tab-range_breakout"' in page and 'id="rangeBreakoutGuide"' in page
    image = client.get("/research/assets/range-breakout.png")
    assert image.headers["content-type"] == "image/png"
    assert image.content.startswith(b"\x89PNG\r\n\x1a\n")
