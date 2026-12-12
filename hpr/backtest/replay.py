"""Bounded, causal replay. Historical OHLC is revealed only at its close."""
from dataclasses import asdict
import math
from collections import defaultdict
import sqlite3
from contextlib import closing
from .engine import Config, Candle
from .spike import SpikeConfig, combine_strategy_events
from ..storage import Store

# New strategies use resting limit orders unless explicitly registered as market.
from ..strategy_settings import FIXED_STOP_STRATEGY, RANGE_BREAKOUT_STRATEGY, STRATEGY_FIELDS, StrategySettings
STRATEGIES={"immediate": "market", "pullback": "limit", FIXED_STOP_STRATEGY: "market", RANGE_BREAKOUT_STRATEGY: "market"}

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
                 *, tp_price=None, sl_price=None, pip_size=.01, stop_pips=25, strategy_settings=None):
        if start < 0 or end < start or end-start > 7*86400:
            raise ValueError("replay range must be at most seven days")
        self.initialize(start,config,detector,mode,wait,reward,enabled,sl_buffer,
                        tp_price=tp_price,sl_price=sl_price,pip_size=pip_size,
                        stop_pips=stop_pips,strategy_settings=strategy_settings)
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
                try:
                    observations = db.execute(
                        "SELECT observed_at,source_time,price FROM price_samples "
                        "WHERE observed_at>=? AND observed_at<=? ORDER BY observed_at", (start,end))
                except sqlite3.OperationalError as exc:
                    if "no such table: price_samples" not in str(exc):
                        raise
                    raise ValueError("10-second samples are unavailable; choose Hybrid or M1") from exc
                for stamp, minute, price in observations:
                    self.feed.append((stamp,1,"sample",(minute,price)))
                if not self.feed:
                    raise ValueError("No 10-second samples in the selected range; choose Hybrid or M1")
        self.feed.sort(key=lambda x:(x[0],x[1]))
        if not self.feed: raise ValueError("no observations in the selected range")

    def initialize(self,start,config,detector,mode,wait,reward,enabled,sl_buffer,
                   *, tp_price=None, sl_price=None, pip_size=.01, stop_pips=25, strategy_settings=None):
        if mode not in ("m1","samples","hybrid"):
            raise ValueError("invalid replay mode")
        if not enabled or set(enabled)-STRATEGIES.keys():
            raise ValueError("invalid strategies")
        if RANGE_BREAKOUT_STRATEGY in enabled and mode=="samples":
            raise ValueError("Range Breakout requires M1 or Hybrid to use the actual candle open")
        default = StrategySettings(wait=wait, reward=reward, sl_buffer=sl_buffer,
                                   tp_price=tp_price, sl_price=sl_price,
                                   pip_size=pip_size, stop_pips=stop_pips,
                                   min_gap=detector.min_gap, body=detector.min_body_ratio,
                                   location=detector.min_close_location, **asdict(config))
        self.strategy_settings = {name: (strategy_settings or {}).get(name, default) for name in enabled}
        distance = self.strategy_settings.get(FIXED_STOP_STRATEGY, default).fixed_distance
        if not math.isfinite(distance) or distance <= 0:
            raise ValueError("stop distance must be positive and finite")
        self.exit_overrides={"tp_price":tp_price,"sl_price":sl_price}
        self.mode=mode
        self.configs = {name: settings.execution_config() for name, settings in self.strategy_settings.items()}
        self.detectors = {name: settings.signal_detector(name)
                          for name, settings in self.strategy_settings.items()}
        self.positions={m:None for m in dict.fromkeys(enabled)}
        self.orders={}
        self.order_history=[]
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
    def fill(self, mode, price, side):
        config = self.configs[mode]
        result=price+side*(config.spread/2+config.slippage)
        if result<=0: raise ValueError("execution cost exceeds price")
        return result

    def new_order(self, mode, direction, kind, entry, sl, tp, signal, expires=None):
        self.sequence+=1
        return dict(id=self.sequence,trade_ref=f"{mode[0].upper()}-{self.sequence:03d}",strategy=mode,direction=direction,type=kind,
                    requested_price=entry,sl=sl,tp=tp,created_at=self.clock,
                    signal_time=signal,expires_at=expires,status="pending")

    def finish_order(self, mode, status, *, rejection=None):
        order=self.orders.pop(mode,None)
        if order:
            result=dict(order,status=status,resolved_at=self.clock)
            if rejection:
                result["rejection"]=rejection
            self.order_history.append(result)

    def open_trade(self, mode, order, stamp, price, *, evidence="observed"):
        d=order["direction"]
        entry=self.fill(mode,price,d)
        if order["type"]=="limit" and (entry-order["requested_price"])*d>1e-9:
            return
        if mode == FIXED_STOP_STRATEGY:
            order["sl"], order["tp"] = self.fixed_bracket(self.strategy_settings[mode], d, entry)
        if mode == RANGE_BREAKOUT_STRATEGY:
            order["tp"] = entry + self.strategy_settings[mode].reward * (entry-order["sl"])
        validate = self.strategy_settings[mode].has_manual_exit or mode in (
            FIXED_STOP_STRATEGY, RANGE_BREAKOUT_STRATEGY)
        if validate and not self.valid_bracket(d,entry,order["sl"],order["tp"]):
            self.finish_order(mode,"rejected",rejection="levels_at_fill")
            return
        self.positions[mode]=dict(order, status="open",entry_time=stamp,entry_price=entry,entry_evidence=evidence,
                                  quantity=self.configs[mode].quantity,side="long" if d==1 else "short")
        self.finish_order(mode,"filled")

    def close_trade(self, mode, stamp, price, reason, *, evidence="observed", ambiguous=False):
        p=self.positions[mode]
        if not p: return
        exit_price=self.fill(mode,price,-p["direction"])
        gross=(exit_price-p["entry_price"])*p["direction"]*self.configs[mode].quantity
        self.trades.append(dict(p,status="closed",exit_time=stamp,exit_price=exit_price,
                                duration_seconds=stamp-p["entry_time"],gross_profit=gross,commission=2*self.configs[mode].commission,
                                net_profit=gross-2*self.configs[mode].commission,reason=reason,
                                exit_evidence=evidence,exit_ambiguous=ambiguous))
        self.positions[mode]=None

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

    def observe(self, stamp, price, *, evidence="observed", at_open=False):
        self.price=price
        for mode in self.positions:
            order=self.orders.get(mode)
            if order:
                d=order["direction"]
                if order["expires_at"] is not None and stamp>order["expires_at"]:
                    self.finish_order(mode,"expired")
                elif mode == RANGE_BREAKOUT_STRATEGY and not at_open:
                    continue
                elif mode != FIXED_STOP_STRATEGY and (price-order["sl"])*d<=0:
                    self.finish_order(mode,"invalidated")
                elif order["type"]=="market" or (self.fill(mode,price,d)-order["requested_price"])*d<=0:
                    self.open_trade(mode,order,stamp,price,evidence=evidence)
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
            if (self.fill(mode,extreme,d)-limit)*d>0:
                continue
            # Infer only a touch at the limit, not a better price at the wick.
            cost=self.configs[mode].spread/2+self.configs[mode].slippage
            self.open_trade(mode,order,stamp,limit-d*cost,evidence="m1_range")
            if self.positions[mode] and (extreme-order["sl"])*d<=0:
                self.close_trade(mode,stamp,order["sl"],"SL",evidence="m1_range",
                                 ambiguous=(bar.high>=order["tp"] if d==1 else bar.low<=order["tp"]))
            # A target wick alone cannot prove TP was touched after the entry.
        self.observe(stamp,bar.close)

    @staticmethod
    def valid_bracket(direction,entry,sl,tp):
        return sl>0 and math.isfinite(tp) and tp>0 and (entry-sl)*direction>0 and (tp-entry)*direction>0

    def fixed_bracket(self, settings, direction, entry):
        distance = settings.fixed_distance
        stop = entry - direction * distance
        target = settings.tp_price
        if target is None:
            target = entry + direction * distance * settings.reward
        return stop, target

    def close_bar(self, bar):
        self.bars.append(asdict(bar))
        events = {}
        for mode, detector in self.detectors.items():
            event = detector.on_bar(bar)
            if event is None:
                continue
            events[mode] = [asdict(event)]
            if not event.qualified or self.positions[mode] or mode in self.orders:
                continue
            d = 1 if event.direction == "bull" else -1
            settings = self.strategy_settings[mode]
            kind=STRATEGIES[mode]
            if mode == RANGE_BREAKOUT_STRATEGY:
                sl = event.range_low if d == 1 else event.range_high
                self.orders[mode] = self.new_order(
                    mode, d, kind, bar.close, sl, None, event.confirmed_at, event.confirmed_at)
                continue
            entry=(event.gap_high if d==1 else event.gap_low) if kind=="limit" else bar.close
            if mode == FIXED_STOP_STRATEGY:
                sl, tp = self.fixed_bracket(self.strategy_settings[mode], d, entry)
            else:
                auto_sl = event.c1_low-settings.sl_buffer if d==1 else event.c1_high+settings.sl_buffer
                sl = auto_sl if settings.sl_price is None else settings.sl_price
                if not settings.has_manual_exit and (entry-sl)*d<=0:
                    continue
                tp = entry+d*abs(entry-sl)*settings.reward if settings.tp_price is None else settings.tp_price
            self.orders[mode]=self.new_order(mode,d,kind,entry,sl,tp,event.confirmed_at,self.clock+settings.wait*60 if kind=="limit" else None)
            if mode != FIXED_STOP_STRATEGY and settings.has_manual_exit and not self.valid_bracket(d,entry,sl,tp):
                self.finish_order(mode,"rejected",rejection="levels_at_signal")

        self.events.extend(combine_strategy_events(events))

    def step(self, advance_seconds=0):
        if self.cursor>=len(self.feed): return self.state()
        # Always process the next timestamp, including after a gap in observations.
        target=max(self.feed[self.cursor][0],self.clock+advance_seconds)
        while self.cursor<len(self.feed) and self.feed[self.cursor][0]<=target:
            stamp,_,kind,value=self.feed[self.cursor]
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
            self.observe(stamp,value,at_open=True)
            self.partial=dict(time=stamp,open=value,high=value,low=value,close=value)
        elif kind=="hybrid_price":
            self.observe(stamp,value,evidence="sample_10s")
            self.partial.update(high=max(self.partial["high"],value),
                                low=min(self.partial["low"],value),close=value)

    def state(self):
        opened=[]
        for mode,p in self.positions.items():
            if p:
                pnl=(self.fill(mode,self.price,-p["direction"])-p["entry_price"])*p["direction"]*self.configs[mode].quantity-2*self.configs[mode].commission
                opened.append(dict(p,unrealized=pnl))
        return dict(clock=self.clock,price=self.price,mode=self.mode,coverage=dict(self.coverage),exit_overrides=self.exit_overrides,
                    strategy_settings={name: settings.model_dump(include=STRATEGY_FIELDS[name])
                                       for name, settings in self.strategy_settings.items()},
                    candles=self.bars[-1000:],partial=self.partial,events=self.events[-240:],
                    open_trades=opened,closed_trades=self.trades,pending_orders=list(self.orders.values()),
                    order_history=self.order_history,waiting_setups=[],
                    totals={m:dict(realized=sum(t["net_profit"] for t in self.trades if t["strategy"]==m),
                                   unrealized=sum(t["unrealized"] for t in opened if t["strategy"]==m),
                                   closed=sum(t["strategy"]==m for t in self.trades),
                                   open=sum(t["strategy"]==m for t in opened)) for m in self.positions},
                    finished=self.cursor>=len(self.feed),
                    next_delay=max(0,self.feed[self.cursor][0]-self.clock) if self.cursor<len(self.feed) else None)


