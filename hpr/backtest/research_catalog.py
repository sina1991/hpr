"""Twenty closed-M1 signal families with five independent entry confirmations."""

from collections import deque
from dataclasses import dataclass
from math import isqrt, sqrt
from statistics import mean, pstdev

from .advanced_patterns import reversal
from .candle_patterns import CandlePattern

HISTORY = 96
WARMUP = 65


def ema_path(values, period):
    value = mean(values[:period])
    result = [value]
    for close in values[period:]:
        value += 2 / (period + 1) * (close - value)
        result.append(value)
    return result


def wma(values, length):
    window = values[-length:]
    return sum(i * value for i, value in enumerate(window, 1)) / (length * (length + 1) / 2)


def hma(values, length):
    root = isqrt(length)
    stages = [2 * wma(values[:i], length // 2) - wma(values[:i], length)
              for i in range(len(values) - root + 1, len(values) + 1)]
    return wma(stages, root)


def dema(values, length):
    path = ema_path(values, length)
    return 2 * path[-1] - ema_path(path, length)[-1]


def kama(values):
    value = mean(values[:10])
    for i in range(10, len(values)):
        noise = sum(abs(values[j] - values[j-1]) for j in range(i - 9, i + 1))
        efficiency = abs(values[i] - values[i-10]) / noise if noise else 0
        alpha = (efficiency * (2/3 - 2/31) + 2/31) ** 2
        value += alpha * (values[i] - value)
    return value


def true_ranges(bars):
    return [max(b.high-b.low, abs(b.high-a.close), abs(b.low-a.close))
            for a,b in zip(bars, bars[1:])]


def close_channel(bars, closes):
    low, high = min(closes[-21:-1]), max(closes[-21:-1])
    half = (high - low) / 2
    return (closes[-1] - (high+low)/2) / half if half else 0


def regression(bars, closes):
    window = closes[-21:-1]
    center = mean(window)
    midpoint = (len(window)-1)/2
    slope = sum((i-midpoint)*(y-center) for i,y in enumerate(window)) / sum(
        (i-midpoint)**2 for i in range(len(window)))
    residual = [y-(center+slope*(i-midpoint)) for i,y in enumerate(window)]
    scale = sqrt(mean(y*y for y in residual))
    return (closes[-1]-center-slope*(len(window)-midpoint))/scale if scale else 0


def envelope(bars, closes):
    center = ema_path(closes[:-1], 20)[-1]
    return 100 * (closes[-1]/center-1)


def keltner(bars, closes):
    center = ema_path(closes[:-1],20)[-1]
    width = mean(true_ranges(bars[:-1])[-14:])
    return (closes[-1]-center)/width if width else 0


def midpoint(bars, closes):
    recent = bars[-21:-1]
    low,high = min(b.low for b in recent),max(b.high for b in recent)
    return closes[-1] - (low+high)/2


def zscore(bars, closes):
    window = closes[-21:-1]
    scale = pstdev(window)
    return (closes[-1]-mean(window))/scale if scale else 0


def cci(bars, closes):
    window = [(b.high+b.low+b.close)/3 for b in bars[-20:]]
    center = mean(window)
    spread = mean(abs(x-center) for x in window)
    return (window[-1]-center)/(.015*spread) if spread else 0


def roc(bars, closes):
    return 100 * (closes[-1]/closes[-11]-1)


def williams(bars, closes):
    low,high = min(b.low for b in bars[-14:]),max(b.high for b in bars[-14:])
    return 50 - 100*(high-closes[-1])/(high-low) if high>low else 0


def rsi_center(bars, closes):
    changes = [b-a for a,b in zip(closes[-15:-1],closes[-14:])]
    total = sum(abs(x) for x in changes)
    return 100*sum(max(0,x) for x in changes)/total-50 if total else 0


def trix(bars, closes):
    path = ema_path(ema_path(ema_path(closes,12),12),12)
    return 100*(path[-1]/path[-2]-1)


def tsi(bars, closes):
    changes = [b-a for a,b in zip(closes,closes[1:])]
    num = ema_path(ema_path(changes,25),13)[-1]
    den = ema_path(ema_path([abs(x) for x in changes],25),13)[-1]
    return 100*num/den if den else 0


def acceleration(bars, closes):
    return closes[-1]-2*closes[-6]+closes[-11]


def wma_cross(bars, closes):
    return wma(closes,8)-wma(closes,24)


def hull_cross(bars, closes):
    return hma(closes,9)-hma(closes,26)


def dema_cross(bars, closes):
    return dema(closes,10)-dema(closes,24)


def kaufman_cross(bars, closes):
    return closes[-1]-kama(closes)


def aroon(bars, closes):
    window=bars[-25:]
    high=max(range(25),key=lambda i:(window[i].high,i))
    low=min(range(25),key=lambda i:(window[i].low,-i))
    return 100*(high-low)/24


def vortex(bars, closes):
    pairs=list(zip(bars[-15:-1],bars[-14:]))
    den=sum(true_ranges(bars[-15:]))
    return sum(abs(y.high-x.low)-abs(y.low-x.high) for x,y in pairs)/den if den else 0


def ultimate(bars, closes):
    pairs=list(zip(bars[-29:-1],bars[-28:]))
    pressure=[y.close-min(y.low,x.close) for x,y in pairs]
    ranges=[max(y.high,x.close)-min(y.low,x.close) for x,y in pairs]
    def average(period):
        den=sum(ranges[-period:])
        return sum(pressure[-period:])/den if den else .5
    return 100*(4*average(7)+2*average(14)+average(28))/7-50


@dataclass(frozen=True)
class Family:
    key: str
    title: str
    rule: str
    score: object
    level: float = 0


FAMILIES = (
    Family("close_channel","Close Channel","Close breaks the preceding 20 closing prices.",close_channel,1),
    Family("regression_band","Regression Band","Close crosses a 20-bar regression projection plus or minus 2 residual deviations.",regression,2),
    Family("ema_envelope","EMA Envelope","Close crosses 0.06% beyond the previous EMA20.",envelope,.06),
    Family("keltner_gate","Keltner Break","Close crosses previous EMA20 plus or minus 1.5 × prior ATR14.",keltner,1.5),
    Family("rolling_midpoint","Rolling Midpoint","Close crosses the midpoint of the previous 20-bar high-low range.",midpoint),
    Family("zscore_return","Z-score Reversion","Z-score returns above −1.5 for long or below +1.5 for short.",zscore,-1.5),
    Family("cci_zero","CCI Zero Line","CCI20 crosses zero.",cci),
    Family("roc_zero","ROC Zero Line","Ten-bar percentage rate of change crosses zero.",roc),
    Family("williams_return","Williams %R Rebound","%R14 rises through −80 for long or falls through −20 for short.",williams,-30),
    Family("rsi_center","RSI Centerline","RSI14 using rolling gains and losses crosses 50.",rsi_center),
    Family("trix_zero","TRIX Zero Line","One-bar percentage change of triple EMA12 crosses zero.",trix),
    Family("tsi_zero","TSI Zero Line","Double-smoothed momentum TSI(25,13) crosses zero.",tsi),
    Family("momentum_accel","Momentum Acceleration","Five-bar price momentum rises above its previous five-bar reading.",acceleration),
    Family("wma_cross","WMA 8/24 Cross","WMA8 crosses WMA24.",wma_cross),
    Family("hma_cross","Hull 9/26 Cross","Hull MA9 crosses Hull MA26.",hull_cross),
    Family("dema_cross","Double EMA 10/24 Cross","DEMA10 crosses DEMA24.",dema_cross),
    Family("kaufman_cross","Kaufman MA Cross","Close crosses KAMA with efficiency period 10 and smoothing 2/30.",kaufman_cross),
    Family("aroon_cross","Aroon Cross","Aroon Up and Down cross using 25 closed bars.",aroon),
    Family("vortex_cross","Vortex Cross","VI+ and VI− cross using 14 closed bars.",vortex),
    Family("ultimate_return","Ultimate Oscillator Rebound","Ultimate Oscillator (7,14,28) rises through 40 or falls through 60.",ultimate,-10),
)

PROFILES = {
    "close": ("Direct Close","Confirm immediately on the family trigger."),
    "body": ("Body Filter","Confirm only when the trigger candle body is at least 60% of its range and points in the signal direction."),
    "follow": ("Follow-through","Require the next close beyond the trigger candle high for long or low for short."),
    "retest": ("Price Retest","Within five bars, require a touch of the trigger close and a close on its signal side. A close through that level invalidates the setup."),
    "trend": ("SMA Trend Filter","Require trigger price and SMA20 slope to agree with the signal direction."),
}


@dataclass(frozen=True)
class Strategy:
    number: int
    family: Family
    profile: str

    @property
    def title(self):
        return f"{self.number}. {self.family.title} · {PROFILES[self.profile][0]}"


CATALOG = {
    f"research_{family.key}_{profile}": Strategy(number, family, profile)
    for number,(family,profile) in enumerate(
        ((family,profile) for family in FAMILIES for profile in PROFILES), 51)
}


class ResearchDetector(CandlePattern):
    def __init__(self, kind, score_cache=None):
        self.kind = kind
        self.spec = CATALOG[kind]
        self.score_cache = score_cache
        super().__init__()

    def reset(self):
        self.bars = deque(maxlen=HISTORY)
        self.previous_score = None
        self.pending = None

    def evaluate(self, bar):
        self.bars.append(bar)
        if len(self.bars) < WARMUP:
            return None
        bars = list(self.bars)
        closes = [item.close for item in bars]
        previous = self.previous_score
        if self.score_cache is None:
            current = self.spec.family.score(bars, closes)
        else:
            if bar.time not in self.score_cache:
                self.score_cache[bar.time] = self.spec.family.score(bars, closes)
            current = self.score_cache[bar.time]
        self.previous_score = current
        if previous is None:
            return None
        level = self.spec.family.level
        side = 1 if previous <= level < current else -1 if previous >= -level > current else 0
        profile = self.spec.profile
        if self.pending is not None:
            trigger, direction = self.pending
            elapsed = (bar.time-trigger.time)//60
            reference = trigger.close
            if profile == "follow":
                self.pending = None
                edge = trigger.high if direction == 1 else trigger.low
                if elapsed == 1 and (bar.close-edge)*direction > 0:
                    return self.event(bar,direction,trigger,reference)
            else:
                distance = (bar.close-reference)*direction
                extreme = bar.low if direction == 1 else bar.high
                if elapsed <= 5 and distance > 0 and (extreme-reference)*direction <= 0:
                    self.pending = None
                    return self.event(bar,direction,trigger,reference)
                if elapsed >= 5 or distance < 0:
                    self.pending = None
        if not side:
            return None
        if profile in ("follow","retest"):
            if self.pending is None:
                self.pending = bar,side
            return None
        if profile == "body" and not (abs(bar.close-bar.open) >= .6*(bar.high-bar.low)
                                      and (bar.close-bar.open)*side > 0):
            return None
        if profile == "trend":
            average = mean(closes[-20:])
            previous_average = mean(closes[-21:-1])
            if (bar.close-average)*side <= 0 or (average-previous_average)*side <= 0:
                return None
        return self.event(bar,side,bar,bar.close)

    def event(self,bar,side,trigger,reference):
        stop = min(trigger.low,bar.low) if side == 1 else max(trigger.high,bar.high)
        return reversal(self.kind,"bull" if side==1 else "bear",bar,stop,
                        swing_time=trigger.time,swing_price=reference)
