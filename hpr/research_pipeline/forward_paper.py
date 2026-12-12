"""Stage 10: chronological, daily delayed paper simulation, no broker connection."""
import csv
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from io import StringIO
import json
import logging
import threading
import time
from typing import Literal

import httpx
from pydantic import Field, model_validator

from .. import historical as legacy
from ..backtest import optimization as engine
from ..backtest.trend import Trend, allows
from ..backtest.engine import Candle
from ..backtest.range_breakout import RangeBreakoutDetector
from ..backtest.replay import Replay
from ..strategy_settings import StrategySettings
from .execution import date_bound, partition_quality
from .final_validation import ENGINE as FINAL_ENGINE, overlap
from .historical_data import cache_state, immutable_write, read_artifact, job_dir, HEX
from .oos import OOSInput, failure_reasons
from .store import PipelineError, NotFound, canonical, digest

STAGE="forward_paper"
ENGINE="forward-paper-1"
DAY=86400
DELAY=3600
LATE_LIMIT=48*3600
MODE=engine.MODE
LOG=logging.getLogger(__name__)


class PaperInput(OOSInput):
    mode: Literal["prospective","replay"]="prospective"
    start: date
    end_exclusive: date
    confirm_paper: bool=False
    csv_sha: str | None=None

    @model_validator(mode="after")
    def check(self):
        if not 1<=(self.end_exclusive-self.start).days<=93 or self.start<date(2000,1,1):
            raise ValueError("Choose 1–93 entire UTC days")
        if self.csv_sha is not None and not HEX.fullmatch(self.csv_sha):raise ValueError("Invalid CSV artifact")
        return self


def initial(capital):
    return dict(last=None,window=[],position=None,pending=None,sequence=0,realized=0.,equity=capital,peak=capital,dd=0.,dd_pct=0.,count=0,gaps=0,absent_minutes=0,signals=0)


