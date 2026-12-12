"""Stage 6: deterministic training-only candidate selection and cost stress."""
import csv
from collections import defaultdict
from hashlib import sha256
from io import StringIO
import json
import logging
import math
from statistics import median
import threading
import time
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..backtest import optimization as engine
from ..backtest.advanced_ranking import METHODS, AXES, ranks
from ..historical import BACKTEST_SLOT
from .historical_data import immutable_write, job_dir, read_artifact
from .optimization import ENGINE as OPT_ENGINE, training_bars
from .store import PipelineError, NotFound, canonical, digest

STAGE = "scenario_selection"
ENGINE = "training-selection-1"
METRICS = dict(profit="net_profit",drawdown="max_drawdown_pct",profit_factor="profit_factor",
               win_rate="win_rate",recovery="recovery_factor",expectancy="expectancy",
               sharpe="sharpe_ratio",sortino="sortino_ratio",calmar="calmar_ratio",
               stability="equity_stability",ulcer="ulcer_index",trades="trades",
               losing_streak="losing_streak",monthly="monthly_consistency",weekly="weekly_consistency")
LOWER = {"drawdown","ulcer","losing_streak"}
COMPONENTS = (*METRICS,"neighbors","cost")
MODES = ("fixed_volume","initial_risk","equity_risk")
DEFAULT_WEIGHTS = dict(profit=25,drawdown=25,profit_factor=15,stability=15,expectancy=10,trades=10)
Method = Literal[*METHODS]
Mode = Literal[*MODES]
Weight = Annotated[float, Field(ge=0,le=100)]

class Stress(BaseModel):
    model_config=ConfigDict(extra="forbid",allow_inf_nan=False)
    spread_ticks: float=Field(2,ge=0,le=10000)
    slippage_ticks: float=Field(1,ge=0,le=10000)
    commission_usd: float=Field(1,ge=0,le=100000)

class SelectionInput(BaseModel):
    model_config=ConfigDict(extra="forbid",allow_inf_nan=False)
    methods: list[Method]=Field(default_factory=lambda:list(METHODS),min_length=1,max_length=20)
    sizing_modes: list[Mode]=Field(default_factory=lambda:list(MODES),min_length=1,max_length=3)
    scope: Literal["top_n","filtered","profitable","exhaustive"]="top_n"
    top_n: int=Field(10,ge=1,le=200)
    min_trades: int=Field(20,ge=1,le=10000000)
    min_pf: float=Field(1.2,ge=0,le=100000)
    max_drawdown_pct: float=Field(20,ge=0,le=100000)
    profitable_only: bool=True
    allow_lossless: bool=True
    weights: dict[str,Weight]=Field(default_factory=lambda:dict(DEFAULT_WEIGHTS))
    stress: list[Stress]=Field(default_factory=lambda:[Stress()],max_length=4)

    @model_validator(mode="after")
    def check(self):
        if len(set(self.methods))!=len(self.methods) or len(set(self.sizing_modes))!=len(self.sizing_modes):
            raise ValueError("Duplicate method or sizing mode")
        if set(self.weights)-set(COMPONENTS) or not any(self.weights.values()):
            raise ValueError("Provide positive weights for supported components")
        if len({canonical(s.model_dump()) for s in self.stress})!=len(self.stress):
            raise ValueError("Duplicate cost profiles")
        if any(not (s.spread_ticks or s.slippage_ticks or s.commission_usd) for s in self.stress):
            raise ValueError("Cost increments cannot all be zero")
        if self.needs_cost and not self.stress:raise ValueError("Cost ranking requires a stress profile")
        return self

    @property
    def needs_cost(self):
        return "cost" in self.methods or ("balanced" in self.methods and self.weights.get("cost",0)>0)

    def normalized(self):
        d=self.model_dump()
        d["methods"]=[k for k in METHODS if k in self.methods]
        d["sizing_modes"]=[k for k in MODES if k in self.sizing_modes]
        d["weights"]={k:self.weights.get(k,0) for k in COMPONENTS}
        d["stress"]=sorted(d["stress"],key=canonical) if self.needs_cost else []
        if self.scope!="top_n":d["top_n"]=10
        return d


