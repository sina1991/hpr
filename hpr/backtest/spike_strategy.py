"""Experimental close-confirmed entry and exit rules."""
from dataclasses import dataclass
import math
from .spike import SpikeConfig, SpikeDetector

@dataclass(frozen=True)
class EntryConfig:
    mode: str = "immediate"
    pullback_bars: int = 10
    reward_risk: float = 2.0

    def __post_init__(self):
        if self.mode not in ("immediate","pullback"):
            raise ValueError("invalid entry mode")
        if self.pullback_bars < 1 or not math.isfinite(self.reward_risk) or self.reward_risk <= 0:
            raise ValueError("invalid entry parameters")

class SpikeStrategy:
    """Target-position strategy; thresholds use signal close, not simulated fill."""
    def __init__(self, entry=EntryConfig(), detector=SpikeConfig()):
        self.config = entry
        self.detector = SpikeDetector(detector)
        self.pending = None
        self.target = 0
        self.stop = self.goal = None
        self.previous = None
        self.setup = None

    def enter(self, bar, event):
        direction = 1 if event.direction == "bull" else -1
        stop = event.gap_low if direction == 1 else event.gap_high
        risk = (bar.close-stop)*direction
        if risk <= 0:
            return 0
        self.setup = event
        self.target = direction
        self.stop = stop
        self.goal = bar.close + direction*risk*self.config.reward_risk
        self.pending = None
        return self.target

    def on_bar(self, bar):
        if self.previous is not None and bar.time != self.previous+60:
            self.pending = None
        self.previous = bar.time
        event = self.detector.on_bar(bar)
        if self.target:
            if ((bar.close-self.stop)*self.target <= 0 or
                (bar.close-self.goal)*self.target >= 0):
                self.target = 0
            return self.target
        if self.pending:
            setup = self.pending
            direction = 1 if setup.direction == "bull" else -1
            if (bar.time-setup.third_time > self.config.pullback_bars*60 or
                (direction == 1 and bar.close <= setup.gap_low) or
                (direction == -1 and bar.close >= setup.gap_high)):
                self.pending = None
            elif bar.low <= setup.gap_high and bar.high >= setup.gap_low:
                if (direction == 1 and bar.close >= setup.gap_high or
                    direction == -1 and bar.close <= setup.gap_low):
                    return self.enter(bar,setup)
        if event and event.qualified:
            if self.config.mode == "immediate":
                return self.enter(bar,event)
            self.pending = event
        return 0
