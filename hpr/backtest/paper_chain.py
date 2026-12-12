"""Three-stage paper strategy driven by closed candles and observed prices."""
from dataclasses import dataclass
from decimal import Decimal

PAPER_CHAIN = "paper_chain"
PIP_SIZES = {"XAUUSD": .01, "EURUSD": .0001}
TARGETS = tuple(map(Decimal, ("16.66", "30.66", "43.50")))


@dataclass(frozen=True)
class ChainSignal:
    direction: str
    third_time: int
    confirmed_at: int
    gap_low: float
    gap_high: float
    gap_size: float
    qualified: bool = True
    kind: str = PAPER_CHAIN


class ChainDetector:
    def __init__(self, pip_size, entry_pips):
        self.pip = Decimal(str(pip_size))
        self.minimum_body = self.pip * Decimal(str(entry_pips))

    def on_bar(self, bar):
        body = Decimal(str(bar.close)) - Decimal(str(bar.open))
        if abs(body) >= self.minimum_body:
            return ChainSignal("bull" if body > 0 else "bear", bar.time, bar.time + 60,
                               min(bar.open, bar.close), max(bar.open, bar.close), float(abs(body)))


class PaperChain:
    def __init__(self, pip_size, settings):
        self.detector = ChainDetector(pip_size, settings.entry_pips)
        self.tp_pips = Decimal(str(settings.tp_pips))
        self.stops = tuple(Decimal(str(value)) for value in
                           (settings.sl_stage_1, settings.sl_stage_2, settings.sl_stage_3))
        self.sl_step = Decimal(str(settings.sl_step_pips))
        self.pip = self.detector.pip
        self.cycle = self.stage = self.step = 1
        self.last_minute = self.signal_after = None
        self.status = "no_coverage"
        self.signals = 0

    def begin_minute(self, replay, stamp, covered):
        if self.status == "coverage_gap":
            return
        if not covered or (self.last_minute is not None and stamp != self.last_minute + 60):
            if self.last_minute is not None:
                self.status = "coverage_gap"
                replay.finish_order(PAPER_CHAIN, "coverage_gap")
            return
        self.last_minute = stamp
        self.status = "complete"

    def on_bar(self, replay, bar):
        if (self.status != "complete" or self.last_minute != bar.time
                or replay.positions[PAPER_CHAIN] or PAPER_CHAIN in replay.orders
                or (self.signal_after is not None and bar.time < self.signal_after)):
            return None
        event = self.detector.on_bar(bar)
        if event:
            self.signals += 1
            direction = 1 if event.direction == "bull" else -1
            replay.orders[PAPER_CHAIN] = replay.new_order(
                PAPER_CHAIN, direction, "market", bar.close, None, None, event.confirmed_at)
        return event

    def enter(self, replay, order, stamp, price):
        direction = order["direction"]
        stop = self.stops[self.stage - 1] + (self.step - 1) * self.sl_step
        levels = dict(sl=float(price - direction * stop * self.pip),
                      tp=float(price + direction * self.tp_pips * self.pip))
        order.update(levels, cycle=self.cycle, stage=self.stage, step=self.step)
        replay.open_trade(PAPER_CHAIN, order, stamp, float(price), evidence="sample_10s")
        replay.positions[PAPER_CHAIN]["quantity"] = float(TARGETS[self.stage - 1] / self.pip)

    def observe(self, replay, stamp, raw):
        if self.status != "complete":
            return
        price = Decimal(str(raw))
        order = replay.orders.get(PAPER_CHAIN)
        if order:
            self.enter(replay, order, stamp, price)
            return
        position = replay.positions[PAPER_CHAIN]
        if position is None:
            return
        direction = position["direction"]
        if (price - Decimal(str(position["tp"]))) * direction >= 0:
            reason, fill = "TP", position["tp"]
        elif (price - Decimal(str(position["sl"]))) * direction <= 0:
            reason, fill = "SL", raw
        else:
            return
        replay.close_trade(PAPER_CHAIN, stamp, fill, reason, evidence="sample_10s")
        trade = replay.trades[-1]
        move = (Decimal(str(fill)) - Decimal(str(position["entry_price"]))) * direction
        pnl = float((move / self.pip * TARGETS[self.stage - 1]).quantize(Decimal(".01")))
        trade.update(gross_profit=pnl, net_profit=pnl)
        if reason == "TP" and self.step < 6:
            self.step += 1
            order = replay.new_order(PAPER_CHAIN, direction, "market", raw, None, None,
                                     position["signal_time"])
            replay.orders[PAPER_CHAIN] = order
            self.enter(replay, order, stamp, price)
            return
        if reason == "SL" and self.stage < 3:
            self.stage += 1
            self.step = 1
        else:
            self.cycle += 1
            self.stage = self.step = 1
        self.signal_after = self.last_minute + 60

    def summary(self):
        return dict(status=self.status, cycle=self.cycle, stage=self.stage, step=self.step,
                    initial_balance=30000, signals=self.signals, pip_size=float(self.pip))
