from dataclasses import dataclass, asdict
from typing import Protocol
import math
import hashlib
import struct

@dataclass(frozen=True)
class Candle:
    time: int
    open: float
    high: float
    low: float
    close: float
    tick_volume: int | None = None

    def __post_init__(self):
        if type(self.time) is not int or self.time < 0 or self.time % 60:
            raise ValueError("invalid candle timestamp")
        if not all(math.isfinite(x) and x > 0 for x in (self.open,self.high,self.low,self.close)):
            raise ValueError("invalid prices")
        if self.low > min(self.open,self.close) or self.high < max(self.open,self.close):
            raise ValueError("invalid OHLC")
        if self.tick_volume is not None and (type(self.tick_volume) is not int or not 0 <= self.tick_volume < 2**63):
            raise ValueError("invalid tick volume")

class Strategy(Protocol):
    def on_bar(self, bar: Candle) -> int: ...

@dataclass(frozen=True)
class Config:
    capital: float = 10000
    quantity: float = 1
    spread: float = 0
    slippage: float = 0
    commission: float = 0

    def __post_init__(self):
        if not all(math.isfinite(x) for x in asdict(self).values()):
            raise ValueError("nonfinite configuration")
        if min(self.capital,self.quantity) <= 0 or min(self.spread,self.slippage,self.commission) < 0:
            raise ValueError("invalid configuration")

def run(bars, strategy: Strategy, config=Config(), *, liquidate=True):
    """Fixed ounce quantity, no margin model; next observed open, final close liquidation."""
    from .spike_strategy import SpikeStrategy
    if isinstance(strategy,SpikeStrategy):
        from .replay import run_spike
        e=strategy.config
        return run_spike(list(bars),config,strategy.detector_config,e.mode,e.pullback_bars,e.reward_risk,e.sl_buffer,liquidate)
    cash = config.capital
    position = pending = 0
    entry = None
    trades, equity = [], []
    peak = cash
    dd = dd_pct = 0.0
    previous = None
    gaps = missing_minutes = signals = 0
    digest = hashlib.sha256()

    def fill(price, side):
        result = price + side * (config.spread / 2 + config.slippage)
        if result <= 0:
            raise ValueError("execution cost exceeds price")
        return result

    def close(price, stamp, reason):
        nonlocal cash, position, entry
        exit_price = fill(price, -position)
        gross = (exit_price - entry[1]) * position * config.quantity
        net = gross - 2 * config.commission
        cash += gross - config.commission
        trades.append(dict(side="long" if position == 1 else "short",
                           entry_time=entry[0], exit_time=stamp, entry_price=entry[1],
                           exit_price=exit_price, quantity=config.quantity,
                           net_profit=net, duration_seconds=stamp-entry[0], reason=reason))
        position, entry = 0, None

    def mark(stamp, price):
        nonlocal peak, dd, dd_pct
        value = cash
        if position:
            value += (fill(price,-position)-entry[1])*position*config.quantity-config.commission
        peak = max(peak,value)
        dd = max(dd,peak-value)
        dd_pct = max(dd_pct,(peak-value)/peak*100)
        equity.append(dict(time=stamp,equity=value))

    for bar in bars:
        if previous is not None:
            if bar.time <= previous.time:
                raise ValueError("candles must be strictly chronological")
            if bar.time - previous.time > 60:
                gaps += 1
                missing_minutes += (bar.time-previous.time)//60-1
        digest.update(struct.pack(">qdddd",bar.time,bar.open,bar.high,bar.low,bar.close))
        if pending != position:
            if position:
                close(bar.open,bar.time,"signal")
            if pending:
                position = pending
                entry = (bar.time,fill(bar.open,position))
                cash -= config.commission
        mark(bar.time+60,bar.close)
        target = strategy.on_bar(bar)
        if type(target) is not int or target not in (-1,0,1):
            raise ValueError("strategy must return -1, 0 or 1")
        signals += target != pending
        pending = target
        previous = bar
    if previous is None:
        raise ValueError("no closed candles in selected range")
    if position and liquidate:
        close(previous.close,previous.time+60,"end_of_data")
    final_equity = equity[-1]["equity"]
    open_position = dict(side="long" if position==1 else "short",entry_time=entry[0],entry_price=entry[1]) if position else None
    wins = [t["net_profit"] for t in trades if t["net_profit"] > 0]
    losses = [t["net_profit"] for t in trades if t["net_profit"] < 0]
    return dict(config=asdict(config), data=dict(candles=len(equity), first_time=equity[0]["time"]-60,
                last_time=previous.time, gaps=gaps, absent_minutes=missing_minutes, sha256=digest.hexdigest()),
                metrics=dict(signals=signals, trades=len(trades), net_profit=final_equity-config.capital,
                final_equity=final_equity, win_rate=100*len(wins)/len(trades) if trades else 0,
                profit_factor=sum(wins)/-sum(losses) if losses else None,
                max_drawdown=dd,max_drawdown_pct=dd_pct,
                average_duration_seconds=sum(t["duration_seconds"] for t in trades)/len(trades) if trades else None),
                trades=trades,equity_curve=equity,open_position=open_position,pending_target=pending)
