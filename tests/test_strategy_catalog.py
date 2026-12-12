from hpr.backtest.engine import Candle
from hpr.backtest.replay import STRATEGIES, run_spike
from hpr.backtest.research_catalog import CATALOG, FAMILIES, PROFILES
from hpr.backtest.strategy_pack import PACK, VOLUME_STRATEGIES
from hpr.research_pipeline.catalog import BASE, inventory, inspect_grid
from hpr.research_pipeline.strategy_configuration import StrategyInput, scenarios
from hpr.strategy_settings import STRATEGY_FIELDS, StrategySettings
from test_dataset_versions import API, HEADERS, OWNER, activate, bind, version_env, wait


def test_inventory_matches_real_engine():
    rows = list(inventory())
    assert len(rows) == len(set(BASE) | set(PACK) | set(CATALOG)) == len(BASE)+len(PACK)+len(CATALOG)
    assert {r["id"] for r in rows} == STRATEGIES.keys() == STRATEGY_FIELDS.keys()
    assert len(CATALOG) == len(FAMILIES)*len(PROFILES)
    assert [r["id"] for r in rows if r["optimization"] or r["research"]] == ["range_breakout"]
    assert {r["id"] for r in rows if r["volume"]} == VOLUME_STRATEGIES
    config = StrategySettings()
    bars = [Candle(1707696000+i*60, 2000., 2001., 1999., 2000.+(i%3)*.1, 10) for i in range(75)]
    for row in rows:
        key = row["id"]
        assert row["backtest"] and row["replay"] and (row["research"] or row["reason"])
        assert row["parameters"].keys() == STRATEGY_FIELDS[key]
        assert all(p["default"] == getattr(config,k) for k,p in row["parameters"].items())
        run_spike(bars, config.execution_config(), config.detector_config(), key)


def test_grid_contract():
    assert inspect_grid({})["valid"] == len(list(scenarios(StrategyInput().normalized()))) == 1584
    partial = inspect_grid({"min_range_pips":250})
    assert partial["valid"] == 1056 and partial["rejected"][0]["count"] == 528
    for bad in ({"strategy":"pullback"}, {"rr":[]}, {"rr":[1,1]}, {"body_ratio":[1.1]},
                {"range_bars":[1]}, {"range_bars":[3.5]}, {"rr":2}, {"max_range_pips":[0]},
                {"rr":list(range(1,32))}, {"rr":list(range(1,31)), "range_bars":list(range(2,32))}):
        assert inspect_grid(bad)["blocked"]


def test_catalog_is_scoped_read_only_and_training_only(version_env,monkeypatch):
    root,app,client,manager,new_job,propose,v,p = version_env
    activate(client,v)
    job = new_job()
    _,stage = wait(client,job,bind(client,job,v).json()["run"]["id"])
    packet = stage["outgoing"][0]
    store = app.state.research_pipeline
    store.send(OWNER,job,packet["id"],"strategy_configuration")
    before = store.overview(OWNER,job)
    from hpr.research_pipeline import catalog
    reader = catalog.verified_snapshot
    def guard(root,j,desc):
        assert desc["partition"]=="research"
        return reader(root,j,desc)
    monkeypatch.setattr(catalog,"verified_snapshot",guard)
    url = f"{API}/jobs/{job}/strategy/catalog"
    assert client.get(url,headers={"x-hpr-user":"bob"}).status_code==404
    data = client.get(url,headers=HEADERS).json()
    assert data["snapshot"]["version"]==packet["payload"]["data_version"]
    assert data["snapshot"]["count"]==7200
    assert [r["id"] for r in data["strategies"] if r["selectable"]]==["range_breakout"]
    assert all(r["data_issue"] for r in data["strategies"] if r["volume"])
    assert before==store.overview(OWNER,job)
