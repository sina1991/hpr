"""Final Report uses immutable evidence and supports early terminal decisions."""
import csv
import time
from io import StringIO

import pytest
from fastapi.testclient import TestClient

from hpr.historical import create_historical_app
from hpr.research_pipeline.final_report import performance
from test_pipeline_execution import ALICE, BOB, PREFIX, env, defaults, handoff, prepare, route, state
from test_pipeline_forward_paper import setup as paper_setup, seed, start as paper_start, done as paper_done
from test_pipeline_selection import ready, run as select_run, done as select_done


def url(job, suffix=""):
    return f"{PREFIX}/jobs/{job}/report{suffix}"


def generate(client, job):
    response = client.post(url(job, "/start"), json={}, headers=ALICE)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("min_trades,decision", [(1, "passed"), (10000000, "failed")])
def test_report_from_paper(env, min_trades, decision):
    root, app, client, job = env
    assert client.post(url(job, "/start"), json={}, headers=ALICE).status_code == 409
    final = paper_setup(env)
    seed(app)
    paper_start(client, job, min_trades=min_trades)
    paper = paper_done(client, job)["outgoing"][0]
    assert handoff(client, job, paper["id"], "final_report").status_code == 200
    output = generate(client, job)["package"]
    data = output["payload"]
    assert output["decision"] == decision
    assert data["sources"]["forward_paper"]["evidence"] == "retrospective_forward_replay"
    assert data["scenario_id"] == final["payload"]["nominated_id"]
    assert data["periods"]["Holdout"]["metrics"]["net_profit"] == final["payload"]["holdout_metrics"]["net_profit"]
    assert data["periods"]["Paper"]["metrics"]["return_pct"] == pytest.approx(
        paper["payload"]["metrics"]["net_profit"] / paper["payload"]["config"]["capital"] * 100
    )
    assert all(row["status"] == "completed" for row in data["timeline"])
    assert data["robustness_tests"]["tests"]["monte_carlo"]["status"] == "completed"
    assert generate(client, job)["duplicate"]
    assert client.get(url(job), headers=BOB).status_code == 404
    assert client.get(url(job, "/trades/Paper"), headers=BOB).status_code == 404
    assert client.get(url(job, "/export"), headers=BOB).status_code == 404
    assert client.get(url(job, "/trades/Paper?limit=1"), headers=ALICE).json()["count"] == data["periods"]["Paper"]["metrics"]["trades"]
    assert client.get(url(job, "/export?format=json"), headers=ALICE).json() == output | {"destination": None, "status": "completed"}
    rows = list(csv.DictReader(StringIO(client.get(url(job, "/export?format=csv"), headers=ALICE).text)))
    assert {"trade", "performance", "report", "robustness"} <= {row["section"] for row in rows}
    restarted = TestClient(create_historical_app(root))
    assert restarted.get(url(job), headers=ALICE).json()["sha256"] == output["sha256"]
    assert restarted.post(url(job, "/start"), headers=ALICE, json={}).json()["duplicate"]


def test_early_quality_and_corrupt_source(env):
    _, app, client, job = env
    prepare(app, client, job, sparse=True)
    spec = defaults(client, job)
    assert client.post(route(job, "start"), json=spec, headers=ALICE).status_code == 200
    package = state(client, job)["stages"][2]["outgoing"][0]
    assert handoff(client, job, package["id"], "final_report").status_code == 200
    store = app.state.research_pipeline
    with store.tx() as db:
        db.execute("UPDATE packages SET sha256=? WHERE id=?", ("bad", package["id"]))
    assert client.post(url(job, "/start"), json={}, headers=ALICE).status_code == 409
    with store.tx() as db:
        db.execute("UPDATE packages SET sha256=? WHERE id=?", (package["sha256"], package["id"]))
    report = generate(client, job)["package"]["payload"]
    assert report["decision"] == "insufficient_data"
    assert report["scenario_id"] is None
    assert all(period is None for period in report["periods"].values())
    assert report["timeline"][-1]["status"] == "not_run"


def test_no_candidate(env):
    _, _, client, job = env
    ready(env, False)
    select_run(client, job, scope="exhaustive")
    package = select_done(client, job)["outgoing"][0]
    assert handoff(client, job, package["id"], "final_report").status_code == 200
    report = generate(client, job)["package"]["payload"]
    assert report["decision"] == "no_qualified_strategy"
    assert report["sources"]["scenario_selection"]["candidate_count"] == 0
    assert report["periods"]["Training"] is None


def test_missing_metrics_and_signed_return():
    assert performance(None, [], 100) is None
    values = performance(dict(net_profit=-10, gross_loss=10, losses=2, max_drawdown=20), [], 100)["metrics"]
    assert "average_win" not in values
    assert values["average_loss_magnitude"] == 5
    assert values["recovery_factor"] == -.5
    assert values["return_pct"] == -10


def test_stopped_prospective_report_preserves_missing_period(env, monkeypatch):
    from datetime import date
    from hpr.historical import day_stamp
    from test_pipeline_forward_paper import url as paper_url

    _, app, client, job = env
    paper_setup(env)
    service = app.state.forward_paper
    start_day = date(2026, 12, 14)
    monkeypatch.setattr(service, "now", lambda: day_stamp(start_day) - 3600)
    monkeypatch.setattr(service, "wait", lambda seconds: time.sleep(.01))
    monkeypatch.setattr(service, "acquire", lambda *args: pytest.fail("Future data was acquired"))
    run = paper_start(client, job, mode="prospective", start=start_day.isoformat(),
                      end_exclusive="2026-12-16")["run"]["id"]
    response = client.post(paper_url(job, run+"/action"), json={"action": "stop"}, headers=ALICE)
    assert response.status_code == 200
    output = paper_done(client, job)["outgoing"][0]
    assert handoff(client, job, output["id"], "final_report").status_code == 200
    report = generate(client, job)["package"]["payload"]
    assert report["decision"] == "failed"
    assert report["reasons"] == ["stopped_by_user"]
    assert report["sources"]["forward_paper"]["evidence"] == "prospective_delayed_daily_m1"
    assert report["periods"]["Paper"] is None
