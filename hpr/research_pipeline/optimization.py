"""Stage 5: exhaustive training-only optimization, durable per-scenario checkpoints."""
import csv
from collections import defaultdict
from datetime import datetime, timezone
from hashlib import sha256
from io import StringIO
import json
import logging
import math
import statistics
import threading
import time

from ..backtest.engine import Candle
from ..backtest import optimization as engine
from ..historical import BACKTEST_SLOT
from .execution import ENGINE as EXEC_ENGINE, optimization_config
from .historical_data import verified_snapshot
from .strategy_configuration import ENGINE as STRATEGY_ENGINE
from .store import PipelineError, NotFound, canonical, digest

STAGE = "optimization"
ENGINE = "training-optimization-1"
METRICS_VERSION = 1
SORTS = {"id", "net_profit", "max_drawdown_pct", "trades", "win_rate", "profit_factor"}


def training_bars(root, job, descriptor):
    if descriptor["partition"] != "training":
        raise PipelineError("Only training snapshot may be opened")
    bars = []
    for line in verified_snapshot(root, job, descriptor).splitlines():
        row = json.loads(line)
        if not isinstance(row,list) or len(row)!=6 or any(type(x) not in (int,float) for x in row[1:5]):
            raise PipelineError("Invalid training candle")
        b = Candle(*row)
        if not descriptor["start_utc"] <= b.time < descriptor["end_exclusive_utc"] or (bars and b.time <= bars[-1].time):
            raise PipelineError("Invalid training timestamps")
        bars.append(b)
    if not bars or (len(bars),bars[0].time,bars[-1].time)!=(descriptor["count"],descriptor["first"],descriptor["last"]):
        raise PipelineError("Training metadata mismatch")
    return bars


