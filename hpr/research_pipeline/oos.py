"""Stage 7: one predeclared validation run on frozen OOS data and candidates."""
import csv
from collections import defaultdict
from hashlib import sha256
from io import StringIO
import json
import logging
from statistics import median
import threading
import time

from pydantic import BaseModel, ConfigDict, Field

from ..backtest import optimization as engine
from ..backtest.engine import Candle
from ..historical import BACKTEST_SLOT
from .execution import partition_quality
from .historical_data import verified_snapshot
from .optimization import compact, daily_closes
from .selection import ENGINE as SELECT_ENGINE
from .store import PipelineError, NotFound, canonical, digest

STAGE="oos"
ENGINE="oos-validation-1"
METRICS_VERSION=1


class OOSInput(BaseModel):
    model_config=ConfigDict(extra="forbid",allow_inf_nan=False)
    min_trades: int=Field(20,ge=1,le=10000000)
    min_pf: float=Field(1.2,ge=0,le=100000)
    max_drawdown_pct: float=Field(20,ge=0,le=100000)
    allow_lossless: bool=True


def read_oos(root,job,descriptor):
    if descriptor["partition"]!="oos":raise PipelineError("Only OOS snapshot may be evaluated")
    bars=[]
    for line in verified_snapshot(root,job,descriptor).splitlines(keepends=True):
        row=json.loads(line)
        if not isinstance(row,list) or len(row)!=6 or not line.endswith(b"\n") or any(type(x) not in (int,float) for x in row[1:5]):
            raise PipelineError("Invalid OOS candle")
        b=Candle(*row)
        if not descriptor["start_utc"]<=b.time<descriptor["end_exclusive_utc"] or (bars and b.time<=bars[-1].time):
            raise PipelineError("OOS timestamps outside partition or unordered")
        bars.append(b)
    if not bars or (len(bars),bars[0].time,bars[-1].time)!=(descriptor["count"],descriptor["first"],descriptor["last"]):
        raise PipelineError("OOS snapshot metadata mismatch")
    return bars


def failure_reasons(m,s):
    reasons=[]
    if m["trades"]<s.min_trades:reasons.append("trades")
    if m["net_profit"]<=0:reasons.append("profit")
    if m["profit_factor"] is None:
        if not(s.allow_lossless and m["gross_profit"]>0 and m["gross_loss"]==0):reasons.append("pf_undefined")
    elif m["profit_factor"]<s.min_pf:reasons.append("pf")
    if m["max_drawdown_pct"]>s.max_drawdown_pct:reasons.append("drawdown")
    return reasons


def comparison(train,oos,capital,training,validation):
    td=(training["end_exclusive_utc"]-training["start_utc"])/86400
    vd=(validation["end_exclusive_utc"]-validation["start_utc"])/86400
    t=train["net_profit"]/capital*100/td
    v=oos["net_profit"]/capital*100/vd
    return dict(training_return_pct=train["net_profit"]/capital*100,oos_return_pct=oos["net_profit"]/capital*100,
                training_daily_return_pct=t,oos_daily_return_pct=v,return_retention_pct=v/t*100 if t>0 else None,
                drawdown_delta_pct=oos["max_drawdown_pct"]-train["max_drawdown_pct"],
                expectancy_delta=oos["expectancy"]-train["expectancy"] if oos["expectancy"] is not None and train["expectancy"] is not None else None)


