"""Persistent, account-isolated optimization jobs for the historical dashboard."""
from contextlib import contextmanager, closing
from datetime import datetime, timedelta, timezone
import json
import logging
import sqlite3
import threading
import uuid

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse
from .backtest.reader import read_bars
from .backtest.optimization import OptimizationConfig, VERSION, candidates, qualify, evaluate, snapshot
from .historical import BACKTEST_SLOT, day_stamp

logger = logging.getLogger(__name__)


class OptimizationJobs:
    def __init__(self, history):
        self.history = history
        self.path = history.path.parent / "optimization.sqlite3"
        self.lock = threading.Lock()
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS jobs (
                  id TEXT PRIMARY KEY, owner TEXT NOT NULL, config TEXT NOT NULL,
                  data TEXT NOT NULL, version INTEGER NOT NULL, status TEXT NOT NULL,
                  total INTEGER NOT NULL, done INTEGER NOT NULL DEFAULT 0, error TEXT);
                CREATE TABLE IF NOT EXISTS results (
                  job TEXT NOT NULL, scenario INTEGER NOT NULL, payload TEXT NOT NULL,
                  profit REAL NOT NULL, PRIMARY KEY(job,scenario));
                CREATE INDEX IF NOT EXISTS ranked ON results(job,profit DESC,scenario);
            """)
            db.execute("UPDATE jobs SET status='paused' WHERE status IN ('running','pausing')")
            db.execute("UPDATE jobs SET status='stopped' WHERE status='stopping'")

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path, timeout=30)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def defaults(self):
        from .historical import history_range
        info = self.history.info()
        today = (datetime.fromtimestamp(info["last"], timezone.utc).date()+timedelta(days=1)
                 if info["last"] is not None else datetime.now(timezone.utc).date())
        start,end = history_range(3,today)
        return OptimizationConfig(start=max(0,day_stamp(start)),end=day_stamp(end)-60,
                                  pip_size=.01 if self.history.symbol=="XAUUSD" else .0001,
                                  tick_size=.001 if self.history.symbol=="XAUUSD" else .00001).model_dump()

    def row(self, owner, job=None):
        with self.db() as db:
            row = db.execute("SELECT * FROM jobs WHERE owner=? AND id=?" if job else
                             "SELECT * FROM jobs WHERE owner=? ORDER BY rowid DESC LIMIT 1",
                             (owner,job) if job else (owner,)).fetchone()
        if job and not row:
            raise HTTPException(404,"Optimization not found")
        if not row:
            return dict(status="idle")
        result = dict(row)
        result.pop("owner")
        result["config"] = json.loads(result["config"])
        result["data"] = json.loads(result["data"])
        return result

    def load(self, config):
        bars = read_bars(self.history.path,config.start,config.end)
        if not bars:
            raise HTTPException(400,"No closed candles in selected UTC range")
        data = snapshot(bars)
        data.update(symbol=self.history.symbol,source=self.history.source,period="M1",
                    requested_start=config.start,requested_end=config.end)
        return bars,data

    def start(self, owner, config):
        with self.lock:
            if not BACKTEST_SLOT.acquire(blocking=False):
                raise HTTPException(409,"Another historical backtest is running")
            try:
                bars,data = self.load(config)
                job = uuid.uuid4().hex
                with self.db() as db:
                    db.execute("INSERT INTO jobs(id,owner,config,data,version,status,total) VALUES(?,?,?,?,?,?,?)",
                               (job,owner,config.model_dump_json(),json.dumps(data),VERSION,"running",config.total))
                self.launch(job,bars,config,0)
            except Exception:
                BACKTEST_SLOT.release()
                raise
        return self.row(owner,job)

    def launch(self, job, bars, config, done):
        threading.Thread(target=self.worker,args=(job,bars,config,done),daemon=True).start()

    def worker(self, job, bars, config, done):
        last_window = None
        last_filter = None
        try:
            for index,scenario in enumerate(config.scenarios(),1):
                if index <= done:
                    continue
                with self.db() as db:
                    status = db.execute("SELECT status FROM jobs WHERE id=?",(job,)).fetchone()[0]
                    if status in ("pausing","stopping"):
                        db.execute("UPDATE jobs SET status=? WHERE id=?",("paused" if status=="pausing" else "stopped",job))
                        return
                if scenario["range_bars"] != last_window:
                    last_window = scenario["range_bars"]
                    rows = candidates(bars,last_window,config.pip_size)
                key = tuple(v for k,v in scenario.items() if k!="rr")
                if key != last_filter:
                    signals = qualify(rows,config,scenario)
                    last_filter = key
                result = evaluate(bars,config,scenario,signals)
                with self.db() as db:
                    db.execute("INSERT INTO results VALUES(?,?,?,?)",(job,index,json.dumps(result),result["metrics"]["net_profit"]))
                    db.execute("UPDATE jobs SET done=? WHERE id=?",(index,job))
            with self.db() as db:
                db.execute("UPDATE jobs SET status='finished' WHERE id=?",(job,))
        except Exception:
            logger.exception("Optimization failed")
            with self.db() as db:
                db.execute("UPDATE jobs SET status='failed',error=? WHERE id=?",("See service log",job))
        finally:
            BACKTEST_SLOT.release()

    def action(self, owner, job, action):
        with self.lock:
            row = self.row(owner,job)
            status = row["status"]
            if action == "resume":
                if status != "paused" or row["version"] != VERSION:
                    raise HTTPException(409,"Job cannot be resumed")
                if not BACKTEST_SLOT.acquire(blocking=False):
                    raise HTTPException(409,"Another historical backtest is running")
                try:
                    config = OptimizationConfig.model_validate(row["config"])
                    bars,data = self.load(config)
                    if data != row["data"]:
                        raise HTTPException(409,"Historical snapshot changed")
                    with self.db() as db:
                        db.execute("UPDATE jobs SET status='running' WHERE id=?",(job,))
                    self.launch(job,bars,config,row["done"])
                except Exception:
                    BACKTEST_SLOT.release()
                    raise
            else:
                with self.db() as db:
                    if action == "pause":
                        changed = db.execute("UPDATE jobs SET status='pausing' WHERE id=? AND status='running'",(job,)).rowcount
                    else:
                        changed = db.execute("UPDATE jobs SET status=CASE WHEN status='paused' THEN 'stopped' ELSE 'stopping' END WHERE id=? AND status IN ('running','pausing','paused')",(job,)).rowcount
                    if not changed:
                        raise HTTPException(409,"Action unavailable")
        return self.row(owner,job)

    def results(self,owner,job,offset=0,limit=100,sort="profit"):
        self.row(owner,job)
        with self.db() as db:
            order = {"profit":"profit DESC","drawdown":"json_extract(payload,'$.metrics.max_drawdown') ASC",
                     "win_rate":"json_extract(payload,'$.metrics.win_rate') DESC","trades":"json_extract(payload,'$.metrics.trades') DESC"}[sort]
            rows = db.execute(f"SELECT scenario,payload FROM results WHERE job=? ORDER BY {order},scenario LIMIT ? OFFSET ?",(job,limit,offset)).fetchall()
        return [dict(id=row["scenario"],**json.loads(row["payload"])) for row in rows]

    def detail(self,owner,job,scenario):
        row = self.row(owner,job)
        with self.db() as db:
            saved = db.execute("SELECT payload FROM results WHERE job=? AND scenario=?",(job,scenario)).fetchone()
        if not saved:
            raise HTTPException(404,"Result not found")
        if row["version"] != VERSION:
            raise HTTPException(409,"Result uses a different engine version")
        if not BACKTEST_SLOT.acquire(blocking=False):
            raise HTTPException(409,"Pause or finish running backtests before inspecting trades")
        try:
            config = OptimizationConfig.model_validate(row["config"])
            bars,data = self.load(config)
            if data != row["data"]:
                raise HTTPException(409,"Historical snapshot changed")
            params = json.loads(saved["payload"])["parameters"]
            signals = qualify(candidates(bars,params["range_bars"],config.pip_size),config,params)
            return evaluate(bars,config,params,signals,detail=True)
        finally:
            BACKTEST_SLOT.release()


def register(app,history,account,render_page):
    from typing import Literal
    from fastapi import Query
    jobs = OptimizationJobs(history)

    @app.get("/historical/optimization",response_class=HTMLResponse)
    def page(request: Request):
        account(request)
        return render_page("optimization.html")

    @app.get("/historical/optimization/status")
    def status(request: Request,job: str|None=None):
        return dict(job=jobs.row(account(request),job),defaults=jobs.defaults(),dataset=history.info())

    @app.post("/historical/optimization/start")
    def start(request: Request,config: OptimizationConfig):
        return jobs.start(account(request),config)

    @app.post("/historical/optimization/{job}/{action}")
    def action(request: Request,job: str,action: Literal["pause","resume","stop"]):
        return jobs.action(account(request),job,action)

    @app.get("/historical/optimization/{job}/results")
    def results(request: Request,job: str,offset: int=Query(0,ge=0),limit: int=Query(100,ge=1,le=5000),
                sort: Literal["profit","drawdown","win_rate","trades"]="profit"):
        return jobs.results(account(request),job,offset,limit,sort)

    @app.get("/historical/optimization/{job}/result/{scenario}")
    def detail(request: Request,job: str,scenario: int):
        return jobs.detail(account(request),job,scenario)
