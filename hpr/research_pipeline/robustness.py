"""Stage 8: fixed-candidate research robustness, never the independent holdout."""
from bisect import bisect_left
import csv
from hashlib import sha256
from io import StringIO
import json
import logging
import random
import threading
import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..backtest import optimization as engine
from ..historical import BACKTEST_SLOT
from .optimization import compact, daily_closes, training_bars
from .oos import ENGINE as OOS_ENGINE
from .selection import Stress
from .store import PipelineError, NotFound, canonical, digest

STAGE="robustness"
ENGINE="robustness-1"
AXES=("range_bars","max_range_pips","breakout_pips","body_ratio","rr")
MODULES=("sensitivity","cost","walk_forward","monte_carlo")
NOMINATION="highest worst cost retention; neighbor pass rate; minimum walk-forward mode pass rate; Monte Carlo p05 return; lowest OOS drawdown; lowest scenario ID"


class RobustnessInput(BaseModel):
    model_config=ConfigDict(extra="forbid",allow_inf_nan=False)
    stress: list[Stress]=Field(default_factory=lambda:[Stress()],min_length=1,max_length=4)
    min_cost_retention_pct: float=Field(50,ge=0,le=100)
    max_stress_dd_pct: float=Field(25,ge=0,le=100000)
    min_neighbor_pass_pct: float=Field(60,ge=0,le=100)
    min_neighbor_count: int=Field(1,ge=1,le=10)
    min_neighbor_retention_pct: float=Field(50,ge=0,le=100)
    walk_mode: Literal["rolling","anchored","both"]="both"
    train_days: int=Field(10,ge=1,le=92)
    test_days: int=Field(5,ge=1,le=92)
    min_folds: int=Field(2,ge=1,le=92)
    min_fold_trades: int=Field(5,ge=1,le=100000)
    min_fold_pass_pct: float=Field(60,ge=0,le=100)
    mc_paths: int=Field(500,ge=10,le=2000)
    mc_seed: int=Field(42,ge=0,le=2**31-1)
    mc_min_trades: int=Field(20,ge=1,le=100000)
    mc_min_positive_pct: float=Field(90,ge=0,le=100)
    mc_max_p95_dd_pct: float=Field(25,ge=0,le=100000)

    @model_validator(mode="after")
    def check(self):
        profiles=[canonical(p.model_dump()) for p in self.stress]
        if len(set(profiles))!=len(profiles) or any(not any(p.model_dump().values()) for p in self.stress):
            raise ValueError("Cost profiles must be distinct and nonzero")
        return self


def neighbors(cfg,params,ids):
    for axis in AXES:
        values=sorted(getattr(cfg,axis));index=values.index(params[axis])
        for j in (index-1,index+1):
            if 0<=j<len(values):
                variant=dict(params,**{axis:values[j]})
                yield axis,ids[canonical(variant)],variant


def folds(start,end,s,mode):
    """Complete UTC calendar windows; test windows never overlap within a mode."""
    train=s.train_days*86400;test=s.test_days*86400
    split=start+train
    while split+test<=end:
        yield (start if mode=="anchored" else split-train,split,split+test)
        split+=test


def evaluate(bars,cfg,params,detail=False,raw=None):
    if raw is None:raw=engine.candidates(bars,params["range_bars"],cfg.pip_size)
    return engine.evaluate(bars,cfg,params,engine.qualify(raw,cfg,params),detail=detail)


def metrics(result):
    return {k:result["metrics"][k] for k in ("net_profit","max_drawdown_pct","trades","profit_factor","win_rate")}


def gate(m,dd,min_trades=1,min_profit=0):
    return m is not None and m["trades"]>=min_trades and m["net_profit"]>0 and m["net_profit"]>=min_profit and m["max_drawdown_pct"]<=dd


