"""Frozen Training sweeps. Never nominate or open a holdout."""

import json, time, os, logging
from concurrent.futures import ThreadPoolExecutor

from math import prod
from .store import canonical, digest, PipelineError
from .catalog import catalog
from .batch_report import nominate, validate
from .execution import instrument, date_bound, parse_research, partition_quality
from ..strategy_settings import StrategySettings, STRATEGY_FIELDS
from ..backtest import optimization as opt
from ..backtest.trend import TrendGrid
from ..backtest.replay import run_spike

LIMIT = opt.MAX_SCENARIOS
ENGINE = "training-grid-v1"
POOL = ThreadPoolExecutor(
    max_workers=max(1, min(8, int(os.getenv("HPR_BATCH_WORKERS", "1"))))
)
RANGE = "range_breakout"
AXES = ("range_bars", "max_range_pips", "breakout_pips", "body_ratio", "rr")
COMMON = {
    "capital",
    "quantity",
    "spread",
    "slippage",
    "commission",
    "tick_size",
    "pip_size",
}


def check(ok, msg):
    if not ok:
        raise PipelineError(msg)


def plan(data, bars, rows, body):
    check(
        body.keys() <= {"grids", "risk", "execution", "trend", "suite"},
        "Unsupported batch settings",
    )
    suite = body.get("suite")
    check(suite is None or suite in ("coverage", "grid"), "Unknown test suite")
    check(suite is None or "grids" not in body, "A suite selects its own strategies")
    grids = {key: {} for key in rows} if suite else body.get("grids")
    check(
        isinstance(grids, dict) and grids and grids.keys() <= rows.keys(),
        "Select known strategies",
    )
    cost = body.get("execution", {})
    check(isinstance(cost, dict) and cost.keys() <= COMMON, "Invalid execution fields")
    symbol = instrument(data["symbol"])
    cfg = StrategySettings(
        **({k: v for k, v in symbol.items() if k in COMMON} | cost)
    ).model_dump(include=COMMON)
    risk = body.get("risk", {})
    check(
        isinstance(risk, dict)
        and risk.keys()
        <= {
            "sizing_modes",
            "risk_percent",
            "contract_size",
            "min_lot",
            "max_lot",
            "lot_step",
        },
        "Invalid sizing fields",
    )
    sizes = opt.OptimizationConfig(
        start=0,
        end=60,
        range_bars=[5],
        max_range_pips=[200],
        breakout_pips=[0],
        body_ratio=[0.5],
        rr=[2],
        **cfg,
        **({"contract_size": symbol["contract_size"]} | risk),
    )
    sizing = [
        dict(sizing_mode=x["sizing_mode"], risk_percent=x["risk_percent"])
        for x in sizes.scenarios()
    ]
    lots = sizes.model_dump(include={"contract_size", "min_lot", "max_lot", "lot_step"})
    trend = body.get("trend")
    variants = (
        list(TrendGrid.model_validate(trend).variants()) if trend else [{"method": "A"}]
    )
    split = date_bound(data["quality_plan"]["oos_start"])
    start = date_bound(data["partitions"]["research"]["start"])
    groups = []
    total = 0
    issues = {}
    skipped = {}
    omitted = 0
    raw = 0
    quality_cache = {}
    for key, g in sorted(grids.items()):
        row = rows[key]
        check(isinstance(g, dict), key)
        allowed = set(AXES) if key == RANGE else STRATEGY_FIELDS[key] - COMMON
        check(g.keys() <= allowed, f"{key}: allowed {sorted(allowed)}")
        if key == RANGE:
            defaults = opt.OptimizationConfig(
                start=start, end=split - 60, **cfg
            ).model_dump()
            g = {k: g.get(k, defaults[k]) for k in AXES}
            if suite == "coverage":
                g = dict(
                    range_bars=[6],
                    max_range_pips=[300],
                    breakout_pips=[0],
                    body_ratio=[0.6],
                    rr=[2],
                )
        axes = {}
        for k, values in sorted(g.items()):
            check(
                isinstance(values, list)
                and 0 < len(values) <= 100
                and all(type(v) in (float, int) for v in values),
                k,
            )
            if key == RANGE:
                vals = [
                    getattr(
                        opt.OptimizationConfig(start=start, end=split - 60, **{k: [v]}),
                        k,
                    )[0]
                    for v in values
                ]
            else:
                vals = [getattr(StrategySettings(**{k: v}), k) for v in values]
            axes[k] = sorted(set(vals))
        raw += prod(map(len, g.values())) * len(variants) * len(sizing)
        n = prod(map(len, axes.values())) * len(variants) * len(sizing)
        window = max(
            [row["warmup"], *[max(v) for k, v in axes.items() if k.endswith("_bars")]]
        )
        if window not in quality_cache:
            quality_cache[window] = partition_quality(
                bars, start, split, data["quality_plan"]["thresholds"], window
            )["issues"]
        quality = dict(issues=quality_cache[window])
        if row["data_issue"] or quality["issues"]:
            reason = row["data_issue"] or quality["issues"]
            if suite:
                skipped[key] = dict(family=row["family"], reason=reason, count=n)
                omitted += n
                continue
            issues[key] = reason
        groups.append(
            dict(
                strategy=key,
                family=row["family"],
                axes=axes,
                count=n,
                offset=total,
                strategy_version=ENGINE,
                defaults=(
                    StrategySettings(**cfg).model_dump(include=STRATEGY_FIELDS[key])
                    if key != RANGE
                    else {"sl_buffer_ticks": 1, "min_range_pips": 0}
                ),
            )
        )
        total += n
    if suite and not groups:
        issues["suite"] = "No strategy has sufficient data"
    return dict(
        **(
            dict(suite=suite, skipped=skipped, requested_strategies=len(grids))
            if suite
            else {}
        ),
        engine=ENGINE,
        version=data.get("data_version"),
        snapshot=data["partitions"]["research"]["sha256"],
        symbol=data["symbol"],
        frame="M1",
        start=start,
        end=split,
        validation=data["quality_plan"],
        execution=cfg,
        sizing=sizing,
        lots=lots,
        variants=variants,
        groups=groups,
        total=total,
        raw=raw,
        valid=total if not issues else 0,
        duplicates=raw - total - omitted,
        chunks=(total + LIMIT - 1) // LIMIT,
        limit=LIMIT,
        issues=issues,
        candle_visits=total * len(bars),
    )


