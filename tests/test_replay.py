from hpr.storage import Store
from hpr.backtest.replay import Replay
from hpr.dashboard import create_app
from fastapi.testclient import TestClient
import sqlite3

def fixture(path):
    s=Store(path)
    with s.connect() as db:
        db.executemany('INSERT INTO candles VALUES(?,?,?,?,?,?,?)',[
            (0,100,102,99,101,None,0),(60,101,110,100,110,None,0),
            (120,109,112,108,111,None,0),(180,111,112,107,109,None,0),
            (240,109,115,109,114,None,0)])
    return s

def test_replay_causal(tmp_path):
    path=tmp_path/'market.sqlite'
    fixture(path)
    r=Replay(path,0,300)
    assert not r.state()['candles']
    first=r.step()
    assert first['partial']['high']==100
    assert not first['candles']
    for i in range(3): s=r.step()
    assert s['clock']==180
    assert s['open_trades'][0]['entry_time']==180
    assert s['partial']['high']==111
    assert s['events'][0]['confirmed_at']==180

def test_sample_mode(tmp_path):
    path=tmp_path/'market.sqlite'
    s=fixture(path)
    with s.connect() as db:
        db.executemany('INSERT INTO price_samples VALUES(?,?,?,?,?)',
                       [(0,0,100,1,'Biquote'),(10,0,102,1,'Biquote'),(60,60,103,1,'Biquote')])
    r=Replay(path,0,60,mode='samples')
    assert r.step()['partial']['high']==100
    assert r.step()['partial']['high']==102
    assert r.step()['candles'][-1]['close']==102

def test_replay_api_and_ledger(tmp_path):
    path=tmp_path/'market.sqlite'
    fixture(path)
    c=TestClient(create_app(path))
    response=c.post('/research/replay?start=0&end=300')
    assert response.status_code==200,response.text
    key=response.json()['session']
    assert c.post('/research/replay/'+key+'/step').json()['price']==100
    with sqlite3.connect(tmp_path/'replay-ledger.sqlite3') as db:
        assert db.execute('SELECT count(*) FROM replay_ledger').fetchone()[0]==1
    assert c.delete('/research/replay/'+key).status_code==200
    assert c.post('/research/replay/'+key+'/step').status_code==404

def test_collector_observation_filter(tmp_path):
    from datetime import datetime,timezone
    s=Store(tmp_path/'market.sqlite')
    b={'openTime':datetime.fromtimestamp(60,timezone.utc).isoformat(),'open':100,
       'high':102,'low':99,'close':101,'isOpen':True}
    s.save_bars([b],observed_at=70)
    s.save_bars([b],observed_at=80)
    s.save_bars([b],observed_at=200)
    s.save_bars([{**b,'isOpen':False}],historical=True,observed_at=90)
    with s.connect() as db:
        assert [r[0] for r in db.execute('SELECT observed_at FROM price_samples ORDER BY observed_at')]==[70,80]

def test_shared_chart_assets(tmp_path):
    path=tmp_path/'market.sqlite'
    fixture(path)
    c=TestClient(create_app(path))
    html=c.get('/').text
    assert html.index('chart-core.js') < html.index('live-chart.js') < html.index('replay.js')
    for control in ('chartTF','chartType','showSMA','showGaps','showAllGaps','showTrades','zoomIn','zoomOut','panLeft','panRight','chartLive','chartExpand','drawLevel','clearLevels'):
        assert f'id="{control}"' in html
        assert html.count(f'id="{control}"')==1
    assert 'id="replayChart"' not in html
    assert html.index('id="replayPlay"') < html.index('id="livePrice"')
    assert c.get('/research/assets/chart-core.js').status_code==200

def test_order_lifecycle_and_manual_close(tmp_path):
    path=tmp_path/'market.sqlite'
    fixture(path)
    r=Replay(path,0,300)
    for _ in range(4): state=r.step()
    assert state['open_trades'][0]['sl']==98.99
    assert state['open_trades'][0]['tp']==135.02
    assert state['pending_orders'][0]['type']=='limit'
    assert state['pending_orders'][0]['requested_price']==108
    state=r.manual_close('immediate')
    assert state['closed_trades'][0]['reason']=='manual'
    assert state['totals']['immediate']['realized']==0
    assert not state['open_trades']
    state=r.cancel('pullback')
    assert state['order_history'][-1]['status']=='cancelled'

def test_limit_execution_only_observed(tmp_path):
    path=tmp_path/'market.sqlite'
    fixture(path)
    r=Replay(path,0,300)
    for _ in range(4): r.step()
    r.observe(181,108)
    assert r.positions['pullback']['entry_price']==108
    r.observe(182,98)
    assert r.trades[-1]['reason']=='SL'
    assert r.trades[-1]['net_profit']==-10

