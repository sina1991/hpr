import time
import pytest
from fastapi.testclient import TestClient
from hpr.historical import HistoricalData, create_historical_app
from hpr.backtest.engine import Candle
from hpr.backtest.optimization import OptimizationConfig, candidates, qualify, evaluate


def bars():
    return [Candle(0,100,101,99,100),Candle(60,100,101,99,100),
            Candle(120,100,102.2,100,102),Candle(180,103,109,98,104),
            Candle(240,104,105,103,104)]


def test_grid_and_ambiguity():
    assert OptimizationConfig(start=0,end=240).total == 1584
    c=OptimizationConfig(start=0,end=240,range_bars=[2],max_range_pips=[200],
                         breakout_pips=[0],body_ratio=[.5],rr=[1],pip_size=.01,tick_size=.001)
    s=next(c.scenarios())
    signals=qualify(candidates(bars(),2,c.pip_size),c,s)
    assert signals[0][0]==2
    r=evaluate(bars(),c,s,signals,detail=True)
    t=r["trades"][0]
    assert t["entry_time"]==180 and t["entry_price"]==103
    assert t["sl"]==pytest.approx(98.999)
    assert t["tp"]==pytest.approx(107.001)
    assert t["reason"]=="SL" and t["exit_ambiguous"]
    assert t["net_profit"]==pytest.approx(-4.001)
    assert r["metrics"]["max_drawdown"]==pytest.approx(4.001)
    assert r["metrics"]==evaluate(bars(),c,s,signals)["metrics"]


def test_gap_and_qualification():
    c=OptimizationConfig(start=0,end=360,range_bars=[2],max_range_pips=[200],
                         breakout_pips=[100],body_ratio=[.95],rr=[1])
    s=next(c.scenarios())
    assert not qualify(candidates(bars(),2,c.pip_size),c,s)
    s.update(body_ratio=.5)
    b=bars()[:3]+[Candle(300,103,109,98,104)]
    r=evaluate(b,c,s,qualify(candidates(b,2,c.pip_size),c,s),detail=True)
    assert r["metrics"]["trades"]==0
    assert r["order_history"][0]["status"]=="expired"
    with pytest.raises(ValueError):
        OptimizationConfig(start=0,end=360,rr=[1,1])


def test_historical_api_persistence_and_accounts(tmp_path,monkeypatch):
    monkeypatch.setenv("HPR_REQUIRE_ACCOUNT","1")
    history=HistoricalData(tmp_path/"xauusd-dukascopy"/"candles.sqlite3","XAUUSD","dukascopy")
    history.save([(b.time,b.open,b.high,b.low,b.close,None,0) for b in bars()])
    client=TestClient(create_historical_app(tmp_path,"/hpr-historical-data"))
    a={"X-HPR-User":"alice"}
    b={"X-HPR-User":"bob"}
    url="/historical/optimization"
    assert client.get(url).status_code==401
    assert "Range Breakout Optimization" in client.get(url,headers=a).text
    response=client.post(url+"/start",headers=a,json=dict(start=0,end=240,range_bars=[2],max_range_pips=[200],breakout_pips=[0],body_ratio=[.5],rr=[1,2]))
    assert response.status_code==200,response.text
    job=response.json()["id"]
    for _ in range(500):
        row=client.get(url+"/status",headers=a).json()["job"]
        if row["status"]!="running":break
        time.sleep(.01)
    assert row["status"]=="finished",row
    assert row["done"]==2
    assert client.get(url+"/status",headers=b).json()["job"]["status"]=="idle"
    assert client.get(url+f"/{job}/results",headers=b).status_code==404
    assert len(client.get(url+f"/{job}/results",headers=a).json())==2
    assert client.get(url+f"/{job}/result/1",headers=a).json()["trades"][0]["reason"]=="SL"
    client=TestClient(create_historical_app(tmp_path))
    assert client.get(url+"/status",headers=a).json()["job"]["done"]==2


def test_oos_disjoint_selection_and_chart(tmp_path,monkeypatch):
    monkeypatch.setenv("HPR_REQUIRE_ACCOUNT","1")
    history=HistoricalData(tmp_path/"xauusd-dukascopy"/"candles.sqlite3","XAUUSD","dukascopy")
    base=bars()
    # Validation differs: the breakout runs to TP without hitting SL.
    future=[Candle(b.time+600,b.open,b.high,b.low,b.close) for b in base[:3]]
    future += [Candle(780,103,112,102,108),Candle(840,108,109,107,108)]
    history.save([(b.time,b.open,b.high,b.low,b.close,None,0) for b in base+future])
    client=TestClient(create_historical_app(tmp_path))
    a={"X-HPR-User":"alice"}; b={"X-HPR-User":"bob"}; url="/historical/optimization"
    config=dict(start=0,end=840,validation_start=600,validation_top=2,validation_min_trades=1,
                range_bars=[2],max_range_pips=[200],breakout_pips=[0],body_ratio=[.5],rr=[1,2,3])
    response=client.post(url+"/start",headers=a,json=config)
    assert response.status_code==200,response.text
    job=response.json()["id"]
    for _ in range(500):
        row=client.get(url+"/status",headers=a).json()["job"]
        if row["status"]=="finished":break
        time.sleep(.01)
    assert row["done"]==3 and row["validation_done"]==2
    assert row["data"]["training"]["last"]==240
    assert row["data"]["validation"]["first"]==600
    report=client.get(url+f"/{job}/report",headers=a).json()
    assert [r["id"] for r in report["validation"]]==[1,2]  # equal train P/L, stable ID
    assert report["validation"][0]["training"]["metrics"]["net_profit"]==pytest.approx(-4.001)
    assert report["validation"][0]["validation"]["metrics"]["net_profit"]==pytest.approx(4.001)
    assert client.get(url+f"/{job}/report",headers=b).status_code==404
    assert client.get(url+f"/{job}/result/3?phase=validation",headers=a).status_code==404
    detail=client.get(url+f"/{job}/result/1?phase=validation",headers=a).json()
    assert detail["equity_curve"][0]=={"time":600,"equity":10000}
    assert detail["equity_curve"][-1]["equity"]==pytest.approx(10004.001)
    assert detail["trades"][0]["entry_time"]==780
    chart=client.get(url+f"/{job}/candles/1?phase=validation&center=780",headers=a).json()
    assert all(c["time"]>=600 for c in chart["candles"])
    assert client.get(url+f"/{job}/candles/1?center=780",headers=b).status_code==404
    assert client.get(url+f"/{job}/candles/1?center=780",headers=a).json()["last"]==240
    assert client.post(url+"/start",headers=a,json={**config,"validation_start":0}).status_code==422
    client=TestClient(create_historical_app(tmp_path))
    assert client.get(url+f"/{job}/validation",headers=a).json()==report["validation"]


def test_equity_no_trade_anchors():
    c=OptimizationConfig(start=0,end=240,range_bars=[2],rr=[1])
    r=evaluate(bars(),c,next(c.scenarios()),[],detail=True)
    assert r["equity_curve"]==[{"time":0,"equity":10000},{"time":300,"equity":10000}]