class Summary:
    """Compare frozen training method membership; never re-rank using OOS."""
    def __init__(self,config=None):
        self.counts=dict(total=0,training_qualified=0,exploratory=0,oos_pass=0,advance=0,profitable=0,no_trades=0,exploratory_oos_pass=0)
        self.reasons=defaultdict(int);self.groups={};self.sizing={}
        if config:
            for method in config["methods"]:
                for mode in config["sizing_modes"]:
                    self.groups[method,mode]=dict(total=0,passed=0,profits=[],drawdowns=[],daily=[],leader=None)
    def add(self,r):
        c=r["candidate"];m=r["oos"]["metrics"]
        for k,b in (("total",True),("training_qualified",c["qualified"]),("exploratory",not c["qualified"]),
                    ("oos_pass",r["oos_pass"]),("advance",r["advance"]),("profitable",m["net_profit"]>0),
                    ("no_trades",m["trades"]==0),("exploratory_oos_pass",not c["qualified"] and r["oos_pass"])):
            self.counts[k]+=int(b)
        for reason in r["failure_reasons"]:self.reasons[reason]+=1
        if "parameters" in r:
            mode=r["parameters"]["sizing_mode"]
            group=self.sizing.setdefault(mode,dict(total=0,passed=0,exploratory=0,profitable=0))
            group["total"]+=1;group["passed"]+=int(r["advance"]);group["exploratory"]+=int(not c["qualified"]);group["profitable"]+=int(m["net_profit"]>0)
        for method,mode,rank in c["methods"]:
            g=self.groups.setdefault((method,mode),dict(total=0,passed=0,profits=[],drawdowns=[],daily=[],leader=None))
            g["total"]+=1;g["passed"]+=int(r["advance"]);g["profits"].append(m["net_profit"]);g["drawdowns"].append(m["max_drawdown_pct"]);g["daily"].append(r["comparison"]["oos_daily_return_pct"])
            if rank==1:g["leader"]=dict(id=c["id"],net_profit=m["net_profit"],drawdown_pct=m["max_drawdown_pct"],trades=m["trades"],passed=r["advance"])
    def result(self):
        methods={}
        for (method,mode),g in sorted(self.groups.items()):
            methods.setdefault(method,{})[mode]=dict(total=g["total"],passed=g["passed"],pass_pct=100*g["passed"]/g["total"] if g["total"] else None,
                median_profit=median(g["profits"]) if g["total"] else None,median_drawdown_pct=median(g["drawdowns"]) if g["total"] else None,
                median_daily_return_pct=median(g["daily"]) if g["total"] else None,training_leader=g["leader"])
        return dict(**self.counts,failure_reasons=dict(self.reasons),methods=methods,sizing=self.sizing)


