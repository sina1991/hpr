"""Research strategies 22–50. All calculations use completed M1 candles."""

from collections import deque
from datetime import datetime
from statistics import mean, pstdev
from zoneinfo import ZoneInfo

from .advanced_patterns import VWAPReclaim, reversal
from .candle_patterns import CandlePattern

NAMES = (
    "RSI Bullish Divergence", "NR7 Breakout", "Rising Three Methods", "Gap Fade",
    "Opening Drive Pullback", "Previous Day Midpoint Rejection", "Bollinger Keltner Squeeze",
    "Measured Move Continuation", "MACD Zero Line Pullback", "Climactic Range Reversal",
    "Gap and Go", "Opening Range Retest", "VWAP First Pullback", "Initial Balance Extension Fade",
    "Asia Range Sweep", "RSI Failure Swing", "Stochastic Trend Pullback", "ADX DMI Trend Ignition",
    "Supertrend Flip", "PSAR Flip", "EMA 9 21 Crossover", "CCI Recross", "MACD Histogram Hook",
    "Heikin Ashi Turn", "Three Push Exhaustion", "Symmetrical Triangle Breakout",
    "Tweezer Reversal", "Marubozu Midpoint Hold", "Failed Opening Drive",
)
PACK = {name.lower().replace(" ", "_"): (number, name)
        for number, name in enumerate(NAMES, 22)}
SESSION = {25, 26, 27, 32, 33, 35, 36, 50}
VWAP_FIRST = "vwap_first_pullback"
VOLUME_STRATEGIES = frozenset({"vwap_reclaim", VWAP_FIRST})


def ema(series, period):
    result = mean(series[:period])
    for value in series[period:]:
        result += (value - result) * 2 / (period + 1)
    return result


def rsi(values):
    changes = [b-a for a,b in zip(values[-15:], values[-14:])]
    gain = sum(max(0,x) for x in changes)
    loss = sum(max(0,-x) for x in changes)
    return 100 * gain / (gain + loss) if gain + loss else 50


def tr(a, b):
    return max(b.high-b.low, abs(b.high-a.close), abs(b.low-a.close))


def atr(bars, period=14):
    return mean(tr(a,b) for a,b in zip(bars[-period-1:], bars[-period:]))


def cross(previous, current, level):
    return previous <= level < current


def pivots(bars, field, lower=False):
    for i in range(1,len(bars)-1):
        a,b,c = (getattr(item,field) for item in bars[i-1:i+2])
        if (b < min(a,c) if lower else b > max(a,c)):
            yield i