def test_strategy_selection_and_batch(tmp_path):
    from hpr.backtest.replay import run_spike
    from hpr.backtest.reader import read_bars
    from hpr.backtest.engine import Config
    from hpr.backtest.spike import SpikeConfig
    path=tmp_path/'market.sqlite'
    fixture(path)
    r=Replay(path,0,300,enabled=('pullback',))
    while not r.state()['finished']: state=r.step()
    assert list(state['totals'])==['pullback']
    batch=run_spike(read_bars(path),Config(),SpikeConfig(),'pullback',liquidate=False)
    assert batch['pending_orders']==state['pending_orders']
    assert batch['trades']==state['closed_trades']
    c=TestClient(create_app(path))
    assert c.get('/research/run?start=0&strategies=pullback').json()['results'][0]['strategy']=='pullback'
    assert c.post('/research/replay?start=0&end=300&strategies=limit').status_code==400

def test_m1_wick_exit_and_ambiguity(tmp_path):
    from hpr.backtest.replay import run_spike
    from hpr.backtest.reader import read_bars
    from hpr.backtest.engine import Config
    from hpr.backtest.spike import SpikeConfig
    path=tmp_path/'market.sqlite'
    store=fixture(path)
    for low, reason, ambiguous in [(107,'TP',False),(98,'SL',True)]:
        with store.connect() as db:
            db.execute('UPDATE candles SET high=136, low=? WHERE time=180',(low,))
        replay=Replay(path,0,300)
        for _ in range(4): snapshot=replay.step()
        assert snapshot['open_trades'][0]['trade_ref']=='I-001'
        trade=replay.step()['closed_trades'][0]
        assert (trade['reason'],trade['exit_ambiguous'])==(reason,ambiguous)
        assert trade['exit_evidence']=='m1_range'
        assert trade['trade_ref']=='I-001'
        batch=run_spike(read_bars(path),Config(),SpikeConfig(),'immediate')
        assert batch['trades'][0]==trade

def test_hybrid_order_and_incomplete_coverage(tmp_path):
    path=tmp_path/'market.sqlite'
    store=fixture(path)
    with store.connect() as db:
        db.execute('UPDATE candles SET high=136, low=98 WHERE time=180')
        db.executemany('INSERT INTO price_samples VALUES(?,?,?,?,?)',
                       [(180+i*10,180,136 if i==1 else 98 if i==2 else 111,1,'Biquote')
                        for i in range(6)])
    def closed():
        replay=Replay(path,0,300,mode='hybrid')
        while replay.cursor<len(replay.feed):
            state=replay.step()
        return state['closed_trades'][0],state['coverage']
    trade,coverage=closed()
    assert (trade['reason'],trade['exit_evidence'],trade['exit_time'])==('TP','sample_10s',190)
    assert coverage=={'sample_minutes':1,'m1_minutes':4}
    response=TestClient(create_app(path)).get('/research/run?start=0&mode=hybrid')
    assert response.status_code==200
    result=response.json()['results'][0]
    assert result['trades'][0]==trade
    assert result['data']['sample_minutes']==1
    with store.connect() as db:
        db.execute('DELETE FROM price_samples WHERE observed_at=230')
    trade,coverage=closed()
    assert trade['reason']=='SL' and trade['exit_ambiguous']
    assert coverage=={'sample_minutes':0,'m1_minutes':5}

def test_team_activity_and_public_watch(tmp_path):
    path=tmp_path/'market.sqlite'
    fixture(path)
    client=TestClient(create_app(path))
    alice={'X-HPR-Operator':'alice'}
    bob={'X-HPR-Operator':'bob'}
    response=client.post('/research/replay?start=0&end=300',headers=alice)
    assert response.status_code==200
    key=response.json()['session']
    assert client.post(f'/research/replay/{key}/step',headers=bob).status_code==404
    assert client.delete(f'/research/replay/{key}',headers=bob).status_code==404
    assert client.post(f'/research/replay/{key}/step',headers=alice).status_code==200
    activity=client.get('/research/activity',headers=bob).json()
    assert activity['activity'][0]['operator']=='alice'
    assert key not in str(activity)
    assert client.get('/watch').status_code==200
    assert len(client.get('/watch/market').json()['candles'])==5