def daily_closes(bars):
    days = {}
    for bar in bars:
        days[bar.time//86400] = bar.time+60
    return list(days.values())


def compact(result, capital, closes, start):
    """Daily close marks including flat days; realized P&L period consistency."""
    curve = result["equity_curve"]
    daily = [dict(time=start,equity=capital)]
    i=0; value=capital
    for stamp in closes:
        while i<len(curve) and curve[i]["time"]<=stamp:
            value=curve[i]["equity"]; i+=1
        daily.append(dict(time=stamp,equity=value))
    metrics = dict(result["metrics"])
    wins=losses=streak=longest=0
    weeks=defaultdict(float); months=defaultdict(float)
    def periods(t):
        d=datetime.fromtimestamp(t,timezone.utc)
        y,w,_=d.isocalendar()
        return (y,w),(d.year,d.month)
    for stamp in closes:
        w,m=periods(stamp-1); weeks[w]+=0; months[m]+=0
    for trade in result["trades"]:
        p=trade["net_profit"]
        if p>0:wins+=p
        if p<0:losses-=p;streak+=1;longest=max(longest,streak)
        else:streak=0
        # A forced close at midnight belongs to the prior observed candle day.
        close_mark=trade["reason"]=="end_of_data" or trade["exit_evidence"]=="m1_range"
        w,m=periods(max(start,trade["exit_time"]-int(close_mark)));weeks[w]+=p;months[m]+=p
    values=[x["equity"] for x in daily]
    returns=[b/a-1 for a,b in zip(values,values[1:])] if all(v>0 for v in values) else []
    sd=statistics.stdev(returns) if len(returns)>1 else 0
    downside=math.sqrt(statistics.mean(min(r,0)**2 for r in returns)) if returns else 0
    mean=statistics.mean(returns) if returns else 0
    peak=capital; squares=[]
    for v in values[1:]:
        peak=max(peak,v);squares.append(((peak-v)/peak*100)**2)
    dd=metrics["max_drawdown"]; dd_pct=metrics["max_drawdown_pct"]
    calmar=None
    if dd_pct and values[-1]>0:
        try:calmar=math.expm1(math.log(values[-1]/capital)*365*86400/(closes[-1]-start))/(dd_pct/100)
        except (OverflowError,ValueError):pass
    metrics.update(gross_profit=wins,gross_loss=losses,
                   expectancy=metrics["net_profit"]/metrics["trades"] if metrics["trades"] else None,
                   recovery_factor=metrics["net_profit"]/dd if dd else None,losing_streak=longest,
                   weekly_consistency=100*sum(v>0 for v in weeks.values())/len(weeks),
                   monthly_consistency=100*sum(v>0 for v in months.values())/len(months),
                   sharpe_ratio=mean/sd*math.sqrt(252) if sd else None,
                   sortino_ratio=mean/downside*math.sqrt(252) if downside and len(returns)>1 else None,
                   calmar_ratio=calmar if calmar is not None and math.isfinite(calmar) else None,
                   ulcer_index=math.sqrt(statistics.mean(squares)))
    return dict(parameters=result["parameters"],metrics=metrics,equity_curve=daily)


class TrainingOptimization:
    def __init__(self,root,store):
        self.root=root;self.store=store
        with store.tx() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS optimization_results (
                run_id TEXT NOT NULL REFERENCES runs(id), scenario INTEGER NOT NULL,
                payload TEXT NOT NULL, sha256 TEXT NOT NULL, PRIMARY KEY(run_id,scenario))""")

    def received(self,owner,job):
        incoming=self.store.incoming(owner,job,STAGE)
        if len(incoming)!=1:raise PipelineError("Send an approved Execution Specification first")
        package=incoming[0]; p=package["payload"]
        if (package["stage"],package["type"],package["engine_version"],package["decision"])!=("backtest_quality","execution_spec",EXEC_ENGINE,"passed") or p["execution_spec_version"]!=1 or p["optimizer_version"]!=engine.VERSION or p["quality_decision"]!="passed" or p["evaluation"]!="not_run":
            raise PipelineError("Unsupported execution specification")
        strat=self.store.package(owner,job,p["strategy_package_id"])
        ref=p["dataset"]; dataset=self.store.package(owner,job,ref["package_id"])
        if (strat["stage"],strat["engine_version"])!=("strategy_configuration",STRATEGY_ENGINE) or strat["sha256"]!=p["strategy_package_sha256"] or package["inputs"]!=[{"id":strat["id"],"sha256":strat["sha256"]}] or strat["payload"]["dataset"]!=ref or dataset["type"]!="dataset" or dataset["sha256"]!=ref["package_sha256"] or strat["inputs"]!=[{"id":dataset["id"],"sha256":dataset["sha256"]}] or dataset["payload"]["partitions"]["research"]["sha256"]!=ref["research_sha256"]:
            raise PipelineError("Execution ancestry mismatch")
        t=p["partitions"]["training"];cfg=engine.OptimizationConfig.model_validate(p["training_config"])
        if t["partition"]!="training" or cfg.validation_start is not None or cfg.start!=t["start_utc"] or cfg.end+60!=t["end_exclusive_utc"] or cfg.total!=p["grid"]["execution_combinations"] or p["quality"]["training"]["decision"]!="passed" or p["quality"]["training"]["count"]!=t["count"] or cfg!=optimization_config(strat["payload"]["config"],p["config"],cfg.start,cfg.end+60):
            raise PipelineError("Training configuration mismatch")
        return package,cfg,t

    def parameters(self,p,t):
        return dict(execution_package_id=p["id"],execution_package_sha256=p["sha256"],training_sha256=t["sha256"],optimizer_version=engine.VERSION)

    def checked_run(self,owner,job,run):
        row=self.store.run(owner,job,run)
        if row["stage"]!=STAGE or row["engine_version"]!=ENGINE:raise NotFound("Optimization run not found")
        return row

    def start(self,owner,job):
        p,cfg,t=self.received(owner,job)
        result=self.store.reserve(owner,job,STAGE,self.parameters(p,t),ENGINE)
        if not result["duplicate"]:
            row=result["run"]
            self.store.checkpoint(owner,job,row["id"],row["attempt"],dict(done=0,total=cfg.total,elapsed_seconds=0,eta_seconds=None))
            if BACKTEST_SLOT.acquire(blocking=False):
                self.launch(owner,job,row)
            else:
                self.store.interrupt(owner,job,row["id"],row["attempt"],"paused","Another backtest is running; resume when available")
            result["run"]=self.checked_run(owner,job,row["id"])
        return result

    def launch(self,owner,job,row):
        try:threading.Thread(target=self.worker,args=(owner,job,row),daemon=True).start()
        except BaseException:
            BACKTEST_SLOT.release()
            self.store.interrupt(owner,job,row["id"],row["attempt"],"failed","Worker could not start")
            raise

    def action(self,owner,job,run,action):
        row=self.checked_run(owner,job,run)
        if row["status"]=="running" and not row["progress"].get("total"):
            raise PipelineError("Preparing optimization; retry shortly")
        if action=="resume":
            p,cfg,t=self.received(owner,job)
            if row["parameters"]!=self.parameters(p,t):raise PipelineError("Run input mismatch")
            if not BACKTEST_SLOT.acquire(blocking=False):raise PipelineError("Another backtest is running; retry shortly")
            try:row=self.store.resume(owner,job,run)
            except BaseException:
                BACKTEST_SLOT.release();raise
            self.launch(owner,job,row)
        elif action=="stop" and row["status"] in ("paused","failed"):
            with self.store.tx() as db:
                r=self.store._run(db,owner,job,run)
                if r["status"] not in ("paused","failed"):raise PipelineError("Run status changed")
                self.store.record(db, job, owner, "stopped", run)
                db.execute("UPDATE runs SET status='stopped',updated_at=? WHERE id=?",(int(time.time()),run))
        else:
            self.store.interrupt(owner,job,run,row["attempt"],"paused" if action=="pause" else "stopped")
        return self.checked_run(owner,job,run)

    def rows(self,owner,job,run):
        self.checked_run(owner,job,run)
        last=0
        while True:
            with self.store.tx() as db:
                batch=db.execute("SELECT * FROM optimization_results WHERE run_id=? AND scenario>? ORDER BY scenario LIMIT 200",(run,last)).fetchall()
            if not batch:return
            for r in batch:
                last=r["scenario"]
                yield last,json.loads(r["payload"]),r["sha256"]

    def manifest(self,owner,job,run,cfg,complete=False):
        rows=self.rows(owner,job,run); h=sha256(); summary=dict(profitable=0,losing=0,flat=0,no_trades=0)
        count=0; scenarios=iter(cfg.scenarios())
        for i,p,checksum in rows:
            count+=1; scenario=next(scenarios,None)
            if i!=count or scenario is None or p["parameters"]!=scenario or digest(p)!=checksum:raise PipelineError("Scenario result integrity mismatch")
            h.update(bytes.fromhex(checksum))
            m=p["metrics"];summary["profitable" if m["net_profit"]>0 else "losing" if m["net_profit"]<0 else "flat"]+=1
            summary["no_trades"]+=int(m["trades"]==0)
        if complete and count!=cfg.total:raise PipelineError("Unexpected scenario count")
        return count,h.hexdigest(),summary

    def worker(self,owner,job,row):
        run=row["id"]; attempt=row["attempt"];started=time.monotonic();prior=row["progress"].get("elapsed_seconds",0)
        try:
            p,cfg,t=self.received(owner,job)
            if row["parameters"]!=self.parameters(p,t):raise PipelineError("Run input mismatch")
            bars=training_bars(self.root,job,t);closes=daily_closes(bars)
            done,_,_=self.manifest(owner,job,run,cfg)
            trend_cache=engine.TrendCache(bars)
            group=None;n=None
            for i,scenario in enumerate(cfg.scenarios(),1):
                if i<=done:continue
                with self.store.tx() as db:self.store._active(db,owner,job,run,attempt)
                if n!=scenario["range_bars"]:
                    n=scenario["range_bars"]; raw=engine.candidates(bars,n,cfg.pip_size);group=None
                key=tuple(scenario[k] for k in ("range_bars","max_range_pips","breakout_pips","body_ratio"))
                if group!=key:signals=engine.qualify(raw,cfg,scenario);group=key
                result=compact(engine.evaluate(bars,cfg,scenario,signals,detail=True,trend_cache=trend_cache),cfg.capital,closes,bars[0].time)
                elapsed=prior+time.monotonic()-started
                progress=dict(done=i,total=cfg.total,elapsed_seconds=round(elapsed,2),eta_seconds=round(elapsed/i*(cfg.total-i),2))
                with self.store.tx() as db:
                    self.store._active(db,owner,job,run,attempt)
                    db.execute("INSERT INTO optimization_results VALUES (?,?,?,?)",(run,i,canonical(result),digest(result)))
                    db.execute("UPDATE runs SET progress=?,updated_at=? WHERE id=?",(canonical(progress),int(time.time()),run))
            count,checksum,summary=self.manifest(owner,job,run,cfg,True)
            payload=dict(optimization_result_version=1,metrics_version=METRICS_VERSION,optimizer_version=engine.VERSION,
                         execution_package_id=p["id"],execution_package_sha256=p["sha256"],dataset=p["payload"]["dataset"],
                         strategy=p["payload"]["strategy"],training=t,training_config=cfg.model_dump(mode="json"),
                         quality=p["payload"]["quality"]["training"],warnings=p["payload"]["warnings"],
                         results=dict(run_id=run,count=count,manifest_sha256=checksum,curve_resolution="observed_utc_daily_close"),summary=summary,
                         evaluation="training_only",oos_status="not_run")
            self.store.finish(owner,job,run,attempt,payload)
        except Exception as exc:
            try:self.store.interrupt(owner,job,run,attempt,"failed",str(exc) if isinstance(exc,PipelineError) else "Optimization failed; see service log")
            except PipelineError:pass
            else:logging.getLogger(__name__).exception("Training optimization failed")
        finally:BACKTEST_SLOT.release()

    def verify_package(self,owner,job,package):
        row=self.checked_run(owner,job,package["run_id"]);p,cfg,t=self.received(owner,job);v=package["payload"]
        verified_snapshot(self.root,job,t)
        count,checksum,summary=self.manifest(owner,job,row["id"],cfg,True)
        if row["status"]!="completed" or row["parameters"]!=self.parameters(p,t) or package["inputs"]!=[{"id":p["id"],"sha256":p["sha256"]}] or v["results"]["run_id"]!=row["id"] or v["results"]["count"]!=count or v["results"]["manifest_sha256"]!=checksum or v["summary"]!=summary or v["training"]!=t or v["oos_status"]!="not_run":
            raise PipelineError("Optimization result package mismatch")

    def results(self,owner,job,run,offset,limit,sort):
        self.checked_run(owner,job,run)
        if sort not in SORTS:raise PipelineError("Unsupported sort")
        order="scenario" if sort=="id" else f"json_extract(payload,'$.metrics.{sort}') IS NULL, json_extract(payload,'$.metrics.{sort}') "+("ASC" if sort=="max_drawdown_pct" else "DESC")+",scenario"
        with self.store.tx() as db:
            count=db.execute("SELECT count(*) FROM optimization_results WHERE run_id=?",(run,)).fetchone()[0]
            rows=[]
            for row in db.execute(f"SELECT * FROM optimization_results WHERE run_id=? ORDER BY {order} LIMIT ? OFFSET ?",(run,limit,offset)):
                p=json.loads(row["payload"])
                if digest(p)!=row["sha256"]:raise PipelineError("Scenario result integrity mismatch")
                rows.append(dict(id=row["scenario"],parameters=p["parameters"],metrics=p["metrics"]))
        return dict(count=count,rows=rows)

    def detail(self,owner,job,run,scenario):
        self.checked_run(owner,job,run)
        with self.store.tx() as db:
            row=db.execute("SELECT * FROM optimization_results WHERE run_id=? AND scenario=?",(run,scenario)).fetchone()
            if not row:raise NotFound("Scenario not found")
            p=json.loads(row["payload"])
            if digest(p)!=row["sha256"]:raise PipelineError("Scenario result integrity mismatch")
            return dict(id=scenario,**p)

    def report(self,owner,job,run):
        row=self.checked_run(owner,job,run)
        package=next((x for x in self.store.overview(owner,job)["stages"][3]["outgoing"] if x["run_id"]==run),None)
        return dict(run=row,package=package)

    def export(self,owner,job,run,fmt):
        report=self.report(owner,job,run)
        if not report["package"]:raise PipelineError("Complete optimization before exporting")
        self.verify_package(owner,job,report["package"])
        rows=self.rows(owner,job,run)
        def stream():
            if fmt=="json":
                yield canonical(report)[:-1]+',"results":['
                for index,(i,p,_) in enumerate(rows):
                    yield ("," if index else "")+canonical(dict(id=i,**p))
                yield "]}"
            else:
                out=StringIO();writer=None
                for i,p,_ in rows:
                    if writer is None:
                        writer=csv.DictWriter(out,fieldnames=["id",*p["parameters"],*p["metrics"]]);writer.writeheader()
                    writer.writerow(dict(id=i,**p["parameters"],**p["metrics"]))
                    yield out.getvalue();out.seek(0);out.truncate(0)
        return stream()
