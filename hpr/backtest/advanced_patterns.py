"""Additional research patterns evaluated using closed M1 candles."""

from collections import deque
from statistics import mean, pstdev

from .candle_patterns import CandlePattern, PatternSignal, range_signal

SECOND_PULLBACK = "second_pullback_breakout"
THREE_BAR = "three_bar_reversal"
VWAP_RECLAIM = "vwap_reclaim"
PRIOR_DAY_BREAKOUT = "prior_day_breakout"
PRIOR_DAY_REJECTION = "prior_day_rejection"
EMA_CHANNEL = "ema_channel_breakout"
BOLLINGER_REENTRY = "bollinger_reentry"
TRENDLINE = "trendline_breakout"
FLAG = "flag_breakout"
FAILED_OUTSIDE = "failed_outside_breakout"

DAY_SECONDS = 86400
AVERAGE_PERIOD = 20


def reversal(kind, direction, bar, stop, **geometry):
    return PatternSignal(kind, direction, bar.time, bar.time + 60, bar.close, stop, **geometry)


class ShortWindowPattern(CandlePattern):
    def __init__(self, size, detect):
        self.size = size
        self.detect = detect
        super().__init__()

    def reset(self):
        self.bars = deque(maxlen=self.size)

    def evaluate(self, bar):
        self.bars.append(bar)
        if len(self.bars) == self.size:
            return self.detect(*self.bars)
        return None


def second_pullback(a, b, recovery, pullback, bar):
    if (b.close < a.close < recovery.close and recovery.high > a.high
            and pullback.close < recovery.close and pullback.low > b.low
            and bar.close > pullback.high):
        return reversal(SECOND_PULLBACK, "bull", bar, pullback.low,
                        swing_time=pullback.time, swing_price=pullback.high)
    if (b.close > a.close > recovery.close and recovery.low < a.low
            and pullback.close > recovery.close and pullback.high < b.high
            and bar.close < pullback.low):
        return reversal(SECOND_PULLBACK, "bear", bar, pullback.high,
                        swing_time=pullback.time, swing_price=pullback.low)
    return None


def three_bar_reversal(a, b, first, middle, bar):
    if (a.close > b.close > first.close and middle.low < first.low
            and middle.close > first.close and bar.close > first.high):
        return reversal(THREE_BAR, "bull", bar, middle.low,
                        swing_time=first.time, swing_price=first.high)
    if (a.close < b.close < first.close and middle.high > first.high
            and middle.close < first.close and bar.close < first.low):
        return reversal(THREE_BAR, "bear", bar, middle.high,
                        swing_time=first.time, swing_price=first.low)
    return None


class VWAPReclaim(CandlePattern):
    def __init__(self, start_minute):
        self.offset = start_minute * 60
        self.usable_candles = 0
        super().__init__()

    def reset(self):
        self.session = None
        self.complete = False
        self.volume = 0
        self.weighted_price = 0.0
        self.previous = None
        self.vwap = None

    def evaluate(self, bar):
        start = (bar.time - self.offset) // DAY_SECONDS * DAY_SECONDS + self.offset
        if start != self.session:
            self.reset()
            self.session = start
            self.complete = bar.time == start
        if bar.tick_volume is None:
            self.complete = False
        if not self.complete:
            return None

        previous, previous_vwap = self.previous, self.vwap
        self.previous = bar
        self.volume += bar.tick_volume
        self.weighted_price += (bar.high + bar.low + bar.close) / 3 * bar.tick_volume
        if not self.volume:
            return None
        self.usable_candles += 1
        self.vwap = self.weighted_price / self.volume
        if previous_vwap is None:
            return None
        if previous.close < previous_vwap and bar.close > self.vwap:
            return reversal(VWAP_RECLAIM, "bull", bar, min(previous.low, bar.low),
                            swing_time=previous.time, swing_price=previous_vwap, reference_end_price=self.vwap)
        if previous.close > previous_vwap and bar.close < self.vwap:
            return reversal(VWAP_RECLAIM, "bear", bar, max(previous.high, bar.high),
                            swing_time=previous.time, swing_price=previous_vwap, reference_end_price=self.vwap)
        return None

    def coverage(self):
        return {"volume_basis": "tick_volume", "usable_candles": self.usable_candles,
                "session_complete_so_far": self.complete and self.volume > 0}


