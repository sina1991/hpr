"""Research diagnostics and forward simulation for immutable batch nominations."""

import json
from datetime import datetime, timezone
from dataclasses import asdict

from .batch import check, evaluate, scenario, experiment_id, ENGINE
from .execution import date_bound, parse_research, partition_quality
from .robustness import RobustnessInput, gate, folds, monte_carlo
from .forward_paper import PaperInput
from .store import canonical, digest
from ..backtest.engine import Candle


def diagnostics(m, bars, index, settings):
    key, params, _, _ = scenario(m, index)
    group = next(g for g in m["groups"] if g["strategy"] == key)
    capital = m["execution"]["capital"]
    split = m["end"]
    end = bars[-1].time + 60
    samples = [b for b in bars if b.time >= split]
    check(samples, "Missing OOS")
    config = dict(m, start=split, end=end)
    base = evaluate(config, samples, index, detail=True)
    profit = base["metrics"]["net_profit"]
    neighbors = []
    stride = len(m["variants"]) * len(m["sizing"])
    for axis, values in reversed(sorted(group["axes"].items())):
        at = values.index(params[axis])
        for delta in (-1, 1):
            if 0 <= at + delta < len(values):
                sibling = index + delta * stride
                metrics = evaluate(config, samples, sibling)
                neighbors.append(
                    dict(
                        axis=axis,
                        index=sibling,
                        metrics=metrics,
                        passed=gate(
                            metrics,
                            settings.max_stress_dd_pct,
                            min_profit=profit
                            * settings.min_neighbor_retention_pct
                            / 100,
                        ),
                    )
                )
        stride *= len(values)
    rate = 100 * sum(n["passed"] for n in neighbors) / max(1, len(neighbors))
    sensitivity = dict(
        neighbors=neighbors,
        pass_pct=rate,
        passed=len(neighbors) >= settings.min_neighbor_count
        and rate >= settings.min_neighbor_pass_pct,
    )
    costs = []
    for stress in settings.stress:
        cost = m["execution"].copy()
        cost["spread"] += stress.spread_ticks * cost["tick_size"]
        cost["slippage"] += stress.slippage_ticks * cost["tick_size"]
        cost["commission"] += stress.commission_usd
        metrics = (
            evaluate(dict(config, execution=cost), samples, index)
            if min(b.low for b in samples) > cost["spread"] / 2 + cost["slippage"]
            else None
        )
        costs.append(
            dict(
                execution=cost,
                metrics=metrics,
                passed=gate(
                    metrics,
                    settings.max_stress_dd_pct,
                    min_profit=profit * settings.min_cost_retention_pct / 100,
                ),
            )
        )
    modes = {}

    def window(a, b):
        subset = [bar for bar in bars if a <= bar.time < b]
        if not subset:
            return None
        return evaluate(dict(m, start=a, end=b), subset, index)

    for mode in (
        ("rolling", "anchored")
        if settings.walk_mode == "both"
        else (settings.walk_mode,)
    ):
        results = []
        for a, b, c in folds(m["start"], end, settings, mode):
            train, test = window(a, b), window(b, c)
            results.append(
                dict(
                    start=a,
                    split=b,
                    end=c,
                    training=train,
                    test=test,
                    passed=all(
                        gate(x, settings.max_stress_dd_pct, settings.min_fold_trades)
                        for x in (train, test)
                    ),
                )
            )
        rate = 100 * sum(r["passed"] for r in results) / max(1, len(results))
        modes[mode] = dict(
            folds=results,
            pass_pct=rate,
            passed=len(results) >= settings.min_folds
            and rate >= settings.min_fold_pass_pct,
        )
    tests = dict(
        sensitivity=sensitivity,
        cost=dict(profiles=costs, passed=all(c["passed"] for c in costs)),
        walk_forward=dict(modes=modes, passed=all(v["passed"] for v in modes.values())),
        monte_carlo=monte_carlo(
            [t["net_profit"] for t in base["trades"]], capital, settings, index
        ),
    )
    return dict(
        strategy=key,
        index=index,
        experiment=experiment_id(m, index),
        tests=tests,
        baseline=base["metrics"],
        passed=profit > 0 and all(t["passed"] for t in tests.values()),
    )


