"""Local-only research dashboard; no writes to market data."""
from pathlib import Path
import sqlite3
import threading
import time
import uuid
import json
from contextlib import closing
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, FileResponse
from .config import Settings
from .storage import Store
from .backtest.reader import read_bars
from .backtest.spike import SpikeConfig, scan
from .backtest.spike_strategy import EntryConfig, SpikeStrategy
from .backtest.engine import Config, run
from dataclasses import asdict

def create_app(path=None):
    path = path or Settings.from_env().db_path
    app = FastAPI(title="HPR Research", docs_url=None, redoc_url=None)

    @app.get("/", response_class=HTMLResponse)
    def home():
        return Path(__file__).with_name("dashboard.html").read_text(encoding="utf-8")

    @app.get("/research/assets/{name}")
    def asset(name: str):
        if name not in {"dashboard.css", "research.js", "workspace.js", "live-chart.js", "replay.js", "chart-core.js"}:
            raise HTTPException(404)
        return FileResponse(Path(__file__).with_name("dashboard_assets") / name)

    @app.get("/research/status")
    def status():
        try:
            lo, hi, count = Store(path,read_only=True).bounds()
            return dict(first=lo,last=hi,count=count)
        except sqlite3.Error:
            raise HTTPException(503,"Market database unavailable")

    @app.get("/research/chart")
    def live_chart(limit: int = 240, min_gap: float = 0, body: float = .6,
                   location: float = .75):
        try:
            if not 30 <= limit <= 1000:
                raise ValueError("limit must be 30..1000")
            from .backtest.engine import Candle
            from .backtest.spike import SpikeDetector
            store = Store(path, read_only=True)
            rows = store.candles(limit=limit + 2, include_open=True)
            detector = SpikeDetector(SpikeConfig(min_gap, body, location))
            events = []
            for row in rows:
                if not row["is_open"]:
                    event = detector.on_bar(Candle(**{k: row[k] for k in ("time","open","high","low","close")}))
                    if event:
                        events.append(asdict(event))
            visible = rows[-limit:]
            return {"candles": visible, "events": events, "collector": {
                "last_success": store.status().get("last_success")}}
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        except sqlite3.Error:
            raise HTTPException(503, "Market database unavailable")

    from .backtest.replay import Replay, run_spike, covered_samples
    sessions = {}
    guard = threading.Lock()
    ledger_path = Path(path).with_name("replay-ledger.sqlite3")

    def persist(key, replay, state):
        # Separate research ledger; market database stays read-only.
        with closing(sqlite3.connect(ledger_path, timeout=10)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS replay_ledger (id TEXT PRIMARY KEY, updated_at INTEGER, mode TEXT, trades TEXT, positions TEXT, virtual_time INTEGER)")
            db.execute("CREATE TABLE IF NOT EXISTS replay_order_ledger (id TEXT PRIMARY KEY, pending TEXT, history TEXT)")
            db.execute("INSERT OR REPLACE INTO replay_order_ledger VALUES(?,?,?)",(key,json.dumps(state["pending_orders"]),json.dumps(state["order_history"])))
            db.execute("INSERT OR REPLACE INTO replay_ledger VALUES(?,?,?,?,?,?)",
                       (key,int(time.time()),replay.mode,json.dumps(state["closed_trades"]),
                        json.dumps(state["open_trades"]),state["clock"]))


    @app.post("/research/replay")
    def start_replay(start:int, end:int, mode:str="m1", min_gap:float=0,
                     body:float=.6, location:float=.75, reward:float=2,
                     wait:int=10, capital:float=10000, quantity:float=1,
                     spread:float=0, slippage:float=0, commission:float=0, strategies:str="immediate,pullback", sl_buffer:float=.01):
        try:
            with guard:
                now=time.monotonic()
                for key in list(sessions):
                    if now-sessions[key][0]>3600: del sessions[key]
                if len(sessions)>=8: raise ValueError("replay session limit reached")
                replay=Replay(path,start,end,Config(capital,quantity,spread,slippage,commission),
                              SpikeConfig(min_gap,body,location),mode,wait,reward,strategies.split(","),sl_buffer)
                key=uuid.uuid4().hex
                state=replay.state()
                persist(key,replay,state)
                sessions[key]=(now,replay)
                return dict(session=key,**state)
        except ValueError as exc:
            raise HTTPException(400,str(exc))
        except sqlite3.Error:
            raise HTTPException(503,"Sample data unavailable; restart updated collector or choose M1")

    @app.post("/research/replay/{key}/step")
    def replay_step(key:str):
        with guard:
            if key not in sessions: raise HTTPException(404,"Replay session expired")
            _,replay=sessions[key]
            sessions[key]=(time.monotonic(),replay)
            try:
                state=replay.step()
                persist(key,replay,state)
                return state
            except ValueError as exc: raise HTTPException(400,str(exc))
            except sqlite3.Error:
                sessions.pop(key,None)
                raise HTTPException(503,"Ledger write failed; replay stopped")

    @app.get("/research/replay/{key}/trade/{trade_id}")
    def replay_trade(key:str, trade_id:int):
        with guard:
            if key not in sessions: raise HTTPException(404,"Replay session expired")
            _,replay=sessions[key]
            trade=next((t for t in replay.trades if t["id"]==trade_id),None)
            if trade is None: raise HTTPException(404,"Trade not found")
            start=trade["entry_time"]-120*60
            end=trade["exit_time"]+120*60
            bars=[b for b in replay.bars if start<=b["time"]<=end]
            if len(bars)>1000: bars=bars[:1000]
            return dict(candles=bars,events=[e for e in replay.events if start<=e["third_time"]<=end],trade=trade)

    @app.post("/research/replay/{key}/action")
    def replay_action(key:str, action:str, strategy:str):
        with guard:
            if key not in sessions: raise HTTPException(404,"Replay session expired")
            _,replay=sessions[key]
            try:
                if action=="close": state=replay.manual_close(strategy)
                elif action=="cancel": state=replay.cancel(strategy)
                else: raise ValueError("invalid action")
                persist(key,replay,state)
                sessions[key]=(time.monotonic(),replay)
                return state
            except ValueError as exc: raise HTTPException(400,str(exc))
            except sqlite3.Error:
                sessions.pop(key,None)
                raise HTTPException(503,"Ledger write failed; replay stopped")

    @app.delete("/research/replay/{key}")
    def replay_delete(key:str):
        with guard: sessions.pop(key,None)
        return {"ok":True}

    @app.get("/research/samples")
    def samples():
        from contextlib import closing
        try:
            with closing(Store(path,read_only=True).connect()) as db:
                row=db.execute("SELECT min(observed_at),max(observed_at),count(*) FROM price_samples").fetchone()
                return dict(first=row[0],last=row[1],count=row[2])
        except sqlite3.Error:
            return dict(first=None,last=None,count=0)

    @app.get("/research/run")
    def research(start:int, end:int|None=None, min_gap:float=0,
                 body:float=.6, location:float=.75, reward:float=2,
                 wait:int=10, capital:float=10000, quantity:float=1,
                 spread:float=0, slippage:float=0, commission:float=0,
                 live:bool=False, strategies:str="immediate,pullback", sl_buffer:float=.01, mode:str="hybrid"):
        try:
            # Bound research resource usage; never silently truncate.
            _, latest, _ = Store(path,read_only=True).bounds()
            upper = end if end is not None else latest
            if upper is None or upper-start > 31*86400:
                raise ValueError("Select at most 31 days per dashboard run")
            bars = read_bars(path,start,upper)
            detector = SpikeConfig(min_gap,body,location)
            cfg = Config(capital,quantity,spread,slippage,commission)
            report = scan(bars,detector)
            if mode not in ("hybrid","m1"):
                raise ValueError("Backtest source must be hybrid or M1")
            with closing(Store(path,read_only=True).connect()) as db:
                samples=covered_samples(db,bars[0].time,bars[-1].time+60) if mode=="hybrid" else {}
            results = []
            for mode in dict.fromkeys(strategies.split(",")):
                results.append(dict(strategy=mode,**run_spike(bars,cfg,detector,mode,wait,reward,sl_buffer,liquidate=not live,samples=samples)))
            return dict(scan=report,results=results,candles=[asdict(b) for b in bars],live=live)
        except ValueError as exc:
            raise HTTPException(400,str(exc))
        except sqlite3.Error:
            raise HTTPException(503,"Market database unavailable")

    return app
