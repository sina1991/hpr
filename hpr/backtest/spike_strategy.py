"""Experimental close-confirmed entry and exit rules."""
from dataclasses import dataclass
import math
from .spike import SpikeConfig, SpikeDetector

@dataclass(frozen=True)
class EntryConfig:
    mode: str = "immediate"
    pullback_bars: int = 10
    reward_risk: float = 2.0
    sl_buffer: float = .0001

    def __post_init__(self):
        if self.mode not in ("immediate","pullback"):
            raise ValueError("invalid entry mode")
        if not math.isfinite(self.sl_buffer) or self.sl_buffer < 0:
            raise ValueError("invalid SL buffer")
        if self.pullback_bars < 1 or not math.isfinite(self.reward_risk) or self.reward_risk <= 0:
            raise ValueError("invalid entry parameters")

class SpikeStrategy:
    """Configuration adapter for engine.run; spike trades use the shared order engine."""
    def __init__(self, entry=EntryConfig(), detector=SpikeConfig()):
        self.config=entry
        self.detector_config=detector