def rejection(row,s):
    p,m=row["parameters"],row["metrics"]
    if p["sizing_mode"] not in s.sizing_modes:return "sizing"
    if m["trades"]<s.min_trades:return "trades"
    if s.profitable_only and m["net_profit"]<=0:return "profit"
    pf=m["profit_factor"]
    if pf is None:
        if not (s.allow_lossless and m["gross_profit"]>0 and m["gross_loss"]==0):return "pf_undefined"
    elif pf<s.min_pf:return "pf"
    if m["max_drawdown_pct"]>s.max_drawdown_pct:return "drawdown"
    return None


def neighbors(rows):
    # Adjacent values on one grid axis, all other axes and risk settings identical.
    buckets=defaultdict(list)
    for sid,row in rows.items():
        p=row["parameters"]
        for axis in AXES:
            buckets[(axis,canonical({k:v for k,v in p.items() if k!=axis}))].append((p[axis],sid))
    adjacent=defaultdict(list)
    for points in buckets.values():
        points.sort()
        for (_,a),(_,b) in zip(points,points[1:]):
            adjacent[a].append(rows[b]["metrics"]["net_profit"])
            adjacent[b].append(rows[a]["metrics"]["net_profit"])
    return {i:dict(score=median(v),count=len(v),positive_pct=100*sum(x>0 for x in v)/len(v)) for i,v in adjacent.items()}


def select(rows,s,costs):
    rejected=defaultdict(int); eligible={}; reasons={}
    for sid,row in rows.items():
        reason=rejection(row,s)
        if reason:rejected[reason]+=1;reasons[sid]=reason
        else:eligible[sid]=row
    near=neighbors(rows) if "neighbors" in s.methods or ("balanced" in s.methods and s.weights.get("neighbors",0)) else {}
    groups=defaultdict(list)
    for sid,row in eligible.items():groups[row["parameters"]["sizing_mode"]].append(sid)
    rankings={method:{} for method in s.methods}
    membership=defaultdict(list)
    for mode,ids in sorted(groups.items()):
        raw={}
        for sid in ids:
            m=rows[sid]["metrics"]
            vals={k:(-m[v] if k in LOWER and m[v] is not None else m[v]) for k,v in METRICS.items()}
            # Lossless positive trades rank above finite PF, without exporting a fictitious number.
            if vals["profit_factor"] is None and m["gross_profit"]>0 and m["gross_loss"]==0:
                vals["profit_factor"]=math.inf
            vals.update(neighbors=near.get(sid,{}).get("score"),cost=costs.get(sid,{}).get("score"))
            raw[sid]=vals
        pct={k:ranks({i:raw[i][k] for i in ids}) for k in COMPONENTS}
        if "balanced" in s.methods:
            weights={k:w for k,w in s.weights.items() if w}
            for sid in ids:
                raw[sid]["balanced"]=sum(pct[k].get(sid,0)*w for k,w in weights.items())/sum(weights.values()) if any(sid in pct[k] for k in weights) else None
            pct["balanced"]=ranks({i:raw[i]["balanced"] for i in ids})
        if "consensus" in s.methods:
            voters=[k for k in s.methods if k in pct]
            if not voters:voters=list(METRICS)
            for sid in ids:
                raw[sid]["consensus"]=sum(pct[k].get(sid,0) for k in voters)/len(voters) if any(sid in pct[k] for k in voters) else None
        for method in s.methods:
            if method=="pareto":
                ordered=sorted(ids,key=lambda i:(-raw[i]["profit"],-raw[i]["drawdown"],i))
                best=-math.inf;last=None;front=[]
                for sid in ordered:
                    point=(raw[sid]["profit"],raw[sid]["drawdown"])
                    if point[1]>best or point==last:
                        front.append(sid);best=point[1];last=point
                ranked=[[sid,None] for sid in front]
            else:
                ordered=sorted((i for i in ids if raw[i][method] is not None),key=lambda i:(-raw[i][method],i))
                ranked=[[sid,None if not math.isfinite(raw[sid][method]) else -raw[sid][method] if method in LOWER else raw[sid][method]] for sid in ordered]
            rankings[method][mode]=ranked
            for index,(sid,_) in enumerate(ranked[:s.top_n] if s.scope=="top_n" else ranked,1):
                membership[sid].append([method,mode,index])
    if not eligible:candidates=[]
    elif s.scope=="top_n":candidates=sorted(membership)
    elif s.scope=="filtered":candidates=sorted(eligible)
    else:candidates=sorted(i for i,row in rows.items() if row["parameters"]["sizing_mode"] in s.sizing_modes and (s.scope=="exhaustive" or row["metrics"]["net_profit"]>0))
    return dict(total=len(rows),eligible_count=len(eligible),rejected=dict(rejected),rankings=rankings,
                candidates=[dict(id=i,qualified=i in eligible,rejection=reasons.get(i),methods=membership[i]) for i in candidates],
                rows={str(i):dict(parameters=row["parameters"],metrics=row["metrics"],neighbor=near.get(i),cost=costs.get(i),rejection=reasons.get(i)) for i,row in rows.items()})


