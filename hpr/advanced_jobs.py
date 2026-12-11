"""Resumable scenario selection and validation for saved optimization jobs."""
from itertools import product
import json
import logging
import threading
import uuid

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal

from .backtest.advanced_ranking import METHODS, diagnostics, neighbor_scores, rank_methods, values
from .backtest.optimization import MAX_SCENARIOS, VERSION, OptimizationConfig, candidates, evaluate, qualify
from .historical import BACKTEST_SLOT
from .backtest.validation_diagnostics import chronological_folds, bootstrap_profits

logger = logging.getLogger(__name__)
DEFAULT_WEIGHTS = dict(profit=25, drawdown=25, profit_factor=15, stability=15, trades=5, recovery=15)
DETAIL_METHODS = {"sharpe", "sortino", "ulcer", "losing_streak", "weekly", "monthly"}
SIZING = Literal["fixed_volume", "initial_risk", "equity_risk"]


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    methods: list[str] = Field(default_factory=lambda: list(METHODS), min_length=1, max_length=20)
    sizing: list[SIZING] = Field(default_factory=lambda: ["initial_risk", "equity_risk", "fixed_volume"], min_length=1, max_length=3)
    scope: Literal["top", "filtered", "profitable", "all"] = "filtered"
    walk: Literal["off", "rolling", "anchored"] = "off"
    train_days: int = Field(30, ge=1, le=90)
    test_days: int = Field(14, ge=1, le=60)
    monte_carlo_paths: int = Field(0, ge=0, le=1000)
    top: int = Field(20, ge=1, le=100)
    min_trades: int = Field(100, ge=1)
    min_pf: float = Field(1.3, ge=0)
    max_drawdown_pct: float = Field(15, ge=0)
    weights: dict[str, float] = Field(default_factory=lambda: DEFAULT_WEIGHTS.copy())
    spreads: list[float] = Field(default_factory=list, max_length=12)
    slippages: list[float] = Field(default_factory=list, max_length=12)
    commissions: list[float] = Field(default_factory=list, max_length=12)


