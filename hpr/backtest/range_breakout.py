"""A rolling range from closed M1 bars. The signal bar is excluded."""
from collections import deque
from dataclasses import dataclass

from .engine import Candle


@dataclass(frozen=True)
class RangeBreakout:
    direction: str
    range_start: int
    range_low: float
    range_high: float
    third_time: int
    confirmed_at: int
    qualified: bool = True
    kind: str = "range_breakout"


class RangeBreakoutDetector:
    def __init__(self, range_bars: int):
        self.window: deque[Candle] = deque(maxlen=range_bars)
        self.last_time = None
        self.discontinuities = 0

    def on_bar(self, bar: Candle) -> RangeBreakout | None:
        if self.last_time is not None:
            if bar.time <= self.last_time:
                raise ValueError("timestamps must strictly increase")
            if bar.time != self.last_time + 60:
                self.window.clear()
                self.discontinuities += 1
        self.last_time = bar.time

        event = None
        if len(self.window) == self.window.maxlen:
            low = min(item.low for item in self.window)
            high = max(item.high for item in self.window)
            if high > low and (bar.close > high or bar.close < low):
                direction = "bull" if bar.close > high else "bear"
                event = RangeBreakout(direction, self.window[0].time, low, high,
                                      bar.time, bar.time + 60)
        self.window.append(bar)
        return event
