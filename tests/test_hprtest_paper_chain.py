from contextlib import closing
from decimal import Decimal

from fastapi.testclient import TestClient
import pytest

from hpr.dashboard import create_app
from hpr.storage import Store


START = 1_800_000_000


def seed(path, base, pip, *, missing=()):
    base, pip = Decimal(base), Decimal(pip)
    with closing(Store(path).connect()) as db, db:
        for index in range(5):
            minute = START + index * 60
            close = base + (6 if index == 0 else 0) * pip
            db.execute("INSERT INTO candles VALUES(?,?,?,?,?,0,0)",
                       (minute, float(base), float(close + 20*pip),
                        float(base - 20*pip), float(close)))
            if index not in missing:
                for bucket in range(6):
                    offset = bucket if index == 1 else 6 if index == 2 else 0
                    db.execute("INSERT INTO price_samples VALUES(?,?,?,1,'test')",
                               (minute + bucket*10, minute, float(base + offset*pip)))


@pytest.fixture
def markets(tmp_path, monkeypatch):
    gold = tmp_path / "gold.sqlite3"
    euro = tmp_path / "euro.sqlite3"
    seed(gold, "2600", ".01")
    seed(euro, "1.1", ".0001")
    monkeypatch.setenv("HPR_EURUSD_DB_PATH", str(euro))
    return TestClient(create_app(gold, root_path="/hprtest"))


@pytest.mark.parametrize(("symbol", "entry", "target"), [
    ("XAUUSD", 2600, 2600.01), ("EURUSD", 1.1, 1.1001),
])
def test_shared_replay_and_backtest(markets, symbol, entry, target):
    params = dict(symbol=symbol, strategies="paper_chain", mode="hybrid",
                  start=START, end=START+300, use_saved=True)
    view = markets.get("/", params={"symbol": symbol})
    assert f'data-symbol="{symbol}"' in view.text
    chart = markets.get("/research/chart", params={"symbol": symbol, "strategy": "paper_chain"}).json()
    assert chart["candles"][0]["open"] == entry
    assert chart["events"][0]["confirmed_at"] == START+60

    response = markets.get("/research/run", params=params)
    assert response.status_code == 200, response.text
    result = response.json()["results"][0]
    assert result["paper_chain"]["balance"] == 30_099.96
    assert result["paper_chain"]["signals"] == 1
    assert result["metrics"]["trades"] == 6
    assert result["trades"][0]["entry_time"] == START+60
    assert result["trades"][0]["entry_price"] == entry
    assert result["trades"][0]["exit_price"] == target
    assert [row["step"] for row in result["trades"]] == list(range(1, 7))

    response = markets.post("/research/replay", params=params)
    assert response.status_code == 200, response.text
    state = response.json()
    key = state["session"]
    while not state["finished"]:
        state = markets.post(f"/research/replay/{key}/step", params={"advance_seconds": 120}).json()
    assert state["symbol"] == symbol
    assert state["paper_chain"] == result["paper_chain"]
    assert state["closed_trades"] == result["trades"]
    assert markets.get("/research/run", params=dict(params, mode="m1")).status_code == 400


@pytest.mark.parametrize(("missing", "status"), [
    ((0, 1, 2, 3, 4), "no_coverage"), ((2,), "coverage_gap"),
])
def test_chain_coverage(tmp_path, missing, status):
    db = tmp_path / "market.sqlite3"
    seed(db, "2600", ".01", missing=missing)
    client = TestClient(create_app(db))
    result = client.get("/research/run", params=dict(
        strategies="paper_chain", start=START, end=START+300)).json()["results"][0]
    assert result["paper_chain"]["status"] == status
    expected = 0 if status == "no_coverage" else 5
    assert result["metrics"]["trades"] == expected
    assert bool(result["open_position"]) == bool(expected)


def test_unknown_market_and_default_gold(markets):
    assert markets.get("/research/status", params={"symbol": "GBPUSD"}).status_code == 404
    assert markets.get("/research/chart").json()["candles"][0]["open"] == 2600


def test_chain_losses_advance_stage_and_require_fresh_candle():
    from hpr.backtest.engine import Candle, Config
    from hpr.backtest.replay import run_spike
    from hpr.backtest.spike import SpikeConfig

    bars = []
    samples = {}
    for index in range(7):
        time = START + index * 60
        # The losing minutes also have signal-sized bodies. They must be ignored.
        close = 1.0994 if index in (2, 3) else 1.1006
        bars.append(Candle(time, 1.1, 1.102, 1.098, close))
        stop = {1: 1.0995, 3: 1.10025, 5: 1.0997}.get(index, 1.1)
        samples[time] = [(time + offset, 1.1 if offset == 0 else stop)
                         for offset in range(0, 60, 10)]

    result = run_spike(bars, Config(), SpikeConfig(), "paper_chain",
                       samples=samples, pip_size=.0001)
    assert [(t["stage"], t["side"], t["reason"], t["signal_time"]) for t in result["trades"]] == [
        (1, "long", "SL", START+60),
        (2, "short", "SL", START+180),
        (3, "long", "SL", START+300),
    ]
    assert result["paper_chain"]["cycle"] == 2
    assert result["paper_chain"]["balance"] == 29_709.55


def test_saved_chain_distances_are_account_and_market_specific(markets):
    headers = {"x-hpr-user": "operator@example.test"}
    path = "/research/strategy-settings/paper_chain"
    params = {"symbol": "EURUSD"}
    response = markets.get(path, headers=headers, params=params)
    assert response.json()["entry_pips"] == 6
    headers["x-hpr-profile"] = response.headers["x-hpr-profile"]
    settings = dict(response.json(), entry_pips=3, tp_pips=2, sl_stage_1=4, sl_step_pips=.5)
    assert markets.put(path, params=params, headers=headers, json=settings).json() == settings
    export = markets.get(f"{path}/export", params=params, headers=headers).json()
    assert export["settings"] == settings
    assert markets.post(f"{path}/import", json=export).json() == settings
    assert markets.get(path, headers=headers).json()["entry_pips"] == 6
    other = {"x-hpr-user": "another@example.test"}
    assert markets.get(path, headers=other, params=params).json()["entry_pips"] == 6

    args = dict(symbol="EURUSD", strategies="paper_chain", mode="hybrid", use_saved=True,
                start=START, end=START+300)
    result = markets.get("/research/run", params=args, headers=headers).json()["results"][0]
    assert result["strategy_settings"] == settings
    assert result["trades"][0]["tp"] == 1.1002
    assert result["trades"][0]["sl"] == 1.0996
    assert result["trades"][0]["net_profit"] == 33.32
    state = markets.post("/research/replay", params=args, headers=headers).json()
    assert state["strategy_settings"]["paper_chain"] == settings
    key = state["session"]
    while not state["finished"]:
        state = markets.post(f"/research/replay/{key}/step",
                             params={"advance_seconds": 120}, headers=headers).json()
    assert state["closed_trades"] == result["trades"]

    from hpr.backtest.engine import Candle
    from hpr.backtest.paper_chain import ChainDetector

    candle = Candle(START, 1.1000, 1.1003, 1.0990, 1.1003)
    assert ChainDetector(.0001, 3).on_bar(candle)
    assert ChainDetector(.0001, 6).on_bar(candle) is None
