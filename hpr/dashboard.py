"""Local-only research dashboard; no writes to market data."""
from pathlib import Path
from html import escape
from hashlib import sha256
import logging
import math
import os
import sqlite3
import threading
import time
import uuid
import json
from contextlib import closing
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, FileResponse, JSONResponse
from .chart_preferences import chart_preferences, valid_preference
from .config import Settings
from .storage import Store
from .backtest.reader import read_bars
from .backtest.paper_chain import PAPER_CHAIN, PIP_SIZES, ChainDetector
from .backtest.spike import SpikeConfig, combine_strategy_events, scan, scan_with_detector
from .backtest.spike_strategy import EntryConfig, SpikeStrategy
from .backtest.engine import Config, run
from dataclasses import asdict

from .strategy_settings import RANGE_BREAKOUT_STRATEGY, STRATEGY_FIELDS, StrategySettings, StrategySettingsFile, load_settings, save_settings

logger = logging.getLogger(__name__)

def create_app(path=None, *, root_path=""):
    path = path or Settings.from_env().db_path
    live_path = os.environ.get("HPR_LIVE_DB_PATH") or path
    eurusd_path = os.environ.get("HPR_EURUSD_DB_PATH")
    markets = {"XAUUSD": (path, live_path)}
    if eurusd_path:
        markets["EURUSD"] = (eurusd_path, os.environ.get("HPR_EURUSD_LIVE_DB_PATH") or eurusd_path)

    def market_paths(symbol):
        if symbol not in markets:
            raise HTTPException(404, "Market is not configured")
        return markets[symbol]

    app = FastAPI(title="HPR Research", docs_url=None, redoc_url=None)

    def render_page(name):
        page = Path(__file__).with_name(name).read_text(encoding="utf-8")
        base = escape(root_path.rstrip("/") + "/", quote=True)
        return page.replace('<base href="/">', f'<base href="{base}">', 1)

    @app.get("/", response_class=HTMLResponse)
    def home(symbol: str = "XAUUSD"):
        market_paths(symbol)
        page = render_page("dashboard.html").replace('data-symbol="XAUUSD"', f'data-symbol="{symbol}"')
        if "EURUSD" in markets:
            page = page.replace('<option value="XAUUSD">XAUUSD</option>',
                                '<option value="XAUUSD">XAUUSD</option><option value="EURUSD">EURUSD</option>')
        return page

    @app.get("/research/assets/{name}")
    def asset(name: str):
        if name not in {"dashboard.css", "research.js", "workspace.js", "live-chart.js", "replay.js", "chart-core.js", "activity.js", "chart-preferences.js",
                        "immediate.png", "pullback.png", "immediate-pip-sl.png", "range-breakout.png"}:
            raise HTTPException(404)
        return FileResponse(Path(__file__).with_name("dashboard_assets") / name)

    @app.get("/watch", response_class=HTMLResponse)
    def watch():
        return render_page("watch.html")

    @app.get("/watch/market")
    def watch_market():
        try:
            bars = Store(live_path,read_only=True).candles(limit=120,include_open=True)
            return {"candles": [{key: row[key] for key in
                                ("time","open","high","low","close")} for row in bars]}
        except sqlite3.Error as exc:
            raise HTTPException(503,"Market database unavailable") from exc

    @app.get("/research/status")
    def status(symbol: str = "XAUUSD"):
        path, _ = market_paths(symbol)
        try:
            lo, hi, count = Store(path,read_only=True).bounds()
            return dict(first=lo,last=hi,count=count)
        except sqlite3.Error:
            raise HTTPException(503,"Market database unavailable")

    @app.get("/research/chart")
    def live_chart(request: Request, limit: int = 240, min_gap: float = 0, body: float = .6,
                   location: float = .75, strategy: str | None = None, symbol: str = "XAUUSD"):
        _, live_path = market_paths(symbol)
        try:
            if not 30 <= limit <= 1000:
                raise ValueError("limit must be 30..1000")
            from .backtest.engine import Candle
            from .backtest.spike import SpikeDetector
            store = Store(live_path, read_only=True)
            preset = read_preset(request, strategy, symbol) if strategy else None
            lookback = preset.range_bars if strategy == RANGE_BREAKOUT_STRATEGY else 2
            rows = store.candles(limit=limit + lookback, include_open=True)
            if strategy == PAPER_CHAIN:
                detector = ChainDetector(PIP_SIZES[symbol], preset.entry_pips)
            else:
                detector = preset.signal_detector(strategy) if preset else SpikeDetector(SpikeConfig(min_gap, body, location))
            events = []
            for row in rows:
                if not row["is_open"]:
                    event = detector.on_bar(Candle(**{k: row[k] for k in ("time","open","high","low","close")}))
                    if event:
                        events.append(asdict(event))
            visible = rows[-limit:]
            return {"candles": visible, "events": events, "strategy": strategy, "collector": {
                "last_success": store.status().get("last_success")}}
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        except sqlite3.Error:
            raise HTTPException(503, "Market database unavailable")

    from .backtest.replay import Replay, run_spike, covered_samples
    sessions = {}
    guard = threading.Lock()
    ledger_dir = Path(os.environ.get("HPR_REPLAY_LEDGER_DIR") or Path(path).parent)
    ledger_path = ledger_dir / "replay-ledger.sqlite3"

    chart_preferences_path = ledger_dir / "chart-preferences.sqlite3"

    def account_name(request):
        account = request.headers.get("x-hpr-user", "")
        return account if account and len(account) <= 256 and not any(
            char.isspace() for char in account
        ) else None

    def account_id(request):
        account = account_name(request)
        if account is None:
            raise HTTPException(401, "Settings require an authenticated account")
        return sha256(account.encode()).hexdigest()

    def preference_key(account, symbol):
        return account if symbol == "XAUUSD" else f"{account}:{symbol}"

    @app.get("/research/chart-preferences")
    def get_chart_preferences(request: Request, symbol: str = "XAUUSD"):
        market_paths(symbol)
        account = account_id(request)
        try:
            values = chart_preferences(chart_preferences_path, preference_key(account, symbol))
        except (sqlite3.Error, ValueError, AttributeError) as exc:
            logger.exception("Could not read chart preferences")
            raise HTTPException(503, "Chart settings unavailable") from exc
        return JSONResponse({"profile": account, "name": account_name(request), "settings": values}, headers={"Cache-Control": "no-store"})

    @app.patch("/research/chart-preferences")
    def update_chart_preferences(request: Request, values: dict, symbol: str = "XAUUSD"):
        market_paths(symbol)
        account = account_id(request)
        if request.headers.get("x-hpr-profile") != account:
            raise HTTPException(409, "Chart settings belong to a different active session")
        if not values or any(not valid_preference(name, value) for name, value in values.items()):
            raise HTTPException(422, "Invalid chart settings")
        try:
            settings = chart_preferences(chart_preferences_path, preference_key(account, symbol), values)
        except (sqlite3.Error, ValueError, AttributeError) as exc:
            logger.exception("Could not write chart preferences")
            raise HTTPException(503, "Chart settings unavailable") from exc
        return JSONResponse(settings, headers={"Cache-Control": "no-store"})

    settings_dir = ledger_dir / "strategy-settings"
    require_account = os.environ.get("HPR_REQUIRE_ACCOUNT") == "1"

    def preset_directory(request):
        if not require_account and account_name(request) is None:
            return settings_dir
        return settings_dir / account_id(request)

    def strategy_directory(request, strategy, symbol):
        directory = preset_directory(request)
        return directory / symbol if strategy == PAPER_CHAIN else directory

    def read_preset(request, strategy, symbol):
        market_paths(symbol)
        if strategy not in STRATEGY_FIELDS:
            raise HTTPException(404, "Unknown strategy")
        try:
            return load_settings(strategy_directory(request, strategy, symbol), strategy)
        except (OSError, ValueError) as exc:
            logger.exception("Could not read settings for %s", strategy)
            raise HTTPException(503, "Saved strategy settings unavailable") from exc

    @app.get("/research/strategy-settings/{strategy}")
    def strategy_preset(request: Request, strategy: str, symbol: str = "XAUUSD"):
        settings = read_preset(request, strategy, symbol)
        headers = {"Cache-Control": "no-store"}
        if account_name(request):
            headers["X-HPR-Profile"] = account_id(request)
        return JSONResponse(settings.model_dump(include=STRATEGY_FIELDS[strategy]), headers=headers)

    def validate_preset(strategy, values):
        if strategy not in STRATEGY_FIELDS:
            raise HTTPException(404, "Unknown strategy")
        if values.model_fields_set - STRATEGY_FIELDS[strategy]:
            raise HTTPException(422, "Settings do not apply to this strategy")
        if not math.isfinite(values.fixed_distance) or values.fixed_distance <= 0:
            raise HTTPException(422, "Stop distance must be positive and finite")

    @app.get("/research/strategy-settings/{strategy}/export")
    def export_strategy_preset(request: Request, strategy: str, symbol: str = "XAUUSD"):
        settings = read_preset(request, strategy, symbol).model_dump(include=STRATEGY_FIELDS[strategy])
        return JSONResponse(
            {"version": 1, "strategy": strategy, "settings": settings},
            headers={"Content-Disposition": f'attachment; filename="hpr-{strategy}.json"',
                     "Cache-Control": "no-store"},
        )

    @app.post("/research/strategy-settings/{strategy}/import")
    def preview_strategy_preset(strategy: str, document: StrategySettingsFile):
        if document.strategy != strategy:
            raise HTTPException(422, "Settings file belongs to a different strategy")
        values = document.settings
        validate_preset(strategy, values)
        if values.model_fields_set != STRATEGY_FIELDS[strategy]:
            raise HTTPException(422, "Settings file is incomplete")
        return values.model_dump(include=STRATEGY_FIELDS[strategy])

    @app.put("/research/strategy-settings/{strategy}")
    def update_strategy_preset(request: Request, strategy: str, values: StrategySettings, symbol: str = "XAUUSD"):
        market_paths(symbol)
        validate_preset(strategy, values)
        profile = request.headers.get("x-hpr-profile")
        if (require_account or profile or account_name(request)) and profile != account_id(request):
            raise HTTPException(409, "Settings belong to a different active session")
        try:
            save_settings(strategy_directory(request, strategy, symbol), strategy, values)
        except OSError as exc:
            logger.exception("Could not save settings for %s", strategy)
            raise HTTPException(503, "Could not save strategy settings") from exc
        return values.model_dump(include=STRATEGY_FIELDS[strategy])

    activity = {}

    def operator(request):
        # The loopback reverse proxy replaces this header with its authenticated user.
        return account_name(request) or request.headers.get("x-hpr-operator", "")[:80]

    def require_owner(key, request):
        if key not in sessions or sessions[key][2] != operator(request):
            raise HTTPException(404,"Replay session not found")

    def track(key, **fields):
        if key not in activity and len(activity)>=60:
            oldest=min(activity,key=lambda item:activity[item]["updated_at"])
            activity.pop(oldest)
        activity.setdefault(key,{}).update(updated_at=int(time.time()),**fields)

    @app.get("/research/activity")
    def recent_activity():
        with guard:
            now=int(time.time())
            rows=sorted(activity.values(),key=lambda item:item["updated_at"],reverse=True)
            return {"activity":[dict(row,status="idle") if row["status"]=="active"
                    and now-row["updated_at"]>60 else dict(row) for row in rows[:30]]}

    def persist(key, replay, state):
        # Separate research ledger; market database stays read-only.
        with closing(sqlite3.connect(ledger_path, timeout=10)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS replay_ledger (id TEXT PRIMARY KEY, updated_at INTEGER, mode TEXT, trades TEXT, positions TEXT, virtual_time INTEGER)")
            db.execute("CREATE TABLE IF NOT EXISTS replay_order_ledger (id TEXT PRIMARY KEY, pending TEXT, history TEXT)")
            db.execute("INSERT OR REPLACE INTO replay_order_ledger VALUES(?,?,?)",(key,json.dumps(state["pending_orders"]),json.dumps(state["order_history"])))
            db.execute("INSERT OR REPLACE INTO replay_ledger VALUES(?,?,?,?,?,?)",
                       (key,int(time.time()),replay.mode,json.dumps(state["closed_trades"]),
                        json.dumps(state["open_trades"]),state["clock"]))


    def track_replay(key,replay,state,owner):
        track(key,operator=owner,kind="Replay",
              status="finished" if state["finished"] else "active",
              mode=replay.mode,clock=state["clock"],open=len(state["open_trades"]),
              closed=len(state["closed_trades"]),pending=len(state["pending_orders"]))

    @app.post("/research/replay")
    def start_replay(request:Request,start:int, end:int, mode:str="m1", min_gap:float=0,
                     body:float=.6, location:float=.75, reward:float=2,
                     wait:int=10, capital:float=10000, quantity:float=1,
                     spread:float=0, slippage:float=0, commission:float=0, strategies:str="immediate,pullback", sl_buffer:float=.01,
                     tp_price:float|None=None, sl_price:float|None=None, pip_size:float=.01, use_saved:bool=False, symbol:str="XAUUSD"):
        path, _ = market_paths(symbol)
        try:
            with guard:
                now=time.monotonic()
                for key in list(sessions):
                    if now-sessions[key][0]>3600: del sessions[key]
                if len(sessions)>=8: raise ValueError("replay session limit reached")
                enabled = strategies.split(",")
                presets = {name:read_preset(request, name, symbol) for name in enabled} if use_saved else None
                replay=Replay(path,start,end,Config(capital,quantity,spread,slippage,commission),
                              SpikeConfig(min_gap,body,location),mode,wait,reward,enabled,sl_buffer,
                              tp_price=tp_price,sl_price=sl_price,pip_size=pip_size,strategy_settings=presets,
                              chain_pip_size=PIP_SIZES[symbol])
                replay.symbol = symbol
                key=uuid.uuid4().hex
                state=replay.state()
                try:
                    persist(key,replay,state)
                except sqlite3.Error as exc:
                    logger.exception("Could not write replay ledger at %s", ledger_path)
                    raise HTTPException(503,"Replay ledger write failed") from exc
                sessions[key]=(now,replay,operator(request))
                track(key,operator=operator(request),kind="Replay",status="active",mode=mode,clock=state["clock"],open=0,closed=0,pending=0)
                return dict(session=key,**state)
        except ValueError as exc:
            raise HTTPException(400,str(exc))
        except sqlite3.Error as exc:
            logger.exception("Could not read replay market data at %s", path)
            raise HTTPException(503,"Replay market data unavailable") from exc

    @app.post("/research/replay/{key}/step")
    def replay_step(key:str,request:Request,advance_seconds:int=Query(default=0,ge=0,le=120)):
        with guard:
            require_owner(key,request)
            _,replay,owner=sessions[key]
            sessions[key]=(time.monotonic(),replay,owner)
            try:
                state=replay.step(advance_seconds)
                persist(key,replay,state)
                track_replay(key,replay,state,owner)
                return state
            except ValueError as exc: raise HTTPException(400,str(exc))
            except sqlite3.Error:
                sessions.pop(key,None)
                raise HTTPException(503,"Ledger write failed; replay stopped")

    @app.get("/research/replay/{key}/trade/{trade_id}")
    def replay_trade(key:str, trade_id:int,request:Request):
        with guard:
            require_owner(key,request)
            _,replay,owner=sessions[key]
            trade=next((t for t in replay.trades if t["id"]==trade_id),None)
            if trade is None: raise HTTPException(404,"Trade not found")
            start=trade["entry_time"]-120*60
            end=trade["exit_time"]+120*60
            bars=[b for b in replay.bars if start<=b["time"]<=end]
            if len(bars)>1000: bars=bars[:1000]
            events = [dict(event, qualified=trade["strategy"] in event["qualified_strategies"])
                      for event in replay.events if start <= event["third_time"] <= end]
            return dict(candles=bars,events=events,trade=trade)

    @app.post("/research/replay/{key}/action")
    def replay_action(key:str, action:str, strategy:str,request:Request):
        with guard:
            require_owner(key,request)
            _,replay,owner=sessions[key]
            try:
                if action=="close": state=replay.manual_close(strategy)
                elif action=="cancel": state=replay.cancel(strategy)
                else: raise ValueError("invalid action")
                persist(key,replay,state)
                track_replay(key,replay,state,owner)
                sessions[key]=(time.monotonic(),replay,owner)
                return state
            except ValueError as exc: raise HTTPException(400,str(exc))
            except sqlite3.Error:
                sessions.pop(key,None)
                raise HTTPException(503,"Ledger write failed; replay stopped")

    @app.delete("/research/replay/{key}")
    def replay_delete(key:str,request:Request):
        with guard:
            if key in sessions:
                require_owner(key,request)
                sessions.pop(key)
                if key in activity: track(key,status="stopped")
        return {"ok":True}

    @app.get("/research/samples")
    def samples(symbol: str = "XAUUSD"):
        path, _ = market_paths(symbol)
        from contextlib import closing
        try:
            with closing(Store(path,read_only=True).connect()) as db:
                row=db.execute("SELECT min(observed_at),max(observed_at),count(*) FROM price_samples").fetchone()
                return dict(first=row[0],last=row[1],count=row[2])
        except sqlite3.Error:
            return dict(first=None,last=None,count=0)

    @app.get("/research/run")
    def research(request:Request,start:int, end:int|None=None, min_gap:float=0,
                 body:float=.6, location:float=.75, reward:float=2,
                 wait:int=10, capital:float=10000, quantity:float=1,
                 spread:float=0, slippage:float=0, commission:float=0,
                 live:bool=False, strategies:str="immediate,pullback", sl_buffer:float=.01, mode:str="hybrid",
                 tp_price:float|None=None, sl_price:float|None=None, pip_size:float=.01, use_saved:bool=False, symbol:str="XAUUSD"):
        path, _ = market_paths(symbol)
        key=uuid.uuid4().hex
        with guard:
            track(key,operator=operator(request),kind="Backtest",status="active",
                  mode=mode,clock=None,open=0,closed=0,pending=0)
        completed=False
        try:
            # Bound research resource usage; never silently truncate.
            _, latest, _ = Store(path,read_only=True).bounds()
            upper = end if end is not None else latest
            if upper is None or upper-start > 31*86400:
                raise ValueError("Select at most 31 days per dashboard run")
            bars = read_bars(path,start,upper)
            detector = SpikeConfig(min_gap,body,location)
            cfg = Config(capital,quantity,spread,slippage,commission)
            if mode not in ("hybrid","m1"):
                raise ValueError("Backtest source must be hybrid or M1")
            if not bars:
                raise ValueError("no closed candles in selected range")
            with closing(Store(path,read_only=True).connect()) as db:
                samples=covered_samples(db,bars[0].time,bars[-1].time+60) if mode=="hybrid" else {}
            results = []
            scans = {}
            legacy_options = dict(wait=wait, reward=reward, sl_buffer=sl_buffer,
                                  tp_price=tp_price, sl_price=sl_price, pip_size=pip_size)
            enabled = dict.fromkeys(strategies.split(","))
            if PAPER_CHAIN in enabled and mode != "hybrid":
                raise ValueError("Paper Chain requires Hybrid with covered 10-second samples")
            split_report = use_saved or RANGE_BREAKOUT_STRATEGY in enabled or PAPER_CHAIN in enabled
            for strategy in enabled:
                preset = read_preset(request, strategy, symbol) if use_saved else None
                options = dict(legacy_options, pip_size=PIP_SIZES[symbol]) if strategy == PAPER_CHAIN else legacy_options
                result = run_spike(bars,cfg,detector,strategy,liquidate=not live,samples=samples,
                                   strategy_settings={strategy:preset} if preset is not None else None,
                                   **options)
                if strategy == PAPER_CHAIN:
                    events = result["paper_chain"].pop("events")
                    scans[strategy] = dict(candles=len(bars), discontinuities=result["data"]["gaps"], events=events)
                    result["qualified_spikes"] = len(events)
                elif split_report:
                    effective = StrategySettings.model_validate(result["strategy_settings"])
                    config = ({"range_bars":effective.range_bars} if strategy == RANGE_BREAKOUT_STRATEGY
                              else asdict(effective.detector_config()))
                    scans[strategy] = scan_with_detector(bars,effective.signal_detector(strategy),config)
                    result["qualified_spikes"] = scans[strategy]["qualified_spikes"]
                results.append(dict(strategy=strategy, **result))
            if split_report:
                events = combine_strategy_events({name:item["events"] for name,item in scans.items()})
                report = dict(next(iter(scans.values())), config=None, scope="any_strategy",
                              events=events, gaps=len(events),
                              qualified_spikes=sum(item["qualified"] for item in events))
            else:
                report = scan(bars,detector)
            with guard:
                if key in activity: track(key,status="finished",closed=sum(r["metrics"]["trades"] for r in results))
            completed=True
            return dict(symbol=symbol,scan=report,results=results,candles=[asdict(b) for b in bars],live=live)
        except ValueError as exc:
            raise HTTPException(400,str(exc))
        except sqlite3.Error:
            raise HTTPException(503,"Market database unavailable")

        finally:
            if not completed:
                with guard:
                    if key in activity: track(key,status="failed")

    return app
