"""Range Breakout grid: causal signals, independent portfolios, shared Replay fills."""
from bisect import bisect_left
from hashlib import sha256
from itertools import product
import struct
from decimal import Decimal, ROUND_FLOOR
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .range_breakout import RangeBreakoutDetector
from .replay import Replay
from .trend import TrendCache, TrendInput, allows, expand
from ..strategy_settings import StrategySettings

MODE = "range_breakout"
MAX_SCENARIOS = 20000
SizingMode = Literal["fixed_volume","initial_risk","equity_risk"]
VERSION = 2
Positive = Annotated[float, Field(gt=0, le=100000)]
Nonnegative = Annotated[float, Field(ge=0, le=100000)]
Ratio = Annotated[float, Field(ge=0, le=1)]
Window = Annotated[int, Field(ge=2, le=120)]


class OptimizationConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    range_bars: list[Window] = Field(default_factory=lambda: [5, 6, 10, 20], min_length=1, max_length=30)
    min_range_pips: Nonnegative = 0
    max_range_pips: list[Positive] = Field(default_factory=lambda: [200, 300, 500], min_length=1, max_length=30)
    breakout_pips: list[Nonnegative] = Field(default_factory=lambda: [0, 5, 10, 20], min_length=1, max_length=30)
    body_ratio: list[Ratio] = Field(default_factory=lambda: [.5, .6, .8], min_length=1, max_length=30)
    rr: list[Positive] = Field(default_factory=lambda: [.5, 1, 1.5, 2, 2.5, 3, 4, .25, .75, 1.25, 5], min_length=1, max_length=30)
    sl_mode: Literal["sl_based"] = "sl_based"
    sl_buffer_ticks: int = Field(1, ge=0, le=100)
    direction: Literal["both"] = "both"
    confirmation_bars: Literal[1] = 1
    trend_filter: TrendInput = False
    break_even: Literal[False] = False
    max_duration: Literal["unlimited"] = "unlimited"
    capital: float = Field(10000, gt=0, le=1e12)
    quantity: float = Field(1, gt=0, le=1e6)
    pip_size: Positive = .01
    tick_size: Positive = .001
    spread: Nonnegative = 0
    slippage: Nonnegative = 0
    commission: Nonnegative = 0
    sizing_modes: list[SizingMode] = Field(default_factory=lambda: ["fixed_volume"], min_length=1,max_length=3)
    risk_percent: list[Annotated[float, Field(gt=0,le=100)]] = Field(default_factory=lambda:[1.],min_length=1,max_length=20)
    contract_size: Positive = 100
    lot_step: Positive = .01
    min_lot: Positive = .01
    max_lot: Positive = 100
    validation_start: int | None = Field(None, ge=0)
    validation_top: int = Field(10, ge=1, le=50)
    validation_min_trades: int = Field(20, ge=1, le=100000)

    @property
    def total(self):
        return (self.trend_filter.total if self.trend_filter else 1)*len(self.range_bars)*len(self.max_range_pips)*len(self.breakout_pips)*len(self.body_ratio)*len(self.rr)*sum(1 if m=="fixed_volume" else len(self.risk_percent) for m in self.sizing_modes)

    @model_validator(mode="after")
    def check_grid(self):
        if self.end < self.start or self.end-self.start >= 93*86400 or self.start%60 or self.end%60:
            raise ValueError("Select an aligned UTC M1 interval of at most 93 days")
        if self.validation_start is not None and (self.validation_start%60 or not self.start < self.validation_start <= self.end):
            raise ValueError("Validation must start strictly inside the selected UTC interval")
        for values in (self.range_bars, self.max_range_pips, self.breakout_pips, self.body_ratio, self.rr, self.sizing_modes, self.risk_percent):
            if len(set(values)) != len(values):
                raise ValueError("Duplicate grid values")
        if self.min_lot > self.max_lot or self.lot_step > self.max_lot:
            raise ValueError("Invalid lot limits")
        if min(self.max_range_pips) < self.min_range_pips or self.total > MAX_SCENARIOS:
            raise ValueError(f"Invalid range heights or grid exceeds {MAX_SCENARIOS} scenarios")
        return self

    def scenarios(self):
        for n, height, distance, body, rr in product(self.range_bars, self.max_range_pips, self.breakout_pips, self.body_ratio, self.rr):
            for mode in self.sizing_modes:
                for risk in ([None] if mode=="fixed_volume" else self.risk_percent):
                    yield from expand(self.trend_filter, dict(range_bars=n, max_range_pips=height, breakout_pips=distance, body_ratio=body, rr=rr,
                               sizing_mode=mode,risk_percent=risk))


