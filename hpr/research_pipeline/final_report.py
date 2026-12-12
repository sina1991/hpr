"""Immutable synthesis of the selected research lineage."""
import csv
from datetime import datetime, timezone
from io import StringIO

from .stages import STAGES, destination
from .store import PipelineError, canonical

STAGE = "final_report"
ENGINE = "final-report-1"
PRIOR = STAGES[:-1]


def performance(metrics, curve, capital):
    if metrics is None:
        return None
    values = dict(metrics)
    values["initial_balance"] = capital
    values["final_balance"] = metrics.get("realized_balance", metrics.get("final_equity"))
    profit = metrics.get("net_profit")
    if capital and profit is not None:
        values["return_pct"] = profit / capital * 100
    for target, total, count in (("average_win", "gross_profit", "wins"), ("average_loss_magnitude", "gross_loss", "losses"),
                                 ("recovery_factor", "net_profit", "max_drawdown")):
        if values.get(target) is None and values.get(total) is not None and values.get(count):
            values[target] = abs(values[total]) / values[count] if target != "recovery_factor" else values[total] / values[count]
    monthly = {}
    for previous, point in zip(curve, curve[1:]):
        month = datetime.fromtimestamp(point["time"] - 1, timezone.utc).strftime("%Y-%m")
        monthly[month] = monthly.get(month, 0) + point["equity"] - previous["equity"]
    return dict(metrics=values, equity=curve, monthly_equity_change=monthly)


