"""Trend pullback to EMA20, confirmed by the immediately following closed M1 bar."""

from dataclasses import dataclass

from .engine import Candle

EMA_PERIOD = 20


@dataclass(frozen=True)
class MovingAveragePullback:
    direction: str
    pullback_time: int
    pullback_ema: float
    ema: float
    stop_reference: float
    third_time: int
    confirmed_at: int
    confirmation_close: float
    qualified: bool = True
    kind: str = "moving_average_pullback"


class MovingAveragePullbackDetector:
    def __init__(self):
        self.ema = None
        self.seed_sum = 0.0
        self.seed_count = 0
        self.last_time = None
        self.pending: tuple[Candle, float, str] | None = None
        self.discontinuities = 0

    def on_bar(self, bar: Candle) -> MovingAveragePullback | None:
        if self.last_time is not None:
            if bar.time <= self.last_time:
                raise ValueError("timestamps must strictly increase")
            if bar.time != self.last_time + 60:
                self.ema = None
                self.seed_sum = 0.0
                self.seed_count = 0
                self.pending = None
                self.discontinuities += 1
        self.last_time = bar.time

        previous_ema = self.ema
        if previous_ema is None:
            self.seed_sum += bar.close
            self.seed_count += 1
            if self.seed_count == EMA_PERIOD:
                self.ema = self.seed_sum / EMA_PERIOD
            return None

        ema = previous_ema + (bar.close - previous_ema) * (2 / (EMA_PERIOD + 1))
        self.ema = ema
        setup, self.pending = self.pending, None
        if setup is not None:
            pullback, pullback_ema, direction = setup
            bullish = direction == "bull"
            if (bullish and bar.close > pullback.high) or (not bullish and bar.close < pullback.low):
                return MovingAveragePullback(
                    direction=direction,
                    pullback_time=pullback.time,
                    pullback_ema=pullback_ema,
                    ema=ema,
                    stop_reference=pullback.low if bullish else pullback.high,
                    third_time=bar.time,
                    confirmed_at=bar.time + 60,
                    confirmation_close=bar.close,
                )

        if ema > previous_ema and bar.low <= ema < bar.close:
            self.pending = (bar, ema, "bull")
        elif ema < previous_ema and bar.close < ema <= bar.high:
            self.pending = (bar, ema, "bear")
        return None
