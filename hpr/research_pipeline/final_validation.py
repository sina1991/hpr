"""One nominated scenario, one independent reserved holdout, one locked request."""
import csv
from io import StringIO
import json
import logging
import threading
import time

from pydantic import Field

from ..backtest import optimization as engine
from ..backtest.engine import Candle
from ..historical import BACKTEST_SLOT
from .execution import date_bound, partition_quality
from .historical_data import verified_snapshot, immutable_write, read_artifact, job_dir, FORMAT
from .optimization import compact, daily_closes
from .oos import OOSInput, comparison, failure_reasons
from .robustness import ENGINE as ROB_ENGINE
from .store import PipelineError, NotFound, canonical

STAGE="final_validation"
ENGINE="final-validation-1"
POLICY="owner_symbol_period_overlap_and_snapshot_hash_v1"


class FinalInput(OOSInput):
    min_retention_pct: float=Field(50,ge=0,le=100)
    confirm_unseen: bool=False


def overlap(a,b,c,d):
    return a<d and c<b


def read_holdout(root,job,d):
    if d["partition"]!="holdout":raise PipelineError("Only reserved Holdout may be evaluated")
    start,end=date_bound(d["start"]),date_bound(d["end_exclusive"])
    bars=[]
    for line in verified_snapshot(root,job,d).splitlines(keepends=True):
        try:
            row=json.loads(line)
            if not isinstance(row,list) or len(row)!=6 or not line.endswith(b"\n") or any(type(x) not in (int,float) for x in row[1:5]):
                raise ValueError("Invalid row")
            bar=Candle(*row)
        except (ValueError,TypeError,OverflowError) as exc:raise PipelineError("Invalid Holdout candle") from exc
        if not start<=bar.time<end or (bars and bar.time<=bars[-1].time):
            raise PipelineError("Holdout candle outside reserved boundary or unordered")
        bars.append(bar)
    if (len(bars),bars[0].time if bars else None,bars[-1].time if bars else None)!=(d["count"],d["first"],d["last"]):
        raise PipelineError("Holdout metadata mismatch")
    return bars


