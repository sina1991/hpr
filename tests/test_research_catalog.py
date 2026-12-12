from contextlib import closing
from xml.etree import ElementTree

import pytest
from fastapi.testclient import TestClient

from hpr.backtest.engine import Candle, Config
from hpr.backtest.replay import Replay
from hpr.backtest.research_catalog import CATALOG, FAMILIES, PROFILES, ResearchDetector
from hpr.backtest.spike import SpikeConfig
from hpr.chart_preferences import valid_preference
from hpr.dashboard import create_app
from hpr.research_guides import chart, example_prices, examples
from hpr.storage import Store


@pytest.mark.parametrize("kind", CATALOG)
def test_illustrated_signal_and_trade_match_the_replay_engine(kind):
    data = examples()
    sample = data["examples"][kind]
    confirm = sample["confirm"]
    replay = Replay.__new__(Replay)
    replay.initialize(0, Config(), SpikeConfig(), "m1", 10, 2, (kind,), .01)
    detector = replay.detectors[kind]
    for i, prices in enumerate(data["candles"][:confirm]):
        detector.on_bar(Candle(i*60, *prices))

    bar = Candle(confirm*60, *data["candles"][confirm])
    replay.apply_candle_event(bar.time+60, "close", bar)
    event, = replay.events
    assert event["kind"] == kind
    assert event["third_time"] == confirm*60
    assert event["swing_time"] == sample["trigger"]*60
    assert event["direction"] == sample["direction"]
    assert event["stop_reference"] == sample["stop_reference"]
    assert not replay.positions[kind]
    entry,stop,target = example_prices(kind)
    replay.apply_candle_event(bar.time+60, "price", entry)
    position = replay.positions[kind]
    assert position is not None
    assert position["entry_time"] == (confirm+1)*60
    assert position["entry_price"] == entry
    assert position["sl"] == pytest.approx(stop)
    assert position["tp"] == pytest.approx(target)
    assert ElementTree.fromstring(chart(kind)).tag.endswith("svg")


def test_catalog_is_complete_and_available_through_hpr(tmp_path):
    assert (len(FAMILIES),len(PROFILES),len(CATALOG)) == (20,5,100)
    assert sorted(s.number for s in CATALOG.values()) == list(range(51,151))
    client = TestClient(create_app(tmp_path/"market.sqlite", root_path="/hprtest"))
    page = client.get("/").text
    gallery = client.get("/research/strategy-guides").text
    assert '<base href="/hprtest/">' in gallery
    for kind in CATALOG:
        assert f'id="tab-{kind}"' in page
        assert f'id="exec{kind}"' in page
        assert f'id="display{kind}"' in page
        assert f'id="{kind}"' in gallery
        assert valid_preference("preferredStrategy", kind)
        assert valid_preference("liveGapStrategy", kind)
        assert valid_preference("exec"+kind, True)
    kind = next(iter(CATALOG))
    assert client.get(f"/research/strategy-guides/{kind}.svg").headers["content-type"] == "image/svg+xml"
    assert client.get("/research/strategy-guides/unknown.svg").status_code == 404


def test_catalog_strategies_run_together_in_dashboard_backtest(tmp_path):
    data = examples()
    path = tmp_path / "market.sqlite"
    with closing(Store(path).connect()) as db,db:
        db.executemany("INSERT INTO candles VALUES(?,?,?,?,?,100,0)",
                       [(i*60,*bar) for i,bar in enumerate(data["candles"][:185])])
    client = TestClient(create_app(path))
    params = {"start": 0, "end": 11040, "mode": "m1", "strategies": ",".join(CATALOG)}
    response = client.get("/research/run", params=params)
    assert response.status_code == 200
    assert {row["strategy"] for row in response.json()["results"]} == CATALOG.keys()
    params.update(mode="samples")
    assert client.post("/research/replay", params=params).status_code == 400
    params.update(mode="m1")
    state = client.post("/research/replay", params=params)
    assert state.status_code == 200
    assert set(state.json()["totals"]) == CATALOG.keys()


def test_gap_resets_indicator_and_pending():
    detector = ResearchDetector("research_close_channel_retest")
    candles = examples()["candles"]
    for i, row in enumerate(candles[:125]):
        detector.on_bar(Candle(i*60,*row))
    assert detector.on_bar(Candle(126*60,*candles[126])) is None
    assert len(detector.bars) == 1
    assert detector.previous_score is None and detector.pending is None


def test_unified_gallery_covers_every_dashboard_strategy(tmp_path):
    from hpr.backtest.replay import STRATEGIES
    from hpr.research_guides import existing_guides, render_catalog

    client = TestClient(create_app(tmp_path/"market.sqlite", root_path="/hprtest"))
    gallery = client.get("/research/strategy-guides").text
    assert f'data-guide-count="{len(STRATEGIES)}"' in gallery
    assert gallery.count("<article ") == len(STRATEGIES)
    for kind in STRATEGIES:
        assert f'<article id="{kind}">' in gallery
    for _,_,filename,_ in existing_guides():
        response = client.get(f"/research/assets/{filename}")
        assert response.status_code == 200 and response.headers["content-type"] == "image/png"
    offline = render_catalog(offline=True)
    assert offline.count("<article ") == len(STRATEGIES)
    assert offline.count("data:image/png;base64,") == len(existing_guides())
    assert offline.count("<svg ") == len(CATALOG)
