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
    assert client.get('/research/run?start=0&live=true&RiskUSD=15').json()['results'][0]['open_position']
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
    for name in ('live-chart','summary','chart','comparison','equity','events','trades'):
        assert f'data-module="{name}"' in html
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