def monte_carlo(profits,capital,s,sid,active=lambda:None):
    """IID bootstrap of realized dollar P&L, not dynamic sizing or intrabar DD."""
    n=len(profits);seed=int.from_bytes(sha256(f"{s.mc_seed}:{sid}".encode()).digest()[:8],"big")
    out=dict(trades=n,seed=seed,paths=0,positive_pct=None,p05_return_pct=None,median_return_pct=None,p95_return_pct=None,p95_drawdown_pct=None,ruin_pct=None,passed=False)
    if n<s.mc_min_trades:return dict(out,status="insufficient_trades")
    # Explicit safety limit; never silently truncate a requested experiment.
    if n*s.mc_paths>10_000_000:return dict(out,status="draw_budget_exceeded")
    rng=random.Random(seed);returns=[];dds=[];ruin=0
    for i in range(s.mc_paths):
        if i%20==0:active()
        balance=peak=capital;dd=0;ruined=False
        for p in rng.choices(profits,k=n):
            balance+=p;peak=max(peak,balance);dd=max(dd,100*(peak-balance)/peak)
            ruined=ruined or balance<=0
        returns.append(100*(balance-capital)/capital);dds.append(dd);ruin+=ruined
    returns.sort();dds.sort()
    def q(values,p):return values[int((len(values)-1)*p)]
    positive=100*sum(p>0 for p in returns)/len(returns);drawdown=q(dds,.95)
    return dict(out,status="completed",paths=s.mc_paths,positive_pct=positive,p05_return_pct=q(returns,.05),median_return_pct=q(returns,.5),p95_return_pct=q(returns,.95),p95_drawdown_pct=drawdown,ruin_pct=100*ruin/s.mc_paths,passed=positive>=s.mc_min_positive_pct and drawdown<=s.mc_max_p95_dd_pct and ruin==0)


def evaluate_candidate(row,cfg,bars,all_bars,t,o,s,ids,active=lambda:None):
    params=row["parameters"];sid=row["candidate"]["id"]
    raw=engine.candidates(bars,params["range_bars"],cfg.pip_size)
    detail=evaluate(bars,cfg,params,True,raw)
    baseline=compact(detail,cfg.capital,daily_closes(bars),bars[0].time)
    if dict(metrics=baseline["metrics"],equity_curve=baseline["equity_curve"])!=row["oos"]:
        raise PipelineError("Robustness baseline differs from frozen OOS")
    base=baseline["metrics"];profit=base["net_profit"]
    profits=[x["net_profit"] for x in detail["trades"]]
    del detail,baseline
    variants=[]
    for axis,i,p in neighbors(cfg,params,ids):
        active()
        m=metrics(evaluate(bars,cfg,p,raw=raw if axis!="range_bars" else None))
        variants.append(dict(id=i,axis=axis,parameters=p,metrics=m,retention_pct=m["net_profit"]/profit*100,passed=gate(m,s.max_stress_dd_pct,min_profit=profit*s.min_neighbor_retention_pct/100)))
    count=len(variants);rate=100*sum(v["passed"] for v in variants)/count if count else 0
    sensitivity=dict(neighbors=variants,count=count,pass_pct=rate,passed=count>=s.min_neighbor_count and rate>=s.min_neighbor_pass_pct)
    costs=[]
    for p in s.stress:
        active()
        c=engine.OptimizationConfig.model_validate(dict(cfg.model_dump(),spread=cfg.spread+p.spread_ticks*cfg.tick_size,slippage=cfg.slippage+p.slippage_ticks*cfg.tick_size,commission=cfg.commission+p.commission_usd))
        valid=min(b.low for b in bars)>c.spread/2+c.slippage
        m=metrics(evaluate(bars,c,params,raw=raw)) if valid else None
        costs.append(dict(profile=p.model_dump(),spread=c.spread,slippage=c.slippage,commission=c.commission,metrics=m,retention_pct=m["net_profit"]/profit*100 if m else None,passed=gate(m,s.max_stress_dd_pct,min_profit=profit*s.min_cost_retention_pct/100)))
    cost=dict(profiles=costs,worst_retention_pct=min(v["retention_pct"] for v in costs) if all(v["retention_pct"] is not None for v in costs) else None,passed=all(v["passed"] for v in costs))
    del raw
    times=[b.time for b in all_bars];modes={}
    def window(a,b):
        active()
        data=all_bars[bisect_left(times,a):bisect_left(times,b)]
        if len(data)<=params["range_bars"] or min(x.low for x in data)<=cfg.spread/2+cfg.slippage:return None
        c=engine.OptimizationConfig.model_validate(dict(cfg.model_dump(),start=a,end=b-60))
        return metrics(evaluate(data,c,params))
    for mode in ("rolling","anchored") if s.walk_mode=="both" else (s.walk_mode,):
        values=[]
        for a,b,c in folds(t["start_utc"],o["end_exclusive_utc"],s,mode):
            train=window(a,b);test=window(b,c)
            values.append(dict(train_start=a,test_start=b,test_end_exclusive=c,training=train,test=test,passed=gate(train,s.max_stress_dd_pct,s.min_fold_trades) and gate(test,s.max_stress_dd_pct,s.min_fold_trades)))
        n=len(values);rate=100*sum(v["passed"] for v in values)/n if n else 0
        modes[mode]=dict(folds=values,count=n,pass_pct=rate,passed=n>=s.min_folds and rate>=s.min_fold_pass_pct)
    walk=dict(modes=modes,passed=all(v["passed"] for v in modes.values()))
    mc=monte_carlo(profits,cfg.capital,s,sid,active)
    tests=dict(sensitivity=sensitivity,cost=cost,walk_forward=walk,monte_carlo=mc)
    reasons=[k for k in MODULES if not tests[k]["passed"]]
    return dict(candidate=row["candidate"],parameters=params,baseline=base,tests=tests,failure_reasons=reasons,advance=not reasons)


