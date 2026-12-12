"""Stage 4: research-only quality gate and frozen execution/partition contract."""
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..backtest.engine import Candle
from ..backtest.optimization import (OptimizationConfig, Nonnegative, SizingMode,
                                     MAX_SCENARIOS, VERSION as OPTIMIZATION_VERSION)
from ..historical import day_stamp
from .historical_data import verified_snapshot, immutable_write, job_dir, FORMAT
from .store import PipelineError
from .strategy_configuration import ENGINE as STRATEGY_ENGINE

STAGE = "backtest_quality"
ENGINE = "execution-spec-1"
SPEC_VERSION = 1
MAX_DAYS = 93
Positive = Annotated[float,Field(ge=1e-12,le=100000)]
POLICY = {
    "calendar": "weekday_utc_proxy_not_exchange_calendar",
    "data": "closed_m1_only_no_imputation",
    "price_model": "source_quote_as_reference_plus_symmetric_half_spread_and_slippage",
    "commission": "fixed_account_usd_per_side_not_per_lot",
    "account_currency": "USD",
    "entry": "next_exact_m1_open_after_closed_signal",
    "gaps": "reset_detector_expire_missing_next_open_fill_open_gap_at_open",
    "ambiguous_m1": "sl_first",
    "position_limit": "one_per_scenario",
    "partition_end": "force_close_at_last_close_separate_portfolios",
    "risk": "planned_stop_loss_includes_round_trip_costs_gaps_can_exceed_budget",
    "equity_risk": "realized_balance_at_entry_flat_before_entry",
    "lot_rounding": "round_down_reject_below_minimum",
    "swap": "not_simulated", "margin": "not_simulated",
    "drawdown": "m1_close_mark_to_market_not_intrabar",
    "holdout": "not_read_in_stage_4",
    "optimization": "training_only_oos_deferred_to_stage_7"
}


def date_bound(value):
    try:
        d=date.fromisoformat(value)
        if d.isoformat()!=value:raise ValueError()
        return day_stamp(d)
    except (ValueError,TypeError):
        raise PipelineError("Use UTC dates in YYYY-MM-DD format") from None


def minute_bound(value):
    try:
        d=datetime.strptime(value,"%Y-%m-%dT%H:%M").replace(tzinfo=timezone.utc)
        if d.strftime("%Y-%m-%dT%H:%M")!=value:raise ValueError()
        return int(d.timestamp())
    except (ValueError,TypeError):
        raise PipelineError("Use UTC split YYYY-MM-DDTHH:MM") from None


def utc_minute(stamp):
    return datetime.fromtimestamp(stamp,timezone.utc).strftime("%Y-%m-%dT%H:%M")


def multiple(value,step):
    return Decimal(str(value)) % Decimal(str(step)) == 0


class ExecutionInput(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True,allow_inf_nan=False,validate_default=True)
    start: str
    end_exclusive: str
    oos_start: str
    capital: Annotated[float,Field(gt=0,le=1e12)]=10000
    sizing_modes: list[SizingMode]=Field(default_factory=lambda:["initial_risk","equity_risk"],min_length=1,max_length=3)
    risk_percent: list[Annotated[float,Field(gt=0,le=100)]]=Field(default_factory=lambda:[1.],min_length=1,max_length=20)
    fixed_lots: Positive | None=1
    contract_size: Positive=100
    lot_step: Positive=.01
    min_lot: Positive=.01
    max_lot: Positive=100
    pip_size: Positive=.01
    tick_size: Positive=.001
    spread: Nonnegative=0
    slippage: Nonnegative=0
    commission: Nonnegative=0
    min_candles: Annotated[int,Field(ge=1,le=133920)]=1000
    min_weekdays: Annotated[int,Field(ge=1,le=67)]=3
    min_daily_coverage_pct: Annotated[float,Field(ge=50,le=100)]=80
    max_daily_gap_minutes: Annotated[int,Field(ge=0,le=720)]=240
    min_eligible_windows: Annotated[int,Field(ge=1,le=133920)]=100

    @model_validator(mode="after")
    def check(self):
        if len(set(self.sizing_modes))!=len(self.sizing_modes) or len(set(self.risk_percent))!=len(self.risk_percent):
            raise ValueError("Duplicate sizing modes or risk percentages")
        if self.min_lot>self.max_lot or not multiple(self.min_lot,self.lot_step) or not multiple(self.max_lot,self.lot_step):
            raise ValueError("Lot limits must be ordered multiples of lot step")
        if self.pip_size<self.tick_size or not multiple(self.pip_size,self.tick_size):
            raise ValueError("Pip must be a positive integer multiple of Tick")
        if "fixed_volume" in self.sizing_modes:
            if self.fixed_lots is None or not self.min_lot<=self.fixed_lots<=self.max_lot or not multiple(self.fixed_lots,self.lot_step):
                raise ValueError("Fixed lots must match lot limits and step")
            if Decimal(str(self.fixed_lots))*Decimal(str(self.contract_size))>1000000:
                raise ValueError("Fixed asset units exceed engine limit")
        start,end,split=self.bounds()
        if not start<split<end or end-start>MAX_DAYS*86400:
            raise ValueError("Split must be strictly inside a UTC range of at most 93 days")
        return self

    def bounds(self):
        return date_bound(self.start),date_bound(self.end_exclusive),minute_bound(self.oos_start)

    def normalized(self):
        v=self.model_dump(mode="json")
        v["sizing_modes"]=sorted(v["sizing_modes"])
        v["risk_percent"]=sorted(v["risk_percent"]) if any(m!="fixed_volume" for m in v["sizing_modes"]) else [1.]
        if "fixed_volume" not in v["sizing_modes"]:v["fixed_lots"]=None
        for key in ("spread","slippage","commission"):v[key]=v[key] or 0.
        return v