class PackWindow(CandlePattern):
    def __init__(self, kind, number, tick):
        self.kind, self.number, self.tick = kind, number, tick
        super().__init__()

    def reset(self):
        self.window = deque(maxlen=150)
        self.setup = {}

    def evaluate(self, bar):
        self.window.append(bar)
        if len(self.window) < 5:
            return None
        raw = list(self.window)
        for side in (1,-1):
            # Reflect prices to apply precisely the same rules in both directions.
            b = raw if side == 1 else [
                replace_prices(item) for item in raw
            ]
            result = self.rule(b, side)
            if result is not None:
                stop, reference = result
                return reversal(self.kind, "bull" if side == 1 else "bear", bar,
                                stop*side, swing_time=reference.time, swing_price=reference.high*side)
        return None

    def rule(self, b, side):
        n = self.number
        a,p,q,r,c = b[-5:]
        close = [x.close for x in b]
        ready = len(b) >= 55
        if n == 23 and len(b) >= 8:
            if all(r.high-r.low < x.high-x.low for x in b[-8:-2]) and c.close > r.high:
                return r.low,r
        if n == 24:
            if a.close>a.open and all(x.close<x.open and a.low<=x.low<=x.high<=a.high for x in (p,q,r)) and c.close>a.high:
                return min(p.low,q.low,r.low),a
        if n == 29 and len(b) >= 6:
            start, impulse, peak, reaction, trough, _ = b[-6:]
            if start.close < impulse.close < peak.close and peak.high > max(start.high, impulse.high):
                if start.low < trough.low < reaction.low and trough.close < reaction.close < peak.close and c.close > peak.high:
                    return trough.low,peak
        if n == 31 and len(b) >= 17:
            if r.high-r.low > 2*atr(b[:-2]) and r.close >= r.low + .7*(r.high-r.low) and c.close > r.high:
                return r.low,r
        if n == 48:
            if abs(q.low-r.low)<=self.tick and q.close<q.open and r.close>r.open and c.close>max(q.high,r.high):
                return min(q.low,r.low),r
        if n == 49:
            span=q.high-q.low
            if span and q.close-q.open >= .85*span and r.low <= (q.high+q.low)/2 < r.close and c.close > r.high:
                return r.low,r
        if n in (22,46,47):
            return self.structure(b,side)
        if n == 45:
            op=b[0].open
            previous=b[0].close
            colors=[]
            for x in b:
                op=(op+previous)/2
                previous=(x.open+x.high+x.low+x.close)/4
                colors.append(previous>op)
            if colors[-3:]==[False,True,True]:
                return min(r.low,c.low),r
        if not ready:
            return None
        if n == 28:
            def squeeze(bars):
                cl=[x.close for x in bars]
                mid=mean(cl[-20:]); width=2*pstdev(cl[-20:])
                center=ema(cl,20); half=1.5*atr(bars,20)
                return center-half < mid-width and mid+width < center+half, center+half
            inside,upper=squeeze(b[:-1])
            if inside and cross(r.close,c.close,upper):
                return min(q.low,r.low,c.low),r
        if n in (30,44):
            macd=[ema(close[:i],12)-ema(close[:i],26) for i in range(26,len(close)+1)]
            hist=[macd[i-1]-ema(macd[:i],9) for i in range(len(macd)-2,len(macd)+1)]
            if n==30 and macd[-3]>0 and 0<=macd[-2]<=atr(b)*.2 and macd[-1]>macd[-2] and c.close>r.high:
                return min(r.low,c.low),r
            if n==44 and macd[-1]>0 and hist[0]<0 and hist[0]<hist[1]<hist[2] and c.close>r.high:
                return min(q.low,r.low,c.low),r
        if n == 37:
            values=[rsi(close[:i]) for i in range(len(close)-3,len(close)+1)]
            if values[0]<30<values[2]<values[1]<values[3]:
                return min(r.low,c.low),r
        if n == 38:
            def k(segment):
                low=min(x.low for x in segment[-14:]); high=max(x.high for x in segment[-14:])
                return 100*(segment[-1].close-low)/(high-low) if high>low else 50
            values=[k(b[:i]) for i in range(len(b)-3,len(b)+1)]
            if c.close>ema(close,50)>ema(close[:-1],50) and values[-2]<=mean(values[:3]) and values[-1]>max(20,mean(values[1:])):
                return min(r.low,c.low),r
        if n == 39:
            def di(segment):
                up=down=total=0
                for x,y in zip(segment[-15:],segment[-14:]):
                    h=y.high-x.high; l=x.low-y.low
                    up+=h if h>max(l,0) else 0
                    down+=l if l>max(h,0) else 0
                    total+=tr(x,y)
                return (up/total,down/total) if total else (0,0)
            values=[di(b[:i]) for i in range(len(b)-14,len(b)+1)]
            dx=[100*abs(u-d)/(u+d) if u+d else 0 for u,d in values]
            if values[-2][0]<=values[-2][1] and values[-1][0]>values[-1][1] and mean(dx[1:])>max(25,mean(dx[:-1])):
                return min(q.low,r.low,c.low),r
        if n in (40,41):
            return self.trailing(b)
        if n == 42 and ema(close[:-1],9)<=ema(close[:-1],21) and ema(close,9)>ema(close,21):
            return min(q.low,r.low,c.low),r
        if n == 43:
            def cci(segment):
                typical=[(x.high+x.low+x.close)/3 for x in segment[-20:]]
                center=mean(typical); deviation=mean(abs(x-center) for x in typical)
                return (typical[-1]-center)/(.015*deviation) if deviation else 0
            if cci(b[:-2])>100 and cross(cci(b[:-1]),cci(b),100) and c.close>r.high:
                return min(r.low,c.low),r
        return None

    def structure(self,b,side):
        n=self.number
        highs=list(pivots(b,"high")); lows=list(pivots(b,"low",True))
        c=b[-1]
        if n==22 and len(lows)>=2:
            i,j=lows[-2:]
            if i>=14 and b[j].low<b[i].low and rsi([x.close for x in b[:j+1]])>rsi([x.close for x in b[:i+1]]):
                ref=max(b[i+1:j],key=lambda x:x.high)
                if cross(b[-2].close,c.close,ref.high):
                    return b[j].low,ref
        if n==46 and len(lows)>=3:
            i,j,k=lows[-3:]
            first=b[i].low-b[j].low; second=b[j].low-b[k].low
            ref=max(b[j+1:k],key=lambda x:x.high)
            if first>second>0 and cross(b[-2].close,c.close,ref.high):
                return b[k].low,ref
        if n==47 and len(highs)>=2 and len(lows)>=2:
            i,j=highs[-2:]; k,l=lows[-2:]
            slope=(b[j].high-b[i].high)/(j-i)
            rise=(b[l].low-b[k].low)/(l-k)
            line=b[j].high+slope*(len(b)-1-j)
            support=b[l].low+rise*(len(b)-1-l)
            if slope<0<rise and support<line and b[-2].close<=line-slope and c.close>line:
                return b[l].low,b[j]
        return None

    def trailing(self,b):
        bullish=False
        if self.number==40:
            upper=lower=(b[9].high+b[9].low)/2
            for i in range(10,len(b)):
                x=b[i]
                mid=(x.high+x.low)/2
                offset=3*atr(b[:i+1],10)
                u,l=mid+offset,mid-offset
                upper=u if u<upper or b[i-1].close>upper else upper
                lower=l if l>lower or b[i-1].close<lower else lower
                previous=bullish
                bullish=x.close>=lower if bullish else x.close>upper
            if not previous and bullish:
                return min(b[-1].low,b[-2].low,lower),b[-2]
        else:
            sar=b[0].high; extreme=b[0].low; acceleration=.02
            for i in range(2,len(b)):
                x=b[i]; previous=bullish
                sar+=acceleration*(extreme-sar)
                if bullish:
                    sar=min(sar,b[i-1].low,b[i-2].low)
                    if x.low<sar:
                        bullish=False; sar,extreme,acceleration=extreme,x.low,.02
                    elif x.high>extreme:
                        extreme=x.high; acceleration=min(.2,acceleration+.02)
                else:
                    sar=max(sar,b[i-1].high,b[i-2].high)
                    if x.high>sar:
                        bullish=True; sar,extreme,acceleration=extreme,x.high,.02
                    elif x.low<extreme:
                        extreme=x.low; acceleration=min(.2,acceleration+.02)
            if not previous and bullish and b[-1].close>ema([x.close for x in b],50):
                return min(sar,b[-1].low),b[-2]
        return None