class ScenarioSelection:
    def __init__(self,root,store,optimization):
        self.root=root;self.store=store;self.optimization=optimization
        with store.tx() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS selection_costs(
                run_id TEXT NOT NULL REFERENCES runs(id),scenario INTEGER NOT NULL,payload TEXT NOT NULL,sha256 TEXT NOT NULL,
                PRIMARY KEY(run_id,scenario))""")

    def received(self,owner,job):
        incoming=self.store.incoming(owner,job,STAGE)
        if len(incoming)!=1:raise PipelineError("Send completed Optimization first")
        p=incoming[0];v=p["payload"]
        if (p["type"],p["stage"],p["engine_version"],p["decision"])!=("optimization_result","optimization",OPT_ENGINE,"not_evaluated") or v["optimization_result_version"]!=1 or v["metrics_version"]!=1 or v["optimizer_version"]!=engine.VERSION or v["evaluation"]!="training_only" or v["oos_status"]!="not_run":
            raise PipelineError("Unsupported training optimization")
        self.optimization.verify_package(owner,job,p)
        cfg=engine.OptimizationConfig.model_validate(v["training_config"])
        if cfg.validation_start is not None:raise PipelineError("Training only")
        return p,cfg

    def checked_run(self,owner,job,run):
        r=self.store.run(owner,job,run)
        if r["stage"]!=STAGE or r["engine_version"]!=ENGINE:raise NotFound("Selection run not found")
        return r

    def start(self,owner,job,s):
        # Full manifest verified in worker, duplicate requests never rerun.
        incoming=self.store.incoming(owner,job,STAGE)
        if len(incoming)!=1:raise PipelineError("Send completed Optimization first")
        result=self.store.reserve(owner,job,STAGE,s.normalized(),ENGINE)
        if not result["duplicate"]:
            self.store.checkpoint(owner,job,result["run"]["id"],result["run"]["attempt"],dict(phase="preparing",done=0,total=0))
            self.launch(owner,job,result["run"])
            result["run"]=self.checked_run(owner,job,result["run"]["id"])
        return result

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
        if row["status"]=="running" and not row["progress"]:
            raise PipelineError("Preparing selection; retry shortly")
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

    def worker(self,owner,job,row):
        run=row["id"];attempt=row["attempt"]
        try:
            s=SelectionInput.model_validate(row["parameters"])
            p,cfg=self.received(owner,job);v=p["payload"]
            if row["inputs"]!=[{"id":p["id"],"sha256":p["sha256"]}]:raise PipelineError("Input changed")
            rows={}
            h=sha256()
            for sid,value,checksum in self.optimization.rows(owner,job,p["run_id"]):
                if digest(value)!=checksum:raise PipelineError("Optimization row checksum mismatch")
                h.update(bytes.fromhex(checksum));rows[sid]={k:value[k] for k in ("parameters","metrics")}
            if len(rows)!=v["results"]["count"] or h.hexdigest()!=v["results"]["manifest_sha256"]:raise PipelineError("Optimization manifest mismatch")
            eligible=[i for i,r in rows.items() if rejection(r,s) is None]
            costs={};total=len(eligible) if s.needs_cost else 0
            self.store.checkpoint(owner,job,run,attempt,dict(phase="cost_stress" if total else "ranking",done=0,total=total,profiles=len(s.stress)))
            if total:
                stress=[engine.OptimizationConfig.model_validate(dict(cfg.model_dump(),spread=cfg.spread+c.spread_ticks*cfg.tick_size,
                      slippage=cfg.slippage+c.slippage_ticks*cfg.tick_size,commission=cfg.commission+c.commission_usd)) for c in s.stress]
                bars=training_bars(self.root,job,v["training"]);last_n=None;key=None
                with self.store.tx() as db:
                    for r in db.execute("SELECT * FROM selection_costs WHERE run_id=?",(run,)):
                        data=json.loads(r["payload"])
                        if r["scenario"] not in eligible or digest(data)!=r["sha256"]:raise PipelineError("Cost checkpoint mismatch")
                        costs[r["scenario"]]=data
                self.store.checkpoint(owner,job,run,attempt,dict(phase="cost_stress",done=len(costs),total=total,profiles=len(stress)))
                trend_cache=engine.TrendCache(bars)
                for sid in eligible:
                    if sid in costs:continue
                    with self.store.tx() as db:self.store._active(db,owner,job,run,attempt)
                    params=rows[sid]["parameters"]
                    if last_n!=params["range_bars"]:
                        last_n=params["range_bars"];raw=engine.candidates(bars,last_n,cfg.pip_size);key=None
                    k=tuple(params[a] for a in AXES[:-1])
                    if k!=key:signals=engine.qualify(raw,cfg,params);key=k
                    results=[]
                    for c in stress:
                        m=engine.evaluate(bars,c,params,signals,trend_cache=trend_cache)["metrics"]
                        results.append(dict(spread=c.spread,slippage=c.slippage,commission=c.commission,
                                            **{k:m[k] for k in ("net_profit","trades","max_drawdown_pct","profit_factor")}))
                    data=dict(score=min([rows[sid]["metrics"]["net_profit"]]+[r["net_profit"] for r in results]),profiles=results)
                    with self.store.tx() as db:
                        self.store._active(db,owner,job,run,attempt)
                        db.execute("INSERT INTO selection_costs VALUES(?,?,?,?)",(run,sid,canonical(data),digest(data)))
                        db.execute("UPDATE runs SET progress=?,updated_at=? WHERE id=?",(canonical(dict(phase="cost_stress",done=len(costs)+1,total=total,profiles=len(stress))),int(time.time()),run))
                    costs[sid]=data
            self.store.checkpoint(owner,job,run,attempt,dict(phase="ranking",done=total,total=total))
            report=select(rows,s,costs)
            report.update(config=s.normalized(),optimization_package_id=p["id"],optimization_package_sha256=p["sha256"],optimization_manifest_sha256=v["results"]["manifest_sha256"],evaluation="training_only")
            content=canonical(report).encode()
            checksum=immutable_write(job_dir(self.root,job,"selection"),content,".json")
            payload=dict(candidate_set_version=1,optimization_package_id=p["id"],optimization_package_sha256=p["sha256"],
                         optimization_run_id=p["run_id"],optimization_manifest_sha256=v["results"]["manifest_sha256"],
                         execution_package_id=v["execution_package_id"],execution_package_sha256=v["execution_package_sha256"],training_sha256=v["training"]["sha256"],
                         config=s.normalized(),total=report["total"],eligible_count=report["eligible_count"],candidate_count=len(report["candidates"]),
                         rejected=report["rejected"],method_counts={m:{g:len(ids) for g,ids in groups.items()} for m,groups in report["rankings"].items()},
                         leaders={m:{g:ids[0][0] if ids else None for g,ids in groups.items()} for m,groups in report["rankings"].items()},
                         artifact=dict(sha256=checksum,bytes=len(content),format="selection-json-v1"),evaluation="training_only",oos_status="not_run",reason=None if report["candidates"] else "no_eligible_scenarios" if not report["eligible_count"] else "no_rankable_scenarios")
            self.store.finish(owner,job,run,attempt,payload,"passed" if report["candidates"] else "no_qualified_strategy")
        except Exception as exc:
            try:self.store.interrupt(owner,job,run,attempt,"failed",str(exc) if isinstance(exc,PipelineError) else "Selection failed; see service log")
            except PipelineError:pass
            else:logging.getLogger(__name__).exception("Scenario selection failed")
        finally:BACKTEST_SLOT.release()

    def verify_package(self,owner,job,p):
        row=self.checked_run(owner,job,p["run_id"]);opt,_=self.received(owner,job);v=p["payload"]
        if p["type"]!="candidate_set" or v["candidate_set_version"]!=1 or v["evaluation"]!="training_only" or v["oos_status"]!="not_run" or v["optimization_run_id"]!=opt["run_id"] or v["execution_package_id"]!=opt["payload"]["execution_package_id"] or v["execution_package_sha256"]!=opt["payload"]["execution_package_sha256"] or v["training_sha256"]!=opt["payload"]["training"]["sha256"] or row["status"]!="completed" or row["inputs"]!=[{"id":opt["id"],"sha256":opt["sha256"]}] or v["optimization_package_id"]!=opt["id"] or v["optimization_package_sha256"]!=opt["sha256"] or v["optimization_manifest_sha256"]!=opt["payload"]["results"]["manifest_sha256"] or v["config"]!=row["parameters"]:
            raise PipelineError("Selection lineage mismatch")
        return self.read_report(job,p)

    def read_report(self,job,p):
        v=p["payload"];a=v["artifact"]
        raw=read_artifact(self.root,job,"selection",a["sha256"],".json")
        if len(raw)!=a["bytes"]:raise PipelineError("Selection artifact size mismatch")
        report=json.loads(raw)
        if a["format"]!="selection-json-v1" or report["evaluation"]!="training_only" or report["optimization_package_sha256"]!=v["optimization_package_sha256"] or report["total"]!=v["total"] or report["rejected"]!=v["rejected"] or (p["decision"]=="passed")!=bool(report["candidates"]) or report["config"]!=v["config"] or report["optimization_package_id"]!=v["optimization_package_id"] or report["optimization_manifest_sha256"]!=v["optimization_manifest_sha256"] or len(report["candidates"])!=v["candidate_count"] or report["eligible_count"]!=v["eligible_count"] or {m:{g:len(ids) for g,ids in groups.items()} for m,groups in report["rankings"].items()}!=v["method_counts"] or {m:{g:ids[0][0] if ids else None for g,ids in groups.items()} for m,groups in report["rankings"].items()}!=v["leaders"]:
            raise PipelineError("Selection artifact mismatch")
        return report

    def package_for(self,owner,job,run):
        self.checked_run(owner,job,run)
        p=next((x for x in self.store.overview(owner,job)["stages"][4]["outgoing"] if x["run_id"]==run),None)
        if not p:raise PipelineError("Complete selection first")
        return p

    def page(self,owner,job,run,method,mode,offset,limit):
        p=self.package_for(owner,job,run);r=self.read_report(job,p)
        if method=="candidates":items=[(x["id"],None,x) for x in r["candidates"]]
        elif method in r["rankings"]:
            items=[(i,score,None) for i,score in r["rankings"][method].get(mode,[])]
        else:raise PipelineError("Unknown ranking")
        return dict(count=len(items),rows=[dict(id=i,score=score,**r["rows"][str(i)],membership=c) for i,score,c in items[offset:offset+limit]])

    def export(self,owner,job,run,fmt):
        p=self.package_for(owner,job,run);r=self.verify_package(owner,job,p)
        if fmt=="json":return iter([canonical(dict(package=p,report=r))])
        def stream():
            out=StringIO();w=csv.writer(out)
            w.writerow(["method","sizing_mode","rank","scenario_id","score","qualified","candidate","net_profit","drawdown_pct","trades","profit_factor","parameters","cost","neighbors","rejection"])
            yield out.getvalue();out.seek(0);out.truncate(0)
            candidates={x["id"] for x in r["candidates"]}
            def line(method,mode,rank,i,score):
                row=r["rows"][str(i)];m=row["metrics"]
                w.writerow([method,mode,rank,i,score,row["rejection"] is None,i in candidates,m["net_profit"],m["max_drawdown_pct"],m["trades"],m["profit_factor"],canonical(row["parameters"]),canonical(row["cost"]),canonical(row["neighbor"]),row["rejection"]])
                value=out.getvalue();out.seek(0);out.truncate(0);return value
            for method,groups in r["rankings"].items():
                for mode,items in groups.items():
                    for rank,(i,score) in enumerate(items,1):yield line(method,mode,rank,i,score)
            for i in sorted(candidates):yield line("candidate",r["rows"][str(i)]["parameters"]["sizing_mode"],None,i,None)
        return stream()