def run_spike(bars, config, detector, mode, wait=10, reward=2, sl_buffer=.01, liquidate=True, *, samples=None, tp_price=None, sl_price=None, pip_size=.01, stop_pips=25, strategy_settings=None):
    """Batch and replay share observed-price order execution."""
    import hashlib, struct
    if not bars: raise ValueError("no closed candles in selected range")
    r=Replay.__new__(Replay)
    r.initialize(bars[0].time,config,detector,"m1",wait,reward,(mode,),sl_buffer,
                 tp_price=tp_price,sl_price=sl_price,pip_size=pip_size,
                 stop_pips=stop_pips,strategy_settings=strategy_settings)
    config=r.configs[mode]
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
        if p: value+=(r.fill(mode,b.close,-p["direction"])-p["entry_price"])*p["direction"]*config.quantity-2*config.commission
        peak=max(peak,value); dd=max(dd,peak-value); dd_pct=max(dd_pct,(peak-value)/peak*100)
        equity.append(dict(time=r.clock,equity=value))
    if liquidate:
        r.close_trade(mode,r.clock,bars[-1].close,"end_of_data")
    wins=[t["net_profit"] for t in r.trades if t["net_profit"]>0]
    losses=[t["net_profit"] for t in r.trades if t["net_profit"]<0]
    final=equity[-1]["equity"]; count=len(r.trades)
    settings = r.strategy_settings[mode]
    return dict(config=asdict(config),exit_overrides=settings.model_dump(include={"sl_price", "tp_price"}),
        strategy_settings=settings.model_dump(include=STRATEGY_FIELDS[mode]),data=dict(candles=len(bars), sample_minutes=covered, m1_minutes=len(bars)-covered, first_time=bars[0].time,last_time=bars[-1].time,gaps=gaps,absent_minutes=missing,sha256=digest.hexdigest()),
        metrics=dict(signals=r.sequence,trades=count,net_profit=final-config.capital,final_equity=final,win_rate=100*len(wins)/count if count else 0,profit_factor=sum(wins)/-sum(losses) if losses else None,max_drawdown=dd,max_drawdown_pct=dd_pct,average_duration_seconds=sum(t["duration_seconds"] for t in r.trades)/count if count else None),
        trades=r.trades,equity_curve=equity,open_position=r.positions[mode],pending_orders=list(r.orders.values()),order_history=r.order_history)


