"""Canonical workflow registry; stage IDs and package types are persistent."""
from dataclasses import dataclass, asdict


@dataclass(frozen=True)
class Stage:
    id: str
    title: str
    output: str
    phase: int


STAGES = (
    Stage("historical_data", "Historical Data", "dataset", 2),
    Stage("strategy_configuration", "Strategy Configuration", "strategy_spec", 3),
    Stage("backtest_quality", "Backtest Quality & Execution", "execution_spec", 4),
    Stage("optimization", "Optimization", "optimization_result", 5),
    Stage("scenario_selection", "Advanced Scenario Selection", "candidate_set", 6),
    Stage("oos", "Out-of-Sample", "oos_result", 7),
    Stage("robustness", "Robustness", "robustness_result", 8),
    Stage("final_validation", "Final Validation", "validation_result", 9),
    Stage("forward_paper", "Forward / Paper", "paper_result", 10),
    Stage("final_report", "Final Report", "research_report", 11),
)
BY_ID = {s.id: s for s in STAGES}
DECISIONS = {"not_evaluated", "passed", "failed", "insufficient_data", "no_qualified_strategy"}
PASS_REQUIRED = {"historical_data", "backtest_quality", "scenario_selection", "oos", "robustness", "final_validation"}
NEGATIVE = DECISIONS - {"not_evaluated", "passed"}


def destination(stage, decision):
    if stage == "final_report":
        return None
    if decision in NEGATIVE:
        return "final_report"
    if stage in PASS_REQUIRED and decision != "passed":
        return None
    return STAGES[STAGES.index(BY_ID[stage]) + 1].id


def registry():
    return [asdict(s) for s in STAGES]