def scenario(m, index):
    group = next(g for g in reversed(m["groups"]) if g["offset"] <= index)
    i, t = divmod(index - group["offset"], len(m["variants"]))
    sizes = m.get("sizing", [{"sizing_mode": "fixed_volume", "risk_percent": None}])
    i, z = divmod(i, len(sizes))
    params = {}
    for k, v in reversed(sorted(group["axes"].items())):
        i, j = divmod(i, len(v))
        params[k] = v[j]
    return group["strategy"], params, m["variants"][t], sizes[z]


def experiment_id(m, index):
    key, parameters, trend, size = scenario(m, index)
    common = {
        k: m[k]
        for k in (
            "engine",
            "snapshot",
            "start",
            "end",
            "symbol",
            "frame",
            "execution",
            "lots",
            "validation",
        )
    }
    defaults = next(g["defaults"] for g in m["groups"] if g["strategy"] == key)
    return digest([common, key, defaults | parameters, trend, size])


def evaluate(m, bars, index, *, detail=False):
    key, p, r, size = scenario(m, index)
    if key == RANGE:
        c = opt.OptimizationConfig(
            start=m["start"],
            end=m["end"] - 60,
            **m["execution"],
            **m.get("lots", {}),
            **{k: [v] for k, v in p.items()},
        )
        s = next(c.scenarios())
        s.update(size, trend=r)
        signals = opt.qualify(opt.candidates(bars, s["range_bars"], c.pip_size), c, s)
        result = opt.evaluate(bars, c, s, signals, detail=detail)
        return result if detail else result["metrics"]
    s = StrategySettings(**m["execution"], **p)
    trend = False
    if r["method"] != "A":
        trend = dict(
            methods=[r["method"]],
            frames=[r["frame"]],
            neutral=r["neutral"],
            insufficient=r["insufficient"],
        )
        if r["method"] == "E":
            trend["alignment"] = r["periods"]
        else:
            trend["periods"] = r["periods"]
            if r["slope"]:
                trend["slopes"] = [r["slope"]]
    c = opt.OptimizationConfig(start=0, end=60, **m["execution"], **m.get("lots", {}))
    out = run_spike(
        bars,
        s.execution_config(),
        s.detector_config(),
        key,
        strategy_settings={key: s},
        trend_filter=trend,
        size_order=lambda balance, order, entry: opt.position_size(
            c, size, balance, entry, order["sl"], order["direction"]
        ),
    )
    out["metrics"]["trend_rejected"] = out["data"].get("trend_rejected", 0)
    return out if detail else out["metrics"]


