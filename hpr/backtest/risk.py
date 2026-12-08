"""Fixed USD risk for the linear XAUUSD simulator."""
from dataclasses import asdict, dataclass, replace
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_FLOOR
import os


def decimal(value):
    try:
        result = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError("Invalid numeric risk setting") from exc
    # Bound inputs so calculations and JSON output stay finite.
    if not result.is_finite() or abs(result) > Decimal("1e12"):
        raise ValueError("Risk settings must be finite and within range")
    return result


class RiskRejected(ValueError):
    """A bracket cannot be modeled within the symbol and risk constraints."""


@dataclass(frozen=True)
class RiskSettings:
    RiskUSD: float = 5.0
    tick_size: float = .01
    tick_value: float = 1.0
    contract_size: float = 100.0
    account_currency: str = "USD"
    usd_per_account_unit: float = 1.0
    min_lot: float = .01
    max_lot: float = 100.0
    lot_step: float = .01
    commission_per_lot_usd: float = 0.0
    swap_per_lot_usd: float = 0.0
    swap_reserve_rollovers: int = 1
    swap_rollover_utc: int = 22

    def __post_init__(self):
        for field, value in asdict(self).items():
            if field != "account_currency":
                if decimal(value) < 0 or (not field.startswith(("commission_", "swap_")) and value == 0):
                    raise ValueError(f"Invalid risk setting: {field}")
        if (not isinstance(self.account_currency, str) or len(self.account_currency) != 3
                or not self.account_currency.isascii() or not self.account_currency.isalpha()
                or not self.account_currency.isupper()):
            raise ValueError("Invalid account currency")
        if self.account_currency == "USD" and self.usd_per_account_unit != 1:
            raise ValueError("USD account conversion must be 1")
        if self.max_lot < self.min_lot or decimal(self.min_lot) % decimal(self.lot_step):
            raise ValueError("Invalid lot bounds or minimum lot off the volume step")
        if type(self.swap_reserve_rollovers) is not int or type(self.swap_rollover_utc) is not int or not 0 <= self.swap_rollover_utc <= 23:
            raise ValueError("Invalid swap rollover settings")
        if self.swap_per_lot_usd and not self.swap_reserve_rollovers:
            raise ValueError("Positive swap requires at least one reserved rollover")
        tick_usd = decimal(self.tick_value) * decimal(self.usd_per_account_unit)
        contract_tick = decimal(self.tick_size) * decimal(self.contract_size)
        if abs(tick_usd-contract_tick) > contract_tick*Decimal(".001"):
            raise ValueError("Tick value and conversion disagree with linear XAUUSD contract size")

    @classmethod
    def from_env(cls):
        defaults = cls()
        values = {}
        currency = os.getenv("HPR_ACCOUNT_CURRENCY", defaults.account_currency)
        if currency != "USD" and not all(name in os.environ for name in ("HPR_TICK_VALUE", "HPR_USD_PER_ACCOUNT_UNIT")):
            raise ValueError("Non-USD accounts require tick value and explicit USD conversion")
        for name, default in asdict(defaults).items():
            key = "HPR_RISK_USD" if name == "RiskUSD" else f"HPR_{name.upper()}"
            if key in os.environ:
                values[name] = type(default)(os.environ[key])
        return replace(defaults, **values)


@dataclass(frozen=True)
class TradePlan:
    lot_size: float
    quantity: float
    tp: float
    initial_tp: float
    risk_usd: float
    reward_ratio: float
    target_profit_usd: float
    expected_profit_usd: float
    estimated_trading_costs: float
    actual_risk_usd: float
    target_mode: str