class OutOfSample:
    def __init__(self,root,store,selection,optimization):
        self.root=root;self.store=store;self.selection=selection;self.optimization=optimization
        with store.tx() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS oos_results(
                run_id TEXT NOT NULL REFERENCES runs(id),scenario INTEGER NOT NULL,payload TEXT NOT NULL,sha256 TEXT NOT NULL,
                PRIMARY KEY(run_id,scenario))""")

    def received(self,owner,job,verify=True):
        incoming=self.store.incoming(owner,job,STAGE)
        if len(incoming)!=1:raise PipelineError("Send a passed Candidate Set first")
        p=incoming[0];v=p["payload"]
        if (p["type"],p["stage"],p["engine_version"],p["decision"])!=("candidate_set","scenario_selection",SELECT_ENGINE,"passed") or v["candidate_set_version"]!=1 or v["evaluation"]!="training_only" or v["oos_status"]!="not_run" or not v["candidate_count"]:
            raise PipelineError("Unsupported candidate set")
        # Validates Training ancestry and manifest, but never opens Research or Holdout.
        report=self.selection.verify_package(owner,job,p) if verify else None
        ex,train_cfg,t=self.optimization.received(owner,job)
        x=ex["payload"];o=x["partitions"]["oos"]
        cfg=engine.OptimizationConfig.model_validate(x["oos_config"])
        if v["execution_package_id"]!=ex["id"] or v["execution_package_sha256"]!=ex["sha256"] or v["training_sha256"]!=t["sha256"] or o["partition"]!="oos" or t["end_exclusive_utc"]!=o["start_utc"] or t["last"]>=o["first"] or cfg.start!=o["start_utc"] or cfg.end+60!=o["end_exclusive_utc"] or cfg.validation_start is not None or x["quality"]["oos"]["decision"]!="passed" or x["quality"]["oos"]["count"]!=o["count"]:
            raise PipelineError("Frozen OOS specification mismatch")
        if cfg.model_dump(exclude={"start","end"})!=train_cfg.model_dump(exclude={"start","end"}):
            raise PipelineError("OOS execution settings differ from Training")
        if report is not None:
            scenarios=dict(enumerate(cfg.scenarios(),1));ids=[]
            for c in report["candidates"]:
                i=c["id"];ids.append(i)
                if i not in scenarios or report["rows"][str(i)]["parameters"]!=scenarios[i] or c["qualified"]!=(c["rejection"] is None) or c["rejection"]!=report["rows"][str(i)]["rejection"]:
                    raise PipelineError("Candidate parameters or qualification mismatch")
            if ids!=sorted(set(ids)) or len(ids)!=v["candidate_count"]:raise PipelineError("Invalid candidate sequence")
        return p,ex,cfg,t,o,report

    def preview(self,owner,job):
        p,ex,cfg,t,o,_=self.received(owner,job,verify=False)
        return dict(candidate_count=p["payload"]["candidate_count"],scope=p["payload"]["config"]["scope"],training=t,oos=o,
                    quality=ex["payload"]["quality"]["oos"],config=cfg.model_dump(),defaults=OOSInput().model_dump())

    def checked_run(self,owner,job,run):
        r=self.store.run(owner,job,run)
        if r["stage"]!=STAGE or r["engine_version"]!=ENGINE:raise NotFound("OOS run not found")
        return r

    def start(self,owner,job,s):
        p,ex,cfg,t,o,_=self.received(owner,job,verify=False)
        r=self.store.reserve(owner,job,STAGE,s.model_dump(),ENGINE)
        if not r["duplicate"]:
            row=r["run"]
            self.store.checkpoint(owner,job,row["id"],row["attempt"],dict(done=0,total=p["payload"]["candidate_count"],phase="verifying",elapsed_seconds=0,eta_seconds=None))
            self.launch(owner,job,row)
            r["run"]=self.checked_run(owner,job,row["id"])
        return r

    def launch(self,owner,job,row,acquired=False):
        if not acquired and not BACKTEST_SLOT.acquire(blocking=False):
            self.store.interrupt(owner,job,row["id"],row["attempt"],"paused","Another backtest is running; resume when available")
            return
        try:threading.Thread(target=self.worker,args=(owner,job,row),daemon=True).start()
        except BaseException:
            BACKTEST_SLOT.release()
            self.store.interrupt(owner,job,row["id"],row["attempt"],"failed","Worker could not start")
            raise

    def action(self,owner,job,run,action):
        row=self.checked_run(owner,job,run)
        if row["status"]=="running" and not row["progress"]:raise PipelineError("Preparing OOS; retry shortly")
        if action=="resume":
            if not BACKTEST_SLOT.acquire(blocking=False):raise PipelineError("Another backtest is running; retry shortly")
            try:row=self.store.resume(owner,job,run)
            except BaseException:
                BACKTEST_SLOT.release();raise
            self.launch(owner,job,row,acquired=True)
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
        self.checked_run(owner,job,run);last=0
        while True:
            with self.store.tx() as db:
                batch=db.execute("SELECT * FROM oos_results WHERE run_id=? AND scenario>? ORDER BY scenario LIMIT 200",(run,last)).fetchall()
            if not batch:return
            for r in batch:
                last=r["scenario"];p=json.loads(r["payload"])
                if digest(p)!=r["sha256"]:raise PipelineError("OOS result checksum mismatch")
                yield last,p,r["sha256"]

    def manifest(self,owner,job,run,report,s,cfg,t,o,complete=False):
        h=sha256();summary=Summary(report["config"]);done=0;advance=[]
        for i,r,checksum in self.rows(owner,job,run):
            if done>=len(report["candidates"]):raise PipelineError("Unexpected OOS row")
            c=report["candidates"][done];base=report["rows"][str(c["id"])]
            if i!=c["id"] or r["candidate"]!=c or r["parameters"]!=base["parameters"] or r["training"]!=base["metrics"]:
                raise PipelineError("OOS result lineage mismatch")
            reasons=failure_reasons(r["oos"]["metrics"],s)
            if r["failure_reasons"]!=reasons or r["oos_pass"]!=(not reasons) or r["advance"]!=(c["qualified"] and not reasons) or r["comparison"]!=comparison(r["training"],r["oos"]["metrics"],cfg.capital,t,o):
                raise PipelineError("OOS result decision mismatch")
            h.update(bytes.fromhex(checksum));summary.add(r);done+=1
            if r["advance"]:advance.append(i)
        if complete and done!=len(report["candidates"]):raise PipelineError("OOS result manifest incomplete")
        return done,h.hexdigest(),summary.result(),advance

    def validate_bars(self,job,ex,cfg,o):
        bars=read_oos(self.root,job,o)
        quality=partition_quality(bars,o["start_utc"],o["end_exclusive_utc"],ex["payload"]["config"],max(cfg.range_bars))
        if quality!=ex["payload"]["quality"]["oos"] or quality["decision"]!="passed":
            raise PipelineError("OOS quality no longer matches approved snapshot")
        if min(x.low for x in bars)<=cfg.spread/2+cfg.slippage:raise PipelineError("Spread/slippage exceeds reference price")
        return bars,quality

    def worker(self,owner,job,row):
        run=row["id"];attempt=row["attempt"];started=time.monotonic();prior=row["progress"].get("elapsed_seconds",0)
        try:
            s=OOSInput.model_validate(row["parameters"])
            p,ex,cfg,t,o,report=self.received(owner,job)
            if row["inputs"]!=[{"id":p["id"],"sha256":p["sha256"]}]:raise PipelineError("OOS input changed")
            bars,quality=self.validate_bars(job,ex,cfg,o);closes=daily_closes(bars)
            total=len(report["candidates"]);done,_,_,_=self.manifest(owner,job,run,report,s,cfg,t,o)
            self.store.checkpoint(owner,job,run,attempt,dict(phase="evaluating",done=done,total=total,elapsed_seconds=prior,eta_seconds=None))
            trend_cache=engine.TrendCache(bars)
            n=None;key=None
            for index,c in enumerate(report["candidates"][done:],done+1):
                with self.store.tx() as db:self.store._active(db,owner,job,run,attempt)
                i=c["id"];base=report["rows"][str(i)];params=base["parameters"]
                if n!=params["range_bars"]:
                    n=params["range_bars"];raw=engine.candidates(bars,n,cfg.pip_size);key=None
                k=tuple(params[a] for a in ("range_bars","max_range_pips","breakout_pips","body_ratio"))
                if k!=key:signals=engine.qualify(raw,cfg,params);key=k
                result=compact(engine.evaluate(bars,cfg,params,signals,detail=True,trend_cache=trend_cache),cfg.capital,closes,bars[0].time)
                reasons=failure_reasons(result["metrics"],s)
                value=dict(candidate=c,parameters=params,training=base["metrics"],oos=dict(metrics=result["metrics"],equity_curve=result["equity_curve"]),
                           comparison=comparison(base["metrics"],result["metrics"],cfg.capital,t,o),
                           failure_reasons=reasons,oos_pass=not reasons,advance=c["qualified"] and not reasons)
                elapsed=prior+time.monotonic()-started
                progress=dict(phase="evaluating",done=index,total=total,elapsed_seconds=round(elapsed,2),eta_seconds=round(elapsed/index*(total-index),2))
                with self.store.tx() as db:
                    self.store._active(db,owner,job,run,attempt)
                    db.execute("INSERT INTO oos_results VALUES(?,?,?,?)",(run,i,canonical(value),digest(value)))
                    db.execute("UPDATE runs SET progress=?,updated_at=? WHERE id=?",(canonical(progress),int(time.time()),run))
            count,checksum,summary,advance=self.manifest(owner,job,run,report,s,cfg,t,o,True)
            payload=dict(oos_result_version=1,metrics_version=METRICS_VERSION,optimizer_version=engine.VERSION,
                         candidate_package_id=p["id"],candidate_package_sha256=p["sha256"],candidate_artifact_sha256=p["payload"]["artifact"]["sha256"],
                         optimization_package_id=p["payload"]["optimization_package_id"],optimization_manifest_sha256=p["payload"]["optimization_manifest_sha256"],
                         execution_package_id=ex["id"],execution_package_sha256=ex["sha256"],dataset=ex["payload"]["dataset"],
                         training=t,oos=o,oos_config=cfg.model_dump(),quality=quality,thresholds=s.model_dump(),scope=report["config"]["scope"],
                         results=dict(run_id=run,count=count,manifest_sha256=checksum,curve_resolution="observed_utc_daily_close"),
                         summary=summary,advance_ids=advance,evaluation="frozen_candidates_oos",holdout_status="not_run")
            self.store.finish(owner,job,run,attempt,payload,"passed" if advance else "no_qualified_strategy")
        except Exception as exc:
            try:self.store.interrupt(owner,job,run,attempt,"failed",str(exc) if isinstance(exc,PipelineError) else "OOS failed; see service log")
            except PipelineError:pass
            else:logging.getLogger(__name__).exception("OOS failed")
        finally:BACKTEST_SLOT.release()

    def verify_package(self,owner,job,p):
        row=self.checked_run(owner,job,p["run_id"]);v=p["payload"]
        c,ex,cfg,t,o,report=self.received(owner,job)
        _,quality=self.validate_bars(job,ex,cfg,o)
        s=OOSInput.model_validate(row["parameters"])
        count,checksum,summary,advance=self.manifest(owner,job,row["id"],report,s,cfg,t,o,True)
        expected=dict(run_id=row["id"],count=count,manifest_sha256=checksum,curve_resolution="observed_utc_daily_close")
        if (p["type"],v["oos_result_version"],row["status"],p["decision"])!=("oos_result",1,"completed","passed" if advance else "no_qualified_strategy") or row["inputs"]!=[{"id":c["id"],"sha256":c["sha256"]}] or v["candidate_package_id"]!=c["id"] or v["candidate_package_sha256"]!=c["sha256"] or v["candidate_artifact_sha256"]!=c["payload"]["artifact"]["sha256"] or v["execution_package_id"]!=ex["id"] or v["execution_package_sha256"]!=ex["sha256"] or v["training"]!=t or v["oos"]!=o or v["oos_config"]!=cfg.model_dump() or v["quality"]!=quality or v["thresholds"]!=s.model_dump() or v["results"]!=expected or v["summary"]!=summary or v["advance_ids"]!=advance or v["holdout_status"]!="not_run" or v["evaluation"]!="frozen_candidates_oos" or v["metrics_version"]!=METRICS_VERSION or v["optimizer_version"]!=engine.VERSION or v["optimization_package_id"]!=c["payload"]["optimization_package_id"] or v["optimization_manifest_sha256"]!=c["payload"]["optimization_manifest_sha256"] or v["dataset"]!=ex["payload"]["dataset"] or v["scope"]!=report["config"]["scope"]:
            raise PipelineError("OOS package mismatch")
        return v

    def package_for(self,owner,job,run):
        self.checked_run(owner,job,run)
        p=next((x for x in self.store.overview(owner,job)["stages"][5]["outgoing"] if x["run_id"]==run),None)
        if not p:raise PipelineError("Complete OOS first")
        return p

    def page(self,owner,job,run,offset,limit,view,method,mode):
        self.checked_run(owner,job,run)
        # SQL filter/pagination; verify each returned row. Full manifest verified at handoff/export.
        predicates=["run_id=?"];args=[run]
        if view=="passed":predicates.append("json_extract(payload,'$.advance')=1")
        elif view=="failed":predicates.append("json_extract(payload,'$.candidate.qualified')=1 AND json_extract(payload,'$.advance')=0")
        elif view=="exploratory":predicates.append("json_extract(payload,'$.candidate.qualified')=0")
        if mode:
            predicates.append("json_extract(payload,'$.parameters.sizing_mode')=?");args.append(mode)
        if method:
            predicates.append("EXISTS (SELECT 1 FROM json_each(payload,'$.candidate.methods') WHERE json_extract(value,'$[0]')=?)");args.append(method)
        where=" AND ".join(predicates)
        with self.store.tx() as db:
            count=db.execute("SELECT COUNT(*) FROM oos_results WHERE "+where,args).fetchone()[0]
            items=db.execute("SELECT * FROM oos_results WHERE "+where+" ORDER BY scenario LIMIT ? OFFSET ?",[*args,limit,offset]).fetchall()
        rows=[]
        for item in items:
            r=json.loads(item["payload"])
            if digest(r)!=item["sha256"]:raise PipelineError("OOS result checksum mismatch")
            rows.append(dict(id=item["scenario"],**{k:v for k,v in r.items() if k!="oos"},oos=r["oos"]["metrics"]))
        return dict(count=count,rows=rows)

    def detail(self,owner,job,run,i):
        self.checked_run(owner,job,run)
        with self.store.tx() as db:
            r=db.execute("SELECT * FROM oos_results WHERE run_id=? AND scenario=?",(run,i)).fetchone()
            if not r:raise NotFound("OOS scenario not found")
            p=json.loads(r["payload"])
            if digest(p)!=r["sha256"]:raise PipelineError("OOS row checksum mismatch")
            return dict(id=i,**p)

    def export(self,owner,job,run,fmt):
        p=self.package_for(owner,job,run);self.verify_package(owner,job,p)
        def stream():
            if fmt=="json":
                yield canonical(dict(package=p))[:-1]+',"rows":['
                for index,(i,r,_) in enumerate(self.rows(owner,job,run)):
                    yield ("," if index else "")+canonical(dict(id=i,**r))
                yield "]}";return
            out=StringIO();w=csv.writer(out)
            w.writerow(["scenario_id","training_qualified","training_rejection","oos_pass","advance","failure_reasons","parameters","methods","training_net_profit","oos_net_profit","training_trades","oos_trades","training_drawdown_pct","oos_drawdown_pct","training_pf","oos_pf","return_retention_pct","training_metrics","oos_metrics"])
            yield out.getvalue();out.seek(0);out.truncate(0)
            for i,r,_ in self.rows(owner,job,run):
                c=r["candidate"];t=r["training"];v=r["oos"]["metrics"]
                w.writerow([i,c["qualified"],c["rejection"],r["oos_pass"],r["advance"],canonical(r["failure_reasons"]),canonical(r["parameters"]),canonical(c["methods"]),t["net_profit"],v["net_profit"],t["trades"],v["trades"],t["max_drawdown_pct"],v["max_drawdown_pct"],t["profit_factor"],v["profit_factor"],r["comparison"]["return_retention_pct"],canonical(t),canonical(v)])
                yield out.getvalue();out.seek(0);out.truncate(0)
        return stream()
