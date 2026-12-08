"""Local-only research dashboard; no writes to market data."""
from pathlib import Path
import sqlite3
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
        if name not in {"dashboard.css", "research.js", "workspace.js"}:
            raise HTTPException(404)
        return FileResponse(Path(__file__).with_name("dashboard_assets") / name)

    @app.get("/research/status")
    def status():
        try:
            lo, hi, count = Store(path,read_only=True).bounds()
            return dict(first=lo,last=hi,count=count)
        except sqlite3.Error:
            raise HTTPException(503,"Market database unavailable")

    @app.get("/research/run")
    def research(start:int, end:int|None=None, min_gap:float=0,
                 body:float=.6, location:float=.75, reward:float=2,
                 wait:int=10, capital:float=10000, quantity:float=1,
                 spread:float=0, slippage:float=0, commission:float=0,
                 live:bool=False):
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
            results = []
            for mode in ("immediate","pullback"):
                entry = EntryConfig(mode,wait,reward)
                results.append(dict(strategy=mode,**run(bars,SpikeStrategy(entry,detector),cfg,liquidate=not live)))
            return dict(scan=report,results=results,candles=[asdict(b) for b in bars],live=live)
        except ValueError as exc:
            raise HTTPException(400,str(exc))
        except sqlite3.Error:
            raise HTTPException(503,"Market database unavailable")

    return app
