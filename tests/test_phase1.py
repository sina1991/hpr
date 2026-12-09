from dataclasses import replace
from datetime import datetime, timezone
import pytest
import httpx
from fastapi.testclient import TestClient
from hpr.api import create_app
from hpr.collector import BiquoteClient, Collector
from hpr.config import Settings
from hpr.schedule import market_status
from hpr.storage import Store


def bar(n, opened=False, price=2600., **kw):
    return {'openTime': datetime.fromtimestamp(1794000000 + n * 60, timezone.utc).isoformat().replace('+00:00','Z'),
            'open': price, 'high': price + 2, 'low': price - 2,
            'close': price + 1, 'isOpen': opened, 'tickVolume': n + 1, **kw}


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / 'state' / 'gold.sqlite3')


@pytest.fixture
def settings(store):
    return replace(Settings.from_env(), db_path=store.path, max_backfill_pages=2,
                   schedule_tz=None, market_open=None, market_close=None)


def test_overlap_does_not_duplicate(store):
    assert store.save_bars([bar(i) for i in range(250)]) == 250
    store.save_bars([bar(i) for i in range(100, 300)])
    assert store.count() == 300
    assert store.save_bars([bar(i) for i in range(100, 300)]) == 0


def test_history_unlimited_by_upstream_cap(store):
    for start in range(0, 950, 250):
        store.save_bars([bar(i) for i in range(start, min(start + 250, 950))])
    assert store.count() == 950
    assert len(store.candles(limit=950)) == 950
    assert store.candles(limit=950)[0]['time'] == 1794000000


@pytest.mark.parametrize('bad', [
    {'high': 0}, {'low': 999999}, {'close': float('nan')}, {'tickVolume': -1},
    {'isOpen': 'false'}, {'openTime': '2026-11-06T00:01:02Z'},
    {'openTime': '2026-11-06T00:01:00'}, {'open': True},
    {'tickVolume': float('inf')}, {'tickVolume': 1.5},
])
def test_bad_bar_rejected_atomically(store, bad):
    with pytest.raises(ValueError):
        store.save_bars([bar(0), {**bar(1), **bad}])
    assert store.count() == 0


def test_closed_never_reopened_but_open_updates(store):
    store.save_bars([bar(0, opened=True)])
    store.save_bars([bar(0, opened=True, price=2620)])
    assert store.latest()['close'] == 2621
    store.save_bars([bar(0, opened=False, price=2630)])
    store.save_bars([bar(0, opened=True, price=2700)])
    assert store.latest()['close'] == 2631 and not store.latest()['is_open']


def test_restart_persists(store):
    store.save_bars([bar(0), bar(1)])
    fresh = Store(store.path)
    assert fresh.count() == 2
    assert fresh.latest()['time'] == 1794000060


def test_api_reads_sqlite_only(store, settings):
    store.save_bars([bar(0), bar(1, opened=True)])
    api = TestClient(create_app(settings=settings))
    assert api.get('/health').json()['market']['state'] == 'unknown'
    p = api.get('/api/v1/price').json()
    assert p == {'symbol':'XAUUSD','interval':'1m','price':2601.0,
                 'time':1794000060,'source':'Biquote','is_open':True}
    candles = api.get('/api/v1/candles?limit=10&include_open=false').json()
    assert candles['returned'] == 1 and candles['count'] == 2
    assert candles['candles'][0]['time'] == 1794000000
    assert api.get('/api/v1/candles?start_time=20&end_time=1').status_code == 400
    assert api.get('/api/v1/candles?limit=10001').status_code == 422


def test_empty_api_returns_404(store, settings):
    assert TestClient(create_app(settings=settings)).get('/api/v1/price').status_code == 404


def test_biquote_request_cap_and_shape():
    requested = []
    def handler(req):
        requested.append(req)
        return httpx.Response(200, json={'bars':[bar(0)]})
    with httpx.Client(transport=httpx.MockTransport(handler)) as mock:
        client = BiquoteClient('https://biquote.io/api/XAUUSD/ohlc', client=mock)
        assert len(client.fetch(300)) == 1
        assert requested[0].url.params['limit'] == '300'
        assert requested[0].url.params['interval'] == '1m'
        with pytest.raises(ValueError):
            client.fetch(301)
        assert len(requested) == 1


def test_mock_collector_backfill_and_no_invented_gaps(store, settings):
    calls = []
    def handler(req):
        calls.append(req)
        to = req.url.params.get('to')
        if not to:
            batch = [bar(i) for i in range(400, 700)]
        else:
            end = int(datetime.fromisoformat(to.replace('Z', '+00:00')).timestamp())
            batch = [bar(i) for i in range(0, 700) if 1794000000 + i * 60 <= end][-300:]
        return httpx.Response(200, json={'bars':batch})
    with httpx.Client(transport=httpx.MockTransport(handler)) as mock:
        collector = Collector(store, BiquoteClient('https://biquote.io/api/XAUUSD/ohlc', client=mock), settings)
        collector.ingest_latest()
        assert store.count() == 300
        assert collector.backfill(max_pages=3) == 2
        assert store.count() == 700
        assert max(int(c.url.params['limit']) for c in calls) <= 300
        assert len(calls) == 4