def run_research(service, user, job, bid):
    frozen = service.report(user, job, bid, "report_nominate")
    result = (
        frozen
        if frozen["report"]
        else service.report(user, job, bid, "report_validate")
    )
    data = service.store.incoming(user, job, "strategy_configuration")[0]["payload"]
    d = data["partitions"]["research"]
    with service.store.tx() as db:
        m = json.loads(
            db.execute(
                "SELECT manifest FROM batches WHERE job=? AND id=?", (job, bid)
            ).fetchone()[0]
        )
    check(digest(m) == bid and d["sha256"] == m["snapshot"], "Dataset changed")
    parts = parse_research(
        service.root, job, d, m["start"], date_bound(d["end_exclusive"]), m["end"]
    )
    bars = parts["training"][0] + parts["oos"][0]
    settings = RobustnessInput()
    for row in result["report"]["rows"]:
        if row["status"] != "evaluated":
            continue
        for index in row["indices"]:
            with service.store.tx() as db:
                if db.execute(
                    "SELECT 1 FROM batch_checks WHERE job=? AND id=? AND idx=?",
                    (job, bid, index),
                ).fetchone():
                    continue
            report = diagnostics(m, bars, index, settings)
            check(
                report["baseline"]
                == row["baseline" if index == row["indices"][0] else "filtered"],
                "OOS mismatch",
            )
            with service.store.tx() as db:
                db.execute(
                    "INSERT OR IGNORE INTO batch_checks VALUES(?,?,?,?)",
                    (job, bid, index, canonical(report)),
                )


def summary(service, user, job, bid):
    coverage = service.coverage_report(user, job, bid)
    with service.store.tx() as db:
        checks = [
            json.loads(r[0])
            for r in db.execute(
                "SELECT report FROM batch_checks WHERE job=? AND id=? ORDER BY idx",
                (job, bid),
            )
        ]
        selection = db.execute(
            "SELECT report FROM batch_reports WHERE job=? AND id=?", (job, bid)
        ).fetchone()
        hold = db.execute(
            "SELECT report FROM batch_holdout WHERE job_id=? AND batch=?", (job, bid)
        ).fetchone()
        paper = db.execute(
            "SELECT report FROM batch_forward WHERE job=? AND id=?", (job, bid)
        ).fetchone()
        state = db.execute(
            "SELECT status,error FROM batch_agents WHERE job=? AND id=?", (job, bid)
        ).fetchone()
    families = {r["strategy"]: r["family"] for r in coverage["rows"]}
    for item in checks:
        item["family"] = families[item["strategy"]]
    checks.sort(
        key=lambda c: (
            not c["passed"],
            c["baseline"]["max_drawdown_pct"],
            -c["baseline"]["net_profit"],
            c["index"],
        )
    )
    report = dict(
        coverage=coverage,
        agent=dict(state) if state else None,
        ranking=checks,
        settings=RobustnessInput().model_dump(),
        oos=json.loads(selection[0]) if selection and selection[0] else None,
        holdout=json.loads(hold[0]) if hold and hold[0] else None,
        paper=json.loads(paper[0]) if paper and paper[0] else None,
    )
    return dict(report, sha256=digest(report))


