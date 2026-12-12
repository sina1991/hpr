"""Stage 3: immutable, engine-compatible strategy grids; no backtest execution."""
from itertools import product, islice
from math import prod
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..backtest.optimization import MAX_SCENARIOS, MODE, Window, Positive, Nonnegative, Ratio
from ..backtest.trend import TrendInput, expand
from .historical_data import ENGINE as DATA_ENGINE, verified_snapshot
from .store import PipelineError, digest

STAGE = "strategy_configuration"
ENGINE = "strategy-config-1"
SPEC_VERSION = 1
AXES = ("range_bars", "max_range_pips", "breakout_pips", "body_ratio", "rr")

# Rules correspond to the existing detector, optimization.qualify and Replay.
RULES = {
    "signal": "closed_m1_close_strictly_outside_previous_contiguous_range",
    "range": "high_low_of_previous_n_closed_bars_excluding_signal_bar",
    "gap_policy": "reset_range_and_expire_entry_if_next_open_missing",
    "entry": "market_at_immediately_following_m1_open",
    "stop_loss": "long_range_low_minus_buffer_ticks_short_range_high_plus_buffer_ticks",
    "target": "actual_entry_plus_rr_times_actual_entry_minus_stop",
    "invalid_bracket": "reject_entry",
    "management": "one_position_per_scenario_no_break_even_no_duration_limit",
}
# New strategy implementations must register their own schema and engine contract.
STRATEGIES = {MODE: {"title": "Range Breakout", "strategy_version": 1}}


class StrategyInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False, validate_default=True)
    strategy: Literal["range_breakout"] = MODE
    range_bars: list[Window] = Field(default_factory=lambda: [5,6,10,20], min_length=1, max_length=30)
    min_range_pips: Nonnegative = 0
    max_range_pips: list[Positive] = Field(default_factory=lambda: [200,300,500], min_length=1, max_length=30)
    breakout_pips: list[Nonnegative] = Field(default_factory=lambda: [0,5,10,20], min_length=1, max_length=30)
    body_ratio: list[Ratio] = Field(default_factory=lambda: [.5,.6,.8], min_length=1, max_length=30)
    rr: list[Positive] = Field(default_factory=lambda: [.5,1,1.5,2,2.5,3,4,.25,.75,1.25,5], min_length=1, max_length=30)
    sl_mode: Literal["sl_based"] = "sl_based"
    sl_buffer_ticks: Annotated[int, Field(ge=0, le=100)] = 1
    direction: Literal["both"] = "both"
    confirmation_bars: Literal[1] = 1
    trend_filter: TrendInput = False
    break_even: Literal[False] = False
    max_duration: Literal["unlimited"] = "unlimited"

    @model_validator(mode="after")
    def check_grid(self):
        for key in AXES:
            values = getattr(self,key)
            if len(set(values)) != len(values):
                raise ValueError(f"Duplicate values in {key}")
        if min(self.max_range_pips) < self.min_range_pips:
            raise ValueError("Every maximum range height must be at least the minimum range height")
        if self.total > MAX_SCENARIOS:
            raise ValueError(f"Strategy grid exceeds {MAX_SCENARIOS} combinations")
        return self

    @property
    def total(self):
        return prod(len(getattr(self,key)) for key in AXES) * (self.trend_filter.total if self.trend_filter else 1)

    def normalized(self):
        values = self.model_dump(mode="json")
        for key in AXES:
            # Grid order has no scientific meaning. Normalize it for idempotent jobs.
            values[key] = sorted(values[key])
        # Normalize negative zero in nonnegative float inputs.
        values["min_range_pips"] = values["min_range_pips"] or 0.0
        values["breakout_pips"] = [v or 0.0 for v in values["breakout_pips"]]
        values["body_ratio"] = [v or 0.0 for v in values["body_ratio"]]
        return values


def scenarios(config):
    """Stable order of unique strategy-only scenarios; execution sizing is not expanded here."""
    trend = StrategyInput.model_validate(config).trend_filter
    for values in product(*(config[key] for key in AXES)):
        yield from expand(trend, dict(zip(AXES,values,strict=True)))


def defaults():
    return dict(strategies=[dict(id=k,**v) for k,v in STRATEGIES.items()],
                config=StrategyInput().model_dump(mode="json"), axes=list(AXES),
                max_combinations=MAX_SCENARIOS, spec_version=SPEC_VERSION, rules=RULES)


