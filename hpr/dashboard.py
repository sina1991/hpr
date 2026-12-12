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
from fastapi.responses import Response, HTMLResponse, FileResponse, JSONResponse
from .chart_preferences import chart_preferences, valid_preference
from .config import Settings
from .storage import Store
from .backtest.reader import read_bars
from .backtest.spike import SpikeConfig, combine_strategy_events, scan, scan_with_detector
from .backtest.spike_strategy import EntryConfig, SpikeStrategy
from .backtest.engine import Config, run
from dataclasses import asdict

from .backtest.moving_average_pullback import EMA_PERIOD
from .research_guides import chart as research_guide_chart, render_catalog, dashboard_catalog
from .backtest.research_catalog import CATALOG, HISTORY
from .backtest.strategy_pack import PACK, SESSION, VOLUME_STRATEGIES
from .backtest.advanced_patterns import (
    AVERAGE_PERIOD, BOLLINGER_REENTRY, EMA_CHANNEL, PRIOR_DAY_BREAKOUT, PRIOR_DAY_REJECTION,
    SHORT_WINDOWS, TRENDLINE,
)
from .backtest.candle_patterns import COMPRESSION, INSIDE_BAR, OPENING_RANGE, SWING_SWEEP
from .backtest.confirmation_patterns import ATR_PERIOD, DONCHIAN_ATR, DOUBLE_TOP_BOTTOM, OUTSIDE_BAR, STRUCTURE_RETEST
from .strategy_settings import BREAKOUT_RETEST_STRATEGY, FAILED_BREAKOUT_STRATEGY, MOVING_AVERAGE_PULLBACK_STRATEGY, NEXT_OPEN_STRATEGIES, PATTERN_FIELDS, RANGE_STRATEGIES, STRATEGY_FIELDS, StrategySettings, StrategySettingsFile, load_settings, save_settings

logger = logging.getLogger(__name__)