class FinalReport:
    def __init__(self, store, verifiers, optimization, oos, robustness, validation, paper):
        self.store = store
        self.verifiers = verifiers
        self.optimization = optimization
        self.oos = oos
        self.robustness = robustness
        self.validation = validation
        self.paper = paper

    def lineage(self, owner, job):
        incoming = self.store.incoming(owner, job, STAGE)
        if len(incoming) != 1:
            raise PipelineError("Send a completed source package to Final Report first")
        packages = {}
        selected = incoming[0]
        target = STAGE
        for stage in reversed(PRIOR):
            if selected["stage"] != stage.id:
                continue
            accepted = self.store.incoming(owner, job, target)
            if (len(accepted) != 1 or accepted[0]["id"] != selected["id"]
                    or destination(stage.id, selected["decision"]) != target
                    or selected["type"] != stage.output):
                raise PipelineError("Final Report handoff mismatch")
            run = self.store.run(owner, job, selected["run_id"])
            if run["status"] != "completed" or run["stage"] != stage.id:
                raise PipelineError("Final Report source run is incomplete")
            packages[stage.id] = (selected, run)
            inputs = selected["inputs"]
            if stage == PRIOR[0]:
                if inputs:
                    raise PipelineError("Dataset must be the lineage root")
                return incoming[0], packages
            if len(inputs) != 1:
                raise PipelineError("Expected one parent package")
            target = stage.id
            selected = self.store.package(owner, job, inputs[0]["id"])
            if selected["sha256"] != inputs[0]["sha256"] or selected["stage"] != PRIOR[PRIOR.index(stage)-1].id:
                raise PipelineError("Final Report parent mismatch")
        raise PipelineError("Final Report lineage has no dataset root")

    def build(self, owner, job, terminal, packages):
        verified = {}
        timeline = []
        sources = {}
        for stage in PRIOR:
            record = packages.get(stage.id)
            entry = dict(stage=stage.id, title=stage.title, phase=stage.phase, status="not_run")
            if record:
                package, run = record
                verifier = self.verifiers.get((stage.id, package["engine_version"]))
                if verifier is None:
                    raise PipelineError("Unsupported Final Report source engine")
                verified[stage.id] = verifier(owner, job, package)
                sources[stage.id] = package["payload"]
                entry.update(status=run["status"], decision=package["decision"], attempt=run["attempt"],
                             started_at=run["created_at"], completed_at=package["created_at"], package_id=package["id"],
                             sha256=package["sha256"], engine_version=package["engine_version"],
                             sent_to=destination(stage.id, package["decision"]))
            timeline.append(entry)

        final = sources.get("final_validation", {})
        paper = sources.get("forward_paper", {})
        robust = sources.get("robustness", {})
        execution = sources.get("backtest_quality", {})
        scenario = final.get("nominated_id", robust.get("nominated_id"))
        config = final.get("holdout_config") or execution.get("training_config") or {}
        capital = config.get("capital")
        periods = dict.fromkeys(("Training", "OOS", "Holdout", "Paper"))
        tests = None
        selection = verified.get("scenario_selection") or {}
        leaders = {
            method: {mode: dict(id=rows[0][0], score=rows[0][1]) if rows else None
                     for mode, rows in groups.items()}
            for method, groups in selection.get("rankings", {}).items()
        }
        rankings = None
        if scenario is not None:
            opt = packages["optimization"][0]
            train = self.optimization.detail(owner, job, opt["run_id"], scenario)
            oos_pkg = packages["oos"][0]
            validation = self.oos.detail(owner, job, oos_pkg["run_id"], scenario)["oos"]
            periods["Training"] = performance(train["metrics"], train["equity_curve"], capital)
            periods["OOS"] = performance(validation["metrics"], validation["equity_curve"], capital)
            robust_pkg = packages["robustness"][0]
            tests = self.robustness.detail(owner, job, robust_pkg["run_id"], scenario)
            rankings = tests["candidate"].get("methods")
        if final:
            record = self.validation.artifact(job, packages["final_validation"][0])
            periods["Holdout"] = performance(record["metrics"], record["equity_curve"], capital)
        if paper:
            record = self.paper.artifact(job, packages["forward_paper"][0])
            if paper["processed_days"] and paper["quality"]["count"]:
                periods["Paper"] = performance(record["metrics"], record["equity_curve"], capital)

        reasons = terminal["payload"].get("failure_reasons") or terminal["payload"].get("reason") or []
        if not reasons and terminal["decision"] != "passed":
            value = terminal["payload"]
            reasons = value.get("rejected") or value.get("summary") or value.get("quality") or {
                key: item.get("issues", []) for key, item in value.get("partitions", {}).items()
            }
        limits = [
            "Thousands of training combinations can create selection bias. OOS, robustness and Holdout provide separate evidence where recorded.",
            "The local registry covers the recorded research account. Prior exposure outside HPR is unverified.",
            "M1 OHLC models fill order, spread, slippage and costs. Intrabar execution and live liquidity remain uncertain.",
            "Sample size and market regime affect generalization. Regime coverage has no independent assessment in this report.",
            "Acceptance applies within this research protocol. Real-money trading remains outside its scope.",
        ]
        if paper.get("mode") == "replay":
            limits.append("Forward Replay uses retrospective observations.")
        elif paper.get("mode") == "prospective":
            limits.append("Prospective Paper uses delayed daily M1 receipts.")
        if paper.get("stopped"):
            limits.append("Paper was stopped. Metrics cover committed days only.")
        return dict(report_version=1, job_id=job, decision=terminal["decision"], reasons=reasons,
                    terminal_stage=terminal["stage"], timeline=timeline, sources=sources,
                    scenario_id=scenario, parameters=final.get("nominated_parameters", robust.get("nominated_parameters")),
                    execution=config, periods=periods, robustness_tests=tests, candidate_rankings=rankings, method_leaders=leaders, limitations=limits)

    def start(self, owner, job):
        terminal, packages = self.lineage(owner, job)
        request = dict(source_id=terminal["id"], source_sha256=terminal["sha256"])
        result = self.store.reserve(owner, job, STAGE, request, ENGINE)
        run = result["run"]
        if result["duplicate"]:
            if run["status"] not in ("failed", "paused", "stopped"):
                return result
            run = self.store.resume(owner, job, run["id"])
        try:
            if run["inputs"] != [{"id": terminal["id"], "sha256": terminal["sha256"]}]:
                raise PipelineError("Final Report input changed")
            report = self.build(owner, job, terminal, packages)
            with self.store.tx() as db:
                report["job"] = self.store._job(db, owner, job)
            result["package"] = self.store.finish(owner, job, run["id"], run["attempt"], report, report["decision"])
        except Exception:
            self.store.interrupt(owner, job, run["id"], run["attempt"], "failed", "Final Report source verification failed")
            raise
        result["run"] = self.store.run(owner, job, run["id"])
        return result

    def result(self, owner, job):
        with self.store.tx() as db:
            self.store._job(db, owner, job)
            row = db.execute("SELECT id FROM packages WHERE job_id=? AND stage=? ORDER BY created_at DESC,rowid DESC LIMIT 1",
                             (job, STAGE)).fetchone()
            if row is None:
                raise PipelineError("Generate the Final Report first")
            package = self.store._package(db, job, row["id"])
        package.update(destination=None, status="completed")
        if package["engine_version"] != ENGINE or package["payload"]["job_id"] != job:
            raise PipelineError("Unsupported Final Report package")
        return package

    def ledger(self, owner, job, period, offset, limit):
        report = self.result(owner, job)["payload"]
        stage_id, producer = ("final_validation", self.validation) if period == "Holdout" else ("forward_paper", self.paper)
        source = next((entry for entry in report["timeline"] if entry["stage"] == stage_id and entry["status"] == "completed"), None)
        if source is None:
            return dict(count=0, rows=[])
        package = self.store.package(owner, job, source["package_id"])
        if source["sha256"] != package["sha256"]:
            raise PipelineError("Ledger source mismatch")
        trades = producer.artifact(job, package)["trades"]
        return dict(count=len(trades), rows=trades[offset:None if limit is None else offset+limit])

    def export(self, owner, job, fmt):
        package = self.result(owner, job)
        if fmt == "json":
            return iter([canonical(package)])

        ledgers = {period: self.ledger(owner, job, period, 0, None)["rows"] for period in ("Holdout", "Paper")}

        def stream():
            buffer = StringIO()
            writer = csv.writer(buffer)
            fields = ("entry_time", "exit_time", "side", "entry_price", "exit_price", "sl", "tp", "lots",
                      "risk_target", "balance_at_entry", "net_profit", "reason")
            writer.writerow(["section", "period", "key", "value_json", *fields])
            report = package["payload"]
            writer.writerow(["report", "", "sha256", canonical(package["sha256"])])
            for period, record in report["periods"].items():
                for key, value in (record["metrics"] if record else {"status": None}).items():
                    writer.writerow(["performance", period, key, canonical(value)])
            for key in ("decision", "reasons", "timeline", "limitations", "parameters", "execution", "candidate_rankings"):
                writer.writerow(["report", "", key, canonical(report[key])])
            for name, value in (report["robustness_tests"] or {}).get("tests", {}).items():
                writer.writerow(["robustness", "", name, canonical(value)])
            yield buffer.getvalue()
            for period, rows in ledgers.items():
                for trade in rows:
                    buffer.seek(0)
                    buffer.truncate()
                    writer.writerow(["trade", period, "trade", canonical(trade), *(trade.get(field) for field in fields)])
                    yield buffer.getvalue()
        return stream()