def run_eurusd_chain(bars, samples):
    """Replay the paper chain on observed snapshots, without inferring intrabar prices."""
    from decimal import Decimal

    pip = Decimal("0.0001")
    targets = tuple(map(Decimal, ("16.66", "30.66", "43.50")))
    stops = tuple(map(Decimal, ("5", "2.5", "3")))
    balance = Decimal("30000")
    cycle = stage = step = 1
    pending = position = None
    trades = []
    previous = signal_after = None
    processed = 0
    status = "complete"
    visible = []

    for bar in bars:
        points = samples.get(bar.time)
        if not points or (previous is not None and bar.time != previous + 60):
            if previous is not None:
                status = "coverage_gap"
                break
            continue
        previous = bar.time
        processed += 1
        visible.append(asdict(bar))
        for stamp, raw in points:
            price = Decimal(str(raw))
            if position is None and pending is not None:
                direction, signal = pending
                position = (stamp, price, direction, signal)
                pending = None
                continue
            if position is None:
                continue
            entry_time, entry, direction, signal = position
            move = (price - entry) * direction / pip
            stop = stops[stage - 1] + step - 1
            if -stop < move < 1:
                continue
            reason = "TP" if move >= 1 else "SL"
            # Limit target fills at target. A crossed stop uses the observed price.
            fill = entry + pip * direction if reason == "TP" else price
            pnl = ((fill - entry) * direction / pip * targets[stage - 1]).quantize(Decimal(".01"))
            balance += pnl
            trades.append(dict(cycle=cycle, stage=stage, step=step, signal=signal,
                               side="BUY" if direction == 1 else "SELL",
                               entry_time=entry_time, exit_time=stamp, entry=float(entry),
                               exit=float(fill), tp=float(entry + pip * direction),
                               sl=float(entry - pip * direction * stop),
                               lots=float(targets[stage - 1] / 10),
                               reason=reason, pnl=float(pnl), balance=float(balance)))
            position = None
            if reason == "TP" and step < 6:
                step += 1
                position = (stamp, price, direction, signal)
            elif reason == "SL" and stage < 3:
                stage += 1
                step = 1
            else:
                cycle += 1
                stage = step = 1
            if position is None:
                signal_after = bar.time + 60
        body = Decimal(str(bar.close)) - Decimal(str(bar.open))
        if (position is None and pending is None and abs(body) >= 6 * pip
                and (signal_after is None or bar.time >= signal_after)):
            pending = (1 if body > 0 else -1, bar.time)

    active = None
    if position:
        stamp, price, direction, signal = position
        active = dict(entry_time=stamp, entry=float(price), side="BUY" if direction == 1 else "SELL",
                      signal=signal, tp=float(price + pip * direction),
                      sl=float(price - pip * direction * (stops[stage - 1] + step - 1)))
    return dict(initial_balance=30000, balance=float(balance), cycle=cycle, stage=stage,
                step=step, status=status if processed else "no_coverage",
                position=active, awaiting_entry=pending is not None, trades=trades, candles=visible)