class ReflectedCandle:
    def __init__(self, bar):
        self.time=bar.time
        self.open=-bar.open; self.close=-bar.close
        self.high=-bar.low; self.low=-bar.high


def replace_prices(bar):
    return ReflectedCandle(bar)


class SessionPattern:
    def __init__(self, kind, number, start_minute):
        self.kind,self.number,self.offset=kind,number,start_minute*60
        self.last_time=None
        self.discontinuities=0
        self.day=None
        self.prior=None
        self.bars=[]

    def on_bar(self, bar):
        if self.last_time is not None:
            if bar.time<=self.last_time:
                raise ValueError("timestamps must strictly increase")
            if bar.time!=self.last_time+60:
                self.discontinuities+=1
                if self.day is not None and bar.time<self.day+86400:
                    self.complete=False
        self.last_time=bar.time
        if self.number==36:
            local=datetime.fromtimestamp(bar.time,ZoneInfo("Europe/London"))
            day=int(local.replace(hour=0,minute=0,second=0,microsecond=0).timestamp())
        else:
            day=(bar.time-self.offset)//86400*86400+self.offset
        if day!=self.day:
            if self.bars and self.complete:
                self.prior=(min(x.low for x in self.bars),max(x.high for x in self.bars))
            self.day=day
            self.bars=[]
            self.complete=bar.time==day
            self.fired=False
            self.breaks={}
        self.bars.append(bar)
        if self.fired or not self.complete:
            return None
        for side in (1,-1):
            b=self.bars if side==1 else [replace_prices(x) for x in self.bars]
            result=self.rule(b,side)
            if result:
                self.fired=True
                stop,level,ref=result
                return reversal(self.kind,"bull" if side==1 else "bear",bar,stop*side,
                                swing_time=ref.time,swing_price=level*side)
        return None

    def rule(self,b,side):
        n=self.number
        i=len(b)-1
        c=b[-1]; first=b[0]
        if n in (25,27,32) and self.prior:
            lo,hi=self.prior if side==1 else (-self.prior[1],-self.prior[0])
            if n==25 and first.high<lo and first.high<c.close<lo and i>0:
                return first.low,lo,first
            if n==32 and first.low>hi and i>0 and min(x.low for x in b)>hi and c.close>first.high:
                return min(x.low for x in b),first.high,first
            if n==27 and i>=2:
                mid=(lo+hi)/2
                t,p=b[-3:-1]
                if t.low<=mid<t.close and p.close>mid and c.close>p.high:
                    return min(t.low,p.low),mid,t
        if n==26 and i==5 and first.close<b[1].close<b[2].close and b[2].close>b[3].close>b[4].close and c.close>b[4].high:
            return min(b[3].low,b[4].low),b[4].high,b[4]
        if n==50 and i==3 and first.close>b[1].close>b[2].close and b[2].close<first.open<c.close:
            return min(x.low for x in b[:3]),first.open,first
        if n==33 and i>=15:
            upper=max(x.high for x in b[:15])
            broken=self.breaks.get(side)
            if broken is None and c.close>upper:
                self.breaks[side]=i
            elif broken is not None:
                if c.close<upper or i-broken>5:
                    self.breaks.pop(side)
                elif c.low<=upper<c.close:
                    return c.low,upper,b[broken]
        if n in (35,36):
            count=60 if n==35 else 480
            if count<=i<count+(120 if n==35 else 60):
                lower=min(x.low for x in b[:count]); upper=max(x.high for x in b[:count])
                level=lower-.5*(upper-lower) if n==35 else lower
                if c.low<level<c.close:
                    return c.low,level,b[count-1]
        return None


