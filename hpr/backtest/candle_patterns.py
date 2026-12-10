"""Closed-M1 candle patterns with next-open simulated execution."""

from collections import deque
from dataclasses import dataclass
from math import isclose

from .engine import Candle

INSIDE_BAR = "inside_bar_breakout"
SWING_SWEEP = "swing_sweep_reversal"
OPENING_RANGE = "opening_range_breakout"
COMPRESSION = "compression_breakout"
PATTERN_STRATEGIES = frozenset({INSIDE_BAR, SWING_SWEEP, OPENING_RANGE, COMPRESSION})


@dataclass(frozen=True)
class PatternSignal:
    kind: str
    direction: str
    third_time: int
    confirmed_at: int
    confirmation_close: float
    stop_reference: float
    range_start: int | None = None
    range_end: int | None = None
    range_low: float | None = None
    range_high: float | None = None
    swing_time: int | None = None
    swing_price: float | None = None
    qualified: bool = True
    breakout_time: int | None = None
    reference_end_price: float | None = None


def range_signal(kind, bar, start, end, low, high):
    if bar.close > high:
        direction, stop = "bull", low
    elif bar.close < low:
        direction, stop = "bear", high
    else:
        return None
    return PatternSignal(kind, direction, bar.time, bar.time + 60, bar.close, stop,
                         range_start=start, range_end=end, range_low=low, range_high=high)


class CandlePattern:
    def __init__(self):
        self.last_time = None
        self.discontinuities = 0
        self.reset()

    def on_bar(self, bar):
        if self.last_time is not None:
            if bar.time <= self.last_time:
                raise ValueError("timestamps must strictly increase")
            if bar.time != self.last_time + 60:
                self.discontinuities += 1
                self.reset()
        self.last_time = bar.time
        return self.evaluate(bar)


class InsideBarBreakout(CandlePattern):
    def __init__(self, wait_bars):
        self.wait_bars = wait_bars
        super().__init__()

    def reset(self):
        self.previous = None
        self.mother = None

    def evaluate(self, bar):
        previous, self.previous = self.previous, bar
        if self.mother is not None:
            mother, inside_time = self.mother
            signal = range_signal(INSIDE_BAR, bar, mother.time, mother.time + 60,
                                  mother.low, mother.high)
            if signal or bar.time >= inside_time + self.wait_bars * 60:
                self.mother = None
            if signal:
                return signal
        if self.mother is None and previous and previous.low < bar.low and bar.high < previous.high:
            self.mother = (previous, bar.time)
        return None


class CompressionBreakout(CandlePattern):
    def reset(self):
        self.window = deque(maxlen=3)

    def evaluate(self, bar):
        signal = None
        if len(self.window) == 3:
            wide, medium, narrow = (item.high - item.low for item in self.window)
            if wide > medium > narrow and not (isclose(wide, medium, abs_tol=1e-10)
                                               or isclose(medium, narrow, abs_tol=1e-10)):
                signal = range_signal(COMPRESSION, bar, self.window[0].time, bar.time,
                                      min(item.low for item in self.window),
                                      max(item.high for item in self.window))
        self.window.append(bar)
        return signal


class SwingSweepReversal(CandlePattern):
    def __init__(self, max_age):
        self.max_age = max_age
        super().__init__()

    def reset(self):
        self.window = deque(maxlen=5)
        self.high = self.low = None

    def evaluate(self, bar):
        self.window.append(bar)
        if len(self.window) == 5:
            a, b, pivot, c, d = self.window
            if pivot.high > max(a.high, b.high, c.high, d.high):
                self.high = pivot
            if pivot.low < min(a.low, b.low, c.low, d.low):
                self.low = pivot

        high, low = self.high, self.low
        if high is not None and bar.time - high.time > self.max_age * 60:
            high = self.high = None
        if low is not None and bar.time - low.time > self.max_age * 60:
            low = self.low = None

        above = high is not None and bar.high > high.high
        below = low is not None and bar.low < low.low
        if above:
            self.high = None
        if below:
            self.low = None
        if above and below:
            return None
        if above and bar.close < high.high:
            return PatternSignal(SWING_SWEEP, "bear", bar.time, bar.time + 60, bar.close,
                                 bar.high, swing_time=high.time, swing_price=high.high)
        if below and bar.close > low.low:
            return PatternSignal(SWING_SWEEP, "bull", bar.time, bar.time + 60, bar.close,
                                 bar.low, swing_time=low.time, swing_price=low.low)
        return None


class OpeningRangeBreakout(CandlePattern):
    def __init__(self, start_minute, duration):
        self.offset = start_minute * 60
        self.duration = duration
        super().__init__()

    def reset(self):
        self.session = None
        self.count = 0
        self.low = self.high = None
        self.fired = False

    def evaluate(self, bar):
        start = (bar.time - self.offset) // 86400 * 86400 + self.offset
        if self.session != start:
            self.reset()
            self.session = start
        index = (bar.time - start) // 60
        if index < self.duration:
            if index == self.count:
                self.low = bar.low if not self.count else min(self.low, bar.low)
                self.high = bar.high if not self.count else max(self.high, bar.high)
                self.count += 1
            return None
        if self.fired or self.count != self.duration:
            return None
        signal = range_signal(OPENING_RANGE, bar, start, start + self.duration * 60,
                              self.low, self.high)
        self.fired = signal is not None
        return signal
