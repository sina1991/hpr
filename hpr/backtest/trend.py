"""Entry-only trend decisions at M1 confirmation, using complete UTC buckets."""
from itertools import product
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

MINUTES = {"M1": 1, "M5": 5, "M15": 15, "M30": 30, "H1": 60}
Period = Annotated[int, Field(ge=2, le=2000)]
Policy = Literal["block", "allow"]


class TrendGrid(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    methods: list[Literal["A", "B", "C", "D", "E"]] = Field(min_length=1, max_length=5)
    frames: list[Literal["M1", "M5", "M15", "M30", "H1"]] = Field(default=["M1"], min_length=1, max_length=5)
    periods: list[Period] = Field(default=[5,10,20,30,50,60,100,150,200], min_length=1, max_length=30)
    slopes: list[Annotated[int, Field(ge=1, le=500)]] = Field(default=[1,3,5,10], min_length=1, max_length=30)
    alignment: list[Period] = Field(default=[10,20,50], min_length=2, max_length=10)
    neutral: Policy = "block"
    insufficient: Policy = "block"

    @model_validator(mode="after")
    def normalize_axes(self):
        for name in ("methods", "frames", "periods", "slopes", "alignment"):
            axis = getattr(self, name)
            if len(set(axis)) != len(axis):
                raise ValueError(f"Duplicate trend values in {name}")
            axis.sort(key=MINUTES.get if name == "frames" else None)
        if self.methods == ["A"]:
            raise ValueError("Use trend_filter=false for baseline only")
        return self

    @property
    def total(self):
        return int("A" in self.methods) + len(self.frames) * (
            int("E" in self.methods) + len(self.periods) * (
                int("B" in self.methods) + len(self.slopes) * sum(m in self.methods for m in "CD")))

    def variants(self):
        for method in self.methods:
            if method == "A":
                yield {"method": "A"}
                continue
            for frame in self.frames:
                common = dict(method=method, frame=frame, neutral=self.neutral, insufficient=self.insufficient)
                if method == "E":
                    yield dict(common, periods=self.alignment)
                else:
                    for period, slope in product(self.periods, self.slopes if method != "B" else [0]):
                        yield dict(common, periods=[period], slope=slope)


TrendInput = Literal[False] | TrendGrid


def expand(grid, params):
    if not grid:
        yield params
    else:
        for rule in grid.variants():
            yield dict(params, trend=rule)


def allows(rule, direction, status):
    if status in ("insufficient", "neutral"):
        return rule[status] == "allow"
    return status == direction


class Trend:
    """Feed every closed M1 in order. State is JSON-safe for Paper checkpoints."""
    def __init__(self, rule, state=None):
        self.rule = rule
        self.width = MINUTES[rule["frame"]] * 60
        self.state = state if state is not None else {}

    def step(self, bar):
        s = self.state
        t = bar.time
        if s and t <= s["last"]:
            raise ValueError("Trend candles must be strictly increasing")
        if not s or t != s["last"] + 60:
            s.clear()
            s.update(start=t, count=0, total=0., ema=[None]*len(self.rule["periods"]),
                     history=[], status="insufficient")
        s["last"] = t
        if (t+60) % self.width or t+60-self.width < s["start"]:
            return s["status"]
        s["count"] += 1
        averages = s["ema"]
        if None in averages:
            s["total"] += bar.close
        for i, n in enumerate(self.rule["periods"]):
            if s["count"] == n:
                averages[i] = s["total"]/n
            elif s["count"] > n:
                averages[i] += (bar.close-averages[i])*2/(n+1)
        if None in averages:
            return "insufficient"
        method = self.rule["method"]
        if method == "E":
            differences = [a-b for a,b in zip(averages, averages[1:])]
        else:
            differences = [bar.close-averages[0]] if method in ("B","D") else []
            if method in ("C","D"):
                history = s["history"]
                history.append(averages[0])
                if len(history) <= self.rule["slope"]:
                    return "insufficient"
                differences.append(averages[0]-history.pop(0))
        s["status"] = ("bull" if min(differences)>0 else "bear" if max(differences)<0 else "neutral")
        return s["status"]


class TrendCache:
    """One cache per immutable partition. Bound storage to 512 one-byte series."""
    labels = ("insufficient", "neutral", "bull", "bear")

    def __init__(self, bars):
        self.bars = bars
        self.series = {}

    def states(self, rule):
        key = (rule["method"], rule["frame"], tuple(rule["periods"]), rule.get("slope"))
        if key not in self.series:
            if len(self.series) >= 512:
                self.series.pop(next(iter(self.series)))
            trend = Trend(rule)
            self.series[key] = bytes(self.labels.index(trend.step(bar)) for bar in self.bars)
        return self.series[key]
