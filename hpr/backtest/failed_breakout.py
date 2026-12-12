"""Detect a close back inside a frozen range after a closed M1 breakout."""

from dataclasses import dataclass

from .engine import Candle
from .range_breakout import RangeBreakout, RangeBreakoutDetector


@dataclass(frozen=True)
class FailedBreakout(RangeBreakout):
    breakout_time: int = 0
    stop_reference: float = 0
    confirmation_close: float = 0
    kind: str = "failed_breakout"


class FailedBreakoutDetector(RangeBreakoutDetector):
    def __init__(self, range_bars: int, failure_bars: int):
        super().__init__(range_bars)
        self.failure_bars = failure_bars
        self.pending: RangeBreakout | None = None
        self.stop_reference = 0.0

    def track(self, breakout: RangeBreakout | None, bar: Candle) -> None:
        self.pending = breakout
        if breakout is not None:
            self.stop_reference = bar.high if breakout.direction == "bull" else bar.low

    def on_bar(self, bar: Candle) -> FailedBreakout | None:
        discontinuities = self.discontinuities
        breakout = super().on_bar(bar)
        setup = self.pending
        if setup is None or discontinuities != self.discontinuities:
            self.track(breakout, bar)
            return None

        bullish = setup.direction == "bull"
        extreme = max(self.stop_reference, bar.high) if bullish else min(self.stop_reference, bar.low)
        if setup.range_low < bar.close < setup.range_high:
            self.pending = None
            return FailedBreakout(
                direction="bear" if bullish else "bull",
                range_start=setup.range_start,
                range_low=setup.range_low,
                range_high=setup.range_high,
                third_time=bar.time,
                confirmed_at=bar.time + 60,
                breakout_time=setup.third_time,
                stop_reference=extreme,
                confirmation_close=bar.close,
            )

        crossed_range = bar.close < setup.range_low if bullish else bar.close > setup.range_high
        if crossed_range or bar.time >= setup.third_time + self.failure_bars * 60:
            self.track(breakout, bar)
        else:
            self.stop_reference = extreme
        return None