def snapshot(bars):
    digest = sha256()
    gaps = missing = 0
    for i, b in enumerate(bars):
        digest.update(struct.pack(">qdddd", b.time,b.open,b.high,b.low,b.close))
        if i and b.time != bars[i-1].time+60:
            gaps += 1
            missing += (b.time-bars[i-1].time)//60-1
    return dict(count=len(bars), first=bars[0].time, last=bars[-1].time, gaps=gaps,
                absent_minutes=missing, sha256=digest.hexdigest())


def candidates(bars, n, pip_size):
    detector = RangeBreakoutDetector(n)
    out = []
    for i,b in enumerate(bars):
        event = detector.on_bar(b)
        if event:
            height = (event.range_high-event.range_low)/pip_size
            distance = (b.close-event.range_high if event.direction=="bull" else event.range_low-b.close)/pip_size
            body = abs(b.close-b.open)/(b.high-b.low) if b.high>b.low else 0
            out.append((i,event,height,distance,body))
    return out


def qualify(rows, config, scenario):
    eps = 1e-8
    return [(i,e) for i,e,h,d,b in rows if
            config.min_range_pips-eps <= h <= scenario["max_range_pips"]+eps
            and d+eps >= scenario["breakout_pips"] and b+eps >= scenario["body_ratio"]]


def position_size(config, scenario, balance, entry, stop, direction):
    """Risk budget includes execution costs and fixed round-trip commission.
    Price gaps may still exceed the planned stop risk. Quantities are asset units.
    """
    mode = scenario.get("sizing_mode","fixed_volume")
    risk = scenario.get("risk_percent")
    cost = config.spread/2 + config.slippage
    unit_loss = (entry-(stop-direction*cost))*direction
    fees = 2*config.commission
    if mode=="fixed_volume":
        quantity = config.quantity
        return dict(quantity=quantity,lots=quantity/config.contract_size,sizing_mode=mode,
                    risk_percent=None,risk_basis=None,risk_target=None,balance_at_entry=balance,
                    planned_stop_loss=quantity*unit_loss+fees)
    basis = config.capital if mode=="initial_risk" else balance
    target = basis*risk/100
    if balance<=0 or target<=fees or unit_loss<=0:
        return dict(rejection="insufficient_risk_budget")
    # Round down, never increase risk to satisfy minimum lot.
    step = Decimal(str(config.lot_step))
    per_lot = Decimal(str(unit_loss))*Decimal(str(config.contract_size))
    raw = min((Decimal(str(target))-Decimal(str(fees)))/per_lot,Decimal(str(config.max_lot)))
    lots = (raw/step).to_integral_value(rounding=ROUND_FLOOR)*step
    if lots < Decimal(str(config.min_lot)):
        return dict(rejection="below_minimum_lot")
    quantity = float(lots*Decimal(str(config.contract_size)))
    return dict(quantity=quantity,lots=float(lots),sizing_mode=mode,risk_percent=risk,
                risk_basis=basis,risk_target=target,balance_at_entry=balance,
                planned_stop_loss=quantity*unit_loss+fees)


