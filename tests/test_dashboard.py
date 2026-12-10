from fastapi.testclient import TestClient
from hpr.dashboard import create_app
from hpr.storage import Store

def test_dashboard(tmp_path):
    path=tmp_path/'market.sqlite'
    store=Store(path)
    with store.connect() as db:
        db.executemany('INSERT INTO candles VALUES(?,?,?,?,?,?,?)',[
            (0,100,102,99,101,None,0),(60,101,110,100,110,None,0),
            (120,109,112,108,111,None,0),(180,111,112,107,109,None,0),
            (240,109,115,109,114,None,0),(300,114,116,113,115,None,1)])
    client=TestClient(create_app(path))
    assert client.get('/').status_code==200
    assert client.get('/research/status').json()['count']==5
    r=client.get('/research/run?start=0').json()
    assert r['scan']['qualified_spikes']>=1
    assert len(r['candles'])==5
    assert len(r['results'])==2
    assert client.get('/research/run?start=0&live=true').json()['results'][0]['open_position']
    assert client.get('/research/run?start=0&body=2').status_code==400
    assert client.get('/research/run?start=0&end=9999999').status_code==400
    assert store.count()==6

def test_missing_database(tmp_path):
    path=tmp_path/'missing.sqlite'
    c=TestClient(create_app(path))
    assert c.get('/research/status').status_code==503
    assert not path.exists()

def test_workspace_assets(tmp_path):
    c=TestClient(create_app(tmp_path/'missing.sqlite'))
    html=c.get('/').text
    for control in ('livePrice', 'comparison', 'equity', 'events', 'trades', 'tradeReport'):
        assert html.count(f'id="{control}"') == 1
    for name in ('immediate', 'pullback', 'immediate_25pip', 'compare'):
        assert f'aria-controls="panel-{name}"' in html
        assert f'role="tabpanel" aria-labelledby="tab-{name}"' in html
    for asset in ('dashboard.css','research.js','workspace.js'):
        assert c.get('/research/assets/'+asset).status_code==200
    assert c.get('/research/assets/unknown.js').status_code==404

def test_live_chart_open_candle_and_confirmed_gap(tmp_path):
    path=tmp_path/'market.sqlite'
    store=Store(path)
    with store.connect() as db:
        db.executemany('INSERT INTO candles VALUES(?,?,?,?,?,?,?)',[
            (0,100,102,99,101,None,0),(60,101,110,100,110,None,0),
            (120,109,112,108,111,None,0),(180,111,120,111,119,None,1)])
    client=TestClient(create_app(path))
    response=client.get('/research/chart?limit=30')
    assert response.status_code==200
    data=response.json()
    assert len(data['candles'])==4
    assert data['candles'][-1]['is_open']
    assert len(data['events'])==1
    assert data['events'][0]['confirmed_at']==180
    assert client.get('/research/chart?limit=1001').status_code==400
    assert client.get('/research/chart?body=2').status_code==400
    assert client.get('/research/assets/live-chart.js').status_code==200
    assert store.count()==4


def test_replay_with_legacy_market_data_and_separate_ledger(tmp_path, monkeypatch):
    market_dir = tmp_path / 'market'
    market_dir.mkdir()
    path = market_dir / 'market.sqlite'
    store = Store(path)
    with store.connect() as db:
        db.execute('INSERT INTO candles VALUES(0,100,102,99,101,NULL,0)')
        db.execute('DROP TABLE price_samples')
    # A directory at the old ledger path models an unwritable destination.
    (market_dir / 'replay-ledger.sqlite3').mkdir()
    monkeypatch.delenv('HPR_REPLAY_LEDGER_DIR', raising=False)
    url = '/research/replay?start=0&end=60'
    client = TestClient(create_app(path))
    failed = client.post(url + '&mode=m1')
    assert failed.status_code == 503
    assert failed.json()['detail'] == 'Replay ledger write failed'

    state_dir = tmp_path / 'state'
    state_dir.mkdir()
    monkeypatch.setenv('HPR_REPLAY_LEDGER_DIR', str(state_dir))
    client = TestClient(create_app(path))
    for mode in ('m1', 'hybrid'):
        response = client.post(url + '&mode=' + mode)
        assert response.status_code == 200
        session = response.json()['session']
        step = client.post('/research/replay/' + session + '/step')
        assert step.status_code == 200
    assert (state_dir / 'replay-ledger.sqlite3').is_file()
    missing = client.post(url + '&mode=samples')
    assert missing.status_code == 400
    assert '10-second samples are unavailable' in missing.json()['detail']