def nomination(r):
    t=r["tests"]
    return (-t["cost"]["worst_retention_pct"],-t["sensitivity"]["pass_pct"],-min(v["pass_pct"] for v in t["walk_forward"]["modes"].values()),-t["monte_carlo"]["p05_return_pct"],r["baseline"]["max_drawdown_pct"],r["candidate"]["id"])


class Robustness:
    def __init__(self,root,store,oos):
        self.root=root;self.store=store;self.oos=oos
        with store.tx() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS robustness_results(
                run_id TEXT NOT NULL REFERENCES runs(id),scenario INTEGER NOT NULL,payload TEXT NOT NULL,sha256 TEXT NOT NULL,
                PRIMARY KEY(run_id,scenario))""")

    def received(self,owner,job,verify=True):
        incoming=self.store.incoming(owner,job,STAGE)
        if len(incoming)!=1:raise PipelineError("Send a passed OOS result first")
        p=incoming[0];v=p["payload"]
        if (p["type"],p["stage"],p["engine_version"],p["decision"])!=("oos_result","oos",OOS_ENGINE,"passed") or v["oos_result_version"]!=1 or v["evaluation"]!="frozen_candidates_oos" or v["holdout_status"]!="not_run" or not v["advance_ids"]:
            raise PipelineError("Unsupported OOS result")
        if verify:self.oos.verify_package(owner,job,p)
        _,ex,cfg,t,o,_=self.oos.received(owner,job,verify=False)
        return p,ex,cfg,t,o

    def preview(self,owner,job):
        p,ex,cfg,t,o=self.received(owner,job,False)
        return dict(candidate_count=len(p["payload"]["advance_ids"]),training=t,oos=o,config=cfg.model_dump(),defaults=RobustnessInput().model_dump())

    def checked_run(self,owner,job,run):
        r=self.store.run(owner,job,run)
        if r["stage"]!=STAGE or r["engine_version"]!=ENGINE:raise NotFound("Robustness run not found")
        return r

    def start(self,owner,job,s):
        p,ex,cfg,t,o=self.received(owner,job,False)
        r=self.store.reserve(owner,job,STAGE,s.model_dump(),ENGINE)
        if not r["duplicate"]:
            row=r["run"]
            self.store.checkpoint(owner,job,row["id"],row["attempt"],dict(done=0,total=len(p["payload"]["advance_ids"]),phase="verifying",elapsed_seconds=0,eta_seconds=None))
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
        if row["status"]=="running" and not row["progress"]:raise PipelineError("Preparing Robustness; retry shortly")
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
                batch=db.execute("SELECT * FROM robustness_results WHERE run_id=? AND scenario>? ORDER BY scenario LIMIT 200",(run,last)).fetchall()
            if not batch:return
            for r in batch:
                last=r["scenario"];p=json.loads(r["payload"])
                if digest(p)!=r["sha256"]:raise PipelineError("Robustness result checksum mismatch")
                yield last,p,r["sha256"]

    def manifest(self,owner,job,run,p,complete=False):
        h=sha256();counts=dict(total=0,advance=0,**{k:0 for k in MODULES});advance=[];best=None
        ids=p["payload"]["advance_ids"]
        original=(r for i,r,_ in self.oos.rows(owner,job,p["run_id"]) if r["advance"])
        for i,r,checksum in self.rows(owner,job,run):
            base=next(original,None);index=counts["total"]
            if index>=len(ids) or i!=ids[index] or base is None or any(r[k]!=base[k] for k in ("candidate","parameters")) or r["baseline"]!=base["oos"]["metrics"]:
                raise PipelineError("Robustness lineage mismatch")
            reasons=[k for k in MODULES if not r["tests"][k]["passed"]]
            if r["failure_reasons"]!=reasons or r["advance"]!=(not reasons):raise PipelineError("Robustness decision mismatch")
            counts["total"]+=1
            for k in MODULES:counts[k]+=int(r["tests"][k]["passed"])
            if r["advance"]:
                advance.append(i);counts["advance"]+=1
                if best is None or nomination(r)<nomination(best):best=r
            h.update(bytes.fromhex(checksum))
        if complete and counts["total"]!=len(ids):raise PipelineError("Robustness manifest incomplete")
        return counts,h.hexdigest(),advance,best

    def worker(self,owner,job,row):
        run=row["id"];attempt=row["attempt"];started=time.monotonic();prior=row["progress"].get("elapsed_seconds",0)
        try:
            s=RobustnessInput.model_validate(row["parameters"])
            p,ex,cfg,t,o=self.received(owner,job)
            if row["inputs"]!=[{"id":p["id"],"sha256":p["sha256"]}]:raise PipelineError("Robustness input changed")
            bars,_=self.oos.validate_bars(job,ex,cfg,o)
            train=training_bars(self.root,job,t);all_bars=train+bars;del train
            ids={canonical(v):i for i,v in enumerate(cfg.scenarios(),1)}
            total=len(p["payload"]["advance_ids"]);counts,_,_,_=self.manifest(owner,job,run,p);done=counts["total"]
            self.store.checkpoint(owner,job,run,attempt,dict(phase="evaluating",done=done,total=total,elapsed_seconds=prior,eta_seconds=None))
            def active():
                with self.store.tx() as db:self.store._active(db,owner,job,run,attempt)
            index=0
            for i,base,_ in self.oos.rows(owner,job,p["run_id"]):
                if not base["advance"]:continue
                index+=1
                if index<=done:continue
                active()
                value=evaluate_candidate(base,cfg,bars,all_bars,t,o,s,ids,active)
                elapsed=prior+time.monotonic()-started
                progress=dict(phase="evaluating",done=index,total=total,elapsed_seconds=round(elapsed,2),eta_seconds=round(elapsed/index*(total-index),2))
                with self.store.tx() as db:
                    self.store._active(db,owner,job,run,attempt)
                    db.execute("INSERT INTO robustness_results VALUES(?,?,?,?)",(run,i,canonical(value),digest(value)))
                    db.execute("UPDATE runs SET progress=?,updated_at=? WHERE id=?",(canonical(progress),int(time.time()),run))
            payload=self.payload(owner,job,run,p,ex,cfg,t,o,s)
            self.store.finish(owner,job,run,attempt,payload,"passed" if payload["advance_ids"] else "no_qualified_strategy")
        except Exception as exc:
            try:self.store.interrupt(owner,job,run,attempt,"failed",str(exc) if isinstance(exc,PipelineError) else "Robustness failed; see service log")
            except PipelineError:pass
            else:logging.getLogger(__name__).exception("Robustness failed")
        finally:BACKTEST_SLOT.release()

    def payload(self,owner,job,run,p,ex,cfg,t,o,s):
        counts,checksum,advance,best=self.manifest(owner,job,run,p,True)
        return dict(robustness_result_version=1,oos_package_id=p["id"],oos_package_sha256=p["sha256"],oos_manifest_sha256=p["payload"]["results"]["manifest_sha256"],
                    execution_package_id=ex["id"],execution_package_sha256=ex["sha256"],dataset=ex["payload"]["dataset"],
                    training=t,oos=o,oos_config=cfg.model_dump(),thresholds=s.model_dump(),results=dict(run_id=run,count=counts["total"],manifest_sha256=checksum),
                    summary=counts,advance_ids=advance,nominated_id=best["candidate"]["id"] if best else None,nominated_parameters=best["parameters"] if best else None,
                    nomination_rule=NOMINATION,evaluation="research_only_robustness",holdout_status="not_run")

    def verify_package(self,owner,job,p):
        row=self.checked_run(owner,job,p["run_id"])
        incoming,ex,cfg,t,o=self.received(owner,job)
        s=RobustnessInput.model_validate(row["parameters"])
        expected=self.payload(owner,job,row["id"],incoming,ex,cfg,t,o,s)
        if p["type"]!="robustness_result" or row["status"]!="completed" or row["inputs"]!=[{"id":incoming["id"],"sha256":incoming["sha256"]}] or p["payload"]!=expected or p["decision"]!=("passed" if expected["advance_ids"] else "no_qualified_strategy"):
            raise PipelineError("Robustness package mismatch")
        return expected

    def package_for(self,owner,job,run):
        self.checked_run(owner,job,run)
        p=next((x for x in self.store.overview(owner,job)["stages"][6]["outgoing"] if x["run_id"]==run),None)
        if not p:raise PipelineError("Complete Robustness first")
        return p

    def page(self,owner,job,run,offset,limit,view):
        self.checked_run(owner,job,run)
        where="run_id=?"+(" AND json_extract(payload,'$.advance')="+("1" if view=="passed" else "0") if view!="all" else "")
        with self.store.tx() as db:
            count=db.execute("SELECT COUNT(*) FROM robustness_results WHERE "+where,(run,)).fetchone()[0]
            items=db.execute("SELECT * FROM robustness_results WHERE "+where+" ORDER BY scenario LIMIT ? OFFSET ?",(run,limit,offset)).fetchall()
        rows=[]
        for item in items:
            r=json.loads(item["payload"])
            if digest(r)!=item["sha256"]:raise PipelineError("Robustness result checksum mismatch")
            tests=r["tests"]
            rows.append(dict(id=item["scenario"],parameters=r["parameters"],baseline=r["baseline"],advance=r["advance"],failure_reasons=r["failure_reasons"],
                sensitivity={k:v for k,v in tests["sensitivity"].items() if k!="neighbors"},cost={k:v for k,v in tests["cost"].items() if k!="profiles"},
                walk_forward=dict(passed=tests["walk_forward"]["passed"],modes={k:{a:b for a,b in v.items() if a!="folds"} for k,v in tests["walk_forward"]["modes"].items()}),monte_carlo=tests["monte_carlo"]))
        return dict(count=count,rows=rows)

    def detail(self,owner,job,run,i):
        self.checked_run(owner,job,run)
        with self.store.tx() as db:
            r=db.execute("SELECT * FROM robustness_results WHERE run_id=? AND scenario=?",(run,i)).fetchone()
            if not r:raise NotFound("Robustness scenario not found")
            p=json.loads(r["payload"])
            if digest(p)!=r["sha256"]:raise PipelineError("Robustness row checksum mismatch")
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
            w.writerow(["scenario_id","advance","nominated","failure_reasons","parameters","baseline","sensitivity","cost","walk_forward","monte_carlo"])
            yield out.getvalue();out.seek(0);out.truncate(0)
            for i,r,_ in self.rows(owner,job,run):
                w.writerow([i,r["advance"],i==p["payload"]["nominated_id"],canonical(r["failure_reasons"]),canonical(r["parameters"]),canonical(r["baseline"]),*[canonical(r["tests"][k]) for k in MODULES]])
                yield out.getvalue();out.seek(0);out.truncate(0)
        return stream()
