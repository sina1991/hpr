"""Chronological folds and trade-profit bootstrap for historical research."""
from bisect import bisect_left
from random import Random
from statistics import median


def chronological_folds(bars, start, end, train_days, test_days, anchored):
    times = [bar.time for bar in bars]
    width, step = train_days * 86400, test_days * 86400
    for split in range(start + width, end + 60 - step + 1, step):
        lower = start if anchored else split - width
        i = bisect_left(times, split)
        train = bars[bisect_left(times, lower):i]
        test = bars[i:bisect_left(times, split + step)]
        if train and test:
            yield lower, split, split + step - 60, train, test


def bootstrap_profits(trades, capital, paths, seed):
    if not trades:
        return None
    rng = Random(seed)
    profits = [trade["net_profit"] for trade in trades]
    endings, drawdowns = [], []
    for _ in range(paths):
        equity = peak = capital
        worst = 0
        for profit in rng.choices(profits, k=len(profits)):
            equity += profit
            peak = max(peak, equity)
            worst = max(worst, (peak - equity) / peak * 100)
        endings.append(equity - capital)
        drawdowns.append(worst)
    endings.sort()
    drawdowns.sort()
    return dict(model="fixed-dollar trade bootstrap", paths=paths, seed=seed,
                p05_profit=endings[int((paths - 1) * .05)], median_profit=median(endings),
                p95_drawdown_pct=drawdowns[int((paths - 1) * .95)])
