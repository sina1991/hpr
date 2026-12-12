"""Additional confirmation patterns evaluated on contiguous, closed M1 bars."""

from collections import deque
from dataclasses import dataclass

from .candle_patterns import CandlePattern, PatternSignal, range_signal

DOUBLE_TOP_BOTTOM = "double_top_bottom"
DONCHIAN_ATR = "donchian_atr_breakout"
OUTSIDE_BAR = "outside_bar_reversal"
STRUCTURE_RETEST = "structure_retest"
CONFIRMATION_STRATEGIES = frozenset({DOUBLE_TOP_BOTTOM, DONCHIAN_ATR, OUTSIDE_BAR, STRUCTURE_RETEST})
ATR_PERIOD = 14


@dataclass(frozen=True)
class DoublePattern:
    second_time: int
    neckline_time: int
    neckline: float
    extreme: float


class DoubleTopBottom(CandlePattern):
    def __init__(self, tolerance, window_bars):
        self.tolerance = tolerance
        self.window_bars = window_bars
        super().__init__()

    def reset(self):
        self.bars = deque(maxlen=self.window_bars + 2)
        self.pivots = {1: None, -1: None}
        self.patterns = {1: None, -1: None}

    def evaluate(self, bar):
        self.bars.append(bar)
        if len(self.bars) < 3:
            return None
        left, pivot = self.bars[-3], self.bars[-2]
        if pivot.high > max(left.high, bar.high):
            self.record_pivot(pivot, -1)
        if pivot.low < min(left.low, bar.low):
            self.record_pivot(pivot, 1)
        for side, pattern in self.patterns.items():
            if pattern is None:
                continue
            invalidated = bar.close > pattern.extreme if side == -1 else bar.close < pattern.extreme
            if invalidated or bar.time - pattern.second_time > self.window_bars * 60:
                self.patterns[side] = None
                continue
            if side * (bar.close - pattern.neckline) > 0:
                self.patterns[side] = None
                return PatternSignal(
                    DOUBLE_TOP_BOTTOM, "bull" if side == 1 else "bear", bar.time, bar.time + 60,
                    bar.close, pattern.extreme, swing_time=pattern.neckline_time,
                    swing_price=pattern.neckline,
                )
        return None

    def record_pivot(self, pivot, side):
        previous, self.pivots[side] = self.pivots[side], pivot
        if previous is None or pivot.time - previous.time > self.window_bars * 60:
            return
        if side == -1:
            if abs(previous.high - pivot.high) > self.tolerance:
                return
            neckline = min((b for b in self.bars if previous.time < b.time < pivot.time), key=lambda b: b.low)
            extreme, level = max(previous.high, pivot.high), neckline.low
        else:
            if abs(previous.low - pivot.low) > self.tolerance:
                return
            neckline = max((b for b in self.bars if previous.time < b.time < pivot.time), key=lambda b: b.high)
            extreme, level = min(previous.low, pivot.low), neckline.high
        self.patterns[side] = DoublePattern(pivot.time, neckline.time, level, extreme)


class DonchianATRBreakout(CandlePattern):
    def __init__(self, channel_bars, atr_factor):
        self.channel_bars = channel_bars
        self.atr_factor = atr_factor
        super().__init__()

    def reset(self):
        self.bars = deque(maxlen=self.channel_bars)
        self.true_ranges = deque(maxlen=ATR_PERIOD)

    def evaluate(self, bar):
        signal = None
        if len(self.bars) == self.channel_bars and len(self.true_ranges) == ATR_PERIOD:
            atr = sum(self.true_ranges) / ATR_PERIOD
            if bar.high - bar.low > atr * self.atr_factor:
                signal = range_signal(DONCHIAN_ATR, bar, self.bars[0].time, bar.time,
                                      min(b.low for b in self.bars), max(b.high for b in self.bars))
        if self.bars:
            close = self.bars[-1].close
            self.true_ranges.append(max(bar.high - bar.low, abs(bar.high - close), abs(bar.low - close)))
        self.bars.append(bar)
        return signal


class OutsideBarReversal(CandlePattern):
    def __init__(self, close_location):
        self.close_location = close_location
        super().__init__()

    def reset(self):
        self.bars = deque(maxlen=3)

    def evaluate(self, bar):
        signal = None
        if len(self.bars) == 3:
            a, b, previous = self.bars
            if bar.high > previous.high and bar.low < previous.low:
                location = (bar.close - bar.low) / (bar.high - bar.low)
                if a.close > b.close > previous.close and location >= self.close_location:
                    signal = ("bull", bar.low)
                elif a.close < b.close < previous.close and location <= 1 - self.close_location:
                    signal = ("bear", bar.high)
        self.bars.append(bar)
        if signal is None:
            return None
        direction, stop = signal
        return PatternSignal(OUTSIDE_BAR, direction, bar.time, bar.time + 60, bar.close, stop,
                             range_start=previous.time, range_end=bar.time,
                             range_low=previous.low, range_high=previous.high)


@dataclass(frozen=True)
class StructureBreak:
    swing_time: int
    level: float
    breakout_time: int
    side: int


class StructureRetest(CandlePattern):
    def __init__(self, swing_age, retest_bars):
        self.swing_age = swing_age
        self.retest_bars = retest_bars
        super().__init__()

    def reset(self):
        self.bars = deque(maxlen=5)
        self.high = self.low = None
        self.pending = None

    def evaluate(self, bar):
        self.bars.append(bar)
        if len(self.bars) == 5:
            a, b, pivot, c, d = self.bars
            if pivot.high > max(a.high, b.high, c.high, d.high):
                self.high = pivot
            if pivot.low < min(a.low, b.low, c.low, d.low):
                self.low = pivot

        broken = None
        if self.high and bar.time - self.high.time <= self.swing_age * 60 and bar.close > self.high.high:
            broken = StructureBreak(self.high.time, self.high.high, bar.time, 1)
            self.high = None
        if self.low and bar.time - self.low.time <= self.swing_age * 60 and bar.close < self.low.low:
            broken = StructureBreak(self.low.time, self.low.low, bar.time, -1)
            self.low = None

        setup = self.pending
        if setup is not None:
            distance = (bar.close - setup.level) * setup.side
            extreme = bar.low if setup.side == 1 else bar.high
            if distance > 0 and (extreme - setup.level) * setup.side <= 0:
                self.pending = broken
                return PatternSignal(
                    STRUCTURE_RETEST, "bull" if setup.side == 1 else "bear", bar.time,
                    bar.time + 60, bar.close, extreme, swing_time=setup.swing_time,
                    swing_price=setup.level, breakout_time=setup.breakout_time,
                )
            if distance < 0 or bar.time - setup.breakout_time >= self.retest_bars * 60:
                self.pending = None
        if self.pending is None:
            self.pending = broken
        return None
