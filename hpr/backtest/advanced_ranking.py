"""Ranking over already evaluated scenarios."""
from collections import defaultdict
from datetime import datetime, timezone
from statistics import mean, median, stdev
from math import sqrt

METHODS = (
    "profit", "drawdown", "profit_factor", "win_rate", "recovery", "expectancy",
    "sharpe", "sortino", "calmar", "stability", "ulcer", "trades", "losing_streak",
    "monthly", "weekly", "balanced", "pareto", "neighbors", "cost", "consensus",
)
AXES = ("range_bars", "max_range_pips", "breakout_pips", "body_ratio", "rr")


def diagnostics(equity, trades, capital):
    daily, weekly, monthly = {}, {}, {}
    peak = capital
    squared = []
    for point in equity:
        stamp = datetime.fromtimestamp(point["time"] - 1, timezone.utc)
        value = point["equity"]
        daily[stamp.date()] = value
        weekly[stamp.isocalendar()[:2]] = value
        monthly[stamp.year, stamp.month] = value
        peak = max(peak, value)
        squared.append(((peak - value) / peak * 100) ** 2)

    def returns(values):
        previous = capital
        for current in values.values():
            if previous > 0:
                yield current / previous - 1
            previous = current

    days = list(returns(daily))
    volatility = stdev(days) if len(days) > 1 else 0
    downside = sqrt(mean(min(x, 0) ** 2 for x in days)) if days else 0
    streak = longest = 0
    for trade in trades:
        streak = streak + 1 if trade["net_profit"] < 0 else 0
        longest = max(streak, longest)

    def consistency(values):
        samples = list(returns(values))
        return mean(x > 0 for x in samples) if len(samples) >= 2 else None

    return dict(sharpe=sqrt(252) * mean(days) / volatility if volatility else None,
                sortino=sqrt(252) * mean(days) / downside if downside else None,
                ulcer=sqrt(mean(squared)) if squared else None, losing_streak=longest,
                weekly=consistency(weekly), monthly=consistency(monthly))


def values(row, capital, days):
    m = row["metrics"]
    profit, trades = m["net_profit"], m["trades"]
    dd = m["max_drawdown_pct"]
    pf = m["profit_factor"]
    annual = None
    if dd and days >= 1 and m["final_equity"] > 0:
        annual = ((m["final_equity"] / capital) ** (365.25 / days) - 1) / (dd / 100)
    return dict(profit=profit, drawdown=-dd, profit_factor=pf if pf is not None else (float("inf") if profit > 0 else None),
                win_rate=m["win_rate"], recovery=profit / m["max_drawdown"] if m["max_drawdown"] else None,
                expectancy=profit / trades if trades else None, calmar=annual,
                stability=m.get("equity_stability"), trades=trades,
                **{k: row.get("diagnostics", {}).get(k) for k in ("sharpe", "sortino", "ulcer", "losing_streak", "weekly", "monthly")})


def neighbor_scores(rows):
    buckets = defaultdict(list)
    for row in rows:
        params = row["parameters"]
        for axis in AXES:
            key = axis, tuple(sorted((k, v) for k, v in params.items() if k != axis))
            buckets[key].append((params[axis], row["id"], row["metrics"]["net_profit"]))
    adjacent = defaultdict(list)
    for points in buckets.values():
        points.sort()
        for (_, left, a), (_, right, b) in zip(points, points[1:]):
            adjacent[left].append(b)
            adjacent[right].append(a)
    return {sid: median(profits) for sid, profits in adjacent.items()}


def ranks(values_by_id):
    points = sorted((value, sid) for sid, value in values_by_id.items() if value is not None)
    scores = {}
    i = 0
    while i < len(points):
        j = i + 1
        while j < len(points) and points[j][0] == points[i][0]:
            j += 1
        percentile = (i + j - 1) / (2 * (len(points) - 1)) if len(points) > 1 else 1
        for _, sid in points[i:j]:
            scores[sid] = percentile
        i = j
    return scores


def rank_methods(rows, methods, weights, capital, days, neighbors, costs):
    groups = defaultdict(list)
    for row in rows:
        groups[row["parameters"].get("sizing_mode", "fixed_volume")].append(row)
    output = {method: {} for method in methods}
    for mode, group in groups.items():
        raw = {}
        for row in group:
            sid = row["id"]
            item = values(row, capital, days)
            for key in ("ulcer", "losing_streak"):
                if item[key] is not None:
                    item[key] = -item[key]
            raw[sid] = dict(item, neighbors=neighbors.get(sid), cost=costs.get(sid))
        normalized = {key: ranks({sid: item[key] for sid, item in raw.items()}) for key in next(iter(raw.values()))}
        for sid, item in raw.items():
            weighted = [(normalized[k][sid], w) for k, w in weights.items() if w and sid in normalized[k]]
            item["balanced"] = sum(x*w for x,w in weighted)/sum(w for _,w in weighted) if weighted else None
        normalized["balanced"] = ranks({sid: m["balanced"] for sid, m in raw.items()})
        voting_methods = set(methods) & normalized.keys() or normalized.keys()
        for sid, item in raw.items():
            votes = [scores[sid] for k, scores in normalized.items() if k in voting_methods and sid in scores]
            item["consensus"] = mean(votes) if votes else None
        for method in methods:
            if method == "pareto":
                ordered = sorted(raw, key=lambda sid: (-raw[sid]["profit"], -raw[sid]["drawdown"], sid))
                frontier = []
                best = float("-inf")
                last = None
                for sid in ordered:
                    point = raw[sid]["profit"], raw[sid]["drawdown"]
                    if point[1] > best or point == last:
                        frontier.append(sid)
                        best = point[1]
                        last = point
                output[method][mode] = frontier
            else:
                output[method][mode] = sorted(
                    (sid for sid in raw if raw[sid][method] is not None),
                    key=lambda sid: (-raw[sid][method], sid))
    return output
