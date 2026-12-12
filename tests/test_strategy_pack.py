from random import Random

import pytest
from fastapi.testclient import TestClient

from hpr.backtest.engine import Candle
from hpr.backtest.replay import STRATEGIES
from hpr.backtest.strategy_pack import PACK, detector
from hpr.dashboard import create_app
from hpr.strategy_settings import STRATEGY_FIELDS, StrategySettings


def test_pack_dashboard_links_all_strategies(tmp_path):
    client = TestClient(create_app(tmp_path / "market.sqlite"))
    page = client.get("/").text
    assert len(PACK) == 29
    for name in PACK:
        assert STRATEGIES[name] == "market"
        assert name in STRATEGY_FIELDS
        assert f'id="tab-{name}"' in page
        assert client.get(f"/research/assets/{name.replace('_', '-')}.png").status_code == 200


@pytest.mark.parametrize("name", PACK)
def test_pack_is_deterministic_and_emits_only_closed_candle_signals(name):
    random = Random(21)
    price = 4200
    candles = []
    for i in range(160):
        close = price + random.randint(-16, 16) / 100
        candles.append(Candle(i*60, price, max(price,close)+.03, min(price,close)-.03, close, 100+i))
        price = close
    a = detector(name, StrategySettings())
    b = detector(name, StrategySettings())
    for candle in candles:
        result = a.on_bar(candle)
        assert result == b.on_bar(candle)
        if result is not None:
            assert result.kind == name
            assert result.confirmed_at == candle.time+60
            assert (result.stop_reference < candle.close) == (result.direction == "bull")


def test_nr7_uses_seven_completed_bars_and_strict_breakout():
    name = "nr7_breakout"
    engine = detector(name, StrategySettings())
    for i in range(6):
        assert engine.on_bar(Candle(i*60, 100, 103, 97, 101)) is None
    assert engine.on_bar(Candle(360, 100, 102, 99, 101)) is None
    signal = engine.on_bar(Candle(420, 101, 105, 100, 104))
    assert signal.direction == "bull"
    assert signal.stop_reference == 99