def test_fast_replay_matches_single_steps_across_observations_and_gaps(tmp_path):
    path = tmp_path / 'market.sqlite'
    with Store(path).connect() as db:
        db.executemany('INSERT INTO candles VALUES(?,?,?,?,?,NULL,0)', [
            (0, 100, 102, 99, 101), (60, 101, 110, 100, 110),
            (120, 109, 112, 108, 111), (180, 111, 116, 105, 109),
            (900, 109, 115, 109, 114),
        ])
    client = TestClient(create_app(path))
    url = '/research/replay?start=0&end=960'
    fast = client.post(url).json()['session']
    manual = client.post(url).json()['session']
    fast_step = f'/research/replay/{fast}/step'
    assert client.post(fast_step + '?advance_seconds=121').status_code == 422

    first = client.post(fast_step + '?advance_seconds=120').json()
    assert first['clock'] == 120
    second = client.post(fast_step + '?advance_seconds=120').json()
    assert second['clock'] == 240
    third = client.post(fast_step + '?advance_seconds=120').json()
    assert third['clock'] == 900
    finished = client.post(fast_step + '?advance_seconds=120').json()
    assert finished['finished']

    frames = [client.post(f'/research/replay/{manual}/step').json() for _ in range(7)]
    assert [frame['clock'] for frame in frames] == [0, 60, 120, 180, 240, 900, 960]
    assert finished == frames[-1]


def test_dashboard_can_use_an_isolated_url_prefix(tmp_path):
    path = tmp_path / 'test.sqlite3'
    Store(path)
    client = TestClient(create_app(path, root_path='/hprtest'))
    for route in ('/', '/watch'):
        html = client.get(route).text
        assert '<base href="/hprtest/">' in html
        assert 'href="research/assets/dashboard.css"' in html
    assert client.get('/research/assets/replay.js').status_code == 200
    assert "request('research/replay?" in client.get('/research/assets/replay.js').text
    assert client.get('/research/status').json()['count'] == 0
    assert '<base href="/">' in TestClient(create_app(path)).get('/').text



def test_chart_controls_are_present_in_dashboard(tmp_path):
    client = TestClient(create_app(tmp_path / 'unused.sqlite3'))
    html = client.get('/').text
    for control in ('chartShifter', 'chartShift', 'chartCrosshair', 'chartMeasure', 'chartAutoScale'):
        assert html.count(f'id="{control}"') == 1



def test_live_chart_uses_collector_while_research_uses_snapshot(tmp_path, monkeypatch):
    snapshot = tmp_path / 'snapshot.sqlite3'
    live = tmp_path / 'live.sqlite3'
    for path, stamp, price in ((snapshot, 0, 100), (live, 60, 200)):
        with Store(path).connect() as db:
            db.execute('INSERT INTO candles VALUES(?,?,?,?,?,NULL,0)', (stamp, price, price, price, price))
    monkeypatch.setenv('HPR_LIVE_DB_PATH', str(live))
    client = TestClient(create_app(snapshot))
    assert client.get('/research/chart?limit=30').json()['candles'][-1]['close'] == 200
    assert client.get('/watch/market').json()['candles'][-1]['time'] == 60
    assert client.get('/research/status').json()['last'] == 0
    assert client.post('/research/replay?start=0&end=60').status_code == 200


def test_settings_form_keeps_strategy_inputs_and_chart_controls(tmp_path):
    html = TestClient(create_app(tmp_path / 'unused.sqlite3')).get('/').text
    for control in ('execImmediate', 'execPullback', 'execImmediate25'):
        assert html.count(f'id="{control}"') == 1
    run_form = html.split('<form id="form"', 1)[1].split('</form>', 1)[0]
    for name in ('min_gap', 'body', 'location', 'quantity', 'capital', 'spread',
                 'slippage', 'commission', 'stop_pips', 'reward'):
        assert f'name="{name}"' not in run_form
    assert 'id="strategyEditor"' in html
    assert 'id="liveGapStrategy"' in html
    assert 'id="strategyTabs"' in html
    assert 'id="exportStrategy"' in html
    assert 'id="importStrategy" type="file"' in html
    assert 'id="strategyEditorMode"' not in html
    for color in ('colorENTRY', 'colorSL', 'colorTP', 'priceLineColor'):
        assert html.count(f'data-line-style="{color}"') == 1
    for input_id in ('start', 'end'):
        assert f'form="form" id="{input_id}"' in html