def forward(service, user, job, bid, body):
    paper = service.paper
    data = service.store.incoming(user, job, "strategy_configuration")[0]["payload"]
    with service.store.tx() as db:
        service.store._job(db, user, job)
        hold = db.execute(
            "SELECT report FROM batch_holdout WHERE job_id=? AND batch=?", (job, bid)
        ).fetchone()
        check(hold and hold[0], "Complete Holdout first")
        hold = json.loads(hold[0])
        check(hold["metrics"] and hold["metrics"]["trades"] > 0, "Holdout needs trades")
        index = hold["nomination"]["index"]
        m = json.loads(
            db.execute(
                "SELECT manifest FROM batches WHERE job=? AND id=?", (job, bid)
            ).fetchone()[0]
        )
        check(
            digest(m) == bid
            and m["engine"] == ENGINE
            and experiment_id(m, index) == hold["nomination"]["experiment"],
            "Candidate changed",
        )
        prior = db.execute(
            "SELECT settings FROM batch_forward WHERE job=? AND id=?", (job, bid)
        ).fetchone()
        if prior:
            s = PaperInput.model_validate_json(prior[0])
        else:
            s = PaperInput.model_validate(body.get("settings", {}))
            check(
                s.confirm_paper and data["source"] != "csv" and not s.csv_sha,
                "Confirm provider simulation",
            )
            a, b = date_bound(str(s.start)), date_bound(str(s.end_exclusive))
            check(
                a
                >= max(
                    hold["end_exclusive"],
                    date_bound(data["partitions"]["research"]["end_exclusive"]),
                ),
                "Period overlaps dataset",
            )
            check(
                (
                    s.start > paper.today()
                    if s.mode == "prospective"
                    else s.end_exclusive <= paper.today()
                ),
                "Invalid Paper dates",
            )
            reason = paper.conflict(db, user, data["symbol"], a, b)
            check(not reason, reason)
            db.execute(
                "INSERT INTO batch_forward VALUES(?,?,?,?,?,?,?,?)",
                (
                    job,
                    bid,
                    user,
                    data["symbol"],
                    a,
                    b,
                    s.model_dump_json(),
                    canonical({}),
                ),
            )
            service.store.record(db, job, user, "batch_forward", bid)
    start, end = date_bound(str(s.start)), date_bound(str(s.end_exclusive))
    cutoff = min(end, date_bound(str(paper.today())))
    bars = []
    for stamp in range(start, cutoff, 86400):
        with service.store.tx() as db:
            cached = db.execute(
                "SELECT candles FROM batch_days WHERE job=? AND id=? AND day=?",
                (job, bid, stamp),
            ).fetchone()
        if not cached:
            rows, _ = paper.acquire(
                {"payload": {"dataset": data}},
                s,
                datetime.fromtimestamp(stamp, timezone.utc).date(),
                lambda *args, **kwargs: None,
            )
            candles = paper.day_bars(rows, stamp)
            with service.store.tx() as db:
                db.execute(
                    "INSERT OR IGNORE INTO batch_days VALUES(?,?,?,?)",
                    (job, bid, stamp, canonical([asdict(c) for c in candles])),
                )
                cached = db.execute(
                    "SELECT candles FROM batch_days WHERE job=? AND id=? AND day=?",
                    (job, bid, stamp),
                ).fetchone()
        bars.extend(Candle(**c) for c in json.loads(cached[0]))
    result = dict(
        mode=s.mode,
        start=start,
        end_exclusive=end,
        through=cutoff,
        nomination=hold["nomination"],
        status="waiting",
    )
    if bars and cutoff < end:
        partial = evaluate(dict(m, start=start, end=cutoff), bars, index, detail=True)
        result["closed_trades"] = [
            t for t in partial["trades"] if t["reason"] != "end_of_data"
        ]
    if bars and cutoff == end:
        quality = partition_quality(
            bars, start, end, m["validation"]["thresholds"], 120
        )
        result.update(status="insufficient_data", issues=quality["issues"])
        if not quality["issues"]:
            detail = evaluate(dict(m, start=start, end=end), bars, index, detail=True)
            result.update(
                status="completed",
                metrics=detail["metrics"],
                trades=detail["trades"],
                orders=detail["order_history"],
            )
    elif cutoff == end:
        result["status"] = "insufficient_data"
    with service.store.tx() as db:
        db.execute(
            "UPDATE batch_forward SET report=? WHERE job=? AND id=?",
            (canonical(result), job, bid),
        )
    return result


def install_recovery(app, service):
    """Single API process owns recovery and the daily forward-data refresh."""
    import asyncio
    from contextlib import asynccontextmanager
    from .batch import POOL

    previous = app.router.lifespan_context

    def recover():
        with service.store.tx() as db:
            interrupted = list(
                db.execute("SELECT actor,job,id FROM batches WHERE status='recovering'")
            )
            db.execute(
                "UPDATE batch_agents SET status='recovering' WHERE status='queued' AND EXISTS (SELECT 1 FROM batches b WHERE b.job=batch_agents.job AND b.id=batch_agents.id AND b.status='completed')"
            )
            reports = list(
                db.execute(
                    "SELECT b.actor,b.job,b.id FROM batches b JOIN batch_agents a ON b.id=a.id AND b.job=a.job WHERE a.status='recovering'"
                )
            )
            db.execute("UPDATE batches SET status='paused' WHERE status='recovering'")
            db.execute(
                "UPDATE batch_agents SET status='paused' WHERE status='recovering'"
            )
        for action, rows in (("start", interrupted), ("agent_start", reports)):
            for actor, job, bid in rows:
                try:
                    service.action(actor, job, action, {"id": bid})
                except Exception:
                    import logging

                    logging.exception("Could not resume batch %s", bid)

    def update():
        with service.store.tx() as db:
            plans = list(db.execute("SELECT owner,job,id,report FROM batch_forward"))
        for owner, job, bid, raw in plans:
            report = json.loads(raw)
            if report.get("status", "waiting") != "waiting":
                continue
            if report.get("through", 0) >= date_bound(str(service.paper.today())):
                continue
            try:
                forward(service, owner, job, bid, {})
            except Exception:
                import logging

                logging.exception("Unable to refresh forward simulation %s", bid)

    async def daily():
        while True:
            await asyncio.get_running_loop().run_in_executor(POOL, update)
            await asyncio.sleep(3600)

    @asynccontextmanager
    async def lifespan(application):
        async with previous(application):
            await asyncio.to_thread(recover)
            task = asyncio.create_task(daily())
            try:
                yield
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    app.router.lifespan_context = lifespan