def test_schedule_unknown_or_weekend_closed():
    ts = lambda dt: datetime.fromisoformat(dt).replace(tzinfo=timezone.utc).timestamp()
    assert market_status(ts('2026-11-07T12:00:00'))['state'] == 'unknown'
    assert market_status(ts('2026-11-07T12:00:00'),'UTC','22:00','21:00')['state'] == 'closed'
    assert market_status(ts('2026-11-09T12:00:00'),'UTC','22:00','21:00')['state'] == 'open'


def test_closed_schedule_skips_upstream(store, settings):
    cfg = replace(settings, schedule_tz='UTC', market_open='22:00', market_close='21:00')
    class ShouldNotFetch:
        def fetch(self, *args, **kwargs):
            raise AssertionError('weekend fetch')
    assert Collector(store, ShouldNotFetch(), cfg).cycle(now=datetime(2026, 11, 7, 12, tzinfo=timezone.utc).timestamp()) == 0
    assert store.status()['market_state'] == 'closed'


def test_collector_records_upstream_error(store, settings):
    class Failing:
        def fetch(self, *args, **kwargs):
            raise httpx.ConnectError('offline')
    with pytest.raises(httpx.HTTPError):
        Collector(store, Failing(), settings).cycle(backfill_pages=0)
    assert 'ConnectError' in store.status()['error']


def test_backfill_only_closed_and_no_duplicate(store, settings):
    store.save_bars([bar(100)])
    class Historical:
        def fetch(self, limit, before=None):
            return [bar(90, opened=True), bar(99), bar(100)]
    col = Collector(store, Historical(), settings)
    assert col.backfill(max_pages=2) == 1
    assert store.count() == 2


@pytest.mark.parametrize('limit', [3, 300])
def test_biquote_extra_open_candle(store, limit):
    batch = [bar(i) for i in range(limit)] + [bar(limit, opened=True)]
    with httpx.Client(transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json={'bars': batch}))) as mock:
        client = BiquoteClient('https://biquote.io/api/XAUUSD/ohlc', client=mock)
        assert len(client.fetch(limit)) == limit + 1
        assert store.save_bars(client.fetch(limit)) == limit + 1
        assert store.count() == limit + 1
        assert store.latest()['is_open']


@pytest.mark.parametrize('batch', [
    [bar(i) for i in range(4)],
    [bar(0), bar(1), bar(2, opened=True), bar(3, opened=True)],
    [bar(i) for i in range(4)] + [bar(4, opened=True)],
])
def test_reject_unexpected_extra_candles(batch):
    with httpx.Client(transport=httpx.MockTransport(
            lambda req: httpx.Response(200, json={'bars': batch}))) as mock:
        with pytest.raises(ValueError):
            BiquoteClient('https://biquote.io/api/XAUUSD/ohlc', client=mock).fetch(3)


def test_storage_rejects_301_closed(store):
    with pytest.raises(ValueError):
        store.save_bars([bar(i) for i in range(301)])
    assert store.count() == 0


def test_api_store_is_read_only(store, settings):
    import sqlite3
    readonly = Store(store.path, read_only=True)
    with pytest.raises(sqlite3.OperationalError):
        readonly.save_bars([bar(0)])
    assert store.count() == 0
    api = TestClient(create_app(settings=settings))
    assert api.get('/api/v1/candles?start_time=999999999999999999999').status_code == 422


def test_api_missing_database_does_not_create_file(tmp_path, settings):
    path = tmp_path / 'missing.sqlite3'
    api = TestClient(create_app(db_path=path, settings=settings))
    assert api.get('/health').status_code == 503
    assert not path.exists()


def test_collector_records_only_fresh_live_observations(store, settings, monkeypatch):
    stamp = 1794000000
    candle = bar(0, opened=True)
    with httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={'bars': [candle]})
    )) as client:
        collector = Collector(store, BiquoteClient(settings.upstream_url, client=client), settings)
        for offset in (0, 10, 120):
            monkeypatch.setattr('hpr.collector.time.time', lambda: stamp + offset)
            collector.ingest_latest()
    assert store.bounds()[2] == 0
    with store.connect() as db:
        samples = db.execute(
            "SELECT observed_at, source_time, price FROM price_samples ORDER BY observed_at"
        ).fetchall()
    assert [tuple(row) for row in samples] == [
        (stamp, stamp, 2601.0), (stamp + 10, stamp, 2601.0),
    ]