class AdvancedJobs:
    def __init__(self, jobs):
        self.jobs = jobs
        self.lock = threading.Lock()
        with jobs.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS advanced_runs (
                    id TEXT PRIMARY KEY, job TEXT NOT NULL, spec TEXT NOT NULL,
                    status TEXT NOT NULL, stage TEXT NOT NULL DEFAULT 'training',
                    done INTEGER NOT NULL DEFAULT 0, total INTEGER NOT NULL DEFAULT 0,
                    report TEXT, error TEXT);
                CREATE TABLE IF NOT EXISTS advanced_results (
                    job TEXT NOT NULL, phase TEXT NOT NULL, scenario INTEGER NOT NULL,
                    environment TEXT NOT NULL, payload TEXT NOT NULL,
                    PRIMARY KEY(job,phase,scenario,environment));
                UPDATE advanced_runs SET status='paused' WHERE status IN ('running','pausing');
                UPDATE advanced_runs SET status='stopped' WHERE status='stopping';
            """)

    def state(self, owner, job, run=None, *, include_report=True):
        self.jobs.row(owner, job)
        with self.jobs.db() as db:
            row = db.execute(
                "SELECT * FROM advanced_runs WHERE job=? AND id=?" if run else
                "SELECT * FROM advanced_runs WHERE job=? ORDER BY rowid DESC LIMIT 1",
                (job, run) if run else (job,)).fetchone()
        if row is None:
            if run:
                raise HTTPException(404, "Selection run not found")
            return {"status": "idle"}
        result = dict(row)
        if not include_report:
            result.pop("report")
        for key in ("spec", "report"):
            if result.get(key):
                result[key] = json.loads(result[key])
        return result

    @staticmethod
    def environments(spec, config):
        return sorted(set(product(spec.spreads or [config.spread],
                                  spec.slippages or [config.slippage],
                                  spec.commissions or [config.commission])))

    def prepare(self, owner, job):
        parent = self.jobs.row(owner, job)
        if parent["status"] != "finished" or parent["version"] != VERSION:
            raise HTTPException(409, "Finish a compatible optimization before selecting scenarios")
        config = OptimizationConfig.model_validate(parent["config"])
        if config.validation_start is None:
            raise HTTPException(400, "The original optimization needs a validation interval")
        return parent, config

    def pool(self, owner, job, spec, config):
        rows = self.jobs.results(owner, job, 0, MAX_SCENARIOS)
        scoped = [row for row in rows if row["parameters"].get("sizing_mode", "fixed_volume") in spec.sizing]
        return rows, self.filter(scoped, spec, config)

    @staticmethod
    def filter(scoped, spec, config):
        if spec.scope in ("top", "filtered", "profitable"):
            scoped = [row for row in scoped if row["metrics"]["net_profit"] > 0]
        if spec.scope in ("top", "filtered"):
            scoped = [row for row in scoped if row["metrics"]["trades"] >= spec.min_trades
                      and row["metrics"]["max_drawdown_pct"] <= spec.max_drawdown_pct
                      and values(row, config.capital, 0)["profit_factor"] >= spec.min_pf]
        return scoped

    def launch(self, owner, job, run, spec, parent, config, rows, scoped, *, new):
        if not BACKTEST_SLOT.acquire(blocking=False):
            raise HTTPException(409, "Another historical backtest is running")
        try:
            bars, data = self.jobs.load(config)
            if data != parent["data"]:
                raise HTTPException(409, "Historical snapshot changed")
            with self.jobs.db() as db:
                if new:
                    db.execute("INSERT INTO advanced_runs(id,job,spec,status) VALUES(?,?,?,'running')",
                               (run, job, spec.model_dump_json()))
                else:
                    db.execute("UPDATE advanced_runs SET status='running',error=NULL WHERE id=?", (run,))
            threading.Thread(target=self.worker,
                             args=(owner, job, run, spec, config, bars, rows, scoped), daemon=True).start()
        except Exception:
            BACKTEST_SLOT.release()
            raise

    def start(self, owner, job, spec):
        with self.lock:
            parent, config = self.prepare(owner, job)
            if self.state(owner, job)["status"] in ("running", "pausing", "stopping", "paused"):
                raise HTTPException(409, "Complete or stop the existing selection run")
            costs = self.environments(spec, config)
            if any(k not in METHODS for k in spec.methods) or len(set(spec.methods)) != len(spec.methods):
                raise HTTPException(400, "Choose distinct supported ranking methods")
            if (not set(spec.weights) <= set(METHODS) - {"balanced", "pareto", "consensus"}
                    or any(not 0 <= w <= 100 for w in spec.weights.values())
                    or not any(spec.weights.values())):
                raise HTTPException(400, "Invalid ranking weights")
            if len(costs) > 60 or any(min(cost) < 0 for cost in costs):
                raise HTTPException(400, "Use up to 60 nonnegative cost environments per run")
            base = config.spread, config.slippage, config.commission
            if ("cost" in spec.methods or spec.weights.get("cost")) and all(cost == base for cost in costs):
                raise HTTPException(400, "Cost Robustness requires a cost environment different from the original")
            rows, scoped = self.pool(owner, job, spec, config)
            run = uuid.uuid4().hex
            self.launch(owner, job, run, spec, parent, config, rows, scoped, new=True)
        return self.state(owner, job, run)

    def action(self, owner, job, run, action):
        with self.lock:
            state = self.state(owner, job, run)
            status = state["status"]
            if action == "resume" and status in ("paused", "failed"):
                if self.state(owner, job)["id"] != run:
                    raise HTTPException(409, "Resume the latest selection run")
                parent, config = self.prepare(owner, job)
                spec = Selection.model_validate(state["spec"])
                rows, scoped = self.pool(owner, job, spec, config)
                self.launch(owner, job, run, spec, parent, config, rows, scoped, new=False)
            elif action == "pause" and status == "running":
                with self.jobs.db() as db:
                    db.execute("UPDATE advanced_runs SET status='pausing' WHERE id=? AND status='running'", (run,))
            elif action == "stop" and status in ("paused", "running", "pausing", "failed"):
                with self.jobs.db() as db:
                    db.execute("""UPDATE advanced_runs SET status=CASE WHEN status IN ('paused','failed')
                               THEN 'stopped' ELSE 'stopping' END WHERE id=? AND status=?""", (run, status))
            else:
                raise HTTPException(409, "Action unavailable")
        return self.state(owner, job, run)

    def checkpoint(self, run, stage, done, total):
        with self.jobs.db() as db:
            status = db.execute("SELECT status FROM advanced_runs WHERE id=?", (run,)).fetchone()[0]
            if status in ("pausing", "stopping"):
                db.execute("UPDATE advanced_runs SET status=? WHERE id=?",
                           ("paused" if status == "pausing" else "stopped", run))
                return False
            db.execute("UPDATE advanced_runs SET stage=?,done=?,total=? WHERE id=?", (stage, done, total, run))
        return True

    def worker(self, owner, job, run, spec, config, bars, rows, scoped):
        training, validation = self.jobs.split(bars, config)
        phases = {"training": training, "validation": validation}
        base = config.spread, config.slippage, config.commission
        costs = self.environments(spec, config)
        known = {item["id"]: item["validation"] for item in self.jobs.validation(owner, job)}
        signal_cache, candidate_cache = {}, {}

        def evaluate_cached(row, phase, cost, detail=False, bootstrap=0):
            sid, params = row["id"], row["parameters"]
            if phase == "validation" and cost == base and sid in known and not detail:
                return known[sid]
            dataset = phases[phase]
            environment = json.dumps(cost)
            with self.jobs.db() as db:
                saved = db.execute("""SELECT payload FROM advanced_results
                    WHERE job=? AND phase=? AND scenario=? AND environment=?""",
                    (job, phase, sid, environment)).fetchone()
            if saved:
                result = json.loads(saved[0])
                if (not detail or "diagnostics" in result) and (not bootstrap or str(bootstrap) in result.get("bootstrap", {})):
                    return result
            c = config.model_copy(update=dict(zip(("spread", "slippage", "commission"), cost)))
            key = phase, params["range_bars"]
            if key not in candidate_cache:
                candidate_cache[key] = candidates(dataset, params["range_bars"], config.pip_size)
            signal_key = key, params["max_range_pips"], params["breakout_pips"], params["body_ratio"]
            if signal_key not in signal_cache:
                signal_cache[signal_key] = qualify(candidate_cache[key], config, params)
            result = evaluate(dataset, c, params, signal_cache[signal_key], detail=detail)
            if detail:
                previous = json.loads(saved[0]).get("bootstrap", {}) if saved else {}
                if bootstrap:
                    previous[str(bootstrap)] = bootstrap_profits(result["trades"], config.capital, bootstrap, sid)
                if previous:
                    result["bootstrap"] = previous
                result["diagnostics"] = diagnostics(result.pop("equity_curve"), result.pop("trades"), config.capital)
                result.pop("order_history")
            with self.jobs.db() as db:
                db.execute("INSERT OR REPLACE INTO advanced_results VALUES(?,?,?,?,?)",
                           (job, phase, sid, environment, json.dumps(result)))
            return result

        def enrich(source, phase, stage):
            total = len(source) * (int(detailed) + len(stress))
            enriched, scores, done = [], {}, 0
            for row in source:
                if detailed:
                    if not self.checkpoint(run, stage, done, total):
                        return None
                    row = dict(id=row["id"], **evaluate_cached(row, phase, base, True))
                    done += 1
                profits = []
                for cost in stress:
                    if not self.checkpoint(run, stage, done, total):
                        return None
                    profits.append(evaluate_cached(row, phase, cost)["metrics"]["net_profit"])
                    done += 1
                if profits:
                    scores[row["id"]] = min(profits)
                enriched.append(row)
            return enriched, scores

        def pick(ranked, eligible):
            if spec.scope != "top":
                return {row["id"] for row in eligible}
            return {sid for groups in ranked.values() for ids in groups.values() for sid in ids[:spec.top]}

        def walk_forward():
            if spec.walk == "off":
                return []
            pool = [row for row in rows if row["parameters"].get("sizing_mode", "fixed_volume") in spec.sizing]
            reports = []
            folds = chronological_folds(bars, config.start, config.end, spec.train_days, spec.test_days, spec.walk == "anchored")
            for index, (lower, split, end, train, test) in enumerate(folds, 1):
                prefix = f"{lower}:{split}:{end}"
                train_key, test_key = prefix+":train", prefix+":test"
                phases.update({train_key: train, test_key: test})
                fold_rows = []
                for position, row in enumerate(pool):
                    if not self.checkpoint(run, f"walk_{index}_training", position, len(pool)):
                        return None
                    fold_rows.append(dict(id=row["id"], **evaluate_cached(row, train_key, base)))
                eligible = self.filter(fold_rows, spec, config)
                enriched = enrich(eligible, train_key, f"walk_{index}_ranking")
                if enriched is None:
                    return None
                eligible, cost_scores = enriched
                ranked = rank_methods(eligible, spec.methods, spec.weights, config.capital,
                                      (split-lower)/86400, neighbor_scores(fold_rows), cost_scores)
                picked = pick(ranked, eligible)
                metrics = {}
                for position, row in enumerate(r for r in eligible if r["id"] in picked):
                    if not self.checkpoint(run, f"walk_{index}_oos", position, len(picked)):
                        return None
                    metrics[row["id"]] = evaluate_cached(row, test_key, base)["metrics"]
                reports.append(dict(train_start=lower, validation_start=split, end=end,
                                    rankings=ranked, metrics=metrics))
                phases.pop(train_key)
                phases.pop(test_key)
                for key in list(signal_cache):
                    if key[0][0] in (train_key, test_key):
                        del signal_cache[key]
                for key in list(candidate_cache):
                    if key[0] in (train_key, test_key):
                        del candidate_cache[key]
            return reports

        try:
            detailed = bool(DETAIL_METHODS.intersection(spec.methods) or DETAIL_METHODS.intersection(spec.weights))
            stress = [cost for cost in costs if cost != base] if "cost" in spec.methods or "cost" in spec.weights else []
            enriched = enrich(scoped, "training", "training")
            if enriched is None:
                return
            rankings_input, cost_scores = enriched
            days = (config.validation_start - config.start) / 86400
            rankings = rank_methods(rankings_input, spec.methods, spec.weights, config.capital, days,
                                    neighbor_scores(rows), cost_scores)
            selected = pick(rankings, rankings_input)
            by_id = {row["id"]: row for row in rankings_input}
            environments = sorted(set(costs) | {base})
            results, done = [], 0
            validation_total = len(selected) * len(environments)
            for sid in sorted(selected):
                for cost in environments:
                    if not self.checkpoint(run, "validation", done, validation_total):
                        return
                    result = evaluate_cached(by_id[sid], "validation", cost)
                    results.append(dict(id=sid, costs=cost, metrics=result["metrics"]))
                    done += 1
            if not self.checkpoint(run, "validation", done, validation_total):
                return
            baseline = {r["id"]: r["metrics"] for r in results if tuple(r["costs"]) == base}
            comparison = []
            for method, groups in rankings.items():
                for mode, ids in groups.items():
                    evaluated = [baseline[sid] for sid in ids[:spec.top] if sid in baseline]
                    comparison.append(dict(method=method, sizing=mode, ids=ids[:spec.top],
                                           evaluated=len(evaluated),
                                           profitable=sum(m["net_profit"] > 0 for m in evaluated),
                                           mean_oos_profit=sum(m["net_profit"] for m in evaluated)/len(evaluated) if evaluated else None))
            walks = walk_forward()
            if walks is None:
                return
            bootstrap = {}
            if spec.monte_carlo_paths:
                leaders = sorted({ids[0] for groups in rankings.values() for ids in groups.values()
                                  if ids and ids[0] in baseline})
                for position, sid in enumerate(leaders):
                    if not self.checkpoint(run, "monte_carlo", position, len(leaders)):
                        return
                    result = evaluate_cached(by_id[sid], "validation", base, True, spec.monte_carlo_paths)
                    bootstrap[sid] = result["bootstrap"][str(spec.monte_carlo_paths)]
            if not self.checkpoint(run, "saving", 1, 1):
                return
            report = dict(walk_forward=walks, monte_carlo=bootstrap, rankings=rankings, comparison=comparison, selected=sorted(selected), results=results,
                          baseline=base, training_diagnostics={r["id"]: r["diagnostics"] for r in rankings_input if "diagnostics" in r},
                          training_cost_score=cost_scores, snapshot=self.jobs.row(owner, job)["data"])
            with self.jobs.db() as db:
                # The existing report, trade viewer and locked holdout can use baseline results.
                rank = db.execute("SELECT coalesce(max(rank),0) FROM validation_results WHERE job=?", (job,)).fetchone()[0]
                for sid, metrics in baseline.items():
                    rank += 1
                    payload = dict(parameters=by_id[sid]["parameters"], metrics=metrics)
                    db.execute("INSERT OR IGNORE INTO validation_results VALUES(?,?,?,?)", (job, sid, rank, json.dumps(payload)))
                db.execute("UPDATE advanced_runs SET status='finished',stage='finished',report=? WHERE id=?",
                           (json.dumps(report), run))
        except Exception:
            logger.exception("Advanced scenario selection failed")
            with self.jobs.db() as db:
                db.execute("UPDATE advanced_runs SET status='failed',error='See service log' WHERE id=?", (run,))
        finally:
            BACKTEST_SLOT.release()


def register_advanced(app, jobs, account):
    advanced = AdvancedJobs(jobs)

    @app.get("/historical/optimization/{job}/advanced")
    def state(request: Request, job: str, include_report: bool = True):
        return advanced.state(account(request), job, include_report=include_report)

    @app.post("/historical/optimization/{job}/advanced")
    def start(request: Request, job: str, spec: Selection):
        return advanced.start(account(request), job, spec)

    @app.get("/historical/optimization/{job}/advanced/{run}")
    def saved(request: Request, job: str, run: str):
        owner = account(request)
        jobs.row(owner, job)
        if run == "latest-finished":
            with jobs.db() as db:
                row = db.execute("""SELECT id FROM advanced_runs WHERE job=? AND status='finished'
                    AND json_array_length(report,'$.selected')>0 ORDER BY rowid DESC LIMIT 1""", (job,)).fetchone()
            if row is None:
                raise HTTPException(404, "Completed selection run not found")
            run = row["id"]
        return advanced.state(owner, job, run)

    @app.post("/historical/optimization/{job}/advanced/{run}/{action}")
    def action(request: Request, job: str, run: str, action: Literal["pause", "resume", "stop"]):
        return advanced.action(account(request), job, run, action)
