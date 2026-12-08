"""Bounded, causal replay. Historical OHLC is revealed only at its close."""
from dataclasses import asdict
import math
import logging
from collections import defaultdict
import sqlite3
from contextlib import closing
from .engine import Config, Candle
from .spike import SpikeConfig, SpikeDetector
from .spike_strategy import EntryConfig
from .risk import FixedRisk, RiskRejected, RiskSettings, decimal
from ..storage import Store

# New strategies use resting limit orders unless explicitly registered as market.
STRATEGIES={"immediate": "market", "pullback": "limit"}
logger=logging.getLogger(__name__)

def covered_samples(db, start, end):
    """Require a real observation in each 10s bucket of the source minute."""
    grouped = defaultdict(list)
    try:
        rows = db.execute(
            "SELECT observed_at,source_time,price FROM price_samples "
            "WHERE observed_at>=? AND observed_at<? ORDER BY observed_at", (start,end))
    except sqlite3.OperationalError as error:
        if "no such table: price_samples" not in str(error):
            raise
        return {}
    for stamp, minute, price in rows:
        if minute % 60 == 0 and minute <= stamp < minute+60:
            grouped[minute].append((stamp,price))
    return {minute: points for minute, points in grouped.items()
            if len({(stamp-minute)//10 for stamp,_ in points}) == 6}


def candle_feed(bar, points=()):
    close_kind = "hybrid_close" if points else "close"
    yield bar.time, 1, "price", bar.open
    for stamp, price in points:
        yield stamp, 2, "hybrid_price", price
    yield bar.time+60, 0, close_kind, bar


class Replay:
    def __init__(self, path, start, end, config=Config(), detector=SpikeConfig(),
                 mode="m1", wait=10, reward=2, enabled=("immediate","pullback"), sl_buffer=.01,
                 *, tp_price=None, sl_price=None, risk_settings=RiskSettings()):
        if start < 0 or end < start or end-start > 7*86400:
            raise ValueError("replay range must be at most seven days")
        self.initialize(start,config,detector,mode,wait,reward,enabled,sl_buffer,
                        tp_price=tp_price,sl_price=sl_price,risk_settings=risk_settings)
        with closing(Store(path,read_only=True).connect()) as db:
            db.execute("BEGIN")
            self.bars=[dict(r) for r in db.execute("SELECT time,open,high,low,close FROM candles WHERE is_open=0 AND time+60<=? ORDER BY time DESC LIMIT 120",(start,))][::-1]
            rows=db.execute("SELECT time,open,high,low,close FROM candles WHERE is_open=0 AND time>=? AND time+60<=? ORDER BY time",(start,end)).fetchall()
            if mode in ("m1","hybrid"):
                samples=covered_samples(db,start,end) if mode=="hybrid" else {}
                for r in rows:
                    b=Candle(*r)
                    self.feed.extend(candle_feed(b,samples.get(b.time,())))
            else:
                # Sample mode builds observed OHLC from sampled prices only.
                for r in db.execute("SELECT observed_at,source_time,price FROM price_samples WHERE observed_at>=? AND observed_at<=? ORDER BY observed_at",(start,end)):
                    self.feed.append((r[0],1,"sample",(r[1],r[2])))
        self.feed.sort(key=lambda x:(x[0],x[1]))
        if not self.feed: raise ValueError("no observations in the selected range")

    def initialize(self,start,config,detector,mode,wait,reward,enabled,sl_buffer,
                   *, tp_price=None, sl_price=None, risk_settings=RiskSettings()):
        if mode not in ("m1","samples","hybrid"):
            raise ValueError("invalid replay mode")
        EntryConfig("immediate",wait,reward)
        if not enabled or set(enabled)-STRATEGIES.keys() or not math.isfinite(sl_buffer) or sl_buffer<0:
            raise ValueError("invalid strategies or SL buffer")
        for name,price in (("TP",tp_price),("SL",sl_price)):
            if price is not None and (not math.isfinite(price) or price<=0):
                raise ValueError(f"{name} price must be positive and finite")
        self.exit_overrides={"tp_price":tp_price,"sl_price":sl_price}
        self.has_manual_exit=tp_price is not None or sl_price is not None
        self.risk=FixedRisk(risk_settings,config)
        self.sl_buffer=sl_buffer
        self.mode=mode
        self.config=config
        self.detector=SpikeDetector(detector)
        self.positions={m:None for m in dict.fromkeys(enabled)}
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
        self.coverage={"sample_minutes":0,"m1_minutes":0}
    def fill(self, price, side):
        result=float(decimal(price)+side*self.risk.side_cost)
        if result<=0: raise ValueError("execution cost exceeds price")
        return result

    def new_order(self, mode, direction, kind, entry, sl, tp, signal, expires=None):
        self.sequence+=1
        return dict(id=self.sequence,trade_ref=f"{mode[0].upper()}-{self.sequence:03d}",strategy=mode,direction=direction,type=kind,symbol="XAUUSD",
                    requested_price=entry,sl=sl,tp=tp,created_at=self.clock,
                    signal_time=signal,expires_at=expires,status="pending")

    def finish_order(self, mode, status, *, rejection=None):
        order=self.orders.pop(mode,None)
        if order:
            result=dict(order,status=status,resolved_at=self.clock)
            if rejection:
                result["rejection"]=rejection
                logger.warning("Simulation order rejected: %s",result)
            self.order_history.append(result)

    def open_trade(self, mode, order, stamp, entry, *, evidence="observed"):
        d=order["direction"]
        if order["type"]=="limit" and (entry-order["requested_price"])*d>1e-9:
            return
        manual_tp=self.exit_overrides["tp_price"]
        if manual_tp is not None and not self.valid_bracket(d,entry,order["sl"],manual_tp):
            self.finish_order(mode,"rejected",rejection="levels_at_fill")
            return
        try:
            plan=self.risk.plan(d,entry,order["sl"],self.reward,manual_tp=manual_tp,
                                lot_cap=order["lot_size"])
        except RiskRejected as exc:
            self.finish_order(mode,"rejected",rejection=str(exc))
            return
        executed=dict(order,**asdict(plan))
        self.positions[mode]=dict(executed,status="open",entry_time=stamp,entry_price=entry,
                                  entry_evidence=evidence,side="long" if d==1 else "short")
        self.orders[mode]=executed
        self.finish_order(mode,"filled")
        logger.info("Simulation position opened: %s",self.positions[mode])

    def marked_pnl(self, position, price, stamp):
        exit_price=self.fill(price,-position["direction"])
        return (exit_price,*self.risk.pnl(position["direction"],position["entry_price"],exit_price,
                                        position["lot_size"],position["entry_time"],stamp))

    def close_trade(self, mode, stamp, price, reason, *, evidence="observed", ambiguous=False):
        p=self.positions[mode]
        if not p: return
        exit_price,gross,commission,swap,net=self.marked_pnl(p,price,stamp)
        trade=dict(p,status="closed",exit_time=stamp,exit_price=exit_price,
                   duration_seconds=stamp-p["entry_time"],gross_profit=gross,
                   commission=commission,swap=swap,net_profit=net,reason=reason,
                   realized_loss_usd=max(0,-net),realized_loss_over_budget=-net>p["risk_usd"],
                   exit_evidence=evidence,exit_ambiguous=ambiguous)
        self.trades.append(trade)
        self.positions[mode]=None
        logger.info("Simulation position closed: %s",trade)

    def manual_close(self, mode):
        if mode not in self.positions or not self.positions[mode] or self.price is None:
            raise ValueError("no open position")
        self.close_trade(mode,self.clock,self.price,"manual")
        self.finish_order(mode,"cancelled")
        return self.state()

    def cancel(self, mode):
        if mode not in self.orders: raise ValueError("no pending order")
        self.finish_order(mode,"cancelled")
        return self.state()

    def observe(self, stamp, price, *, evidence="observed"):
        self.price=price
        for mode in self.positions:
            order=self.orders.get(mode)
            if order:
                d=order["direction"]
                if order["expires_at"] is not None and stamp>order["expires_at"]:
                    self.finish_order(mode,"expired")
                elif (price-order["sl"])*d<=0:
                    self.finish_order(mode,"invalidated")
                else:
                    try:
                        entry=self.fill(price,d)
                    except ValueError:
                        self.finish_order(mode,"rejected",rejection="invalid_entry_fill")
                    else:
                        if order["type"]=="market" or (entry-order["requested_price"])*d<=0:
                            self.open_trade(mode,order,stamp,entry,evidence=evidence)
            p=self.positions[mode]
            if p:
                d=p["direction"]
                if (price-p["sl"])*d<=0: self.close_trade(mode,stamp,price,"SL",evidence=evidence)
                elif (price-p["tp"])*d>=0: self.close_trade(mode,stamp,price,"TP",evidence=evidence)

    def observe_m1_close(self, bar):
        """Resolve OHLC bracket and resting-limit touches without inventing timestamps."""
        stamp=bar.time+60
        for mode,p in self.positions.items():
            if not p or p["entry_time"]>bar.time:
                continue
            long=p["direction"]==1
            stop=bar.low<=p["sl"] if long else bar.high>=p["sl"]
            target=bar.high>=p["tp"] if long else bar.low<=p["tp"]
            if stop or target:
                # OHLC has no touch order. Use the adverse outcome and record it.
                self.close_trade(mode,stamp,p["sl"] if stop else p["tp"],
                                 "SL" if stop else "TP",
                                 evidence="m1_range",ambiguous=stop and target)
        for mode,order in list(self.orders.items()):
            if (order["type"]!="limit" or order["created_at"]>bar.time
                    or stamp>order["expires_at"] or self.positions[mode]):
                continue
            d=order["direction"]
            extreme=bar.low if d==1 else bar.high
            limit=order["requested_price"]
            if (decimal(extreme)+d*self.risk.side_cost-decimal(limit))*d>0:
                continue
            # Infer only a touch at the limit, not a better price at the wick.
            self.open_trade(mode,order,stamp,limit,evidence="m1_range")
            if self.positions[mode] and (extreme-order["sl"])*d<=0:
                self.close_trade(mode,stamp,order["sl"],"SL",evidence="m1_range",
                                 ambiguous=(bar.high>=order["tp"] if d==1 else bar.low<=order["tp"]))
            # A target wick alone cannot prove TP was touched after the entry.
        self.observe(stamp,bar.close)

    @staticmethod
    def valid_bracket(direction,entry,sl,tp):
        return sl>0 and tp>0 and (entry-sl)*direction>0 and (tp-entry)*direction>0

    def close_bar(self, bar):
        self.bars.append(asdict(bar))
        event=self.detector.on_bar(bar)
        if event: self.events.append(asdict(event))
        if not event or not event.qualified: return
        d=1 if event.direction=="bull" else -1
        c1_edge=event.c1_low if d==1 else event.c1_high
        auto_sl=float(decimal(c1_edge)-d*decimal(self.sl_buffer))
        manual_sl=self.exit_overrides["sl_price"]
        manual_tp=self.exit_overrides["tp_price"]
        sl=auto_sl if manual_sl is None else manual_sl
        for mode in self.positions:
            if self.positions[mode] or mode in self.orders:
                continue
            kind=STRATEGIES[mode]
            entry=(event.gap_high if d==1 else event.gap_low) if kind=="limit" else bar.close
            target=entry+d*abs(entry-sl)*self.reward if manual_tp is None else manual_tp
            expires=self.clock+self.wait*60 if kind=="limit" else None
            order=self.new_order(mode,d,kind,entry,sl,target,event.confirmed_at,expires)
            self.orders[mode]=order
            if self.has_manual_exit and not self.valid_bracket(d,entry,sl,target):
                self.finish_order(mode,"rejected",rejection="levels_at_signal")
                continue
            try:
                expected_entry=entry if kind=="limit" else self.fill(entry,d)
                if kind=="limit" and not self.risk.on_tick(decimal(entry)):
                    raise RiskRejected("limit_off_tick")
                plan=self.risk.plan(d,expected_entry,sl,self.reward,manual_tp=manual_tp)
            except ValueError as exc:
                self.finish_order(mode,"rejected",rejection=str(exc))
                continue
            order.update(asdict(plan),expected_entry_price=expected_entry,planned_lot_size=plan.lot_size)

    def step(self):
        if self.cursor>=len(self.feed): return self.state()
        stamp=self.feed[self.cursor][0]
        while self.cursor<len(self.feed) and self.feed[self.cursor][0]==stamp:
            _,_,kind,value=self.feed[self.cursor]
            self.cursor+=1
            self.clock=stamp
            if kind!="sample":
                self.apply_candle_event(stamp,kind,value)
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
                self.observe(stamp,price,evidence="sample_10s")
        return self.state()

    def apply_candle_event(self, stamp, kind, value):
        self.clock=stamp
        if kind in ("close","hybrid_close"):
            self.partial=None
            if kind=="close":
                self.observe_m1_close(value)
            else:
                self.observe(stamp,value.close)
            self.coverage["m1_minutes" if kind=="close" else "sample_minutes"]+=1
            self.close_bar(value)
        elif kind=="price":
            self.observe(stamp,value)
            self.partial=dict(time=stamp,open=value,high=value,low=value,close=value)
        elif kind=="hybrid_price":
            self.observe(stamp,value,evidence="sample_10s")
            self.partial.update(high=max(self.partial["high"],value),
                                low=min(self.partial["low"],value),close=value)

    def state(self):
        opened=[]
        for p in self.positions.values():
            if p:
                _,_,_,_,pnl=self.marked_pnl(p,self.price,self.clock)
                opened.append(dict(p,unrealized=pnl))
        return dict(clock=self.clock,price=self.price,mode=self.mode,coverage=dict(self.coverage),exit_overrides=self.exit_overrides,risk_settings=asdict(self.risk.settings),
                    candles=self.bars[-1000:],partial=self.partial,events=self.events[-240:],
                    open_trades=opened,closed_trades=self.trades,pending_orders=list(self.orders.values()),
                    order_history=self.order_history,waiting_setups=[],
                    totals={m:dict(realized=sum(t["net_profit"] for t in self.trades if t["strategy"]==m),
                                   unrealized=sum(t["unrealized"] for t in opened if t["strategy"]==m),
                                   closed=sum(t["strategy"]==m for t in self.trades),
                                   open=sum(t["strategy"]==m for t in opened)) for m in self.positions},
                    finished=self.cursor>=len(self.feed),
                    next_delay=max(0,self.feed[self.cursor][0]-self.clock) if self.cursor<len(self.feed) else None)


def run_spike(bars, config, detector, mode, wait=10, reward=2, sl_buffer=.01, liquidate=True, *, samples=None, tp_price=None, sl_price=None, risk_settings=RiskSettings()):
    """Batch and replay share observed-price order execution."""
    import hashlib, struct
    if not bars: raise ValueError("no closed candles in selected range")
    r=Replay.__new__(Replay)
    r.initialize(bars[0].time,config,detector,"m1",wait,reward,(mode,),sl_buffer,
                 tp_price=tp_price,sl_price=sl_price,risk_settings=risk_settings)
    samples=samples or {}
    covered=0
    equity=[]; digest=hashlib.sha256(); gaps=missing=0; previous=None
    peak=config.capital; dd=dd_pct=0; realized=0; counted=0
    for b in bars:
        if previous is not None and b.time>previous+60:
            gaps+=1; missing+=(b.time-previous)//60-1
        previous=b.time
        digest.update(struct.pack(">qdddd",b.time,b.open,b.high,b.low,b.close))
        points=samples.get(b.time,())
        covered+=bool(points)
        for stamp,price in points:
            digest.update(struct.pack(">qd",stamp,price))
        for stamp,_,kind,value in candle_feed(b,points):
            r.apply_candle_event(stamp,kind,value)
        p=r.positions[mode]
        realized+=sum(t["net_profit"] for t in r.trades[counted:]); counted=len(r.trades)
        value=config.capital+realized
        if p: value+=r.marked_pnl(p,b.close,r.clock)[-1]
        peak=max(peak,value); dd=max(dd,peak-value); dd_pct=max(dd_pct,(peak-value)/peak*100)
        equity.append(dict(time=r.clock,equity=value))
    if liquidate:
        r.close_trade(mode,r.clock,bars[-1].close,"end_of_data")
    wins=[t["net_profit"] for t in r.trades if t["net_profit"]>0]
    losses=[t["net_profit"] for t in r.trades if t["net_profit"]<0]
    final=equity[-1]["equity"]; count=len(r.trades)
    return dict(config=asdict(config),exit_overrides=r.exit_overrides,risk_settings=asdict(r.risk.settings),data=dict(candles=len(bars), sample_minutes=covered, m1_minutes=len(bars)-covered, first_time=bars[0].time,last_time=bars[-1].time,gaps=gaps,absent_minutes=missing,sha256=digest.hexdigest()),
        metrics=dict(signals=r.sequence,trades=count,net_profit=final-config.capital,final_equity=final,win_rate=100*len(wins)/count if count else 0,profit_factor=sum(wins)/-sum(losses) if losses else None,max_drawdown=dd,max_drawdown_pct=dd_pct,average_duration_seconds=sum(t["duration_seconds"] for t in r.trades)/count if count else None),
        trades=r.trades,equity_curve=equity,open_position=r.positions[mode],pending_orders=list(r.orders.values()),order_history=r.order_history)