def instrument(symbol):
    if symbol=="XAUUSD":return dict(contract_size=100.,pip_size=.01,tick_size=.001)
    if symbol=="EURUSD":return dict(contract_size=100000.,pip_size=.0001,tick_size=.00001)
    raise PipelineError("Unsupported instrument for USD account simulation")


def parse_research(root,job,descriptor,start,end,split):
    """Validate all research rows, materialize only selected partition bytes. Never read holdout."""
    raw=verified_snapshot(root,job,descriptor)
    result={"training": ([],bytearray()),"oos": ([],bytearray())}
    lower,upper=date_bound(descriptor["start"]),date_bound(descriptor["end_exclusive"])
    previous=None;first=None;count=0
    for line in BytesIO(raw):
        try:
            row=json.loads(line)
            if (not isinstance(row,list) or len(row)!=6 or not line.endswith(b"\n")
                    or any(type(x) not in (int,float) for x in row[1:5])):
                raise ValueError("Invalid snapshot row")
            bar=Candle(*row)
        except (ValueError,TypeError,OverflowError) as exc:
            raise PipelineError("Invalid research candle") from exc
        if not lower<=bar.time<upper or (previous is not None and bar.time<=previous):
            raise PipelineError("Research timestamps are not strictly ordered in UTC bounds")
        if first is None:first=bar.time
        previous=bar.time;count+=1
        if start<=bar.time<end:
            section="training" if bar.time<split else "oos"
            result[section][0].append(bar)
            result[section][1].extend(line)
    if count!=descriptor["count"] or first!=descriptor["first"] or previous!=descriptor["last"]:
        raise PipelineError("Research snapshot metadata does not match candles")
    return result


