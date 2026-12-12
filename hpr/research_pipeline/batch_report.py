"""Paired validation with nominations fixed before opening OOS."""

import json

from .execution import date_bound, parse_research, partition_quality
from .store import canonical, digest

METRICS = ("net_profit", "trades", "max_drawdown_pct", "profit_factor")
VERSION = 1


def nominate(db, job, batch, manifest):
    """Pick a single pair per strategy on filtered Training net profit."""
    variants = manifest["variants"]
    baseline = next((i for i, v in enumerate(variants) if v["method"] == "A"), None)
    if baseline is None or len(variants) < 2:
        raise ValueError("Select group A and at least one of B–E")
    pairs = []
    for group in manifest["groups"]:
        low, high = group["offset"], group["offset"] + group["count"]
        row = db.execute(
            """SELECT f.idx,b.idx FROM batch_results f JOIN batch_results b
               ON b.job=f.job AND b.id=f.id AND b.idx=f.idx-(f.idx-?)%?+?
               WHERE f.job=? AND f.id=? AND f.idx>=? AND f.idx<?
               AND f.idx!=b.idx AND f.error IS NULL AND b.error IS NULL
               AND json_extract(f.result,'$.trades')>0
               AND json_extract(b.result,'$.trades')>0
               ORDER BY json_extract(f.result,'$.net_profit') DESC,f.idx LIMIT 1""",
            (low, len(variants), baseline, job, batch, low, high),
        ).fetchone()
        pairs.append(
            dict(
                strategy=group["strategy"],
                family=group["family"],
                indices=list(row)[::-1] if row else None,
            )
        )
    return dict(
        version=VERSION,
        batch=batch,
        policy="best_filtered_training_net_profit_both_traded",
        pairs=pairs,
    )


def validate(root, job, data, manifest, frozen, evaluate, scenario):
    descriptor = data["partitions"]["research"]
    if (
        descriptor["sha256"] != manifest["snapshot"]
        or data["quality_plan"] != manifest["validation"]
    ):
        raise ValueError("Snapshot changed")
    start, end = manifest["end"], date_bound(descriptor["end_exclusive"])
    bars = parse_research(root, job, descriptor, start, end, start)["oos"][0]
    config = dict(manifest, start=start, end=end)
    rows = []
    for pair in frozen["pairs"]:
        row = dict(pair)
        rows.append(row)
        if pair["indices"] is None:
            row["status"] = "no_training_pair"
            continue
        a, b = pair["indices"]
        _, parameters, _, _ = scenario(manifest, a)
        group = next(g for g in manifest["groups"] if g["strategy"] == pair["strategy"])
        window = max(
            [
                group.get("warmup", 120),
                *[value for key, value in parameters.items() if key.endswith("_bars")],
            ]
        )
        issues = partition_quality(
            bars, start, end, manifest["validation"]["thresholds"], window
        )["issues"]
        if issues:
            row.update(status="insufficient_data", issues=issues)
            continue
        try:
            left, right = (evaluate(config, bars, index) for index in (a, b))
            row.update(
                status="evaluated",
                baseline=left,
                filtered=right,
                scenarios=[scenario(manifest, index) for index in (a, b)],
                delta={
                    k: (
                        right[k] - left[k]
                        if right.get(k) is not None and left.get(k) is not None
                        else None
                    )
                    for k in METRICS
                },
            )
            midpoint = start + ((end - start) // 120) * 60
            row["temporal_checks"] = []
            for begin, stop in ((start, midpoint), (midpoint, end)):
                section = [bar for bar in bars if begin <= bar.time < stop]
                quality = partition_quality(
                    section, begin, stop, manifest["validation"]["thresholds"], window
                )
                period = dict(start=begin, end_exclusive=stop, issues=quality["issues"])
                if not period["issues"]:
                    fold = dict(config, start=begin, end=stop)
                    period["baseline"] = evaluate(fold, section, a)
                    period["filtered"] = evaluate(fold, section, b)
                row["temporal_checks"].append(period)
        except (ValueError, ArithmeticError) as exc:
            row.update(status="error", error=str(exc))
    report = dict(
        version=VERSION,
        batch=frozen["batch"],
        nomination=digest(frozen),
        snapshot=manifest["snapshot"],
        start=start,
        end_exclusive=end,
        scope="OOS",
        rows=rows,
    )
    return dict(report, sha256=digest(report))