def test_strategy_json_roundtrip_previews_before_saving(tmp_path):
    client = TestClient(create_app(tmp_path / 'unused.sqlite3'))
    fixed = '/research/strategy-settings/immediate_25pip'
    response = client.get(fixed + '/export')
    assert response.status_code == 200
    assert 'attachment' in response.headers['content-disposition']
    assert response.headers['cache-control'] == 'no-store'
    document = response.json()
    assert document['version'] == 1
    assert document['strategy'] == 'immediate_25pip'
    assert document['settings']['stop_pips'] == 25

    document['settings']['stop_pips'] = 35
    assert client.post('/research/strategy-settings/pullback/import', json=document).status_code == 422
    assert client.post(fixed + '/import', json=dict(document, version=2)).status_code == 422
    assert client.post(fixed + '/import', json=dict(document, settings={'stop_pips': 35})).status_code == 422
    assert client.post(fixed + '/import', json=dict(document, settings=dict(
        document['settings'], stop_pips=-1))).status_code == 422

    preview = client.post(fixed + '/import', json=document)
    assert preview.status_code == 200
    assert preview.json()['stop_pips'] == 35
    assert client.get(fixed).json()['stop_pips'] == 25
    assert not (tmp_path / 'strategy-settings').exists()
    assert client.put(fixed, json=preview.json()).status_code == 200
    assert client.get(fixed + '/export').json() == document


def test_each_strategy_has_its_own_visual_guide(tmp_path):
    client = TestClient(create_app(tmp_path / 'unused.sqlite3', root_path='/hprtest'))
    page = client.get('/').text
    guides = {
        'immediate': ('immediateGuide', 'immediate.png'),
        'pullback': ('pullbackGuide', 'pullback.png'),
        'immediate_25pip': ('fixedPipGuide', 'immediate-pip-sl.png'),
        'range_breakout': ('rangeBreakoutGuide', 'range-breakout.png'),
    }
    for strategy, (element, asset) in guides.items():
        details = page.split(f'id="{element}"', 1)[1].split('</details>', 1)[0]
        assert f'data-strategy-guide="{strategy}"' in details
        assert f'href="research/assets/{asset}"' in details
        assert f'src="research/assets/{asset}"' in details
        response = client.get(f'/research/assets/{asset}')
        assert response.status_code == 200
        assert response.headers['content-type'] == 'image/png'
        assert response.content.startswith(b'\x89PNG\r\n\x1a\n')


def test_chart_preferences_are_private_persistent_and_patchable(tmp_path):
    market = tmp_path / 'unused.sqlite3'
    route = '/research/chart-preferences'
    user_a = {'x-hpr-user': 'oidc-subject-a'}
    user_b = {'x-hpr-user': 'oidc-subject-b'}
    client = TestClient(create_app(market))
    assert client.get(route).status_code == 401
    assert client.patch(route, json={'showSMA': True}).status_code == 401
    first = client.get(route, headers=user_a)
    assert first.headers['cache-control'] == 'no-store'
    assert first.json()['settings'] == {}
    profile_a = first.json()['profile']
    profile_b = client.get(route, headers=user_b).json()['profile']
    assert profile_a != profile_b
    assert client.patch(route, headers={**user_b, 'x-hpr-profile': profile_a},
                        json={'showSMA': True}).status_code == 409

    def patch(user, profile, changes):
        return client.patch(route, headers={**user, 'x-hpr-profile': profile}, json=changes)

    assert patch(user_a, profile_a, {'widthTP': 6}).status_code == 422
    assert patch(user_a, profile_a, {'showSMA': 'true'}).status_code == 422
    assert patch(user_a, profile_a, {'account': 'oidc-subject-b'}).status_code == 422
    assert patch(user_a, profile_a, {'colorSL': '#223344', 'widthSL': 3}).status_code == 200
    assert patch(user_a, profile_a, {'dashSL': 'dot', 'showSMA': True}).status_code == 200
    assert patch(user_b, profile_b, {'colorSL': '#abcdef', 'chartTF': '15'}).status_code == 200

    restarted = TestClient(create_app(market))
    assert restarted.get(route, headers=user_a).json()['settings'] == {
        'colorSL': '#223344', 'widthSL': 3, 'dashSL': 'dot', 'showSMA': True,
    }
    assert restarted.get(route, headers=user_b).json()['settings'] == {
        'colorSL': '#abcdef', 'chartTF': '15',
    }
    assert (tmp_path / 'chart-preferences.sqlite3').exists()
    assert not market.exists()