def create_app(path=None, *, root_path="", settings=None, historical=None,
               historical_root="", pipeline_root=None, pipeline_histories=None):
    cfg = settings or Settings.from_env()
    path = path or cfg.db_path
    symbol = historical.symbol if historical else cfg.symbol
    market_label = "EUR/USD" if symbol == "EURUSD" else "Gold/USD"
    pip_size = (.0001 if symbol == "EURUSD" else .01) if historical else cfg.pip_size
    default_fields = {"pip_size": pip_size, "sl_buffer": pip_size}
    if historical and symbol == "EURUSD":
        default_fields["tick_size"] = .00001
    defaults = StrategySettings(**default_fields)
    live_path = path if historical else (os.environ.get("HPR_LIVE_DB_PATH") or path)
    app = FastAPI(title="HPR Research", docs_url=None, redoc_url=None)

    def render_page(name):
        page = (Path(__file__).parent / name).read_text(encoding="utf-8")
        base = escape(root_path.rstrip("/") + "/", quote=True)
        return (page.replace('<base href="/">', f'<base href="{base}">', 1)
                .replace('@HPR_SYMBOL@', symbol).replace('@HPR_MARKET@', market_label))

    @app.get("/", response_class=HTMLResponse)
    def home():
        page = dashboard_catalog(render_page("dashboard.html"))
        if historical:
            from .historical_ui import historical_page
            page = historical_page(page, historical, historical_root)
        return page

    @app.get("/research/strategy-guides", response_class=HTMLResponse)
    def research_strategy_guides():
        return render_catalog(base_path=root_path.rstrip("/") + "/")

    @app.get("/research/strategy-guides/{kind}.svg")
    def research_strategy_guide_chart(kind: str):
        if kind not in CATALOG:
            raise HTTPException(404)
        return Response(research_guide_chart(kind), media_type="image/svg+xml")

    @app.get("/research/assets/{name}")
    def asset(name: str):
        if name not in {f"{key.replace('_', '-')}.png" for key in PACK} and name not in {"dashboard.css", "research.js", "workspace.js", "live-chart.js", "replay.js", "chart-core.js", "activity.js", "chart-preferences.js", "historical.js", "optimization.js", "optimization-report.js", "optimization-best.js", "optimization-advanced.js",
                        "immediate.png", "pullback.png", "immediate-pip-sl.png", "range-breakout.png", "breakout-retest.png", "failed-breakout.png", "inside-bar-breakout.png", "swing-sweep-reversal.png", "opening-range-breakout.png", "compression-breakout.png", "double-top-bottom.png", "donchian-atr-breakout.png", "outside-bar-reversal.png", "structure-retest.png", "second-pullback-breakout.png", "three-bar-reversal.png", "vwap-reclaim.png", "prior-day-breakout.png", "prior-day-rejection.png", "ema-channel-breakout.png", "bollinger-reentry.png", "trendline-breakout.png", "flag-breakout.png", "failed-outside-breakout.png", "moving-average-pullback.png"}:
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
    def status():
        try:
            lo, hi, count = Store(path,read_only=True).bounds()
            return dict(first=lo,last=hi,count=count)
        except sqlite3.Error:
            raise HTTPException(503,"Market database unavailable")

    @app.get("/research/chart")
    def live_chart(request: Request, limit: int = 240, min_gap: float = 0, body: float = .6,
                   location: float = .75, strategy: str | None = None):
        try:
            if not 30 <= limit <= 1000:
                raise ValueError("limit must be 30..1000")
            from .backtest.engine import Candle
            from .backtest.spike import SpikeDetector
            store = Store(live_path, read_only=True)
            preset = read_preset(request, strategy) if strategy else None
            lookback = preset.range_bars if strategy in RANGE_STRATEGIES else 2
            if strategy == BREAKOUT_RETEST_STRATEGY:
                lookback += preset.retest_bars + 1
            elif strategy == FAILED_BREAKOUT_STRATEGY:
                lookback += preset.failure_bars + 1
            elif strategy == MOVING_AVERAGE_PULLBACK_STRATEGY:
                lookback = 5 * EMA_PERIOD + 2
            elif strategy == INSIDE_BAR:
                lookback = preset.inside_wait_bars + 2
            elif strategy == SWING_SWEEP:
                lookback = preset.swing_max_age + 3
            elif strategy == OPENING_RANGE:
                lookback = 1440
            elif strategy == COMPRESSION:
                lookback = 4
            elif strategy == DOUBLE_TOP_BOTTOM:
                lookback = 2 * preset.double_window_bars + 3
            elif strategy == DONCHIAN_ATR:
                lookback = max(preset.donchian_bars, ATR_PERIOD + 1) + 1
            elif strategy == OUTSIDE_BAR:
                lookback = 4
            elif strategy == STRUCTURE_RETEST:
                lookback = preset.swing_max_age + preset.retest_bars + 3
            elif strategy in SHORT_WINDOWS:
                lookback = SHORT_WINDOWS[strategy][0]
            elif strategy in VOLUME_STRATEGIES:
                lookback = 1440
            elif strategy in (PRIOR_DAY_BREAKOUT, PRIOR_DAY_REJECTION):
                lookback = 2880
            elif strategy == EMA_CHANNEL:
                lookback = 5 * AVERAGE_PERIOD + 2
            elif strategy == BOLLINGER_REENTRY:
                lookback = AVERAGE_PERIOD + 2
            elif strategy == TRENDLINE:
                lookback = preset.swing_max_age + 3
            elif strategy in CATALOG:
                lookback = HISTORY + 6
            elif strategy in PACK:
                lookback = 2880 if PACK[strategy][0] in SESSION else 150
                if strategy in VOLUME_STRATEGIES:
                    lookback = 1440
            rows = store.candles(limit=limit + lookback, include_open=True)
            detector = preset.signal_detector(strategy) if preset else SpikeDetector(SpikeConfig(min_gap, body, location))
            events = []
            for row in rows:
                if not row["is_open"]:
                    event = detector.on_bar(Candle(
                        *(row[key] for key in ("time", "open", "high", "low", "close")),
                        tick_volume=row["tick_volume"] if strategy in VOLUME_STRATEGIES else None,
                    ))
                    if event:
                        events.append(asdict(event))
            visible = rows[-limit:]
            result = {"candles": visible, "events": events, "strategy": strategy, "collector": {
                "last_success": store.status().get("last_success")}}
            if strategy in VOLUME_STRATEGIES:
                result["vwap"] = detector.coverage()
            return result
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        except sqlite3.Error:
            raise HTTPException(503, "Market database unavailable")

    from .backtest.replay import Replay, run_spike, covered_samples
    sessions = {}
    guard = threading.Lock()
    ledger_dir = Path(path).parent if historical else Path(os.environ.get("HPR_REPLAY_LEDGER_DIR") or Path(path).parent)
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

    @app.get("/research/chart-preferences")
    def get_chart_preferences(request: Request):
        account = account_id(request)
        try:
            values = chart_preferences(chart_preferences_path, account)
        except (sqlite3.Error, ValueError, AttributeError) as exc:
            logger.exception("Could not read chart preferences")
            raise HTTPException(503, "Chart settings unavailable") from exc
        return JSONResponse({"profile": account, "name": account_name(request), "settings": values}, headers={"Cache-Control": "no-store"})

    @app.patch("/research/chart-preferences")
    def update_chart_preferences(request: Request, values: dict):
        account = account_id(request)
        if request.headers.get("x-hpr-profile") != account:
            raise HTTPException(409, "Chart settings belong to a different active session")
        if not values or any(not valid_preference(name, value) for name, value in values.items()):
            raise HTTPException(422, "Invalid chart settings")
        try:
            settings = chart_preferences(chart_preferences_path, account, values)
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

    def read_preset(request, strategy):
        if strategy not in STRATEGY_FIELDS:
            raise HTTPException(404, "Unknown strategy")
        try:
            return load_settings(preset_directory(request), strategy, defaults=defaults)
        except (OSError, ValueError) as exc:
            logger.exception("Could not read settings for %s", strategy)
            raise HTTPException(503, "Saved strategy settings unavailable") from exc

    @app.get("/research/strategy-settings/{strategy}")
    def strategy_preset(request: Request, strategy: str):
        settings = read_preset(request, strategy)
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
    def export_strategy_preset(request: Request, strategy: str):
        settings = read_preset(request, strategy).model_dump(include=STRATEGY_FIELDS[strategy])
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
    def update_strategy_preset(request: Request, strategy: str, values: StrategySettings):
        validate_preset(strategy, values)
        profile = request.headers.get("x-hpr-profile")
        if (require_account or profile or account_name(request)) and profile != account_id(request):
            raise HTTPException(409, "Settings belong to a different active session")
        try:
            save_settings(preset_directory(request), strategy, values)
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
                     spread:float=0, slippage:float=0, commission:float=0, strategies:str="immediate,pullback", sl_buffer:float=cfg.pip_size,
                     tp_price:float|None=None, sl_price:float|None=None, pip_size:float=cfg.pip_size, use_saved:bool=False):
        try:
            if historical and mode != "m1":
                raise ValueError("Historical replay requires M1")
            with guard:
                now=time.monotonic()
                for key in list(sessions):
                    if now-sessions[key][0]>3600: del sessions[key]
                if len(sessions)>=8: raise ValueError("replay session limit reached")
                enabled = strategies.split(",")
                presets = {name:read_preset(request, name) for name in enabled} if use_saved else None
                replay=Replay(path,start,end,Config(capital,quantity,spread,slippage,commission),
                              SpikeConfig(min_gap,body,location),mode,wait,reward,enabled,sl_buffer,
                              tp_price=tp_price,sl_price=sl_price,pip_size=pip_size,strategy_settings=presets)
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
    def samples():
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
                 live:bool=False, strategies:str="immediate,pullback", sl_buffer:float=pip_size, mode:str|None=None,
                 tp_price:float|None=None, sl_price:float|None=None, pip_size:float=pip_size, use_saved:bool=False):
        mode = mode if mode is not None else ("m1" if historical else "hybrid")
        key=uuid.uuid4().hex
        with guard:
            track(key,operator=operator(request),kind="Backtest",status="active",
                  mode=mode,clock=None,open=0,closed=0,pending=0)
        completed=False
        historical_slot = False
        try:
            if historical:
                from .historical import BACKTEST_SLOT
                if live or mode != "m1":
                    raise ValueError("Historical backtest requires closed M1 candles")
                if len(set(strategies.split(","))) > 4:
                    raise ValueError("Select up to four strategies for detailed results, or use Compare All for the ranking")
                historical_slot = BACKTEST_SLOT.acquire(blocking=False)
                if not historical_slot:
                    raise HTTPException(409, "Another historical backtest is running")
            # Bound research resource usage; never silently truncate.
            _, latest, _ = Store(path,read_only=True).bounds()
            upper = end if end is not None else latest
            max_days = 93 if historical else 31
            if upper is None or upper-start > max_days*86400:
                raise ValueError(f"Select at most {max_days} days per dashboard run")
            enabled = dict.fromkeys(strategies.split(","))
            bars = read_bars(path, start, upper, include_volume=bool(VOLUME_STRATEGIES.intersection(enabled)))
            detector = SpikeConfig(min_gap,body,location)
            execution = Config(capital,quantity,spread,slippage,commission)
            if mode not in ("hybrid","m1"):
                raise ValueError("Backtest source must be hybrid or M1")
            if not bars:
                raise ValueError("no closed candles in selected range")
            if historical and VOLUME_STRATEGIES.intersection(enabled) and not any(b.tick_volume is not None for b in bars):
                raise ValueError("This strategy requires verified tick volume; choose a different strategy or a CSV with tick_volume")
            with closing(Store(path,read_only=True).connect()) as db:
                samples=covered_samples(db,bars[0].time,bars[-1].time+60) if mode=="hybrid" else {}
            results = []
            scans = {}
            legacy_options = dict(wait=wait, reward=reward, sl_buffer=sl_buffer,
                                  tp_price=tp_price, sl_price=sl_price, pip_size=pip_size)
            split_report = use_saved or bool(NEXT_OPEN_STRATEGIES.intersection(enabled))
            for strategy in enabled:
                preset = read_preset(request, strategy) if use_saved else None
                result = run_spike(bars,execution,detector,strategy,liquidate=not live,samples=samples,
                                   strategy_settings={strategy:preset} if preset is not None else None,
                                   **legacy_options)
                if split_report:
                    effective = StrategySettings.model_validate(result["strategy_settings"])
                    if strategy == MOVING_AVERAGE_PULLBACK_STRATEGY:
                        config = {"ema_period": EMA_PERIOD}
                    elif strategy in PATTERN_FIELDS:
                        config = effective.model_dump(include=PATTERN_FIELDS[strategy])
                    elif strategy in RANGE_STRATEGIES:
                        config = effective.model_dump(include={"range_bars", "retest_bars", "failure_bars"} & STRATEGY_FIELDS[strategy])
                    else:
                        config = asdict(effective.detector_config())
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
            report["symbol"] = symbol
            candles = [asdict(bar) for bar in bars]
            if historical:
                for candle in candles:
                    candle.pop("tick_volume", None)
            response = dict(scan=report,results=results,candles=candles,live=live)
            if historical:
                response["historical"] = dict(symbol=historical.symbol, source=historical.source, period="M1", requested_start=start, requested_end=upper)
            return response
        except ValueError as exc:
            raise HTTPException(400,str(exc))
        except sqlite3.Error:
            raise HTTPException(503,"Market database unavailable")

        finally:
            if historical_slot:
                BACKTEST_SLOT.release()
            if not completed:
                with guard:
                    if key in activity: track(key,status="failed")

    if historical:
        from .historical import BACKTEST_SLOT, MAX_DAYS, MAX_UPLOAD
        from starlette.concurrency import run_in_threadpool

        def historical_account(request):
            return account_id(request) if require_account or account_name(request) else "local"
        from .optimization_jobs import register
        register(app, historical, historical_account, render_page)
        if pipeline_root is not None:
            from .research_pipeline.api import register as register_pipeline
            register_pipeline(app, pipeline_root, historical_account, render_page, pipeline_histories)

        @app.get("/historical/status")
        def historical_status():
            return historical.info()

        @app.post("/historical/download")
        def historical_download(request: Request, months: int = 3, resume: bool = False):
            historical_account(request)
            try:
                return historical.start_download(months, resume=resume)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

        @app.post("/historical/import")
        async def historical_import(request: Request):
            historical_account(request)
            if request.headers.get("content-type") != "text/csv":
                raise HTTPException(415, "CSV content required")
            payload = bytearray()
            async for chunk in request.stream():
                payload.extend(chunk)
                if len(payload) > MAX_UPLOAD:
                    raise HTTPException(413, "CSV limit is 16 MiB")
            try:
                return await run_in_threadpool(historical.import_csv, bytes(payload))
            except (ValueError, UnicodeError) as exc:
                raise HTTPException(400, str(exc)) from exc

        comparison = {}

        @app.get("/historical/compare")
        def historical_comparison(request: Request):
            owner = historical_account(request)
            with guard:
                return dict(comparison.get(owner, {"status": "idle"}))

        def compare_worker(bars, presets, owner):
            def update(**values):
                with guard:
                    comparison[owner].update(values)

            rows = []
            try:
                has_volume = any(bar.tick_volume is not None for bar in bars)
                for name, preset in presets.items():
                    if name in VOLUME_STRATEGIES and not has_volume:
                        row = {"strategy": name, "status": "skipped", "reason": "Tick volume unavailable"}
                    else:
                        try:
                            result = run_spike(bars, preset.execution_config(), preset.detector_config(), name,
                                               strategy_settings={name: preset})
                            row = {"strategy": name, "status": "finished", "metrics": result["metrics"],
                                   "data": result["data"], "settings": result["strategy_settings"]}
                            del result
                        except ValueError as exc:
                            row = {"strategy": name, "status": "failed", "reason": str(exc)}
                    rows.append(row)
                    update(done=len(rows))
                rows.sort(key=lambda row: (row["status"] != "finished", -row.get("metrics", {}).get("net_profit", 0)))
                update(status="finished", rows=rows)
            except Exception:
                logger.exception("Historical comparison failed")
                update(status="failed", rows=rows, error="Comparison failed; see service log")
            finally:
                BACKTEST_SLOT.release()

        @app.post("/historical/compare")
        def compare_historical(request: Request, start: int, end: int):
            owner = historical_account(request)
            if end < start or end-start > MAX_DAYS*86400:
                raise HTTPException(400, "Select at most 93 days")
            if not BACKTEST_SLOT.acquire(blocking=False):
                raise HTTPException(409, "Another historical backtest is running")
            try:
                bars = read_bars(path, start, end, include_volume=True)
                if not bars:
                    raise HTTPException(400, "No closed candles in the selected range")
                presets = {name: read_preset(request, name) for name in STRATEGY_FIELDS}
                with guard:
                    comparison.pop(owner, None)
                    if len(comparison) >= 16:
                        comparison.pop(next(iter(comparison)))
                    comparison[owner] = dict(status="running", done=0, total=len(presets),
                                             symbol=historical.symbol, source=historical.source, start=start, end=end,
                                             first=bars[0].time, last=bars[-1].time, count=len(bars), period="M1")
                threading.Thread(target=compare_worker, args=(bars, presets, owner), daemon=True).start()
            except (ValueError, sqlite3.Error) as exc:
                BACKTEST_SLOT.release()
                raise HTTPException(400, str(exc)) from exc
            except Exception:
                BACKTEST_SLOT.release()
                raise
            return {"status": "running", "total": len(presets)}

    return app