class FinalValidation:
    def __init__(self,root,store,robustness):
        self.root=root;self.store=store;self.robustness=robustness
        with store.tx() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS holdout_claims(
                run_id TEXT PRIMARY KEY REFERENCES runs(id),owner TEXT NOT NULL,job_id TEXT NOT NULL REFERENCES jobs(id),
                symbol TEXT NOT NULL,start_utc INTEGER NOT NULL,end_exclusive_utc INTEGER NOT NULL,
                snapshot_sha256 TEXT NOT NULL,created_at INTEGER NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS batch_forward(job,id,owner,symbol,start_utc,end_exclusive_utc,settings,report,PRIMARY KEY(job,id))""")
            db.execute("""CREATE TABLE IF NOT EXISTS batch_holdout(
                job_id TEXT PRIMARY KEY REFERENCES jobs(id), batch TEXT NOT NULL, owner TEXT NOT NULL,
                symbol TEXT NOT NULL, start_utc INTEGER NOT NULL, end_exclusive_utc INTEGER NOT NULL,
                snapshot_sha256 TEXT NOT NULL, nomination TEXT NOT NULL, report TEXT)""")
            db.execute("CREATE INDEX IF NOT EXISTS holdout_owner_market ON holdout_claims(owner,symbol,start_utc,end_exclusive_utc)")

    def received(self,owner,job,verify=False):
        incoming=self.store.incoming(owner,job,STAGE)
        if len(incoming)!=1:raise PipelineError("Send a passed Robustness result first")
        p=incoming[0];v=p["payload"]
        if (p["type"],p["stage"],p["engine_version"],p["decision"])!=("robustness_result","robustness",ROB_ENGINE,"passed") or v["robustness_result_version"]!=1 or v["evaluation"]!="research_only_robustness" or v["holdout_status"]!="not_run" or v["nominated_id"] not in v["advance_ids"]:
            raise PipelineError("Unsupported or unqualified Robustness result")
        if verify:self.robustness.verify_package(owner,job,p)
        ex=self.store.package(owner,job,v["execution_package_id"])
        ref=v["dataset"];dataset=self.store.package(owner,job,ref["package_id"])
        if ex["sha256"]!=v["execution_package_sha256"] or ex["payload"]["dataset"]!=ref or dataset["type"]!="dataset" or dataset["decision"]!="passed" or dataset["sha256"]!=ref["package_sha256"]:
            raise PipelineError("Final Validation ancestry mismatch")
        data=dataset["payload"];research=data["partitions"]["research"];hold=data["partitions"].get("holdout")
        if data["period"]!="M1" or data["timezone"]!="UTC" or data["symbol"]!=ref["symbol"] or data["source"]!=ref["source"] or research["sha256"]!=ref["research_sha256"]:
            raise PipelineError("Invalid dataset specification")
        cfg=engine.OptimizationConfig.model_validate(v["oos_config"])
        sid=v["nominated_id"];params=v["nominated_parameters"]
        if dict(enumerate(cfg.scenarios(),1)).get(sid)!=params or cfg.validation_start is not None:
            raise PipelineError("Frozen nomination mismatch")
        if hold:
            a,b=date_bound(hold["start"]),date_bound(hold["end_exclusive"])
            r0,r1=date_bound(research["start"]),date_bound(research["end_exclusive"])
            if hold["partition"]!="holdout" or hold["format"]!=FORMAT or a>=b or overlap(a,b,r0,r1) or hold["sha256"]==research["sha256"] or data["holdout_policy"]!="reserved_not_for_optimization" or not r0<=v["training"]["start_utc"]<v["training"]["end_exclusive_utc"]==v["oos"]["start_utc"]<v["oos"]["end_exclusive_utc"]<=r1:
                raise PipelineError("Holdout is not separate from the entire original research period")
        return p,ex,dataset,cfg,hold

    def bounds(self,d):return date_bound(d["start"]),date_bound(d["end_exclusive"])

    def conflict(self,db,owner,dataset,hold,exclude_run=None):
        """Conservative owner-wide ledger; never expose another job's content."""
        a,b=self.bounds(hold);symbol=dataset["payload"]["symbol"]
        if db.execute("SELECT 1 FROM batch_forward WHERE (owner=? OR ?) AND symbol=? AND start_utc<? AND end_exclusive_utc>?",(owner,self.store.shared,symbol,b,a)).fetchone():
            return "holdout_overlaps_batch_paper"
        if db.execute("""SELECT 1 FROM batch_holdout WHERE (owner=? OR ?)
                       AND (snapshot_sha256=? OR (symbol=? AND start_utc<? AND end_exclusive_utc>?))""",
                       (owner,self.store.shared,hold["sha256"],symbol,b,a)).fetchone():
            return "holdout_previously_claimed"
        if db.execute("""SELECT 1 FROM holdout_claims WHERE (owner=? OR ?) AND run_id!=?
                       AND (snapshot_sha256=? OR (symbol=? AND start_utc<? AND end_exclusive_utc>?))""",
                       (owner,self.store.shared,exclude_run or "",hold["sha256"],symbol,b,a)).fetchone():
            return "holdout_previously_claimed"
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='paper_claims'").fetchone() and db.execute(
            "SELECT 1 FROM paper_claims WHERE (owner=? OR ?) AND symbol=? AND start_utc<? AND end_exclusive_utc>?",(owner,self.store.shared,symbol,b,a)).fetchone():
            return "holdout_overlaps_prior_paper"
        # Include every historical request (even incomplete) to conservatively prevent
        # validation on a range already requested for research in any job/source.
        for r in db.execute("""SELECT r.parameters FROM runs r JOIN jobs j ON j.id=r.job_id
                              WHERE (j.owner=? OR ?) AND r.stage='historical_data' AND r.engine_version='historical-data-1'""",(owner,self.store.shared)):
            x=json.loads(r["parameters"]);rr=x["ranges"]["research"]
            if x["symbol"]==symbol and overlap(a,b,date_bound(rr["start"]),date_bound(rr["end_exclusive"])):
                return "holdout_overlaps_prior_research"
        # Exact byte identity is also prohibited if a research dataset was relabelled.
        for r in db.execute("""SELECT p.job_id,p.id FROM packages p JOIN jobs j ON j.id=p.job_id
                              WHERE (j.owner=? OR ?) AND p.type='dataset' AND p.engine_version='historical-data-1'""",(owner,self.store.shared)):
            x=self.store._package(db,r["job_id"],r["id"])["payload"]["partitions"]["research"]
            if x["sha256"]==hold["sha256"]:return "holdout_overlaps_prior_research"
        return None

    def status(self,owner,job,dataset,hold):
        if not hold:return "holdout_not_reserved"
        a,b=self.bounds(hold)
        if b-a>93*86400:return "holdout_exceeds_93_days"
        with self.store.tx() as db:
            existing=db.execute("SELECT run_id FROM holdout_claims WHERE job_id=? AND (owner=? OR ?)",(job,owner,self.store.shared)).fetchone()
            if existing:return "locked_to_this_job"
            return self.conflict(db,owner,dataset,hold) or "available"

    def preview(self,owner,job):
        p,ex,dataset,cfg,hold=self.received(owner,job)
        v=p["payload"]
        return dict(nominated_id=v["nominated_id"],parameters=v["nominated_parameters"],nomination_rule=v["nomination_rule"],
                    dataset=v["dataset"],training=v["training"],oos=v["oos"],holdout=hold,
                    holdout_status=self.status(owner,job,dataset,hold),config=cfg.model_dump(),quality_settings={k:ex["payload"]["config"][k] for k in ("min_candles","min_weekdays","min_daily_coverage_pct","max_daily_gap_minutes","min_eligible_windows")},
                    defaults=FinalInput().model_dump(),policy=POLICY)

    def checked_run(self,owner,job,run):
        r=self.store.run(owner,job,run)
        if r["stage"]!=STAGE or r["engine_version"]!=ENGINE:raise NotFound("Final Validation run not found")
        return r

    def start(self,owner,job,s):
        p,ex,dataset,cfg,hold=self.received(owner,job)
        if not s.confirm_unseen:raise PipelineError("Confirm this holdout was not previously inspected or used for selection")
        if not hold:raise PipelineError("No reserved Holdout; create a research job with independent reserved data")
        a,b=self.bounds(hold)
        if b-a>93*86400:raise PipelineError("Holdout exceeds 93 days; reserve a supported independent range in a new job")
        # No Holdout read until this transaction locks both criteria and the data claim.
        def claim(db,run):
            reason=self.conflict(db,owner,dataset,hold)
            if reason:raise PipelineError(reason)
            db.execute("INSERT INTO holdout_claims VALUES(?,?,?,?,?,?,?,?)",(run,owner,job,dataset["payload"]["symbol"],a,b,hold["sha256"],int(time.time())))
        out=self.store.reserve(owner,job,STAGE,s.model_dump(),ENGINE,on_new=claim)
        if not out["duplicate"]:
            row=out["run"]
            self.store.checkpoint(owner,job,row["id"],row["attempt"],dict(done=0,total=1,phase="verifying",elapsed_seconds=0))
            self.launch(owner,job,row)
            out["run"]=self.checked_run(owner,job,row["id"])
        return out

    def check_claim(self,db,owner,job,run,dataset,hold,check_conflict=False):
        a,b=self.bounds(hold)
        claim=db.execute("SELECT * FROM holdout_claims WHERE run_id=?",(run,)).fetchone()
        if not claim or (not self.store.shared and claim["owner"] != owner) or (claim["job_id"],claim["symbol"],claim["start_utc"],claim["end_exclusive_utc"],claim["snapshot_sha256"])!=(job,dataset["payload"]["symbol"],a,b,hold["sha256"]):
            raise PipelineError("Holdout reservation mismatch")
        if check_conflict:
            reason=self.conflict(db,owner,dataset,hold,run)
            if reason:raise PipelineError(reason)
        return dict(policy=POLICY,run_id=run,created_at=claim["created_at"],scope="same_account_local_registry",snapshot_sha256=hold["sha256"])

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
        if row["status"]=="running" and not row["progress"]:raise PipelineError("Preparing Final Validation; retry shortly")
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

    def baseline(self,owner,job,p):
        v=p["payload"];i=v["nominated_id"]
        oos=self.store.package(owner,job,v["oos_package_id"])
        r=self.robustness.oos.detail(owner,job,oos["run_id"],i)
        if not r["advance"] or r["parameters"]!=v["nominated_parameters"]:
            raise PipelineError("Nominated OOS baseline mismatch")
        return r

    def evaluate(self,owner,job,row,p,ex,dataset,cfg,hold,s):
        run=row["id"];attempt=row["attempt"];start,end=self.bounds(hold);v=p["payload"];params=v["nominated_parameters"]
        with self.store.tx() as db:
            self.store._active(db,owner,job,run,attempt)
            claim=self.check_claim(db,owner,job,run,dataset,hold,True)
        bars=read_holdout(self.root,job,hold)
        quality=partition_quality(bars,start,end,ex["payload"]["config"],max(cfg.range_bars))
        if bars and min(x.low for x in bars)<=cfg.spread/2+cfg.slippage:
            quality["issues"].append("execution_cost_exceeds_price");quality["decision"]="insufficient_data"
        config=engine.OptimizationConfig.model_validate(dict(cfg.model_dump(),start=start,end=end-60))
        base=self.baseline(owner,job,p)
        if quality["decision"]=="passed":
            self.store.checkpoint(owner,job,run,attempt,dict(done=0,total=1,phase="evaluating",elapsed_seconds=0))
            result=engine.evaluate(bars,config,params,engine.qualify(engine.candidates(bars,params["range_bars"],config.pip_size),config,params),detail=True)
            small=compact(result,config.capital,daily_closes(bars),bars[0].time)
            metrics=small["metrics"]
            cmp=comparison(base["oos"]["metrics"],metrics,config.capital,v["oos"],dict(start_utc=start,end_exclusive_utc=end))
            retention=cmp["return_retention_pct"]
            reasons=failure_reasons(metrics,s)
            if retention is None or retention<s.min_retention_pct:reasons.append("retention")
            decision="passed" if not reasons else "failed"
            report=dict(metrics=metrics,equity_curve=small["equity_curve"],trades=result["trades"],orders=result["order_history"],comparison=cmp)
        else:
            reasons=quality["issues"];decision="insufficient_data"
            report=dict(metrics=None,equity_curve=[],trades=[],orders=[],comparison=None)
        return claim,config,quality,base,decision,reasons,report

    def worker(self,owner,job,row):
        run=row["id"];attempt=row["attempt"];started=time.monotonic()
        try:
            s=FinalInput.model_validate(row["parameters"])
            p,ex,dataset,cfg,hold=self.received(owner,job,True)
            if not s.confirm_unseen or not hold or row["inputs"]!=[{"id":p["id"],"sha256":p["sha256"]}]:raise PipelineError("Locked input mismatch")
            claim,config,quality,base,decision,reasons,report=self.evaluate(owner,job,row,p,ex,dataset,cfg,hold,s)
            v=p["payload"];artifact=dict(scenario_id=v["nominated_id"],parameters=v["nominated_parameters"],**report)
            raw=canonical(artifact).encode();checksum=immutable_write(job_dir(self.root,job,"final-validation"),raw,".json")
            payload=dict(validation_result_version=1,optimizer_version=engine.VERSION,robustness_package_id=p["id"],robustness_package_sha256=p["sha256"],
                         robustness_manifest_sha256=v["results"]["manifest_sha256"],execution_package_id=ex["id"],execution_package_sha256=ex["sha256"],
                         dataset=v["dataset"],training=v["training"],oos=v["oos"],holdout=hold,holdout_config=config.model_dump(),
                         nominated_id=v["nominated_id"],nominated_parameters=v["nominated_parameters"],nomination_rule=v["nomination_rule"],
                         thresholds=s.model_dump(),quality=quality,independence=claim,
                         training_metrics=base["training"],oos_metrics=base["oos"]["metrics"],holdout_metrics=report["metrics"],comparison=report["comparison"],
                         failure_reasons=reasons,artifact=dict(sha256=checksum,bytes=len(raw),trades=len(report["trades"]),orders=len(report["orders"])),
                         evaluation="single_frozen_candidate_holdout",holdout_status="evaluated" if report["metrics"] is not None else "insufficient_data")
            # Recheck prior research and publish under the same registry transaction to
            # avoid a concurrent overlapping historical request slipping in before finish.
            def finalize(db):
                self.check_claim(db,owner,job,run,dataset,hold,True)
                db.execute("UPDATE runs SET progress=? WHERE id=?",(canonical(dict(done=1,total=1,phase="completed",elapsed_seconds=round(time.monotonic()-started,2))),run))
            self.store.finish(owner,job,run,attempt,payload,decision,on_finish=finalize)
        except Exception as exc:
            try:self.store.interrupt(owner,job,run,attempt,"failed",str(exc) if isinstance(exc,PipelineError) else "Final Validation failed; see service log")
            except PipelineError:pass
            else:logging.getLogger(__name__).exception("Final Validation failed")
        finally:BACKTEST_SLOT.release()

    def package_for(self,owner,job,run):
        self.checked_run(owner,job,run)
        p=next((x for x in self.store.overview(owner,job)["stages"][7]["outgoing"] if x["run_id"]==run),None)
        if not p:raise PipelineError("Complete Final Validation first")
        return p

    def artifact(self,job,p):
        d=p["payload"]["artifact"];raw=read_artifact(self.root,job,"final-validation",d["sha256"],".json")
        if len(raw)!=d["bytes"]:raise PipelineError("Final Validation artifact size mismatch")
        a=json.loads(raw)
        if len(a["trades"])!=d["trades"] or len(a["orders"])!=d["orders"]:raise PipelineError("Final Validation ledger count mismatch")
        return a

    def verify_package(self,owner,job,p):
        row=self.checked_run(owner,job,p["run_id"])
        incoming,ex,dataset,cfg,hold=self.received(owner,job,True)
        v=p["payload"];b=incoming["payload"];s=FinalInput.model_validate(row["parameters"])
        if not hold:raise PipelineError("Missing reserved Holdout")
        start,end=self.bounds(hold);config=engine.OptimizationConfig.model_validate(dict(cfg.model_dump(),start=start,end=end-60))
        with self.store.tx() as db:claim=self.check_claim(db,owner,job,row["id"],dataset,hold)
        # Revalidate snapshot bytes (no new backtest or candidate selection).
        verified_snapshot(self.root,job,hold)
        base=self.baseline(owner,job,incoming);a=self.artifact(job,p)
        expected=dict(validation_result_version=1,optimizer_version=engine.VERSION,robustness_package_id=incoming["id"],robustness_package_sha256=incoming["sha256"],robustness_manifest_sha256=b["results"]["manifest_sha256"],
                      execution_package_id=ex["id"],execution_package_sha256=ex["sha256"],dataset=b["dataset"],training=b["training"],oos=b["oos"],holdout=hold,holdout_config=config.model_dump(),
                      nominated_id=b["nominated_id"],nominated_parameters=b["nominated_parameters"],nomination_rule=b["nomination_rule"],thresholds=s.model_dump(),independence=claim,training_metrics=base["training"],oos_metrics=base["oos"]["metrics"],
                      holdout_metrics=a["metrics"],comparison=a["comparison"],evaluation="single_frozen_candidate_holdout")
        if p["type"]!="validation_result" or row["status"]!="completed" or not s.confirm_unseen or row["inputs"]!=[{"id":incoming["id"],"sha256":incoming["sha256"]}] or any(v[k]!=value for k,value in expected.items()) or a["scenario_id"]!=b["nominated_id"] or a["parameters"]!=b["nominated_parameters"]:
            raise PipelineError("Final Validation package lineage mismatch")
        m=a["metrics"];q=v["quality"]
        if m is None:
            reasons=q["issues"];decision="insufficient_data";status="insufficient_data"
            if q["decision"]!="insufficient_data" or not reasons or a["equity_curve"] or a["trades"] or a["orders"] or a["comparison"] is not None:raise PipelineError("Invalid insufficient-data report")
        else:
            cmp=comparison(base["oos"]["metrics"],m,config.capital,b["oos"],dict(start_utc=start,end_exclusive_utc=end))
            reasons=failure_reasons(m,s)
            if cmp["return_retention_pct"] is None or cmp["return_retention_pct"]<s.min_retention_pct:reasons.append("retention")
            decision="passed" if not reasons else "failed";status="evaluated"
            if q["decision"]!="passed" or cmp!=a["comparison"] or m["trades"]!=len(a["trades"]) or a["equity_curve"][0]["equity"]!=config.capital or a["equity_curve"][-1]["equity"]!=m["final_equity"]:
                raise PipelineError("Final Validation metric mismatch")
        if p["decision"]!=decision or v["failure_reasons"]!=reasons or v["holdout_status"]!=status:raise PipelineError("Final Validation decision mismatch")
        return v

    def result(self,owner,job,run):
        p=self.package_for(owner,job,run);a=self.artifact(job,p)
        return dict(package=p,equity_curve=a["equity_curve"],trade_count=len(a["trades"]),order_count=len(a["orders"]))

    def trades(self,owner,job,run,offset,limit):
        p=self.package_for(owner,job,run);a=self.artifact(job,p)
        return dict(count=len(a["trades"]),rows=a["trades"][offset:offset+limit])

    def export(self,owner,job,run,fmt):
        p=self.package_for(owner,job,run);self.verify_package(owner,job,p);a=self.artifact(job,p)
        if fmt=="json":return iter([canonical(dict(package=p,report=a))])
        def stream():
            buf=StringIO();w=csv.writer(buf)
            # Fixed columns incl complete trade JSON for audit; zero trades still export summary.
            w.writerow(["scenario_id","decision","row_type","entry_time","exit_time","side","lots","quantity","entry_price","sl","tp","exit_price","net_profit","reason","detail_json"])
            w.writerow([a["scenario_id"],p["decision"],"summary",*([""]*11),canonical(p["payload"])])
            yield buf.getvalue();buf.seek(0);buf.truncate()
            for t in a["trades"]:
                w.writerow([a["scenario_id"],p["decision"],"trade",*[t.get(k) for k in ("entry_time","exit_time","side","lots","quantity","entry_price","sl","tp","exit_price","net_profit","reason")],canonical(t)])
                yield buf.getvalue();buf.seek(0);buf.truncate()
        return stream()
