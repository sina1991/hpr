"""Bounded, causal replay. Historical OHLC is revealed only at its close."""
from dataclasses import asdict
from contextlib import closing
from .engine import Config, Candle
from .spike import SpikeConfig, SpikeDetector
from .spike_strategy import SpikeStrategy, EntryConfig
from ..storage import Store

class Replay:
    def __init__(self, path, start, end, config=Config(), detector=SpikeConfig(),
                 mode="m1", wait=10, reward=2):
        if start < 0 or end < start or end-start > 7*86400:
            raise ValueError("replay range must be at most seven days")
        if mode not in ("m1","samples"):
            raise ValueError("invalid replay mode")
        self.mode=mode
        self.config=config
        self.detector=SpikeDetector(detector)
        self.strategies={m:SpikeStrategy(EntryConfig(m,wait,reward),detector) for m in ("immediate","pullback")}
        self.positions={m:None for m in self.strategies}
        self.pending={m:0 for m in self.strategies}
        self.trades=[]
        self.events=[]
        self.price=None
        self.clock=start
        self.bars=[]
        self.partial=None
        self.cursor=0
        self.feed=[]
        with closing(Store(path,read_only=True).connect()) as db:
            db.execute("BEGIN")
            self.bars=[dict(r) for r in db.execute("SELECT time,open,high,low,close FROM candles WHERE is_open=0 AND time+60<=? ORDER BY time DESC LIMIT 120",(start,))][::-1]
            rows=db.execute("SELECT time,open,high,low,close FROM candles WHERE is_open=0 AND time>=? AND time+60<=? ORDER BY time",(start,end)).fetchall()
            if mode=="m1":
                for r in rows:
                    b=Candle(*r)
                    self.feed.extend([(b.time,1,"price",b.open),(b.time+60,0,"close",b)])
            else:
                # Sample mode builds observed OHLC from sampled prices only.
                for r in db.execute("SELECT observed_at,source_time,price FROM price_samples WHERE observed_at>=? AND observed_at<=? ORDER BY observed_at",(start,end)):
                    self.feed.append((r[0],1,"sample",(r[1],r[2])))
        self.feed.sort(key=lambda x:(x[0],x[1]))
        if not self.feed: raise ValueError("no observations in the selected range")

    def fill(self, price, side):
        result=price+side*(self.config.spread/2+self.config.slippage)
        if result<=0: raise ValueError("execution cost exceeds price")
        return result

    def observe(self, stamp, price):
        self.price=price
        for mode,target in self.pending.items():
            position=self.positions[mode]
            current=position["direction"] if position else 0
            if target==current: continue
            if position:
                exit_price=self.fill(price,-current)
                pnl=(exit_price-position["entry_price"])*current*self.config.quantity-2*self.config.commission
                self.trades.append(dict(position,exit_time=stamp,exit_price=exit_price,net_profit=pnl))
                self.positions[mode]=None
            if target:
                self.positions[mode]=dict(strategy=mode,direction=target,entry_time=stamp,entry_price=self.fill(price,target))

    def close_bar(self, bar):
        self.bars.append(asdict(bar))
        self.bars=self.bars[-1000:]
        event=self.detector.on_bar(bar)
        if event: self.events.append(asdict(event))
        for mode,strategy in self.strategies.items():
            self.pending[mode]=strategy.on_bar(bar)

    def step(self):
        if self.cursor>=len(self.feed): return self.state()
        stamp=self.feed[self.cursor][0]
        while self.cursor<len(self.feed) and self.feed[self.cursor][0]==stamp:
            _,_,kind,value=self.feed[self.cursor]
            self.cursor+=1
            self.clock=stamp
            if kind=="close":
                self.price=value.close
                self.partial=None
                self.close_bar(value)
            elif kind=="price":
                self.observe(stamp,value)
                self.partial=dict(time=stamp,open=value,high=value,low=value,close=value)
            else:
                source,price=value
                if self.partial and source>self.partial["time"]:
                    self.close_bar(Candle(**self.partial))
                    self.partial=None
                if self.partial is None:
                    self.partial=dict(time=source,open=price,high=price,low=price,close=price)
                elif source==self.partial["time"]:
                    self.partial.update(high=max(self.partial["high"],price),low=min(self.partial["low"],price),close=price)
                else:
                    continue
                self.observe(stamp,price)
        return self.state()

    def state(self):
        opened=[]
        for p in self.positions.values():
            if p:
                pnl=(self.fill(self.price,-p["direction"])-p["entry_price"])*p["direction"]*self.config.quantity-2*self.config.commission
                opened.append(dict(p,unrealized=pnl))
        return dict(clock=self.clock,price=self.price,mode=self.mode,
                    candles=self.bars[-1000:],partial=self.partial,events=self.events[-240:],
                    open_trades=opened,closed_trades=self.trades,
                    finished=self.cursor>=len(self.feed),
                    next_delay=max(0,self.feed[self.cursor][0]-self.clock) if self.cursor<len(self.feed) else None)