def evaluate(bars, config, scenario, signals, *, detail=False, trend_cache=None):
    """Skip flat bars; process each exposed bar exactly as the regular M1 replay."""
    rule = scenario.get("trend")
    states = None
    blocked = {"bull": 0, "bear": 0, "neutral": 0, "insufficient": 0}
    if rule and rule["method"] != "A":
        cache = trend_cache or TrendCache(bars)
        if cache.bars is not bars:
            raise ValueError("Trend cache belongs to another partition")
        states = cache.states(rule)
    settings = StrategySettings(range_bars=scenario["range_bars"], reward=scenario["rr"],
        capital=config.capital, quantity=config.quantity, spread=config.spread,
        slippage=config.slippage, commission=config.commission, pip_size=config.pip_size,
        tick_size=config.tick_size)
    r = Replay.__new__(Replay)
    execution = settings.execution_config()
    r.initialize(bars[0].time, execution, settings.detector_config(), "m1", 1, settings.reward,
                 (MODE,), 0, strategy_settings={MODE: settings})
    indices = [i for i,_ in signals]
    cursor = 0
    realized = 0.
    peak = config.capital
    dd = dd_pct = 0.
    counted = 0
    equity = [dict(time=bars[0].time,equity=config.capital)] if detail else []
    offset = config.tick_size*config.sl_buffer_ticks
    r.position_sizer = lambda mode,order,entry: position_size(
        config,scenario,config.capital+realized,entry,order["sl"],order["direction"])

    def mark(i):
        nonlocal realized, peak, dd, dd_pct, counted
        for t in r.trades[counted:]:
            realized += t["net_profit"]
        counted = len(r.trades)
        value = config.capital+realized
        p = r.positions[MODE]
        if p:
            value += (r.fill(MODE,bars[i].close,-p["direction"])-p["entry_price"])*p["direction"]*p["quantity"]-2*config.commission
        peak = max(peak,value)
        dd = max(dd,peak-value)
        dd_pct = max(dd_pct,(peak-value)/peak*100)
        if detail:
            equity.append(dict(time=bars[i].time+60,equity=value))

    while cursor < len(signals):
        i,event = signals[cursor]
        # Cursor has already skipped signals while a position was open.
        if states is not None:
            status = TrendCache.labels[states[i]]
            if not allows(rule, event.direction, status):
                blocked[status] += 1
                cursor += 1
                continue
        direction = 1 if event.direction=="bull" else -1
        stop = event.range_low-offset if direction==1 else event.range_high+offset
        r.clock = event.confirmed_at
        r.orders[MODE] = r.new_order(MODE,direction,"market",bars[i].close,stop,None,event.confirmed_at,event.confirmed_at)
        r.orders[MODE].update(range_start=event.range_start,range_low=event.range_low,
                              range_high=event.range_high,signal_bar_time=event.third_time)
        cursor += 1
        if i+1 == len(bars):
            r.finish_order(MODE,"cancelled",rejection="end_of_data")
            break
        if detail:
            mark(i)
        j = i+1
        while j < len(bars):
            b = bars[j]
            r.clock = b.time
            r.observe(b.time,b.open,at_open=True)
            r.clock = b.time+60
            r.observe_m1_close(b)
            mark(j)
            if not r.positions[MODE] and MODE not in r.orders:
                break
            j += 1
        # A new signal at the close of the exit candle may be used.
        cursor = bisect_left(indices,j,lo=cursor)
    if r.positions[MODE]:
        r.clock = bars[-1].time+60
        r.close_trade(MODE,r.clock,bars[-1].close,"end_of_data")
        mark(len(bars)-1)
    wins = [t["net_profit"] for t in r.trades if t["net_profit"]>0]
    losses = [t["net_profit"] for t in r.trades if t["net_profit"]<0]
    count = len(r.trades)
    # Signed R² of realized equity vs trade number; flat/downward trends score zero.
    # No extra candle scan and no fabricated equity observations.
    sx=sy=sxx=syy=sxy=balance=0.
    for i,trade in enumerate(r.trades,1):
        balance+=trade["net_profit"]
        sx+=i; sy+=balance; sxx+=i*i; syy+=balance*balance; sxy+=i*balance
    cov=count*sxy-sx*sy
    varx=count*sxx-sx*sx; vary=count*syy-sy*sy
    stability=min(1.,cov*cov/(varx*vary))*100 if count>=3 and cov>0 and varx>0 and vary>0 else 0.
    metrics = dict(signals=len(signals), orders=r.sequence, trades=count, wins=len(wins), losses=len(losses),
        equity_stability=stability, net_profit=realized, final_equity=config.capital+realized, win_rate=100*len(wins)/count if count else 0,
        profit_factor=sum(wins)/-sum(losses) if losses else None, max_drawdown=dd, max_drawdown_pct=dd_pct,
        ambiguous_exits=sum(t["exit_ambiguous"] for t in r.trades),
        end_of_data_exits=sum(t["reason"]=="end_of_data" for t in r.trades),
        sizing_rejections=sum(o.get("rejection") in ("insufficient_risk_budget","below_minimum_lot") for o in r.order_history),
        average_duration_seconds=sum(t["duration_seconds"] for t in r.trades)/count if count else None)
    if rule:
        metrics.update(trend_rejected=sum(blocked.values()), trend_reasons=blocked)
    result = dict(parameters=scenario,metrics=metrics)
    if detail:
        final = dict(time=bars[-1].time+60,equity=config.capital+realized)
        if equity[-1]["time"] == final["time"]:
            equity[-1] = final
        else:
            equity.append(final)
        result.update(trades=r.trades,order_history=r.order_history,equity_curve=equity)
    return result