def partition_quality(bars,start,end,config,max_window,*,detail_gaps=False):
    """Conservative weekday proxy; weekends are reported, not treated as missing market time."""
    by_day=defaultdict(list)
    gaps=missing=longest=run=eligible=0
    previous=None
    for b in bars:
        by_day[b.time//86400*86400].append(b.time)
        if previous is not None and b.time!=previous+60:
            gaps+=1;missing+=(b.time-previous)//60-1
            eligible+=max(0,run-max_window-1);run=0
        run+=1;longest=max(longest,run);previous=b.time
    eligible+=max(0,run-max_window-1)
    daily=[];issues=[]
    day=start//86400*86400
    weekdays=expected=observed=0
    worst_gap=0
    while day<end:
        a,b=max(start,day),min(end,day+86400)
        ts=by_day[day]
        minutes=(b-a)//60
        label=datetime.fromtimestamp(day,timezone.utc).date()
        if label.weekday()<5:
            weekdays+=1;expected+=minutes;observed+=len(ts)
            prev=a-60;gap=0;gap_start=None
            for t in ts:
                size=(t-prev)//60-1
                if size>gap:gap,gap_start=size,prev+60
                prev=t
            size=(b-prev)//60-1
            if size>gap:gap,gap_start=size,prev+60
            coverage=len(ts)*100/minutes
            status="passed" if ts and coverage>=config["min_daily_coverage_pct"] and gap<=config["max_daily_gap_minutes"] else "insufficient_data"
            worst_gap=max(worst_gap,gap)
            daily.append(dict(date=label.isoformat(),expected_minutes=minutes,count=len(ts),coverage_pct=round(coverage,4),
                              largest_missing_minutes=gap,status=status))
            if detail_gaps:
                daily[-1].update(gap_start_utc=utc_minute(gap_start) if gap_start is not None else None,
                                 gap_end_exclusive_utc=utc_minute(gap_start+gap*60) if gap_start is not None else None)
        day+=86400
    bad=[d["date"] for d in daily if d["status"]!="passed"]
    if len(bars)<max(config["min_candles"],max_window+2):issues.append("minimum_candles")
    if weekdays<config["min_weekdays"]:issues.append("minimum_weekdays")
    if eligible<config["min_eligible_windows"]:issues.append("minimum_contiguous_windows")
    if bad:issues.append("weekday_coverage_or_gap")
    return dict(count=len(bars),first=bars[0].time if bars else None,last=bars[-1].time if bars else None,
                weekday_days=weekdays,weekday_expected_minutes=expected,weekday_observed_minutes=observed,
                weekday_coverage_pct=round(observed*100/expected,4) if expected else None,
                weekend_candles=len(bars)-observed,internal_gaps=gaps,internal_missing_minutes=missing,
                leading_missing_minutes=(bars[0].time-start)//60 if bars else None,
                trailing_missing_minutes=(end-60-bars[-1].time)//60 if bars else None,
                longest_contiguous_bars=longest,eligible_contiguous_windows=eligible,
                max_window=max_window,worst_weekday_gap_minutes=worst_gap,insufficient_days=bad,
                daily=daily,issues=issues,decision="insufficient_data" if issues else "passed")


def optimization_config(strategy,configuration,start,end):
    """Only one partition at a time; no automatic validation/OOS in legacy optimizer."""
    fields={k:v for k,v in strategy.items() if k!="strategy"}
    fields.update({k:configuration[k] for k in ("capital","sizing_modes","risk_percent","contract_size","lot_step",
                   "min_lot","max_lot","pip_size","tick_size","spread","slippage","commission")})
    fields["quantity"]=float(Decimal(str(configuration["fixed_lots"]))*Decimal(str(configuration["contract_size"]))) if configuration["fixed_lots"] is not None else 1.
    return OptimizationConfig(start=start,end=end-60,validation_start=None,**fields)


class ExecutionConfiguration:
    def __init__(self,root,store,strategy):
        self.root=root;self.store=store;self.strategy=strategy

    def received(self,owner,job):
        incoming=self.store.incoming(owner,job,STAGE)
        if len(incoming)!=1:raise PipelineError("Send a Strategy Specification package first")
        package=incoming[0]
        if (package["stage"],package["type"],package["engine_version"],package["decision"])!=(
                "strategy_configuration","strategy_spec",STRATEGY_ENGINE,"not_evaluated"):
            raise PipelineError("Unsupported Strategy Specification")
        self.strategy.verify_package(owner,job,package)
        reference=package["payload"]["dataset"]
        dataset=self.store.package(owner,job,reference["package_id"])
        if dataset["sha256"]!=reference["package_sha256"] or package["inputs"]!=[{"id":dataset["id"],"sha256":dataset["sha256"]}]:
            raise PipelineError("Dataset ancestry mismatch")
        research=dataset["payload"]["partitions"]["research"]
        if research["sha256"]!=reference["research_sha256"] or research["partition"]!="research":
            raise PipelineError("Research ancestry mismatch")
        return package,research

    def quality_plan(self,owner,job,package):
        ref=package["payload"]["dataset"]
        return self.store.package(owner,job,ref["package_id"])["payload"].get("quality_plan")

    def defaults(self,owner,job):
        package,research=self.received(owner,job)
        lower,upper=date_bound(research["start"]),date_bound(research["end_exclusive"])
        start=max(lower,upper-MAX_DAYS*86400);span=upper-start
        split=start+max(60,span//3*2//60*60)
        # Prefer an exact UTC day boundary for multi-day windows.
        if span>=3*86400:split=start+max(1,(span//86400)*2//3)*86400
        config=ExecutionInput(start=utc_minute(start)[:10],end_exclusive=utc_minute(upper)[:10],oos_start=utc_minute(split),
                              **instrument(package["payload"]["dataset"]["symbol"])).model_dump(mode="json")
        plan=self.quality_plan(owner,job,package)
        if plan:
            config.update(start=research["start"],end_exclusive=research["end_exclusive"],
                          oos_start=plan["oos_start"]+"T00:00",**plan["thresholds"])
        return dict(config=config,quality_locked=bool(plan),research_start=research["start"],research_end_exclusive=research["end_exclusive"],
                    max_days=MAX_DAYS,max_combinations=MAX_SCENARIOS,policy=POLICY,
                    strategy_combinations=package["payload"]["grid"]["combination_count"],
                    range_truncated=lower<start)

    def specification(self,owner,job,value):
        config=ExecutionInput.model_validate(value).normalized()
        start,end,split=ExecutionInput.model_validate(config).bounds()
        package,research=self.received(owner,job)
        if not date_bound(research["start"])<=start<split<end<=date_bound(research["end_exclusive"]):
            raise PipelineError("Training and OOS must be within the research partition")
        plan=self.quality_plan(owner,job,package)
        if plan and (config["start"]!=research["start"] or config["end_exclusive"]!=research["end_exclusive"]
                     or split!=date_bound(plan["oos_start"]) or
                     any(config[k]!=v for k,v in plan["thresholds"].items())):
            raise PipelineError("Dataset dates and quality thresholds are locked in Historical Data")
        strat=package["payload"]["config"]
        train_config=optimization_config(strat,config,start,split)
        oos_config=optimization_config(strat,config,split,end)
        # No actual backtest is executed here.
        data=parse_research(self.root,job,research,start,end,split)
        quality={};partitions={};artifacts={}
        warnings=["Weekday UTC proxy is not a verified exchange calendar; holidays and session breaks are not inferred.",
                  "Reference OHLC is not actual bid/ask execution; symmetric spread, slippage and fixed per-side commission are simulated.",
                  "No swap, margin, liquidity, leverage or intrabar drawdown model. Broker instrument and lot settings are user assumptions.",
                  "Passing quality is not evidence of profitable trades; OOS is reserved and never optimized."]
        if not config["spread"] or not config["slippage"] or not config["commission"]:
            warnings.append("One or more execution costs are zero; results may be optimistic.")
        for kind,a,b in (("training",start,split),("oos",split,end)):
            bars,raw=data[kind]
            if bars and min(x.low for x in bars)<=config["spread"]/2+config["slippage"]:
                raise PipelineError("Spread/slippage exceeds reference price")
            report=partition_quality(bars,a,b,config,max(strat["range_bars"]))
            quality[kind]=report
            checksum=sha256(raw).hexdigest()
            partitions[kind]=dict(partition=kind,format=FORMAT,start_utc=a,end_exclusive_utc=b,
                                  first=report["first"],last=report["last"],count=len(bars),bytes=len(raw),sha256=checksum)
            artifacts[kind]=raw
        decision="passed" if all(r["decision"]=="passed" for r in quality.values()) else "insufficient_data"
        direct=package["payload"]["dataset"]
        payload=dict(execution_spec_version=SPEC_VERSION,strategy_package_id=package["id"],strategy_package_sha256=package["sha256"],
                     dataset=direct,strategy=package["payload"]["strategy"],config=config,
                     policy=POLICY,optimizer_version=OPTIMIZATION_VERSION,
                     training_config=train_config.model_dump(mode="json"),oos_config=oos_config.model_dump(mode="json"),
                     grid=dict(strategy_combinations=package["payload"]["grid"]["combination_count"],execution_combinations=train_config.total,
                               sizing_multiplier=train_config.total//package["payload"]["grid"]["combination_count"],limit=MAX_SCENARIOS),
                     partitions=partitions,quality=quality,quality_decision=decision,warnings=warnings,evaluation="not_run")
        return payload,artifacts

    def preview(self,owner,job,config):
        spec,_=self.specification(owner,job,config)
        return spec

    def complete(self,owner,job,run,spec,artifacts):
        try:
            for kind,raw in artifacts.items():
                checksum=immutable_write(job_dir(self.root,job,"snapshots"),raw,".jsonl")
                if checksum!=spec["partitions"][kind]["sha256"]:raise PipelineError("Partition checksum mismatch")
            self.store.checkpoint(owner,job,run["id"],run["attempt"],{"phase":"quality_checked","combinations":spec["grid"]["execution_combinations"],"decision":spec["quality_decision"]})
            self.store.finish(owner,job,run["id"],run["attempt"],spec,spec["quality_decision"])
        except Exception:
            try:self.store.interrupt(owner,job,run["id"],run["attempt"],"failed","Execution package creation failed")
            except PipelineError:pass
            raise

    def start(self,owner,job,config):
        spec,artifacts=self.specification(owner,job,config)
        result=self.store.reserve(owner,job,STAGE,spec["config"],ENGINE)
        if not result["duplicate"]:
            self.complete(owner,job,result["run"],spec,artifacts)
            result["run"]=self.store.run(owner,job,result["run"]["id"])
        return result

    def resume(self,owner,job,run_id):
        row=self.store.run(owner,job,run_id)
        if row["stage"]!=STAGE or row["engine_version"]!=ENGINE:raise PipelineError("Not a compatible Execution Specification run")
        spec,artifacts=self.specification(owner,job,row["parameters"])
        run=self.store.resume(owner,job,run_id)
        self.complete(owner,job,run,spec,artifacts)
        return self.store.run(owner,job,run_id)

    def verify_package(self,owner,job,package):
        row=self.store.run(owner,job,package["run_id"])
        expected,_=self.specification(owner,job,row["parameters"])
        if expected!=package["payload"] or package["decision"]!=expected["quality_decision"]:
            raise PipelineError("Execution specification or lineage mismatch")
        for descriptor in expected["partitions"].values():
            verified_snapshot(self.root,job,descriptor)