def indices(start, total):
    while start < total:
        end = min(total, (start // LIMIT + 1) * LIMIT)
        yield from range(start, end)
        start = end


def _initialize_worker(manifest, bars):
    global _worker_inputs
    _worker_inputs = (manifest, bars)


def _calculate(index):
    try:
        return canonical(evaluate(*_worker_inputs, index)), None
    except Exception as exc:
        return "null", str(exc)[:500] or type(exc).__name__


def ordered_results(m, bars, start):
    """Bound outstanding work and commit only consecutive results."""
    from concurrent.futures import ProcessPoolExecutor
    from multiprocessing import get_context

    workers = min(
        max(1, int(os.getenv("HPR_SCENARIO_PROCESSES", "1"))), 8, os.cpu_count() or 1
    )
    if workers == 1 or m["total"] - start < 2:
        for i in indices(start, m["total"]):
            try:
                result = canonical(evaluate(m, bars, i)), None
            except Exception as exc:
                result = "null", str(exc)[:500] or type(exc).__name__
            yield i, result
        return
    with ProcessPoolExecutor(
        max_workers=workers,
        mp_context=get_context("spawn"),
        initializer=_initialize_worker,
        initargs=(m, bars),
    ) as pool:
        for first in range(start, m["total"], workers):
            pending = [
                (i, pool.submit(_calculate, i))
                for i in range(first, min(first + workers, m["total"]))
            ]
            for i, future in pending:
                yield i, future.result()


class Batches:
    def __init__(self, root, store, final_validation=None, paper=None):
        self.paper = paper
        self.root, self.store = root, store
        self.final_validation = final_validation
        with store.tx() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS batch_checks(job,id,idx,report,PRIMARY KEY(job,id,idx))"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS batch_agents(job,id,status,error,PRIMARY KEY(job,id))"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS batch_days(job,id,day,candles,PRIMARY KEY(job,id,day))"
            )
            db.execute(
                "UPDATE batch_agents SET status=? WHERE status='running'",
                ("recovering" if paper else "paused",),
            )

            db.execute(
                "CREATE TABLE IF NOT EXISTS batches(job,id,manifest,actor,created,status,done,failed,error,PRIMARY KEY(job,id))"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS batch_results(job,id,idx,result,error,PRIMARY KEY(job,id,idx))"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS batch_reports(job,id,selection,report,PRIMARY KEY(job,id))"
            )
            db.execute(
                "UPDATE batches SET status=CASE WHEN status='pausing' THEN 'paused' ELSE ? END WHERE status IN ('running','pausing')",
                ("recovering" if paper else "paused",),
            )

    def data(self, user, job):
        incoming = self.store.incoming(user, job, "strategy_configuration")
        check(
            incoming and incoming[0]["payload"].get("quality_plan"),
            "Send Dataset with locked OOS and quality plan",
        )
        data = incoming[0]["payload"]
        d = data["partitions"]["research"]
        split = date_bound(data["quality_plan"]["oos_start"])
        bars = parse_research(self.root, job, d, date_bound(d["start"]), split, split)[
            "training"
        ][0]
        return data, bars

    def report(self, user, job, bid, action):
        check(isinstance(bid, str), "Invalid batch reference")
        with self.store.tx() as db:
            self.store._job(db, user, job)
            batch = db.execute(
                "SELECT manifest,status FROM batches WHERE job=? AND id=?", (job, bid)
            ).fetchone()
            check(batch and batch["status"] == "completed", "Complete Training first")
            manifest = json.loads(batch["manifest"])
            check(
                digest(manifest) == bid and manifest["engine"] == ENGINE,
                "Manifest or engine changed",
            )
            row = db.execute(
                "SELECT selection,report FROM batch_reports WHERE job=? AND id=?",
                (job, bid),
            ).fetchone()
            if row is None:
                check(action == "report_nominate", "Freeze nominations first")
                frozen = nominate(db, job, bid, manifest)
                db.execute(
                    "INSERT INTO batch_reports VALUES(?,?,?,NULL)",
                    (job, bid, canonical(frozen)),
                )
                self.store.record(db, job, user, "batch_oos_nominated", bid)
                return {"selection": frozen, "report": None}
            frozen = json.loads(row["selection"])
            if row["report"] or action != "report_validate":
                return {
                    "selection": frozen,
                    "report": json.loads(row["report"]) if row["report"] else None,
                }
        data = self.store.incoming(user, job, "strategy_configuration")[0]["payload"]
        report = validate(self.root, job, data, manifest, frozen, evaluate, scenario)
        with self.store.tx() as db:
            db.execute(
                "UPDATE batch_reports SET report=? WHERE job=? AND id=? AND report IS NULL",
                (canonical(report), job, bid),
            )
        return {"selection": frozen, "report": report}

    def coverage_report(self, user, job, bid):
        check(isinstance(bid, str), "Invalid batch reference")
        with self.store.tx() as db:
            self.store._job(db, user, job)
            batch = db.execute(
                "SELECT manifest,status FROM batches WHERE job=? AND id=?", (job, bid)
            ).fetchone()
            check(batch, "Unknown batch")
            manifest = json.loads(batch["manifest"])
            check(digest(manifest) == bid, "Manifest changed")
            rows = []
            for group in manifest["groups"]:
                start = group["offset"]
                done, errors, traded, best = db.execute(
                    """
                    SELECT count(*),coalesce(sum(error IS NOT NULL),0),
                    coalesce(sum(CASE WHEN json_extract(result,'$.trades')>0 THEN 1 ELSE 0 END),0),
                    max(CASE WHEN json_extract(result,'$.trades')>0 THEN json_extract(result,'$.net_profit') END)
                    FROM batch_results WHERE job=? AND id=? AND idx>=? AND idx<?
                """,
                    (job, bid, start, start + group["count"]),
                ).fetchone()
                rows.append(
                    dict(
                        strategy=group["strategy"],
                        family=group["family"],
                        planned=group["count"],
                        done=done,
                        errors=errors,
                        traded=traded,
                        zero_trade=done - errors - traded,
                        best_net_profit=best,
                    )
                )
            return dict(
                batch=bid,
                scope="Training",
                status=batch["status"],
                suite=manifest.get("suite"),
                rows=rows,
                skipped=manifest.get("skipped", {}),
            )

    def investigate(self, user, job, bid):
        from .batch_agent import run_research

        try:
            run_research(self, user, job, bid)
            status, error = "completed", None
        except Exception as exc:
            logging.exception("Research interrupted")
            status, error = "paused", str(exc)[:500]
        with self.store.tx() as db:
            db.execute(
                "UPDATE batch_agents SET status=?,error=? WHERE job=? AND id=?",
                (status, error, job, bid),
            )

    def action(self, user, job, a, b):
        if a in ("agent_start", "agent_report", "agent_forward"):
            from .batch_agent import summary, forward

            bid = b.get("id")
            check(isinstance(bid, str), "Invalid batch")
            if a == "agent_start":
                with self.store.tx() as db:
                    self.store._job(db, user, job)
                    row = db.execute(
                        "SELECT status FROM batches WHERE job=? AND id=?", (job, bid)
                    ).fetchone()
                    check(row and row[0] == "completed", "Complete Training first")
                    changed = db.execute(
                        "INSERT INTO batch_agents VALUES(?,?,'running',NULL) ON CONFLICT(job,id) DO UPDATE SET status='running',error=NULL WHERE status='paused'",
                        (job, bid),
                    ).rowcount
                if changed:
                    POOL.submit(self.investigate, user, job, bid)
            if a == "agent_forward":
                return forward(self, user, job, bid, b)
            return summary(self, user, job, bid)
        if a == "coverage_report":
            return self.coverage_report(user, job, b.get("id"))
        if a in ("holdout_validate", "holdout_status"):
            from .batch_holdout import holdout_action

            return holdout_action(self, user, job, a, b)
        if a in ("report_nominate", "report_validate", "report_status"):
            return self.report(user, job, b.get("id"), a)

        if a == "preview":
            data, bars = self.data(user, job)
            rows = {
                r["id"]: r
                for r in catalog(self.root, self.store, user, job)["strategies"]
            }
            m = plan(data, bars, rows, b)
            bid = digest(m)
        else:
            bid = b.get("id", "")
            check(
                isinstance(bid, str)
                and type(b.get("offset", 0)) is int
                and 0 <= b.get("offset", 0) < 2**63,
                "Invalid batch reference",
            )
        with self.store.tx() as db:
            self.store._job(db, user, job)
            if a == "list":
                return [
                    dict(x)
                    for x in db.execute(
                        "SELECT id,status,done,failed FROM batches WHERE job=? ORDER BY created DESC",
                        (job,),
                    )
                ]
            if a == "preview":
                db.execute(
                    "INSERT OR IGNORE INTO batches VALUES(?,?,?,?,?,?,0,0,NULL)",
                    (
                        job,
                        bid,
                        canonical(m),
                        user,
                        time.time(),
                        "blocked" if m["issues"] else "pending",
                    ),
                )
            row = db.execute(
                "SELECT * FROM batches WHERE job=? AND id=?", (job, bid)
            ).fetchone()
            check(row, "Unknown batch")
            result = dict(row)
            m = result["manifest"] = json.loads(row["manifest"])
            check(
                digest(m) == bid and m["engine"] == ENGINE, "Manifest or engine changed"
            )
            if a == "auto_start":
                check(
                    row["status"] in ("approved", "paused"),
                    "Approve batch before starting",
                )
                check(
                    len(m["variants"]) > 1
                    and any(v["method"] == "A" for v in m["variants"]),
                    "Select A and a trend method",
                )
                db.execute(
                    "INSERT OR IGNORE INTO batch_agents VALUES(?,?,'queued',NULL)",
                    (job, bid),
                )
                a = "start"
            if a in ("approve", "start", "pause"):
                old, new = {
                    "approve": (("pending",), "approved"),
                    "start": (("approved", "paused"), "running"),
                    "pause": (("running",), "pausing"),
                }[a]
                check(row["status"] in old, "Invalid batch transition")
                db.execute(
                    "UPDATE batches SET status=?,error=NULL WHERE job=? AND id=?",
                    (new, job, bid),
                )
                self.store.record(db, job, user, "batch_" + a, bid)
                result["status"] = new
            else:
                check(a in ("preview", "status"), "Unknown action")
            result["results"] = [
                dict(
                    index=i,
                    chunk=i // LIMIT + 1,
                    experiment=experiment_id(m, i),
                    scenario=scenario(m, i),
                    metrics=json.loads(v),
                    error=e,
                )
                for i, v, e in db.execute(
                    "SELECT idx,result,error FROM batch_results WHERE job=? AND id=? ORDER BY idx LIMIT 50 OFFSET ?",
                    (job, bid, max(0, int(b.get("offset", 0)))),
                )
            ]
        if a == "start":
            POOL.submit(self.worker, user, job, bid, m, row["done"])
        return result

    def worker(self, user, job, bid, m, start):
        try:
            data, bars = self.data(user, job)
            check(
                data["partitions"]["research"]["sha256"] == m["snapshot"]
                and data["quality_plan"] == m["validation"],
                "Snapshot changed",
            )
            for i, (v, e) in ordered_results(m, bars, start):
                with self.store.tx() as db:
                    state = db.execute(
                        "SELECT status FROM batches WHERE job=? AND id=?", (job, bid)
                    ).fetchone()[0]
                    if state not in ("running", "pausing"):
                        return
                    db.execute(
                        "INSERT INTO batch_results VALUES(?,?,?,?,?)",
                        (job, bid, i, v, e),
                    )
                    db.execute(
                        "UPDATE batches SET done=done+1,failed=failed+?,status=CASE WHEN ?=done+1 THEN 'completed' WHEN status='pausing' THEN 'paused' ELSE status END WHERE job=? AND id=?",
                        (int(e is not None), m["total"], job, bid),
                    )
                    if state == "pausing":
                        return
            with self.store.tx() as db:
                queued = db.execute(
                    "UPDATE batch_agents SET status='running' WHERE job=? AND id=? AND status='queued'",
                    (job, bid),
                ).rowcount
            if queued:
                self.investigate(user, job, bid)
        except Exception as exc:
            logging.exception("Batch interrupted")
            with self.store.tx() as db:
                db.execute(
                    "UPDATE batches SET status='paused',error=? WHERE job=? AND id=?",
                    (str(exc), job, bid),
                )