class FirstVWAPPullback(VWAPReclaim):
    def reset(self):
        super().reset()
        self.streak=0
        self.pending=None
        self.used=False

    def evaluate(self,bar):
        previous=self.previous
        super().evaluate(bar)
        if not self.complete or not self.vwap or self.used:
            return None
        side=1 if bar.close>self.vwap else -1 if bar.close<self.vwap else 0
        setup,self.pending=self.pending,None
        if setup is not None:
            candle,direction=setup
            if side==direction and (bar.close>candle.high if side==1 else bar.close<candle.low):
                self.used=True
                return reversal(VWAP_FIRST,"bull" if side==1 else "bear",bar,
                                candle.low if side==1 else candle.high,
                                swing_time=candle.time,swing_price=self.vwap)
        if previous is not None and abs(self.streak)>=2 and self.streak*side>0:
            if bar.low<=self.vwap<=bar.high:
                self.pending=(bar,side)
                self.used=False
        self.streak=self.streak+side if self.streak*side>0 else side
        return None


def detector(kind,settings):
    number,_=PACK[kind]
    if number in SESSION:
        return SessionPattern(kind,number,settings.session_start_minute)
    if kind==VWAP_FIRST:
        return FirstVWAPPullback(settings.session_start_minute)
    return PackWindow(kind,number,settings.tick_size)