class FixedRisk:
    def __init__(self, settings, execution):
        self.settings = settings
        self.tick = decimal(settings.tick_size)
        # Conservatively account for tiny permitted metadata discrepancies.
        self.usd_per_price_lot = max(
            decimal(settings.tick_value)*decimal(settings.usd_per_account_unit)/self.tick,
            decimal(settings.contract_size),
        )
        self.min_lot = decimal(settings.min_lot)
        self.max_lot = decimal(settings.max_lot)
        self.step = decimal(settings.lot_step)
        self.budget = decimal(settings.RiskUSD)
        self.side_cost = decimal(execution.spread)/2+decimal(execution.slippage)
        self.fixed_fee = 2*decimal(execution.commission)
        self.lot_fee = 2*decimal(settings.commission_per_lot_usd)
        self.swap_fee = decimal(settings.swap_per_lot_usd)
        self.reserved_swap = self.swap_fee*settings.swap_reserve_rollovers

    def on_tick(self, price):
        units = price/self.tick
        return abs(units-units.to_integral_value()) <= Decimal("1e-8")

    def plan(self, direction, entry, stop, reward, *, manual_tp=None, lot_cap=None,
             entry_cost=None):
        """Entry is an executed-price estimate. SL/TP are trigger prices."""
        try:
            entry, stop, reward = map(decimal, (entry,stop,reward))
            entry_cost = self.side_cost if entry_cost is None else decimal(entry_cost)
            target = decimal(manual_tp) if manual_tp is not None else None
        except ValueError as exc:
            raise RiskRejected("invalid_price_or_reward") from exc
        distance = (entry-stop)*direction
        if direction not in (-1,1) or min(entry,stop,reward) <= 0 or distance <= 0:
            raise RiskRejected("invalid_stop_or_entry")
        if not self.on_tick(stop):
            raise RiskRejected("stop_off_tick")
        if target is not None and (target<=0 or (target-entry)*direction<=0 or not self.on_tick(target)):
            raise RiskRejected("invalid_direct_tp")

        exit_cost = self.side_cost
        if stop-direction*exit_cost <= 0:
            raise RiskRejected("invalid_stop_fill")
        stop_loss_per_lot = (distance+exit_cost)*self.usd_per_price_lot + self.lot_fee + self.reserved_swap
        if self.fixed_fee + self.min_lot*stop_loss_per_lot > self.budget:
            raise RiskRejected("minimum_lot_exceeds_risk")

        upper = min(self.max_lot, (self.budget-self.fixed_fee)/stop_loss_per_lot)
        if lot_cap is not None:
            upper = min(upper,decimal(lot_cap))
        lots = (upper/self.step).to_integral_value(rounding=ROUND_FLOOR)*self.step
        # Guard against a quotient rounded up by Decimal context precision.
        if self.fixed_fee + lots*stop_loss_per_lot > self.budget:
            lots -= self.step
        if lots < self.min_lot:
            raise RiskRejected("minimum_lot_exceeds_risk")
        price_value = lots*self.usd_per_price_lot
        fees = self.fixed_fee+lots*(self.lot_fee+self.reserved_swap)
        target_usd = self.budget*reward
        initial = entry+direction*distance*reward
        if target is None:
            needed = (target_usd+fees)/price_value+exit_cost
            candidate = entry+direction*needed
            rounding = ROUND_CEILING if direction == 1 else ROUND_FLOOR
            target = (candidate/self.tick).to_integral_value(rounding=rounding)*self.tick
        exit_price = target-direction*exit_cost
        if min(target,exit_price) <= 0 or abs(target) > Decimal("1e12"):
            raise RiskRejected("target_price_out_of_range")
        expected = (exit_price-entry)*direction*price_value-fees
        if manual_tp is None and expected < target_usd:
            target += direction*self.tick
            if min(target,target-direction*exit_cost) <= 0:
                raise RiskRejected("target_price_out_of_range")
            expected = (target-direction*exit_cost-entry)*direction*price_value-fees
        if manual_tp is not None and expected <= 0:
            raise RiskRejected("direct_tp_has_no_net_profit")
        values = (lots,lots*decimal(self.settings.contract_size),target,initial,self.budget,reward,target_usd,
                  expected,fees+(entry_cost+exit_cost)*price_value,self.fixed_fee+lots*stop_loss_per_lot)
        return TradePlan(*map(float,values),"manual" if manual_tp is not None else "risk_reward")

    def pnl(self, direction, entry, exit_price, lots, entry_time, exit_time):
        lots = decimal(lots)
        gross = (decimal(exit_price)-decimal(entry))*direction*lots*self.usd_per_price_lot
        commission = self.fixed_fee+lots*self.lot_fee
        shift = self.settings.swap_rollover_utc*3600
        rollovers = max(0,(exit_time-shift)//86400-(entry_time-shift)//86400)
        swap = self.swap_fee*lots*rollovers
        return float(gross),float(commission),float(swap),float(gross-commission-swap)
