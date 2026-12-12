"""Confirm a retest of a frozen breakout level on closed M1 candles."""

from dataclasses import dataclass

from .engine import Candle
from .range_breakout import RangeBreakout, RangeBreakoutDetector


@dataclass(frozen=True)
class BreakoutRetest(RangeBreakout):
    breakout_time: int = 0
    retest_price: float = 0
    kind: str = "breakout_retest"


class BreakoutRetestDetector(RangeBreakoutDetector):
    def __init__(self, range_bars: int, retest_bars: int):
        super().__init__(range_bars)
        self.retest_bars = retest_bars
        self.pending: RangeBreakout | None = None

    def on_bar(self, bar: Candle) -> BreakoutRetest | None:
        discontinuities = self.discontinuities
        breakout = super().on_bar(bar)
        setup = self.pending
        if setup is None or discontinuities != self.discontinuities:
            self.pending = breakout
            return None

        bullish = setup.direction == "bull"
        level = setup.range_high if bullish else setup.range_low
        extreme = bar.low if bullish else bar.high
        side = 1 if bullish else -1
        close_distance = side * (bar.close - level)
        if close_distance < 0:
            self.pending = breakout
            return None
        if close_distance > 0 and side * (extreme - level) <= 0:
            self.pending = None
            return BreakoutRetest(
                direction=setup.direction,
                range_start=setup.range_start,
                range_low=setup.range_low,
                range_high=setup.range_high,
                third_time=bar.time,
                confirmed_at=bar.time + 60,
                breakout_time=setup.third_time,
                retest_price=extreme,
            )
        if bar.time >= setup.third_time + self.retest_bars * 60:
            self.pending = breakout
        return None
