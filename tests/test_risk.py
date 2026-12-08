from dataclasses import replace
from decimal import Decimal
import math

import pytest

from hpr.backtest.engine import Config
from hpr.backtest.risk import FixedRisk, RiskRejected, RiskSettings


@pytest.mark.parametrize("direction", [1, -1])
@pytest.mark.parametrize("reward", [1, 2, 3, 4, 1.35, .75])
def test_fixed_dollar_target_and_step(direction, reward):
    settings = RiskSettings()
    model = FixedRisk(settings, Config(spread=.12, slippage=.03, commission=.1))
    entry = 2300.09 if direction == 1 else 2299.91
    sizes = []
    for distance in (.2, .6, 1, 2, 4):
        stop = round(entry-direction*distance, 2)
        plan = model.plan(direction, entry, stop, reward)
        assert plan.risk_usd == 5
        assert 0 < plan.actual_risk_usd <= plan.risk_usd
        assert plan.target_profit_usd == 5*reward
        assert plan.expected_profit_usd >= plan.target_profit_usd
        assert (plan.tp-entry)*direction > 0
        assert Decimal(str(plan.tp)) % Decimal(".01") == 0
        assert Decimal(str(plan.lot_size)) % Decimal(".01") == 0
        assert plan.quantity == 100*plan.lot_size
        assert math.isclose(plan.initial_tp, entry+direction*distance*reward)
        _, _, _, net = model.pnl(direction,entry,model.settings.tick_size*round(plan.tp/.01)-direction*.09,
                                plan.lot_size,0,60)
        assert math.isclose(net, plan.expected_profit_usd)
        sizes.append(plan.lot_size)
    assert sizes == sorted(set(sizes), reverse=True)


def test_volume_bounds_and_minimum_exact_boundary():
    model = FixedRisk(RiskSettings(max_lot=.03), Config())
    assert model.plan(1,2300,2299.99,1).lot_size == .03
    exact = model.plan(1,2300,2295,2)
    assert exact.lot_size == .01 and exact.actual_risk_usd == 5
    with pytest.raises(RiskRejected,match="minimum_lot_exceeds_risk"):
        model.plan(1,2300,2294.99,2)
    with pytest.raises(RiskRejected,match="minimum_lot_exceeds_risk"):
        FixedRisk(RiskSettings(),Config(commission=2.5)).plan(1,2300,2299,2)


def test_fx_spec_validation_and_costs():
    eur=RiskSettings(account_currency="EUR",usd_per_account_unit=1.25,tick_value=.8,
                     commission_per_lot_usd=2,swap_per_lot_usd=3,swap_reserve_rollovers=2)
    model=FixedRisk(eur,Config(spread=.1,slippage=.05,commission=.12))
    plan=model.plan(-1,2299.90,2301,1.5)
    assert plan.actual_risk_usd <= 5 and plan.expected_profit_usd >= 7.5
    _, commission, swap, net=model.pnl(-1,2299.9,plan.tp+.1,plan.lot_size,0,2*86400)
    assert math.isclose(commission,.24+4*plan.lot_size)
    assert math.isclose(swap,6*plan.lot_size)
    assert math.isclose(net,plan.expected_profit_usd)
    with pytest.raises(ValueError,match="Tick value"):
        replace(eur,tick_value=1)
    with pytest.raises(ValueError,match="lot bounds"):
        replace(eur,min_lot=.015)
    with pytest.raises(ValueError,match="finite"):
        replace(eur,RiskUSD=float("nan"))
    with pytest.raises(RiskRejected,match="stop_off_tick"):
        model.plan(-1,2299.9,2301.005,2)
    with pytest.raises(RiskRejected,match="invalid_stop_or_entry"):
        model.plan(-1,2299.9,2299.8,2)


def test_manual_tp_remains_exact_and_reports_its_own_profit():
    model=FixedRisk(RiskSettings(),Config())
    plan=model.plan(1,2300,2299,3,manual_tp=2301)
    assert (plan.tp,plan.target_mode,plan.expected_profit_usd,plan.target_profit_usd)==(2301,"manual",5,15)