def test_resting_limit_fills_on_wick_without_assuming_target_order(tmp_path):
    path=tmp_path/'market.sqlite'
    store=fixture(path)
    with store.connect() as db:
        db.execute('UPDATE candles SET high=130 WHERE time=180')
        db.execute('UPDATE candles SET high=130 WHERE time=240')
    replay=Replay(path,0,300,mode='hybrid',enabled=('pullback',))
    for _ in range(4): state=replay.step()
    assert state['pending_orders'][0]['requested_price']==108
    state=replay.step()
    position=state['open_trades'][0]
    assert (position['entry_price'],position['entry_evidence'])==(108,'m1_range')
    assert not state['closed_trades']
    trade=replay.step()['closed_trades'][0]
    assert trade['reason']=='TP' and trade['entry_time']==240 and trade['exit_time']==300
    result=TestClient(create_app(path)).get('/research/run?start=0&strategies=pullback').json()['results'][0]
    assert result['trades'][0]==trade


def test_direct_tp_and_sl_are_independent_in_replay_and_backtest(tmp_path):
    path=tmp_path/'market.sqlite'
    store=fixture(path)
    with store.connect() as db:
        db.execute('UPDATE candles SET high=122 WHERE time=240')
    client=TestClient(create_app(path))
    for query,sl,tp in [
        ("tp_price=112",98.99,112),
        ("sl_price=106",106,121),
        ("tp_price=112&sl_price=106",106,112),
    ]:
        params=f'start=0&strategies=immediate&{query}'
        response=client.post(f'/research/replay?end=300&{params}')
        assert response.status_code==200, response.text
        session=response.json()['session']
        for _ in range(4):
            snapshot=client.post(f'/research/replay/{session}/step').json()
        order=snapshot['open_trades'][0]
        assert (order['sl'],order['tp'])==(sl,tp)
        result=client.get(f'/research/run?{params}').json()['results'][0]
        trade=result['trades'][0]
        assert (trade['sl'],trade['tp'],trade['reason'])==(sl,tp,'TP')
        assert result['exit_overrides']==snapshot['exit_overrides']


def test_invalid_direct_exit_is_rejected_at_signal_or_fill(tmp_path):
    path=tmp_path/'market.sqlite'
    store=fixture(path)
    client=TestClient(create_app(path))
    assert client.post('/research/replay?start=0&end=300&tp_price=nan').status_code==400
    assert client.get('/research/run?start=0&sl_price=-1').status_code==400
    for high, open_price, target, rejection in [
        (112,111,110,'levels_at_signal'),
        (114,113,112,'levels_at_fill'),
    ]:
        with store.connect() as db:
            db.execute('UPDATE candles SET high=?, open=? WHERE time=180',(high,open_price))
        result=client.get(f'/research/run?start=0&strategies=immediate&tp_price={target}').json()['results'][0]
        first=result['order_history'][0]
        assert (first['status'],first['rejection'])==('rejected',rejection)
        assert all(trade['id']!=first['id'] for trade in result['trades'])


def test_direct_exit_levels_for_short_limit(tmp_path):
    path=tmp_path/'market.sqlite'
    store=fixture(path)
    with store.connect() as db:
        db.execute('UPDATE candles SET open=220-open, high=220-low, low=220-high, close=220-close')
    client=TestClient(create_app(path))
    result=client.get('/research/run?start=0&strategies=pullback&tp_price=106&sl_price=115').json()['results'][0]
    trade=result['trades'][0]
    assert (trade['side'],trade['entry_price'],trade['sl'],trade['tp'],trade['reason'])==('short',112,115,106,'TP')


def test_fixed_25_pip_immediate_in_replay_and_backtest(tmp_path):
    import pytest

    path = tmp_path / 'market.sqlite'
    store = fixture(path)
    client = TestClient(create_app(path))
    params = '&start=0&strategies=immediate_25pip&spread=.2&sl_price=50'

    replay = client.post('/research/replay?end=300' + params)
    assert replay.status_code == 200
    key = replay.json()['session']
    for _ in range(4):
        state = client.post(f'/research/replay/{key}/step').json()
    trade = state['open_trades'][0]
    assert trade['type'] == 'market'
    assert trade['entry_price'] == pytest.approx(111.1)
    assert trade['entry_price'] - trade['sl'] == pytest.approx(.25)
    assert trade['tp'] - trade['entry_price'] == pytest.approx(.50)

    with store.connect() as db:
        db.execute('UPDATE candles SET open=300-open, high=300-low, low=300-high, close=300-close')
    response = client.get('/research/run?mode=m1&pip_size=.10&tp_price=180' + params)
    assert response.status_code == 200
    trade = response.json()['results'][0]['trades'][0]
    assert trade['side'] == 'short'
    assert trade['sl'] - trade['entry_price'] == pytest.approx(2.50)
    assert trade['tp'] == 180


