from test_dataset_versions import version_env, activate, bind, wait, OWNER, API, HEADERS
from hpr.research_pipeline.batch import *
from hpr.backtest.engine import Candle


def test_engines():
    bars = [
        Candle(1707696000 + i * 60, 100, 102, 99, 101 + i % 3 * 0.1, 10)
        for i in range(300)
    ]
    for key in STRATEGY_FIELDS:
        axes = (
            {
                k: [v[0]]
                for k, v in opt.OptimizationConfig(start=0, end=60).model_dump().items()
                if k in AXES
            }
            if key == RANGE
            else {}
        )
        m = dict(
            start=0,
            end=60,
            groups=[dict(strategy=key, offset=0, axes=axes)],
            variants=[{"method": "A"}],
            execution={},
        )
        assert evaluate(m, bars, 0)["trades"] >= 0


def test_batch(version_env, monkeypatch):
    root, app, client, manager, new_job, propose, v, p = version_env
    activate(client, v)
    job = new_job()
    _, stage = wait(client, job, bind(client, job, v).json()["run"]["id"])
    app.state.research_pipeline.send(
        OWNER, job, stage["outgoing"][0]["id"], "strategy_configuration"
    )

    def send(action, **body):
        response = client.post(
            f"{API}/jobs/{job}/batch/{action}", json=body, headers=HEADERS
        )
        assert response.status_code == 200, response.text
        return response.json()

    big = send("preview", grids={RANGE: {}}, trend=dict(methods=list("ABCDE")))
    assert big["manifest"]["total"] == 131472 and big["manifest"]["chunks"] == 7
    obj = send(
        "preview",
        grids={"failed_breakout": {"reward": [1, 1, 2]}, "inside_bar_breakout": {}},
    )
    assert obj["status"] == "pending", obj["manifest"]["issues"]
    bid = obj["id"]
    send("approve", id=bid)
    monkeypatch.setattr(POOL, "submit", lambda f, *args: f(*args))
    send("start", id=bid)
    result = send("status", id=bid)
    assert result["done"] == 3 and not result["failed"], result["results"]
    import hpr.research_pipeline.batch as module

    original = module.evaluate
    seen = []
    config = dict(
        grids={"inside_bar_breakout": {"reward": [1, 2]}},
        risk={"sizing_modes": ["equity_risk", "initial_risk"]},
    )
    bid = send("preview", **config)["id"]
    assert send("preview", **config)["id"] == bid
    send("approve", id=bid)

    def interrupt(m, bars, i):
        seen.append(i)
        if i == 0:
            send("pause", id=bid)
        if i == 1:
            raise ValueError("one bad scenario")
        return original(m, bars, i)

    monkeypatch.setattr(module, "evaluate", interrupt)
    send("start", id=bid)
    assert send("status", id=bid)["status"] == "paused"
    Batches(root, app.state.research_pipeline)
    send("start", id=bid)
    final = send("status", id=bid)
    assert final["failed"] == 1 and seen == [0, 1, 2, 3]
    assert list(indices(19999, 20002)) == [19999, 20000, 20001]
    # Re-opening after process loss retains committed rows and pauses orphaned work.
    with app.state.research_pipeline.tx() as db:
        db.execute("UPDATE batches SET status='running' WHERE id=?", (bid,))
    Batches(root, app.state.research_pipeline)
    assert send("status", id=bid)["status"] == "paused"
    assert (
        client.post(
            f"{API}/jobs/{job}/batch/status",
            json={"id": bid},
            headers={"x-hpr-user": "bob"},
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"{API}/jobs/{job}/batch/approve", json={"id": bid}, headers=HEADERS
        ).status_code
        >= 400
    )
    assert send("preview", grids={RANGE: {}})["manifest"]["total"] == 1584
    pair = send(
        "preview",
        grids={RANGE: {}},
        trend=dict(methods=["A", "D"], periods=[50], slopes=[3]),
    )
    assert pair["manifest"]["total"] == 3168
    assert experiment_id(pair["manifest"], 0) == experiment_id(big["manifest"], 0)

    obj = send(
        "preview",
        grids={"failed_breakout": {"reward": [1, 2]}},
        trend={"methods": ["A", "D"], "periods": [50], "slopes": [3]},
    )
    bid = obj["id"]
    send("approve", id=bid)

    def training_metrics(m, bars, i):
        return {"trades": 1, "net_profit": [0, 3, 1, 7][i]}

    monkeypatch.setattr(module, "evaluate", training_metrics)
    send("start", id=bid)
    freeze = send("report_nominate", id=bid)
    assert freeze["selection"]["pairs"][0]["indices"] == [2, 3]
    assert freeze["report"] is None

    def oos_metrics(manifest, bars, index):
        assert bars
        return dict(original(manifest, bars, index), trades=1)

    monkeypatch.setattr(module, "evaluate", oos_metrics)
    result = send("report_validate", id=bid)
    assert result["report"]["rows"][0]["status"] == "evaluated"
    assert result == send("report_status", id=bid)

    import hpr.research_pipeline.batch_holdout as holdout

    read = holdout.read_holdout
    calls = []

    def checked_read(root, job_id, descriptor):
        with app.state.research_pipeline.tx() as db:
            assert db.execute(
                "SELECT 1 FROM batch_holdout WHERE job_id=?", (job_id,)
            ).fetchone()
        calls.append(descriptor["sha256"])
        return read(root, job_id, descriptor)

    monkeypatch.setattr(holdout, "read_holdout", checked_read)
    endpoint = f"{API}/jobs/{job}/batch/holdout_validate"
    assert (
        client.post(endpoint, json={"id": bid, "index": 3}, headers=HEADERS).status_code
        == 409
    )
    assert not calls
    monkeypatch.setattr(holdout, "evaluate", oos_metrics)
    result = send("holdout_validate", id=bid, index=3, confirm_unseen=True)
    assert result["scope"] == "Holdout" and result["metrics"] is not None
    assert send("holdout_status", id=bid)["report"] == result
    assert send("holdout_validate", id=bid, index=3, confirm_unseen=True) == result
    assert len(calls) == 1

    from hpr.research_pipeline import batch_agent

    def detail(manifest, bars, index, **kwargs):
        result = original(manifest, bars, index, **kwargs)
        if kwargs.get("detail"):
            result["metrics"]["trades"] = 1
        return result

    monkeypatch.setattr(batch_agent, "evaluate", detail)
    report = send("agent_start", id=bid)
    assert report["agent"]["status"] == "completed", report["agent"]
    assert len(report["ranking"]) == 2
    assert set(report["ranking"][0]["tests"]) == {
        "cost",
        "monte_carlo",
        "sensitivity",
        "walk_forward",
    }
    from datetime import datetime, timezone

    def fetch(p, s, day, progress):
        stamp = int(
            datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp()
        )
        return [
            (stamp + j * 60, 2000.0, 2001.0, 1999.0, 2000.5, None, 0)
            for j in range(1440)
        ], "cache"

    monkeypatch.setattr(app.state.forward_paper, "acquire", fetch)
    monkeypatch.setattr(batch_agent, "evaluate", original)
    forward = send(
        "agent_forward",
        id=bid,
        settings=dict(
            start="2024-03-04",
            end_exclusive="2024-03-09",
            mode="replay",
            confirm_paper=True,
        ),
    )
    assert forward["status"] == "completed", forward
    assert send("agent_report", id=bid)["paper"] == forward
    assert send("agent_forward", id=bid) == forward

    suite = send("preview", suite="coverage")
    manifest = suite["manifest"]
    assert manifest["requested_strategies"] == 154
    assert len(manifest["groups"]) + len(manifest["skipped"]) == 154
    assert manifest["duplicates"] == 0
    assert all(group["count"] == 1 for group in manifest["groups"])
    coverage = send("coverage_report", id=bid)
    assert coverage["rows"][0]["done"] == 4
    assert coverage["rows"][0]["traded"] == 4
    assert send("coverage_report", id=suite["id"])["skipped"] == manifest["skipped"]
    monkeypatch.setattr(module, "evaluate", original)
    send("approve", id=suite["id"])
    send("start", id=suite["id"])
    report = send("coverage_report", id=suite["id"])
    assert report["status"] == "completed"
    assert all(row["done"] == 1 and not row["errors"] for row in report["rows"])


def test_auto_research(version_env, monkeypatch):
    root, app, client, manager, new_job, propose, version, package = version_env
    activate(client, version)
    job = new_job()
    _, stage = wait(client, job, bind(client, job, version).json()["run"]["id"])
    app.state.research_pipeline.send(
        OWNER, job, stage["outgoing"][0]["id"], "strategy_configuration"
    )

    def submit(action, **body):
        response = client.post(
            f"{API}/jobs/{job}/batch/{action}", json=body, headers=HEADERS
        )
        assert response.status_code == 200, response.text
        return response.json()

    monkeypatch.setattr(POOL, "submit", lambda f, *a: f(*a))
    plan = submit(
        "preview",
        grids={"failed_breakout": {}},
        trend=dict(methods=["A", "D"], periods=[5], slopes=[1]),
    )
    bid = plan["id"]
    submit("approve", id=bid)
    submit("auto_start", id=bid)
    report = submit("agent_report", id=bid)
    assert report["agent"]["status"] == "completed"
    assert report["oos"]["rows"][0]["status"] == "no_training_pair"
    assert report["holdout"] is None