class Portfolio:
    """Only consumes one closed candle at a time; state is checkpointed at day boundaries."""
    def __init__(self,cfg,params,state):
        self.cfg=cfg;self.params=params;self.s=json.loads(canonical(state))
        r=self.r=Replay.__new__(Replay)
        settings=StrategySettings(range_bars=params["range_bars"],reward=params["rr"],capital=cfg.capital,quantity=cfg.quantity,
                                  spread=cfg.spread,slippage=cfg.slippage,commission=cfg.commission,pip_size=cfg.pip_size,tick_size=cfg.tick_size)
        r.initialize(cfg.start,settings.execution_config(),settings.detector_config(),"m1",1,settings.reward,(MODE,),0,strategy_settings={MODE:settings})
        r.positions[MODE]=self.s["position"];r.sequence=self.s["sequence"]
        if self.s["pending"]:r.orders[MODE]=self.s["pending"]
        self.detector=RangeBreakoutDetector(params["range_bars"])
        self.detector.window.extend(Candle(**b) for b in self.s["window"])
        self.detector.last_time=self.s["last"]["time"] if self.s["last"] else None
        self.signals=[];self.counted=0
        rule = params.get("trend")
        self.trend = None
        if rule and rule["method"] != "A":
            self.trend = Trend(rule, self.s.setdefault("trend_state", {}))
        r.position_sizer=lambda mode,order,entry:engine.position_size(cfg,params,cfg.capital+sum_realized(),entry,order["sl"],order["direction"])
        def sum_realized():return self.s["realized"]+sum(t["net_profit"] for t in r.trades[self.counted:])

    def mark(self,b):
        r=self.r;s=self.s;cfg=self.cfg
        s["realized"]+=sum(t["net_profit"] for t in r.trades[self.counted:]);self.counted=len(r.trades)
        value=cfg.capital+s["realized"];p=r.positions[MODE]
        if p:value+=(r.fill(MODE,b.close,-p["direction"])-p["entry_price"])*p["direction"]*p["quantity"]-2*cfg.commission
        s["equity"]=value;s["peak"]=max(s["peak"],value)
        s["dd"]=max(s["dd"],s["peak"]-value);s["dd_pct"]=max(s["dd_pct"],100*(s["peak"]-value)/s["peak"])

    def step(self,b):
        r=self.r;s=self.s;cfg=self.cfg;params=self.params
        if s["last"] and b.time<=s["last"]["time"]:raise PipelineError("Paper candle order violation")
        if s["last"] and b.time!=s["last"]["time"]+60:
            s["gaps"]+=1;s["absent_minutes"]+=(b.time-s["last"]["time"])//60-1
        r.clock=b.time;r.observe(b.time,b.open,at_open=True)
        r.clock=b.time+60;r.observe_m1_close(b);self.mark(b)
        status = self.trend.step(b) if self.trend else None
        event=self.detector.on_bar(b)
        if event:
            height=(event.range_high-event.range_low)/cfg.pip_size
            distance=(b.close-event.range_high if event.direction=="bull" else event.range_low-b.close)/cfg.pip_size
            body=abs(b.close-b.open)/(b.high-b.low) if b.high>b.low else 0
            if engine.qualify([(0,event,height,distance,body)],cfg,params):
                s["signals"]+=1
                accepted=not r.positions[MODE] and MODE not in r.orders
                evidence = {}
                if self.trend:
                    rejected = accepted and not allows(self.trend.rule, event.direction, status)
                    evidence = dict(trend_status=status, trend_rejected=rejected)
                    accepted = accepted and not rejected
                if accepted:
                    direction=1 if event.direction=="bull" else -1
                    offset=cfg.tick_size*cfg.sl_buffer_ticks
                    stop=event.range_low-offset if direction==1 else event.range_high+offset
                    r.orders[MODE]=r.new_order(MODE,direction,"market",b.close,stop,None,event.confirmed_at,event.confirmed_at)
                    r.orders[MODE].update(range_start=event.range_start,range_low=event.range_low,range_high=event.range_high,signal_bar_time=event.third_time)
                self.signals.append(dict(**asdict(event),**evidence,accepted=accepted,order_id=r.sequence if accepted else None))
        s["last"]=asdict(b);s["count"]+=1

    def settle(self):
        if self.s["last"]:
            b=Candle(**self.s["last"]);self.r.clock=b.time+60
            if self.r.positions[MODE]:self.r.close_trade(MODE,self.r.clock,b.close,"end_of_data")
            self.r.finish_order(MODE,"cancelled",rejection="end_of_data")
            self.mark(b)

    def checkpoint(self):
        self.s.update(window=[asdict(b) for b in self.detector.window],position=self.r.positions[MODE],pending=self.r.orders.get(MODE),sequence=self.r.sequence)
        return dict(state=self.s,trades=self.r.trades,orders=self.r.order_history,signals=self.signals)


def metrics(state,trades,orders,capital):
    wins=[t["net_profit"] for t in trades if t["net_profit"]>0];losses=[t["net_profit"] for t in trades if t["net_profit"]<0]
    n=len(trades)
    return dict(signals=state["signals"],orders=state["sequence"],trades=n,wins=len(wins),losses=len(losses),net_profit=state["realized"],
                final_equity=state["equity"],realized_balance=capital+state["realized"],return_pct=100*(state["equity"]-capital)/capital,
                gross_profit=sum(wins),gross_loss=-sum(losses),profit_factor=sum(wins)/-sum(losses) if losses else None,
                win_rate=100*len(wins)/n if n else 0,expectancy=state["realized"]/n if n else None,max_drawdown=state["dd"],max_drawdown_pct=state["dd_pct"],
                commission=sum(t["commission"] for t in trades),ambiguous_exits=sum(t["exit_ambiguous"] for t in trades),
                end_of_data_exits=sum(t["reason"]=="end_of_data" for t in trades),
                sizing_rejections=sum(o.get("rejection") in ("insufficient_risk_budget","below_minimum_lot") for o in orders))


