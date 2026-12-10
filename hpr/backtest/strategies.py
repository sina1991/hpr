from collections import deque

class MovingAverage:
    """Example target-position strategy; 1 long, -1 short, 0 flat."""
    def __init__(self, fast=10, slow=30):
        if not 1 <= fast < slow:
            raise ValueError("require 1 <= fast < slow")
        self.fast, self.slow = fast, slow
        self.prices = deque(maxlen=slow)

    def on_bar(self, bar):
        self.prices.append(bar.close)
        if len(self.prices) < self.slow:
            return 0
        values = list(self.prices)
        a = sum(values[-self.fast:]) / self.fast
        b = sum(values) / self.slow
        return (a > b) - (a < b)


class Breakout:
    def __init__(self, lookback=20):
        if lookback < 1:
            raise ValueError("lookback must be positive")
        self.bars = deque(maxlen=lookback)
        self.target = 0

    def on_bar(self, bar):
        if len(self.bars) == self.bars.maxlen:
            if bar.close > max(b.high for b in self.bars):
                self.target = 1
            elif bar.close < min(b.low for b in self.bars):
                self.target = -1
        self.bars.append(bar)
        return self.target