class StrategyConfiguration:
    def __init__(self, root, store):
        self.root = root
        self.store = store

    def dataset(self, owner, job):
        incoming = self.store.incoming(owner,job,STAGE)
        if len(incoming)!=1:
            raise PipelineError("Send a passed Dataset package to Strategy Configuration first")
        package = incoming[0]
        if (package["stage"],package["type"],package["engine_version"],package["decision"]) != (
                "historical_data","dataset",DATA_ENGINE,"passed"):
            raise PipelineError("Unsupported or unqualified Dataset package")
        data = package["payload"]
        research = data.get("partitions",{}).get("research")
        if (data.get("dataset_version")!=1 or data.get("period")!="M1" or data.get("timezone")!="UTC"
                or not research or research.get("partition")!="research" or research.get("quality")!="passed"
                or not isinstance(research.get("count"),int) or research["count"]<=0):
            raise PipelineError("Dataset research partition is incompatible or incomplete")
        # Never pass the holdout descriptor or read its prices in this stage.
        verified_snapshot(self.root,job,research)
        reference = dict(package_id=package["id"],package_sha256=package["sha256"],
                    symbol=data["symbol"],source=data["source"],period=data["period"],timezone=data["timezone"],
                    price_side=data["price_side"],research_sha256=research["sha256"],
                    research_count=research["count"],research_start=research["start"],
                    research_end_exclusive=research["end_exclusive"],holdout_reserved="holdout" in data["partitions"])
        if "data_version" in data:
            reference["data_version"] = data["data_version"]
        return reference

    def specification(self, owner, job, config):
        model=StrategyInput.model_validate(config)
        config=model.normalized()
        dataset=self.dataset(owner,job)
        counts={key:len(config[key]) for key in AXES}
        rules = RULES
        order = list(AXES)
        if model.trend_filter:
            counts["trend"] = model.trend_filter.total
            order.append("trend")
            rules = dict(RULES, trend=dict(version=1, decision="signal_close_before_order",
                         price="last_complete_utc_bucket_close", seed="sma", gap="reset",
                         boundary="reset_each_partition", exit="unchanged"))
        return dict(strategy_spec_version=SPEC_VERSION,strategy=config["strategy"],
                    strategy_version=STRATEGIES[config["strategy"]]["strategy_version"],
                    dataset=dataset,config=config,rules=rules,
                    grid=dict(axes=counts,combination_count=model.total,limit=MAX_SCENARIOS,
                              order=order,sha256=digest(config)),
                    evaluation="not_run",sizing="deferred_to_execution")

    def preview(self,owner,job,config):
        spec=self.specification(owner,job,config)
        return dict(specification=spec,sample=list(islice(scenarios(spec["config"]),5)),
                    warnings=["Research candle count is too small for at least one configured window; phase 4 must check eligibility"]
                    if spec["dataset"]["research_count"]<max(spec["config"]["range_bars"])+2 else [])

    def complete(self,owner,job,run,spec):
        try:
            self.store.checkpoint(owner,job,run["id"],run["attempt"],
                                  {"phase":"validated","combinations":spec["grid"]["combination_count"]})
            # A configuration is technically validated, but its profitability is NOT evaluated.
            package=self.store.finish(owner,job,run["id"],run["attempt"],spec,"not_evaluated")
        except Exception as exc:
            try:
                self.store.interrupt(owner,job,run["id"],run["attempt"],"failed","Strategy package creation failed")
            except PipelineError:
                pass
            raise exc
        return package

    def start(self,owner,job,config):
        spec=self.specification(owner,job,config)
        result=self.store.reserve(owner,job,STAGE,spec["config"],ENGINE)
        if not result["duplicate"]:
            self.complete(owner,job,result["run"],spec)
            result["run"]=self.store.run(owner,job,result["run"]["id"])
        return result

    def resume(self,owner,job,run_id):
        row=self.store.run(owner,job,run_id)
        if row["stage"]!=STAGE or row["engine_version"]!=ENGINE:
            raise PipelineError("Not a compatible Strategy Configuration execution")
        spec=self.specification(owner,job,row["parameters"])
        run=self.store.resume(owner,job,run_id)
        self.complete(owner,job,run,spec)
        return self.store.run(owner,job,run_id)

    def verify_package(self,owner,job,package):
        row=self.store.run(owner,job,package["run_id"])
        expected=self.specification(owner,job,row["parameters"])
        if package["payload"]!=expected or package["decision"]!="not_evaluated":
            raise PipelineError("Invalid strategy specification or dataset lineage")