def test_saved_settings_survive_restart_and_apply_independently(tmp_path):
    import json
    import pytest

    path = tmp_path / 'market.sqlite'
    fixture(path)
    client = TestClient(create_app(path))
    prefix = '/research/strategy-settings/'
    fixed = prefix + 'immediate_25pip'
    assert client.get(fixed).json()['stop_pips'] == 25
    assert client.put(fixed, json={'stop_pips': 0}).status_code == 422
    assert client.put(fixed, json={'wait': 4}).status_code == 422
    assert client.put(prefix + 'unknown', json={'reward': 3}).status_code == 404
    assert client.put(fixed, json={'stop_pips': 50, 'pip_size': .01, 'reward': 3}).status_code == 200
    assert client.put(prefix + 'immediate', json={'sl_price': 109, 'reward': 2}).status_code == 200
    assert client.put(prefix + 'pullback', json={'wait': 3, 'reward': 4}).status_code == 200
    settings_dir = tmp_path / 'strategy-settings'
    assert json.loads((settings_dir / 'immediate_25pip.json').read_text())['stop_pips'] == 50
    assert json.loads((settings_dir / 'pullback.json').read_text())['wait'] == 3

    client = TestClient(create_app(path))
    assert client.get(fixed).json()['stop_pips'] == 50
    args = 'start=0&end=300&use_saved=true&mode=m1&strategies=immediate,immediate_25pip,pullback'
    replay = client.post('/research/replay?' + args)
    assert replay.status_code == 200, replay.text
    key = replay.json()['session']
    assert client.put(fixed, json={'stop_pips': 75, 'pip_size': .01, 'reward': 3}).status_code == 200
    for _ in range(4):
        state = client.post(f'/research/replay/{key}/step').json()
    trades = {trade['strategy']: trade for trade in state['open_trades']}
    assert trades['immediate']['sl'] == 109
    trade = trades['immediate_25pip']
    assert trade['entry_price'] - trade['sl'] == pytest.approx(.50)
    assert trade['tp'] - trade['entry_price'] == pytest.approx(1.50)
    order = state['pending_orders'][0]
    assert order['expires_at'] - order['created_at'] == 180

    backtest = client.get('/research/run?' + args)
    assert backtest.status_code == 200, backtest.text
    fixed_result = backtest.json()['results'][1]
    trade = fixed_result['trades'][0]
    assert trade['entry_price'] - trade['sl'] == pytest.approx(.75)
    assert trade['tp'] - trade['entry_price'] == pytest.approx(2.25)


def test_each_strategy_owns_detection_and_execution_settings(tmp_path):
    import pytest

    path = tmp_path / 'market.sqlite'
    fixture(path)
    client = TestClient(create_app(path))
    prefix = '/research/strategy-settings/'
    assert client.put(prefix + 'immediate', json={
        'min_gap': 8, 'body': .65, 'location': .8,
        'quantity': 7, 'capital': 2500,
    }).status_code == 200
    assert client.put(prefix + 'immediate_25pip', json={
        'min_gap': 5, 'body': .5, 'location': .7, 'stop_pips': 25,
        'quantity': 3, 'spread': .1, 'slippage': .01, 'commission': .03, 'capital': 5000,
    }).status_code == 200
    assert client.put(prefix + 'pullback', json={'body': 1.1}).status_code == 422
    assert client.get(prefix + 'pullback').json()['min_gap'] == 0

    args = 'start=0&end=300&use_saved=true&mode=m1&strategies=immediate,immediate_25pip'
    response = client.post('/research/replay?' + args)
    assert response.status_code == 200
    session = response.json()['session']
    for _ in range(4):
        state = client.post(f'/research/replay/{session}/step').json()
    assert state['events'][0]['qualified_strategies'] == ['immediate_25pip']
    trade, = state['open_trades']
    assert trade['strategy'] == 'immediate_25pip'
    assert trade['entry_price'] == pytest.approx(111.06)
    assert trade['quantity'] == 3
    closed = client.post(f'/research/replay/{session}/action?action=close&strategy=immediate_25pip').json()
    assert closed['closed_trades'][0]['commission'] == pytest.approx(.06)

    response = client.get('/research/run?' + args)
    assert response.status_code == 200
    report = response.json()
    immediate, fixed = report['results']
    assert immediate['qualified_spikes'] == immediate['metrics']['trades'] == 0
    assert fixed['qualified_spikes'] >= 1
    assert fixed['config']['capital'] == 5000
    assert fixed['trades'][0]['quantity'] == 3
    assert fixed['trades'][0]['commission'] == pytest.approx(.06)
    assert report['scan']['events'][0]['qualified_strategies'] == ['immediate_25pip']

    for strategy, qualifies in [('immediate', False), ('immediate_25pip', True)]:
        chart = client.get('/research/chart?strategy=' + strategy).json()
        assert chart['strategy'] == strategy
        assert chart['events'][0]['qualified'] is qualifies