class PriorDayPattern:
    """Use the preceding observed UTC trading day and keep its range frozen."""

    def __init__(self, kind):
        self.kind = kind
        self.last_time = None
        self.discontinuities = 0
        self.day = None
        self.current = self.prior = None
        self.fired = False

    def on_bar(self, bar):
        if self.last_time is not None:
            if bar.time <= self.last_time:
                raise ValueError("timestamps must strictly increase")
            if bar.time != self.last_time + 60:
                self.discontinuities += 1
        self.last_time = bar.time
        day = bar.time // DAY_SECONDS * DAY_SECONDS
        if day != self.day:
            if self.current is not None and self.current_started_in_range:
                self.prior = self.current
            self.current_started_in_range = self.day is not None or bar.time == day
            self.current = (bar.time, bar.low, bar.high)
            self.day = day
            self.fired = False
        else:
            start, low, high = self.current
            self.current = (start, min(low, bar.low), max(high, bar.high))
        if self.fired or self.prior is None:
            return None

        start, low, high = self.prior
        if high <= low:
            return None
        if self.kind == PRIOR_DAY_BREAKOUT:
            signal = range_signal(self.kind, bar, start, start // DAY_SECONDS * DAY_SECONDS + DAY_SECONDS, low, high)
        else:
            signal = None
            if low < bar.close < high:
                if bar.high > high and bar.low >= low:
                    signal = reversal(self.kind, "bear", bar, bar.high,
                                      swing_time=start, swing_price=high)
                elif bar.low < low and bar.high <= high:
                    signal = reversal(self.kind, "bull", bar, bar.low,
                                      swing_time=start, swing_price=low)
        self.fired = signal is not None
        return signal


class EMAChannelBreakout(CandlePattern):
    def reset(self):
        self.seed = []
        self.upper = self.lower = self.previous_close = None

    def evaluate(self, bar):
        upper, lower, previous = self.upper, self.lower, self.previous_close
        self.previous_close = bar.close
        if upper is None:
            self.seed.append(bar)
            if len(self.seed) == AVERAGE_PERIOD:
                self.upper = mean(b.high for b in self.seed)
                self.lower = mean(b.low for b in self.seed)
                self.seed.clear()
            return None
        alpha = 2 / (AVERAGE_PERIOD + 1)
        self.upper += alpha * (bar.high - upper)
        self.lower += alpha * (bar.low - lower)
        if previous <= upper < bar.close:
            return reversal(EMA_CHANNEL, "bull", bar, lower,
                            swing_time=bar.time - 60, swing_price=upper)
        if previous >= lower > bar.close:
            return reversal(EMA_CHANNEL, "bear", bar, upper,
                            swing_time=bar.time - 60, swing_price=lower)
        return None


class BollingerReentry(CandlePattern):
    def __init__(self, deviation):
        self.deviation = deviation
        super().__init__()

    def reset(self):
        self.closes = deque(maxlen=AVERAGE_PERIOD)
        self.previous = None

    def evaluate(self, bar):
        self.closes.append(bar.close)
        if len(self.closes) < AVERAGE_PERIOD:
            return None
        center = mean(self.closes)
        spread = self.deviation * pstdev(self.closes)
        low, high = center - spread, center + spread
        side = 1 if bar.close < low else -1 if bar.close > high else 0
        setup, self.previous = self.previous, (bar, side)
        if setup is None or not low < bar.close < high:
            return None
        previous, previous_side = setup
        if previous_side == 1:
            return reversal(BOLLINGER_REENTRY, "bull", bar, min(bar.low, previous.low),
                            swing_time=previous.time, swing_price=low)
        if previous_side == -1:
            return reversal(BOLLINGER_REENTRY, "bear", bar, max(bar.high, previous.high),
                            swing_time=previous.time, swing_price=high)
        return None


def line_at(a_time, a_price, b_time, b_price, time):
    return b_price + (b_price - a_price) * (time - b_time) / (b_time - a_time)


class TrendlineBreakout(CandlePattern):
    def __init__(self, pivot_age):
        self.pivot_age = pivot_age
        super().__init__()

    def reset(self):
        self.bars = deque(maxlen=self.pivot_age + 3)
        self.highs = deque(maxlen=2)
        self.lows = deque(maxlen=2)

    def evaluate(self, bar):
        self.bars.append(bar)
        if len(self.bars) < 3:
            return None
        left, pivot = self.bars[-3], self.bars[-2]
        if pivot.high > max(left.high, bar.high):
            self.highs.append(pivot)
        if pivot.low < min(left.low, bar.low):
            self.lows.append(pivot)
        for side, pivots in ((1, self.highs), (-1, self.lows)):
            if len(pivots) != 2 or bar.time - pivots[0].time > self.pivot_age * 60:
                continue
            older, newer = pivots
            a, b = (older.high, newer.high) if side == 1 else (older.low, newer.low)
            if (b - a) * side >= 0:
                continue
            previous_line = line_at(older.time, a, newer.time, b, pivot.time)
            level = line_at(older.time, a, newer.time, b, bar.time)
            if (pivot.close - previous_line) * side <= 0 < (bar.close - level) * side:
                segment = [c for c in self.bars if c.time >= newer.time]
                stop = min(c.low for c in segment) if side == 1 else max(c.high for c in segment)
                pivots.popleft()
                return reversal(TRENDLINE, "bull" if side == 1 else "bear", bar, stop,
                                swing_time=older.time, swing_price=a, reference_end_price=level)
        return None


def flag_breakout(impulse, a, b, c, bar):
    span = impulse.high - impulse.low
    if not span or abs(impulse.close - impulse.open) < .65 * span:
        return None
    if any(item.high > impulse.high or item.low < impulse.low or item.high-item.low >= span for item in (a, b, c)):
        return None
    if impulse.close > impulse.open and a.high > b.high > c.high and a.low > b.low > c.low:
        level = line_at(a.time, a.high, c.time, c.high, bar.time)
        if bar.close > level:
            return reversal(FLAG, "bull", bar, c.low, swing_time=a.time, swing_price=a.high,
                            reference_end_price=level)
    if impulse.close < impulse.open and a.high < b.high < c.high and a.low < b.low < c.low:
        level = line_at(a.time, a.low, c.time, c.low, bar.time)
        if bar.close < level:
            return reversal(FLAG, "bear", bar, c.high, swing_time=a.time, swing_price=a.low,
                            reference_end_price=level)
    return None


def failed_outside(previous, outside, breakout, bar):
    if not (outside.high > previous.high and outside.low < previous.low
            and outside.low < bar.close < outside.high):
        return None
    if breakout.close > outside.high:
        direction, stop = "bear", max(breakout.high, bar.high)
    elif breakout.close < outside.low:
        direction, stop = "bull", min(breakout.low, bar.low)
    else:
        return None
    return reversal(FAILED_OUTSIDE, direction, bar, stop,
                    swing_time=outside.time, swing_price=outside.high if direction == "bear" else outside.low,
                    breakout_time=breakout.time)


SHORT_WINDOWS = {
    SECOND_PULLBACK: (5, second_pullback),
    THREE_BAR: (5, three_bar_reversal),
    FLAG: (5, flag_breakout),
    FAILED_OUTSIDE: (4, failed_outside),
}
ADVANCED_STRATEGIES = frozenset(SHORT_WINDOWS) | {
    VWAP_RECLAIM, PRIOR_DAY_BREAKOUT, PRIOR_DAY_REJECTION, EMA_CHANNEL, BOLLINGER_REENTRY, TRENDLINE,
}
