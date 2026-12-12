"""Claim independent Holdout before evaluating one frozen batch candidate."""

import json
from threading import Lock

from .batch import ENGINE, check, evaluate, experiment_id
from .execution import date_bound, partition_quality
from .final_validation import overlap, read_holdout
from .historical_data import FORMAT
from .store import canonical, digest

_validation_lock = Lock()


def holdout_action(service, user, job, action, body):
    if action == "holdout_status":
        return _holdout_action(service, user, job, action, body)
    check(
        _validation_lock.acquire(blocking=False), "A batch Holdout is already running"
    )
    try:
        return _holdout_action(service, user, job, action, body)
    finally:
        _validation_lock.release()


def _holdout_action(service, user, job, action, body):
    bid = body.get("id")
    check(isinstance(bid, str), "Invalid batch reference")
    with service.store.tx() as db:
        service.store._job(db, user, job)
        claim = db.execute(
            "SELECT * FROM batch_holdout WHERE job_id=?", (job,)
        ).fetchone()
        if action == "holdout_status":
            if not claim or claim["batch"] != bid:
                return None
            return dict(
                nomination=json.loads(claim["nomination"]),
                report=json.loads(claim["report"]) if claim["report"] else None,
            )
    check(body.get("confirm_unseen") is True, "Confirm unseen Holdout")
    index = body.get("index")
    check(type(index) is int, "Choose one frozen filtered scenario")
    incoming = service.store.incoming(user, job, "strategy_configuration")
    check(len(incoming) == 1, "Dataset unavailable")
    dataset = incoming[0]
    data = dataset["payload"]
    research = data["partitions"]["research"]
    hold = data["partitions"].get("holdout")
    check(
        hold
        and data["holdout_policy"] == "reserved_not_for_optimization"
        and hold["partition"] == "holdout"
        and hold["format"] == FORMAT,
        "No reserved Holdout",
    )
    start, end = service.final_validation.bounds(hold)
    check(
        0 < end - start <= 93 * 86400
        and hold["sha256"] != research["sha256"]
        and not overlap(
            start,
            end,
            date_bound(research["start"]),
            date_bound(research["end_exclusive"]),
        ),
        "Holdout must be separate from research and at most 93 days",
    )
    with service.store.tx() as db:
        batch = db.execute(
            """SELECT b.manifest,r.selection,r.report FROM batches b
            JOIN batch_reports r ON b.job=r.job AND b.id=r.id
            WHERE b.job=? AND b.id=? AND b.status='completed'""",
            (job, bid),
        ).fetchone()
        check(batch and batch["report"], "Complete OOS first")
        manifest = json.loads(batch["manifest"])
        report = json.loads(batch["report"])
        selection = json.loads(batch["selection"])
        checksum = report.pop("sha256")
        check(
            digest(manifest) == bid
            and manifest["engine"] == ENGINE
            and manifest["snapshot"] == research["sha256"]
            and manifest["validation"] == data["quality_plan"]
            and digest(report) == checksum
            and report["nomination"] == digest(selection),
            "Batch lineage changed",
        )
        row = next(
            (r for r in report["rows"] if r["indices"] and r["indices"][1] == index),
            None,
        )
        check(
            row and row["status"] == "evaluated" and row["filtered"]["trades"] > 0,
            "Filtered candidate must have traded on OOS",
        )
        nomination = dict(
            batch=bid,
            index=index,
            experiment=experiment_id(manifest, index),
            oos_report=checksum,
            holdout=hold["sha256"],
        )
        claim = db.execute(
            "SELECT * FROM batch_holdout WHERE job_id=?", (job,)
        ).fetchone()
        if claim:
            check(
                claim["nomination"] == canonical(nomination),
                "Holdout nomination is locked",
            )
            if claim["report"]:
                return json.loads(claim["report"])
        else:
            reason = service.final_validation.conflict(db, user, dataset, hold)
            check(not reason, reason)
            db.execute(
                "INSERT INTO batch_holdout VALUES(?,?,?,?,?,?,?,?,NULL)",
                (
                    job,
                    bid,
                    user,
                    data["symbol"],
                    start,
                    end,
                    hold["sha256"],
                    canonical(nomination),
                ),
            )
            service.store.record(db, job, user, "batch_holdout_claimed", bid)
    bars = read_holdout(service.root, job, hold)
    window = max(
        120,
        max(
            (v for k, v in row["scenarios"][1][1].items() if k.endswith("_bars")),
            default=0,
        ),
    )
    quality = partition_quality(
        bars, start, end, manifest["validation"]["thresholds"], window
    )
    if (
        bars
        and min(bar.low for bar in bars)
        <= manifest["execution"]["spread"] / 2 + manifest["execution"]["slippage"]
    ):
        quality["issues"].append("execution_cost_exceeds_price")
    result = dict(
        nomination=nomination,
        scope="Holdout",
        start=start,
        end_exclusive=end,
        issues=quality["issues"],
        metrics=(
            None
            if quality["issues"]
            else evaluate(dict(manifest, start=start, end=end), bars, index)
        ),
    )
    result["sha256"] = digest(result)
    with service.store.tx() as db:
        db.execute(
            "UPDATE batch_holdout SET report=? WHERE job_id=? AND report IS NULL",
            (canonical(result), job),
        )
    return result
