"""Three-bar microgap detector; research convention, not a trade signal."""
from collections import deque
from dataclasses import dataclass, asdict
import math
from .engine import Candle

@dataclass(frozen=True)
class SpikeConfig:
    min_gap: float = 0.0
    min_body_ratio: float = 0.6
    min_close_location: float = 0.75

    def __post_init__(self):
        if not math.isfinite(self.min_gap) or self.min_gap < 0:
            raise ValueError("min_gap must be nonnegative and finite")
        for x in (self.min_body_ratio, self.min_close_location):
            if not math.isfinite(x) or not 0 <= x <= 1:
                raise ValueError("ratios must be in [0,1]")

@dataclass(frozen=True)
class Spike:
    direction: str
    first_time: int
    impulse_time: int
    third_time: int
    confirmed_at: int
    gap_low: float
    gap_high: float
    gap_size: float
    body_ratio: float
    close_location: float
    qualified: bool
    c1_low: float
    c1_high: float

class SpikeDetector:
    """Feed strictly increasing CLOSED 1m bars, one at a time."""
    def __init__(self, config=SpikeConfig()):
        self.config = config
        self.window = deque(maxlen=3)
        self.last_time = None
        self.discontinuities = 0

    def on_bar(self, bar: Candle) -> Spike | None:
        if self.last_time is not None:
            if bar.time <= self.last_time:
                raise ValueError("timestamps must strictly increase")
            if bar.time != self.last_time + 60:
                self.window.clear()
                self.discontinuities += 1
        self.last_time = bar.time
        self.window.append(bar)
        if len(self.window) != 3:
            return None
        a,b,c = self.window
        if c.low > a.high:
            direction, low, high = "bull", a.high, c.low
            directional = b.close > b.open
            location = (b.close-b.low)/(b.high-b.low) if b.high>b.low else 0
        elif c.high < a.low:
            direction, low, high = "bear", c.high, a.low
            directional = b.close < b.open
            location = (b.high-b.close)/(b.high-b.low) if b.high>b.low else 0
        else:
            return None
        ratio = abs(b.close-b.open)/(b.high-b.low) if b.high>b.low else 0
        size = high-low
        qualified = (directional and size >= self.config.min_gap
                     and ratio >= self.config.min_body_ratio
                     and location >= self.config.min_close_location)
        return Spike(direction,a.time,b.time,c.time,c.time+60,low,high,size,ratio,location,qualified,a.low,a.high)

def scan(bars, config=SpikeConfig()):
    return scan_with_detector(bars, SpikeDetector(config), asdict(config))


def scan_with_detector(bars, detector, config):
    events = []
    count = 0
    for bar in bars:
        count += 1
        event = detector.on_bar(bar)
        if event is not None:
            events.append(asdict(event))
    if not count:
        raise ValueError("no closed candles in selected range")
    return dict(symbol="XAUUSD",interval="1m",config=config,
                candles=count,discontinuities=detector.discontinuities,
                gaps=len(events),qualified_spikes=sum(e["qualified"] for e in events),
                events=events)



def combine_strategy_events(events_by_strategy):
    """Show each gap once and retain the strategies that qualified it."""
    combined = {}
    for strategy, events in events_by_strategy.items():
        for event in events:
            row = combined.setdefault((event["third_time"],event.get("kind","p_gap")), dict(
                event, qualified=False, qualified_strategies=[]))
            if event["qualified"]:
                row["qualified"] = True
                row["qualified_strategies"].append(strategy)
    return [combined[stamp] for stamp in sorted(combined)]