class ForwardPaper:
    def __init__(self,root,store,validation,history):
        self.root=root;self.store=store;self.validation=validation;self.history=history
        with store.tx() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS paper_days(
             run_id TEXT NOT NULL REFERENCES runs(id),day INTEGER NOT NULL,payload TEXT NOT NULL,sha256 TEXT NOT NULL,
             PRIMARY KEY(run_id,day))""")
            db.execute("""CREATE TABLE IF NOT EXISTS paper_claims(
             run_id TEXT PRIMARY KEY REFERENCES runs(id),owner TEXT NOT NULL,symbol TEXT NOT NULL,
             start_utc INTEGER NOT NULL,end_exclusive_utc INTEGER NOT NULL,registered_at INTEGER NOT NULL)""")

    def now(self):return int(time.time())
    def today(self):return datetime.fromtimestamp(self.now(),timezone.utc).date()

    def received(self,owner,job,verify=False):
        items=self.store.incoming(owner,job,STAGE)
        if len(items)!=1:raise PipelineError("Send a passed Final Validation package first")
        p=items[0];v=p["payload"]
        if (p["type"],p["stage"],p["engine_version"],p["decision"])!=("validation_result","final_validation",FINAL_ENGINE,"passed") or v["validation_result_version"]!=1 or v["holdout_status"]!="evaluated" or v["evaluation"]!="single_frozen_candidate_holdout":raise PipelineError("Unsupported final validation package")
        if verify:self.validation.verify_package(owner,job,p)
        reference=v["dataset"];d=self.store.package(owner,job,reference["package_id"])
        ex=self.store.package(owner,job,v["execution_package_id"])
        if d["sha256"]!=reference["package_sha256"] or ex["sha256"]!=v["execution_package_sha256"]:raise PipelineError("Paper ancestry mismatch")
        cutoff=max(date_bound(x["end_exclusive"]) for x in d["payload"]["partitions"].values())
        cfg=engine.OptimizationConfig.model_validate(v["holdout_config"])
        if dict(enumerate(cfg.scenarios(),1)).get(v["nominated_id"])!=v["nominated_parameters"] or cfg.validation_start is not None:raise PipelineError("Frozen candidate mismatch")
        return p,ex,cfg,cutoff

    def preview(self,owner,job):
        p,ex,cfg,cutoff=self.received(owner,job)
        v=p["payload"];today=self.today();earliest=datetime.fromtimestamp(cutoff,timezone.utc).date()
        start=max(earliest,today+timedelta(days=1));replay_end=min(today,earliest+timedelta(days=30))
        mode="replay" if v["dataset"]["source"]=="csv" else "prospective"
        a,b=(earliest,replay_end) if mode=="replay" and earliest<replay_end else (start,start+timedelta(days=30))
        return dict(nominated_id=v["nominated_id"],parameters=v["nominated_parameters"],dataset=v["dataset"],config=cfg.model_dump(),earliest=earliest.isoformat(),
                    today=today.isoformat(),prospective_start=start.isoformat(),replay_end=replay_end.isoformat(),prospective_supported=v["dataset"]["source"]!="csv",
                    defaults=PaperInput(start=a,end_exclusive=b,mode=mode).model_dump(mode="json"),delay_seconds=DELAY)

    def upload(self,owner,job,content):
        p,_,_,_=self.received(owner,job)
        if p["payload"]["dataset"]["source"]!="csv":raise PipelineError("CSV only for a CSV-source replay")
        if self.store.overview(owner,job)["stages"][8]["runs"]:raise PipelineError("Paper request is already locked")
        return self.history.upload(owner,job,content)

    def checked_run(self,owner,job,run):
        r=self.store.run(owner,job,run)
        if r["stage"]!=STAGE or r["engine_version"]!=ENGINE:raise NotFound("Paper run not found")
        return r

    def conflict(self,db,owner,symbol,a,b,exclude=None):
        if db.execute("SELECT 1 FROM batch_forward WHERE (owner=? OR ?) AND symbol=? AND start_utc<? AND end_exclusive_utc>?",(owner,self.store.shared,symbol,b,a)).fetchone():
            return "Paper period overlaps batch Paper"
        if db.execute("""SELECT 1 FROM paper_claims WHERE (owner=? OR ?) AND symbol=? AND run_id!=? AND start_utc<? AND end_exclusive_utc>?""",(owner,self.store.shared,symbol,exclude or "",b,a)).fetchone():return "Paper period already claimed by this account"
        if db.execute("""SELECT 1 FROM batch_holdout WHERE (owner=? OR ?) AND symbol=? AND start_utc<? AND end_exclusive_utc>?""",(owner,self.store.shared,symbol,b,a)).fetchone():return "Paper period overlaps a prior batch Holdout"
        if db.execute("""SELECT 1 FROM holdout_claims WHERE (owner=? OR ?) AND symbol=? AND start_utc<? AND end_exclusive_utc>?""",(owner,self.store.shared,symbol,b,a)).fetchone():return "Paper period overlaps a prior Holdout"
        for r in db.execute("""SELECT r.parameters FROM runs r JOIN jobs j ON j.id=r.job_id WHERE (j.owner=? OR ?) AND r.stage='historical_data' AND r.engine_version='historical-data-1'""",(owner,self.store.shared)):
            x=json.loads(r["parameters"])
            if x["symbol"]==symbol and any(overlap(a,b,date_bound(d["start"]),date_bound(d["end_exclusive"])) for d in x["ranges"].values()):return "Paper period overlaps prior historical research or reservation"
        return None

    def start(self,owner,job,s):
        p,ex,cfg,cutoff=self.received(owner,job)
        v=p["payload"];a,b=legacy.day_stamp(s.start),legacy.day_stamp(s.end_exclusive);source=v["dataset"]["source"];symbol=v["dataset"]["symbol"]
        if not s.confirm_paper:raise PipelineError("Confirm simulation only and locked settings")
        if a<cutoff:raise PipelineError("Paper must begin after the entire original research and Holdout")
        if source=="csv":
            if s.mode!="replay" or not s.csv_sha:raise PipelineError("CSV source supports retrospective replay with a new CSV only")
            read_artifact(self.root,job,"uploads",s.csv_sha,".csv")
        elif s.csv_sha:raise PipelineError("Cannot change the frozen data source")
        def claim(db,run):
            now=self.now();today=legacy.day_stamp(datetime.fromtimestamp(now,timezone.utc).date())
            if s.mode=="prospective" and a<=today:raise PipelineError("Prospective start must be at least tomorrow UTC")
            if s.mode=="replay" and b>today:raise PipelineError("Replay must use completed UTC days")
            error=self.conflict(db,owner,symbol,a,b)
            if error:raise PipelineError(error)
            db.execute("INSERT INTO paper_claims VALUES(?,?,?,?,?,?)",(run,owner,symbol,a,b,now))
        out=self.store.reserve(owner,job,STAGE,s.model_dump(mode="json"),ENGINE,on_new=claim)
        if not out["duplicate"]:
            row=out["run"];self.store.checkpoint(owner,job,row["id"],row["attempt"],dict(done=0,total=(b-a)//DAY,phase="verifying"))
            self.launch(owner,job,row);out["run"]=self.checked_run(owner,job,row["id"])
        return out

    def claim(self,db,owner,run,p,s,check=False):
        a,b=legacy.day_stamp(s.start),legacy.day_stamp(s.end_exclusive);symbol=p["payload"]["dataset"]["symbol"]
        r=db.execute("SELECT * FROM paper_claims WHERE run_id=?",(run,)).fetchone()
        if not r or (not self.store.shared and r["owner"] != owner) or (r["symbol"],r["start_utc"],r["end_exclusive_utc"])!=(symbol,a,b):raise PipelineError("Paper claim mismatch")
        if check:
            err=self.conflict(db,owner,symbol,a,b,run)
            if err:raise PipelineError(err)
        return dict(r)

    def launch(self,owner,job,row):
        try:threading.Thread(target=self.worker,args=(owner,job,row),daemon=True,name="hpr-paper").start()
        except BaseException:
            self.store.interrupt(owner,job,row["id"],row["attempt"],"failed","Paper worker could not start");raise

    def action(self,owner,job,run,action):
        row=self.checked_run(owner,job,run)
        if action=="resume":
            row=self.store.resume(owner,job,run);self.launch(owner,job,row)
        elif action=="stop":
            # Invalidate the current attempt atomically. Finalize only committed days.
            with self.store.tx() as db:
                row=self.store._run(db,owner,job,run)
                if row["status"] not in ("running","paused","failed","stopped"):raise PipelineError("Paper already completed")
                if row["status"]=="running" and row["progress"].get("stop_requested"):return row
                self.store.record(db, job, owner, "stop_requested", run)
                progress=dict(row["progress"],stop_requested=True,phase="finalizing_stop")
                db.execute("UPDATE runs SET status='running',attempt=attempt+1,progress=?,error=NULL,updated_at=? WHERE id=?",(canonical(progress),self.now(),run))
                row=self.store._run(db,owner,job,run)
            self.launch(owner,job,row)
        else:
            if row["progress"].get("stop_requested"):raise PipelineError("Stop finalization is already requested")
            self.store.interrupt(owner,job,run,row["attempt"],"paused")
        return self.checked_run(owner,job,run)

    def progress(self,owner,job,row,**changes):
        with self.store.tx() as db:
            r=self.store._active(db,owner,job,row["id"],row["attempt"])
            progress=dict(r["progress"],**changes)
            db.execute("UPDATE runs SET progress=?,updated_at=? WHERE id=?",(canonical(progress),self.now(),row["id"]))

    def wait(self,seconds):time.sleep(seconds)

    def acquire(self,p,s,day,progress):
        source=p["payload"]["dataset"]["source"];symbol=p["payload"]["dataset"]["symbol"]
        if source=="csv":
            raise PipelineError("CSV data must be loaded from the locked artifact")
        history=self.history.histories[(symbol,source)]
        with history.lock:
            if s.mode=="replay":
                c,rows=cache_state(history,day,day+timedelta(days=1),True)
                if c["inconsistent_days"]:raise PipelineError("Paper cache count mismatch")
                if not c["missing_days"]:return rows,"cache"
            # Prospective is freshly fetched, not a prior cached day; no cache mutation.
            with httpx.Client(timeout=30,follow_redirects=False) as client:
                if source=="dukascopy":
                    rows=self.history.download_request(history,lambda:legacy.fetch_day(client,symbol,day),day.isoformat(),progress)
                else:
                    try:rows=self.history.download_request(history,lambda:legacy.fetch_forexsb(client,symbol,day,day+timedelta(days=1)),day.isoformat(),progress)
                    except ValueError as exc:
                        if str(exc)!="ForexSB has no candles in the requested period":raise
                        rows=[]
            return rows,"provider"

    def days(self,owner,job,run,verify=True):
        self.checked_run(owner,job,run)
        with self.store.tx() as db:items=db.execute("SELECT * FROM paper_days WHERE run_id=? ORDER BY day",(run,)).fetchall()
        out=[];previous=None
        for item in items:
            p=json.loads(item["payload"])
            if digest(p)!=item["sha256"] or p["day"]!=item["day"] or p["previous_sha256"]!=previous:raise PipelineError("Paper checkpoint integrity mismatch")
            if verify:
                raw=read_artifact(self.root,job,"paper-candles",p["snapshot"]["sha256"],".jsonl")
                if len(raw)!=p["snapshot"]["bytes"] or len(raw.splitlines())!=p["snapshot"]["count"]:raise PipelineError("Paper snapshot size/count mismatch")
            previous=item["sha256"];out.append((p,previous))
        return out

    def day_bars(self,rows,stamp):
        bars=[]
        for t,o,h,l,c,v,is_open in rows:
            b=Candle(t,o,h,l,c,v)
            if is_open!=0 or not stamp<=t<stamp+DAY or (bars and t<=bars[-1].time):raise PipelineError("Invalid paper candle")
            bars.append(b)
        return bars

    def worker(self,owner,job,row):
        run=row["id"];attempt=row["attempt"]
        try:
            s=PaperInput.model_validate(row["parameters"]);p,ex,cfg,cutoff=self.received(owner,job,True);v=p["payload"]
            if row["inputs"]!=[{"id":p["id"],"sha256":p["sha256"]}]:raise PipelineError("Paper inputs changed")
            a,b=legacy.day_stamp(s.start),legacy.day_stamp(s.end_exclusive)
            if a<cutoff or not s.confirm_paper:raise PipelineError("Paper boundary mismatch")
            cfg=engine.OptimizationConfig.model_validate(dict(cfg.model_dump(),start=a,end=b-60));params=v["nominated_parameters"]
            with self.store.tx() as db:claim=self.claim(db,owner,run,p,s,not row["progress"].get("stop_requested",False))
            days=self.days(owner,job,run);state=days[-1][0]["result"]["state"] if days else initial(cfg.capital)
            if [x["day"] for x,_ in days]!=list(range(a,a+len(days)*DAY,DAY)) or len(days)>(b-a)//DAY:raise PipelineError("Paper checkpoint day sequence mismatch")
            stop=row["progress"].get("stop_requested",False)
            csv_rows=None
            if not stop and s.csv_sha:
                csv_rows=legacy.parse_csv(read_artifact(self.root,job,"uploads",s.csv_sha,".csv"))
            for stamp in range(a+len(days)*DAY,b,DAY):
                if stop:break
                self.progress(owner,job,row,phase="waiting_data",next_day=stamp,done=len(days),total=(b-a)//DAY)
                ready=stamp+DAY+(DELAY if s.mode=="prospective" else 0)
                while self.now()<ready:
                    self.progress(owner,job,row,phase="waiting_day",next_at=ready)
                    self.wait(min(30,max(1,ready-self.now())))
                day=datetime.fromtimestamp(stamp,timezone.utc).date()
                while True:
                    self.progress(owner,job,row,phase="fetching",next_at=None)
                    if csv_rows is not None:rows=[r for r in csv_rows if stamp<=r[0]<stamp+DAY];origin="csv"
                    else:rows,origin=self.acquire(p,s,day,lambda **kw:self.progress(owner,job,row,**kw))
                    received_at=self.now()
                    bars=self.day_bars(rows,stamp)
                    q=partition_quality(bars,stamp,stamp+DAY,ex["payload"]["config"],max(cfg.range_bars))
                    # For late publication, retry incomplete weekday coverage rather than manufacturing a zero day.
                    if s.mode=="prospective" and day.weekday()<5 and q["insufficient_days"] and received_at<stamp+DAY+LATE_LIMIT:
                        self.progress(owner,job,row,phase="waiting_provider",next_at=min(received_at+900,stamp+DAY+LATE_LIMIT))
                        retry=min(received_at+900,stamp+DAY+LATE_LIMIT)
                        while self.now()<retry:
                            self.wait(min(30,max(1,retry-self.now())));self.progress(owner,job,row)
                        continue
                    break
                while not legacy.BACKTEST_SLOT.acquire(timeout=1):self.progress(owner,job,row,phase="waiting_engine")
                try:
                    self.progress(owner,job,row,phase="evaluating",next_at=None)
                    pf=Portfolio(cfg,params,state)
                    if bars and min(x.low for x in bars)<=cfg.spread/2+cfg.slippage:raise PipelineError("Paper execution cost exceeds observed price")
                    for bar in bars:pf.step(bar)
                    result=pf.checkpoint()
                finally:legacy.BACKTEST_SLOT.release()
                raw=b"".join((canonical([x.time,x.open,x.high,x.low,x.close,x.tick_volume])+"\n").encode() for x in bars)
                checksum=immutable_write(job_dir(self.root,job,"paper-candles"),raw,".jsonl")
                value=dict(day=stamp,received_at=received_at,origin=origin,snapshot=dict(sha256=checksum,bytes=len(raw),count=len(bars),first=bars[0].time if bars else None,last=bars[-1].time if bars else None),
                           previous_sha256=days[-1][1] if days else None,result=result)
                checksum=digest(value)
                with self.store.tx() as db:
                    self.store._active(db,owner,job,run,attempt);self.claim(db,owner,run,p,s,True)
                    db.execute("INSERT INTO paper_days VALUES(?,?,?,?)",(run,stamp,canonical(value),checksum))
                    db.execute("UPDATE runs SET progress=?,updated_at=? WHERE id=?",(canonical(dict(done=len(days)+1,total=(b-a)//DAY,phase="checkpoint",next_day=stamp+DAY)),self.now(),run))
                days.append((value,checksum));state=result["state"]
            self.finish(owner,job,row,p,ex,cfg,s,claim,days,stop)
        except Exception as exc:
            try:self.store.interrupt(owner,job,run,attempt,"failed",str(exc) if isinstance(exc,PipelineError) else "Paper execution failed; see service log")
            except PipelineError:pass
            else:LOG.exception("Paper failed")

    def aggregate(self,days,cfg,params,settle=False):
        state=days[-1][0]["result"]["state"] if days else initial(cfg.capital)
        trades=[];orders=[];signals=[];curve=[dict(time=cfg.start,equity=cfg.capital)];receipts=[]
        for d,checksum in days:
            r=d["result"];trades.extend(r["trades"]);orders.extend(r["orders"]);signals.extend(r["signals"])
            curve.append(dict(time=d["day"]+DAY,equity=r["state"]["equity"]))
            receipts.append(dict(day=d["day"],received_at=d["received_at"],origin=d["origin"],snapshot=d["snapshot"],sha256=checksum))
        if settle:
            pf=Portfolio(cfg,params,state);pf.settle();r=pf.checkpoint();state=r["state"]
            trades.extend(r["trades"]);orders.extend(r["orders"]);curve[-1]["equity"]=state["equity"]
        return dict(state=state,metrics=metrics(state,trades,orders,cfg.capital),equity_curve=curve,receipts=receipts,trades=trades,orders=orders,signals=signals)

    def report(self,job,p,ex,cfg,s,days,stop):
        v=p["payload"];params=v["nominated_parameters"]
        bars=[]
        for d,_ in days:
            desc=d["snapshot"];raw=read_artifact(self.root,job,"paper-candles",desc["sha256"],".jsonl")
            current=self.day_bars([(*json.loads(line),0) for line in raw.splitlines()],d["day"])
            if (len(current),current[0].time if current else None,current[-1].time if current else None)!=(desc["count"],desc["first"],desc["last"]):raise PipelineError("Paper snapshot metadata mismatch")
            if s.mode=="prospective" and (d["origin"]!="provider" or d["received_at"]<d["day"]+DAY+DELAY):raise PipelineError("Prospective receipt violation")
            bars.extend(current)
        completed=len(days)==(cfg.end+60-cfg.start)//DAY and not stop
        result=self.aggregate(days,cfg,params,completed)
        end=cfg.start+len(days)*DAY
        quality=partition_quality(bars,cfg.start,end,ex["payload"]["config"],max(cfg.range_bars))
        m=result["metrics"]
        if stop:decision="failed";reasons=["stopped_by_user"]
        elif not completed:raise PipelineError("Paper manifest incomplete")
        elif quality["decision"]!="passed":decision="insufficient_data";reasons=quality["issues"]
        else:
            reasons=failure_reasons(m,s)
            decision="failed" if reasons else "passed"
        return dict(scenario_id=v["nominated_id"],parameters=params,mode=s.mode,stopped=stop,quality=quality,
                    decision=decision,failure_reasons=reasons,**result)

    def finish(self,owner,job,row,p,ex,cfg,s,claim,days,stop):
        run=row["id"];attempt=row["attempt"];v=p["payload"]
        report=self.report(job,p,ex,cfg,s,days,stop)
        raw=canonical(report).encode();check=immutable_write(job_dir(self.root,job,"paper-results"),raw,".json")
        payload=self.payload(p,ex,cfg,s,claim,days,report,check,len(raw))
        def finalize(db):
            self.claim(db,owner,run,p,s,not stop)
            db.execute("UPDATE runs SET progress=? WHERE id=?",(canonical(dict(done=len(days),total=(cfg.end+60-cfg.start)//DAY,phase="stopped" if stop else "completed",stop_requested=stop)),run))
        self.store.finish(owner,job,run,attempt,payload,report["decision"],on_finish=finalize)

    def payload(self,p,ex,cfg,s,claim,days,report,checksum,size):
        v=p["payload"];m=report["metrics"];state=report["state"]
        return dict(paper_result_version=1,optimizer_version=engine.VERSION,validation_package_id=p["id"],validation_package_sha256=p["sha256"],
                    execution_package_id=ex["id"],execution_package_sha256=ex["sha256"],dataset=v["dataset"],nominated_id=v["nominated_id"],nominated_parameters=v["nominated_parameters"],
                    config=cfg.model_dump(),settings=s.model_dump(mode="json"),claim=claim,mode=s.mode,
                    evidence="prospective_delayed_daily_m1" if s.mode=="prospective" else "retrospective_forward_replay",
                    simulation_only=True,stopped=report["stopped"],processed_days=len(days),planned_days=(cfg.end+60-cfg.start)//DAY,
                    manifest_sha256=days[-1][1] if days else None,quality=report["quality"],metrics=m,holdout_metrics=v["holdout_metrics"],
                    position=state["position"],pending=state["pending"],failure_reasons=report["failure_reasons"],
                    artifact=dict(sha256=checksum,bytes=size,trades=len(report["trades"]),orders=len(report["orders"]),signals=len(report["signals"])))

    def package_for(self,owner,job,run):
        self.checked_run(owner,job,run)
        p=next((x for x in self.store.overview(owner,job)["stages"][8]["outgoing"] if x["run_id"]==run),None)
        if not p:raise PipelineError("Complete Paper first")
        return p

    def artifact(self,job,p):
        d=p["payload"]["artifact"];raw=read_artifact(self.root,job,"paper-results",d["sha256"],".json")
        if len(raw)!=d["bytes"]:raise PipelineError("Paper artifact size mismatch")
        return json.loads(raw)

    def verify_package(self,owner,job,p):
        row=self.checked_run(owner,job,p["run_id"])
        incoming,ex,cfg,cutoff=self.received(owner,job,True);s=PaperInput.model_validate(row["parameters"])
        a,b=legacy.day_stamp(s.start),legacy.day_stamp(s.end_exclusive)
        cfg=engine.OptimizationConfig.model_validate(dict(cfg.model_dump(),start=a,end=b-60))
        if not s.confirm_paper or a<cutoff or row["status"]!="completed" or row["inputs"]!=[{"id":incoming["id"],"sha256":incoming["sha256"]}]:raise PipelineError("Paper lineage mismatch")
        with self.store.tx() as db:claim=self.claim(db,owner,row["id"],incoming,s)
        days=self.days(owner,job,row["id"])
        if [x["day"] for x,_ in days]!=list(range(a,a+len(days)*DAY,DAY)) or len(days)>(b-a)//DAY:raise PipelineError("Paper manifest sequence mismatch")
        if s.mode=="prospective" and claim["registered_at"]>=a:raise PipelineError("Prospective plan was not locked before start")
        artifact=self.artifact(job,p)
        # Reconstruct the ledger from committed days, never replay historical orders or optimize.
        expected=self.report(job,incoming,ex,cfg,s,days,artifact["stopped"])
        v=p["payload"];raw=canonical(expected).encode()
        if artifact!=expected or p["type"]!="paper_result" or p["decision"]!=expected["decision"] or v!=self.payload(incoming,ex,cfg,s,claim,days,expected,sha256(raw).hexdigest(),len(raw)):
            raise PipelineError("Paper package mismatch")
        return v

    def result(self,owner,job,run):
        row=self.checked_run(owner,job,run)
        if row["status"]=="completed":
            p=self.package_for(owner,job,run);r=self.artifact(job,p)
        else:
            incoming,_,cfg,_=self.received(owner,job);s=PaperInput.model_validate(row["parameters"])
            cfg=engine.OptimizationConfig.model_validate(dict(cfg.model_dump(),start=legacy.day_stamp(s.start),end=legacy.day_stamp(s.end_exclusive)-60))
            p=None;r=self.aggregate(self.days(owner,job,run,False),cfg,incoming["payload"]["nominated_parameters"])
        return dict(package=p,metrics=r["metrics"],equity_curve=r["equity_curve"],receipts=r["receipts"],state=r["state"],trade_count=len(r["trades"]),signal_count=len(r["signals"]),order_count=len(r["orders"]))

    def ledger(self,owner,job,run,kind,offset,limit):
        row=self.checked_run(owner,job,run)
        if row["status"]=="completed":values=self.artifact(job,self.package_for(owner,job,run))[kind]
        else:values=[v for d,_ in self.days(owner,job,run,False) for v in d["result"][kind]]
        return dict(count=len(values),rows=values[offset:offset+limit])

    def export(self,owner,job,run,fmt):
        p=self.package_for(owner,job,run);self.verify_package(owner,job,p);r=self.artifact(job,p)
        if fmt=="json":return iter([canonical(dict(package=p,report=r))])
        def stream():
            buf=StringIO();w=csv.writer(buf);w.writerow(["row_type","scenario_id","decision","time_utc","side","lots","entry","sl","tp","exit","net_profit","reason","detail_json"])
            w.writerow(["summary",r["scenario_id"],p["decision"],*([""]*9),canonical(p["payload"])])
            yield buf.getvalue();buf.seek(0);buf.truncate()
            for kind in ("trades","orders","signals","receipts"):
                for t in r[kind]:
                    stamp=t.get("entry_time",t.get("created_at",t.get("confirmed_at",t.get("day"))))
                    w.writerow([kind,r["scenario_id"],p["decision"],stamp,*[t.get(k) for k in ("side","lots","entry_price","sl","tp","exit_price","net_profit","reason")],canonical(t)])
                    yield buf.getvalue();buf.seek(0);buf.truncate()
        return stream()
