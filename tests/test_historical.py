from datetime import date
import lzma
import time

from fastapi.testclient import TestClient
import httpx
import pytest

from hpr.historical import (HistoricalData, RECORD, create_historical_app, day_stamp,
                            decode_day, decode_forexsb, fetch_day, history_range, parse_csv, FOREXSB_RECORD)
from hpr.strategy_settings import STRATEGY_FIELDS
from hpr.storage import Store


def wait_for(client, url, field):
    for _ in range(500):
        data = client.get(url).json()
        job = data[field] if field else data
        if job['status'] != 'running':
            return job
        time.sleep(.01)
    pytest.fail('background job did not finish')


def test_calendar_and_binary_records():
    assert history_range(1, date(2024, 3, 31)) == (date(2024, 2, 29), date(2024, 3, 31))
    assert history_range(3, date(2026, 12, 11))[0] == date(2026, 9, 11)
    day = date(2024, 1, 15)
    binary = RECORD.pack(60, 2000000, 2000100, 1999900, 2000200, 1.5)
    binary += RECORD.pack(120, 2000100, 2000100, 2000100, 2000100, 0)
    assert decode_day(lzma.compress(binary), 'XAUUSD', day) == [(day_stamp(day)+60, 2000, 2000.2, 1999.9, 2000.1, None, 0)]
    with pytest.raises(ValueError):
        decode_day(lzma.compress(binary + b'x'), 'XAUUSD', day)
    requested = []
    def respond(request):
        requested.append(str(request.url))
        return httpx.Response(200, content=lzma.compress(binary))
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert len(fetch_day(client, 'XAUUSD', day)) == 1
    assert requested == ['https://datafeed.dukascopy.com/datafeed/XAUUSD/2024/00/15/BID_candles_min_1.bi5']


def test_csv_format_and_atomic_conflicts(tmp_path):
    payload = b'2024.01.15,00:01,2000,2001,1999,2000.5,50\n2024.01.15,00:02,2000.5,2001,2000,2001,99\n'
    data = HistoricalData(tmp_path/'csv.sqlite', 'XAUUSD', 'csv')
    assert data.import_csv(payload)['count'] == 2
    assert data.import_csv(payload)['count'] == 2
    assert parse_csv(payload)[0][5] is None
    # ForexSB's current MetaTrader export uses one date/time column.
    assert parse_csv(b'2024-01-15 00:01,2000,2001,1999,2000,5\n')[0][1:5] == (2000, 2001, 1999, 2000)
    assert parse_csv(b'Time\tOpen\tHigh\tLow\tClose\tVolume\tSpread\n2024-01-15 00:01:00\t2000\t2001\t1999\t2000\t1\t2\n')[0][5] is None
    assert parse_csv(b'timestamp,open,high,low,close,tick_volume\n1705276860000,2000,2001,1999,2000,99')[0][5] == 99
    with pytest.raises(ValueError, match='Conflicting'):
        data.import_csv(b'2024.01.14,00:01,2000,2001,1999,2000,1\n2024.01.15,00:01,2000,2003,1999,2002,50\n')
    assert data.store.count() == 2
    with pytest.raises(ValueError):
        data.import_csv(b'2024.01.15,00:03,2000,1999,1999,2000,50\n')
    assert data.store.count() == 2


def test_download_job_cache_and_failure(tmp_path, monkeypatch):
    client_type = httpx.Client
    monkeypatch.setattr('hpr.historical.httpx.Client', lambda **kwargs: client_type(trust_env=False, **kwargs))
    monkeypatch.setattr('hpr.historical.history_range', lambda months: (date(2024, 1, 15), date(2024, 1, 17)))
    calls = []
    def fake_fetch(client, symbol, day):
        calls.append(day)
        return [(day_stamp(day), 2000, 2001, 1999, 2000, None, 0)]
    monkeypatch.setattr('hpr.historical.fetch_day', fake_fetch)
    client = TestClient(create_historical_app(tmp_path))
    assert client.post('/historical/download?months=3').status_code == 200
    assert wait_for(client, '/historical/status', 'job')['status'] == 'finished'
    assert client.get('/research/status').json()['count'] == 2
    assert client.post('/historical/download?months=3').status_code == 200
    assert wait_for(client, '/historical/status', 'job')['status'] == 'finished'
    assert len(calls) == 2
    monkeypatch.setattr('hpr.historical.history_range', lambda months: (date(2024, 1, 17), date(2024, 1, 19)))
    def failed_fetch(client, symbol, day):
        if day.day == 18:
            raise ValueError('429')
        return fake_fetch(client, symbol, day)
    monkeypatch.setattr('hpr.historical.fetch_day', failed_fetch)
    client.post('/historical/download?months=3')
    assert wait_for(client, '/historical/status', 'job')['status'] == 'failed'
    assert client.get('/research/status').json()['count'] == 3