def test_account_strategy_settings_are_isolated_across_dashboard_and_replay(tmp_path, monkeypatch):
    monkeypatch.setenv('HPR_REQUIRE_ACCOUNT', '1')
    market = tmp_path / 'market.sqlite'
    with Store(market).connect() as db:
        db.execute('INSERT INTO candles VALUES(0,100,102,99,101,NULL,0)')
    route = '/research/strategy-settings/immediate_25pip'
    preferences = '/research/chart-preferences'
    user_a = {'x-hpr-user': 'alice'}
    user_b = {'x-hpr-user': 'bob'}
    client = TestClient(create_app(market))
    assert client.get(route).status_code == 401
    first = client.get(preferences, headers=user_a).json()
    assert first['name'] == 'alice'
    signed = {**user_a, 'x-hpr-profile': first['profile']}
    assert client.put(route, headers=user_b, json={'stop_pips': 35}).status_code == 409
    assert client.put(route, headers={**signed, **user_b}, json={'stop_pips': 35}).status_code == 409
    assert client.put(route, headers=signed, json={'stop_pips': 35}).status_code == 200
    view = {'replaySpeed': '1200', 'replayMode': 'm1', 'start': '2026-12-10T00:00',
            'end': '', 'execImmediate25': True, 'preferredStrategy': 'immediate_25pip'}
    assert client.patch(preferences, headers=signed, json=view).status_code == 200
    assert client.patch(preferences, headers=signed, json={'end': '2026-02-31T12:00'}).status_code == 422

    restarted = TestClient(create_app(market))
    assert restarted.get(preferences, headers=user_a).json()['settings'] == view
    assert restarted.get(preferences, headers=user_b).json()['settings'] == {}
    query = '&use_saved=true&strategies=immediate_25pip'
    for account, pips in ((user_a, 35), (user_b, 25)):
        assert restarted.get(route + '/export', headers=account).json()['settings']['stop_pips'] == pips
        backtest = restarted.get('/research/run?start=0' + query, headers=account).json()
        replay = restarted.post('/research/replay?start=0&end=60' + query, headers=account).json()
        assert backtest['results'][0]['strategy_settings']['stop_pips'] == pips
        assert replay['strategy_settings']['immediate_25pip']['stop_pips'] == pips


def test_shared_eurusd_dashboard_preserves_market_and_price_defaults(tmp_path, monkeypatch):
    from hpr.api import create_app as create_data_api
    from hpr.config import Settings

    monkeypatch.setenv('HPR_SYMBOL', 'EURUSD')
    monkeypatch.setenv('HPR_DB_PATH', str(tmp_path / 'eurusd.sqlite3'))
    config = Settings.from_env()
    assert config.api_port == 18081
    assert config.upstream_url.endswith('/EURUSD/ohlc')
    with Store(config.db_path).connect() as db:
        db.execute('INSERT INTO candles VALUES(0,1.08321,1.08324,1.08320,1.08323,NULL,0)')
    ui = TestClient(create_app(root_path='/hpr-eurousd', settings=config))
    api = TestClient(create_data_api(settings=config))
    assert api.get('/health').json()['service'] == 'hpr-eurousd-data'
    assert api.get('/api/v1/price').json()['symbol'] == 'EURUSD'
    for route in ('/', '/watch'):
        html = ui.get(route).text
        assert '<base href="/hpr-eurousd/">' in html
        assert 'data-symbol="EURUSD"' in html
        assert '@HPR_' not in html
    assert ui.get('/research/strategy-settings/immediate_25pip').json()['pip_size'] == .0001
    assert ui.get('/research/strategy-settings/immediate').json()['sl_buffer'] == .0001
    query = '&use_saved=true&strategies=immediate_25pip'
    result = ui.get('/research/run?start=0' + query).json()
    assert result['scan']['symbol'] == 'EURUSD'
    replay = ui.post('/research/replay?start=0&end=60' + query).json()
    assert replay['strategy_settings']['immediate_25pip']['pip_size'] == .0001
