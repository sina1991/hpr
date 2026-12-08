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
        self.positions["limit"]=None
        self.orders={}
        self.order_history=[]
        self.reward=reward
        self.wait=wait
        self.sequence=0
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

    def new_order(self, mode, direction, kind, entry, sl, tp, signal, expires=None):
        self.sequence+=1
        return dict(id=self.sequence,strategy=mode,direction=direction,type=kind,
                    requested_price=entry,sl=sl,tp=tp,created_at=self.clock,
                    signal_time=signal,expires_at=expires,status="pending")

    def finish_order(self, mode, status):
        order=self.orders.pop(mode,None)
        if order:
            self.order_history.append(dict(order,status=status,resolved_at=self.clock))

    def open_trade(self, mode, order, stamp, price):
        d=order["direction"]
        entry=self.fill(price,d)
        if order["type"]=="limit" and (entry-order["requested_price"])*d>1e-9:
            return
        self.positions[mode]=dict(order, status="open",entry_time=stamp,entry_price=entry,
                                  quantity=self.config.quantity)
        self.finish_order(mode,"filled")

    def close_trade(self, mode, stamp, price, reason):
        p=self.positions[mode]
        if not p: return
        exit_price=self.fill(price,-p["direction"])
        gross=(exit_price-p["entry_price"])*p["direction"]*self.config.quantity
        self.trades.append(dict(p,status="closed",exit_time=stamp,exit_price=exit_price,
                                gross_profit=gross,commission=2*self.config.commission,
                                net_profit=gross-2*self.config.commission,reason=reason))
        self.positions[mode]=None

    def manual_close(self, mode):
        if mode not in self.positions or not self.positions[mode] or self.price is None:
            raise ValueError("no open position")
        self.close_trade(mode,self.clock,self.price,"manual")
        if mode in self.strategies:
            self.strategies[mode].target=0
            self.strategies[mode].pending=None
            self.pending[mode]=0
        self.finish_order(mode,"cancelled")
        return self.state()

    def cancel(self, mode):
        if mode not in self.orders: raise ValueError("no pending order")
        self.finish_order(mode,"cancelled")
        if mode in self.strategies:
            self.strategies[mode].target=0
            self.pending[mode]=0
        return self.state()

    def observe(self, stamp, price):
        self.price=price
        for mode,target in self.pending.items():
            position=self.positions[mode]
            current=position["direction"] if position else 0
            if target==current: continue
            if position:
                self.close_trade(mode,stamp,price,position.get("exit_signal","signal"))
            if target and mode in self.orders:
                self.open_trade(mode,self.orders[mode],stamp,price)
        self.observe_limit(stamp,price)

    def observe_limit(self, stamp, price):
        # Limit strategy: observed executable price only, not inferred intrabar fills.
        order=self.orders.get("limit")
        if order:
            d=order["direction"]
            if stamp>order["expires_at"]:
                self.finish_order("limit","expired")
            elif (price-order["sl"])*d<=0:
                self.finish_order("limit","invalidated")
            elif (self.fill(price,d)-order["requested_price"])*d<=0:
                self.open_trade("limit",order,stamp,price)
        p=self.positions["limit"]
        if p:
            d=p["direction"]
            if (price-p["sl"])*d<=0: self.close_trade("limit",stamp,price,"SL")
            elif (price-p["tp"])*d>=0: self.close_trade("limit",stamp,price,"TP")

    def close_bar(self, bar):
        self.bars.append(asdict(bar))
        event=self.detector.on_bar(bar)
        if event: self.events.append(asdict(event))
        for mode,strategy in self.strategies.items():
            old=self.pending[mode]
            target=strategy.on_bar(bar)
            self.pending[mode]=target
            if target and not old:
                setup=strategy.setup
                self.orders[mode]=self.new_order(mode,target,"market",bar.close,strategy.stop,strategy.goal,setup.confirmed_at)
            elif old and not target and not self.positions[mode]:
                self.finish_order(mode,"cancelled")
            elif old and not target and self.positions[mode]:
                p=self.positions[mode]
                p["exit_signal"]="SL" if (bar.close-p["sl"])*old<=0 else "TP"
        if event and event.qualified and not self.positions["limit"] and "limit" not in self.orders:
            d=1 if event.direction=="bull" else -1
            entry=event.gap_high if d==1 else event.gap_low
            sl=event.gap_low if d==1 else event.gap_high
            tp=entry+d*abs(entry-sl)*self.reward
            self.orders["limit"]=self.new_order("limit",d,"limit",entry,sl,tp,event.confirmed_at,self.clock+self.wait*60)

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
                self.observe_limit(stamp,value.close)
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
                    open_trades=opened,closed_trades=self.trades,pending_orders=list(self.orders.values()),
                    order_history=self.order_history,waiting_setups=[dict(strategy=m,**asdict(s.pending)) for m,s in self.strategies.items() if s.pending],
                    totals={m:dict(realized=sum(t["net_profit"] for t in self.trades if t["strategy"]==m),
                                   unrealized=sum(t["unrealized"] for t in opened if t["strategy"]==m),
                                   closed=sum(t["strategy"]==m for t in self.trades),
                                   open=sum(t["strategy"]==m for t in opened)) for m in self.positions},
                    finished=self.cursor>=len(self.feed),
                    next_delay=max(0,self.feed[self.cursor][0]-self.clock) if self.cursor<len(self.feed) else None)