def test_dashboard_isolation_and_three_month_range(tmp_path, monkeypatch):
    live = tmp_path/'live.sqlite'
    Store(live)
    monkeypatch.setenv('HPR_LIVE_DB_PATH', str(live))
    monkeypatch.setenv('HPR_REQUIRE_ACCOUNT', '1')
    client = TestClient(create_historical_app(tmp_path/'history', '/hpr-historical-data'))
    assert 'HPR Historical Data' in client.get('/').text
    assert '<base href="/hpr-historical-data/eurusd-csv/">' in client.get('/eurusd-csv/').text
    assert client.get('/research/assets/historical.js').status_code == 200
    payload = b'2024.01.15,00:01,2000,2002,1999,2001,50\n2024.04.14,00:01,2001,2003,2000,2002,50\n'
    headers = {'Content-Type': 'text/csv', 'X-HPR-User': 'alice'}
    assert client.post('/csv/historical/import', content=payload, headers={'Content-Type':'text/csv'}).status_code == 401
    assert client.post('/csv/historical/import', content=payload, headers=headers).status_code == 200
    assert client.get('/csv/research/status').json()['count'] == 2
    assert client.get('/research/status').json()['count'] == 0
    assert client.get('/eurusd-csv/research/status').json()['count'] == 0
    bounds = client.get('/csv/research/status').json()
    first, last = bounds['first'], bounds['last']
    params = {'start': first, 'end': last, 'mode': 'm1', 'strategies': 'immediate', 'use_saved': 'true'}
    response = client.get('/csv/research/run', params=params, headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()['historical']['source'] == 'csv'
    assert len(response.json()['candles']) == 2
    assert client.get('/csv/research/run', params={**params, 'mode':'hybrid'}, headers=headers).status_code == 400
    assert client.get('/csv/research/run', params={**params, 'strategies':'vwap_reclaim'}, headers=headers).status_code == 400
    assert client.get('/csv/research/chart', params={'limit':30}, headers=headers).json()['candles'][0]['time'] == first
    assert Store(live, read_only=True).count() == 0
    assert client.get('/eurusd/research/strategy-settings/immediate_25pip', headers=headers).json()['pip_size'] == .0001


def test_compare_all_with_tick_volume_skip(tmp_path):
    client = TestClient(create_historical_app(tmp_path))
    payload = b'2024.01.15,00:01,2000,2002,1999,2001,50\n2024.01.15,00:02,2001,2003,2000,2002,50\n'
    client.post('/csv/historical/import', headers={'Content-Type':'text/csv'}, content=payload)
    info = client.get('/csv/research/status').json()
    headers = {'X-HPR-User':'alice'}
    assert client.post('/csv/historical/compare', params={'start':info['first'], 'end':info['last']}, headers=headers).status_code == 200
    for _ in range(500):
        data = client.get('/csv/historical/compare', headers=headers).json()
        if data['status'] != 'running':
            break
        time.sleep(.01)
    assert data['status'] == 'finished', data
    assert len(data['rows']) == len(STRATEGY_FIELDS) == 154
    assert sum(row['status'] == 'finished' for row in data['rows']) == 152
    assert {row['strategy'] for row in data['rows'] if row['status'] == 'skipped'} == {'vwap_reclaim','vwap_first_pullback'}
    assert client.get('/csv/historical/compare', headers={'X-HPR-User':'bob'}).json() == {'status':'idle'}


def test_forexsb_binary_and_source_isolation(tmp_path):
    start, end = date(2024, 1, 15), date(2024, 1, 16)
    minute = (day_stamp(start) - day_stamp(date(2000,1,1))) // 60
    payload = FOREXSB_RECORD.pack(minute, 2000000, 2000200, 1999900, 2000100, 50, 20)
    assert decode_forexsb(payload, 'XAUUSD', start, end) == [(day_stamp(start), 2000, 2000.2, 1999.9, 2000.1, None, 0)]
    client = TestClient(create_historical_app(tmp_path))
    assert client.get('/forexsb/historical/status').json()['source'] == 'forexsb'
    assert client.get('/eurusd-forexsb/historical/status').json()['symbol'] == 'EURUSD'


def test_rate_limit_recovery_and_resume(tmp_path, monkeypatch):
    from hpr.historical import retry_delay
    from email.utils import formatdate
    start, end = date(2024, 1, 15), date(2024, 1, 18)
    monkeypatch.setattr('hpr.historical.history_range', lambda months: (start, end))
    path = tmp_path/'history.sqlite'
    data = HistoricalData(path, 'XAUUSD', 'dukascopy')
    requests, waits = [], []
    def limited(day, header='90'):
        request = httpx.Request('GET', 'https://example.test/' + str(day))
        response = httpx.Response(429, request=request, headers={'Retry-After':header})
        response.raise_for_status()
    def fetch(client, symbol, day):
        requests.append(day)
        if day.day == 16:
            limited(day)
        return [(day_stamp(day), 2000, 2001, 1999, 2000, None, 0)]
    def wait(seconds):
        job = data.info()['job']
        assert job['status'] == 'running' and job['phase'] == 'waiting_retry'
        assert job['http_status'] == 429 and job['retry_day'] == '2024-01-16'
        assert data.info()['count'] == data.info()['cached_days'] == 1
        waits.append(seconds)
    monkeypatch.setattr('hpr.historical.fetch_day', fetch)
    monkeypatch.setattr(data, 'wait', wait)
    data.start_download(3)
    with data.lock:
        info = data.info()
    assert waits == [90, 120, 240, 480]
    assert info['job']['status'] == 'failed' and info['job']['done'] == 1
    assert info['count'] == info['cached_days'] == 1
    assert info['empty_days'] == []
    restored = HistoricalData(path, 'XAUUSD', 'dukascopy')
    with pytest.raises(ValueError, match='cooldown'):
        restored.start_download(3, resume=True)
    restored.set_job(retry_at=0)
    # The calendar has moved, but resume must use the original requested dates.
    monkeypatch.setattr('hpr.historical.history_range', lambda months: (date(2024, 2, 1), date(2024, 2, 2)))
    requests.clear()
    def success(client, symbol, day):
        requests.append(day)
        return [(day_stamp(day), 2000, 2001, 1999, 2000, None, 0)]
    monkeypatch.setattr('hpr.historical.fetch_day', success)
    restored.start_download(3, resume=True)
    with restored.lock:
        info = restored.info()
    assert requests == [date(2024, 1, 16), date(2024, 1, 17)]
    assert info['job']['status'] == 'finished' and info['job']['done'] == 3
    assert info['count'] == info['cached_days'] == 3
    with pytest.raises(httpx.HTTPStatusError) as caught:
        limited(start, formatdate(time.time()+600, usegmt=True))
    assert 598 <= retry_delay(caught.value, 1) <= 600


def test_interrupted_download_state_and_navigation(tmp_path, monkeypatch):
    monkeypatch.setenv('HPR_REQUIRE_ACCOUNT', '1')
    data = HistoricalData(tmp_path/'xauusd-dukascopy'/'candles.sqlite3', 'XAUUSD', 'dukascopy')
    data.set_job(status='running', phase='waiting_retry', start=1705276800, end=1705449540,
                 retry_at=int(time.time())+60, done=1, total=2, months=3)
    client = TestClient(create_historical_app(tmp_path, '/hpr-historical-data'))
    assert client.get('/historical/status').json()['job']['status'] == 'failed'
    assert client.post('/historical/download?resume=true', headers={'X-HPR-User':'alice'}).status_code == 400
    for prefix in ('', '/eurusd'):
        home = client.get(prefix+'/').text
        assert 'class="historical-nav"' in home and 'href="historical/optimization"' in home
        opt = client.get(prefix+'/historical/optimization', headers={'X-HPR-User':'alice'})
        assert opt.status_code == 200 and 'href="./"' in opt.text
        assert 'class="historical-nav"' in opt.text
