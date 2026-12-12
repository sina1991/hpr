"""Persistent, account-isolated optimization jobs for the historical dashboard."""
from contextlib import contextmanager, closing
from datetime import datetime, timedelta, timezone
from bisect import bisect_left
from dataclasses import asdict
import json
import logging
import sqlite3
import threading
import uuid

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, Field
from .backtest.scenario_ranking import RankingFilters, rank_scenarios
from .backtest.reader import read_bars
from .backtest.optimization import OptimizationConfig, VERSION, MAX_SCENARIOS, candidates, qualify, evaluate, snapshot
from .historical import BACKTEST_SLOT, day_stamp

logger = logging.getLogger(__name__)

class FinalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: int = Field(ge=1)
    advanced_run: str | None = Field(default=None, max_length=32)
    costs: tuple[float, float, float] | None = None
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    filters: RankingFilters = Field(default_factory=RankingFilters)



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
                CREATE TABLE IF NOT EXISTS final_validation (
                  job TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS validation_results (
                  job TEXT NOT NULL, scenario INTEGER NOT NULL, rank INTEGER NOT NULL,
                  payload TEXT NOT NULL, PRIMARY KEY(job,scenario));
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
                                  sizing_modes=["initial_risk","equity_risk"],
                                  contract_size=100 if self.history.symbol=="XAUUSD" else 100000,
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
        if result["config"].get("validation_start") is not None:
            with self.db() as db:
                eligible = db.execute("SELECT COUNT(*) FROM results WHERE job=? AND json_extract(payload,'$.metrics.trades')>=?",
                    (result["id"],result["config"]["validation_min_trades"])).fetchone()[0]
                result["validation_done"] = db.execute("SELECT COUNT(*) FROM validation_results WHERE job=?",(result["id"],)).fetchone()[0]
            result["validation_total"] = min(eligible,result["config"]["validation_top"]) if result["done"]==result["total"] else None
            if result["validation_done"] and result["status"] == "finished":
                result["validation_total"] = max(result["validation_total"] or 0, result["validation_done"])
        return result

    def load(self, config):
        bars = read_bars(self.history.path,config.start,config.end)
        if not bars:
            raise HTTPException(400,"No closed candles in selected UTC range")
        data = snapshot(bars)
        data.update(symbol=self.history.symbol,source=self.history.source,period="M1",
                    requested_start=config.start,requested_end=config.end)
        if config.validation_start is not None:
            train,validation = self.split(bars,config)
            if not train or not validation:
                raise HTTPException(400,"Both training and validation intervals require closed candles")
            data["training"] = snapshot(train)
            data["validation"] = snapshot(validation)
        return bars,data

    @staticmethod
    def split(bars,config):
        if config.validation_start is None:
            return bars,[]
        index = bisect_left([b.time for b in bars],config.validation_start)
        return bars[:index],bars[index:]

    def checkpoint(self,job):
        with self.db() as db:
            status = db.execute("SELECT status FROM jobs WHERE id=?",(job,)).fetchone()[0]
            if status in ("pausing","stopping"):
                db.execute("UPDATE jobs SET status=? WHERE id=?",("paused" if status=="pausing" else "stopped",job))
                return False
        return True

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
            bars,validation = self.split(bars,config)
            for index,scenario in enumerate(config.scenarios(),1):
                if index <= done:
                    continue
                if not self.checkpoint(job):
                    return
                if scenario["range_bars"] != last_window:
                    last_window = scenario["range_bars"]
                    rows = candidates(bars,last_window,config.pip_size)
                key = tuple(scenario[k] for k in ("range_bars","max_range_pips","breakout_pips","body_ratio"))
                if key != last_filter:
                    signals = qualify(rows,config,scenario)
                    last_filter = key
                result = evaluate(bars,config,scenario,signals)
                with self.db() as db:
                    db.execute("INSERT INTO results VALUES(?,?,?,?)",(job,index,json.dumps(result),result["metrics"]["net_profit"]))
                    db.execute("UPDATE jobs SET done=? WHERE id=?",(index,job))
            if validation:
                # Selection is derived only from the completed training results.
                with self.db() as db:
                    selected = db.execute("""SELECT scenario,payload FROM results WHERE job=?
                        AND json_extract(payload,'$.metrics.trades')>=?
                        ORDER BY profit DESC,scenario LIMIT ?""",
                        (job,config.validation_min_trades,config.validation_top)).fetchall()
                    completed = {r[0] for r in db.execute("SELECT scenario FROM validation_results WHERE job=?",(job,))}
                cache = {}
                for rank,record in enumerate(selected,1):
                    if record["scenario"] in completed:
                        continue
                    if not self.checkpoint(job):
                        return
                    scenario = json.loads(record["payload"])["parameters"]
                    n = scenario["range_bars"]
                    if n not in cache:
                        cache[n] = candidates(validation,n,config.pip_size)
                    result = evaluate(validation,config,scenario,qualify(cache[n],config,scenario))
                    with self.db() as db:
                        db.execute("INSERT INTO validation_results VALUES(?,?,?,?)",
                                   (job,record["scenario"],rank,json.dumps(result)))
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
                if status != "paused" or row["version"] not in (1, VERSION):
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

    def validation(self,owner,job):
        self.row(owner,job)
        with self.db() as db:
            rows = db.execute("""SELECT v.scenario,v.rank,v.payload,r.payload AS training
                FROM validation_results v JOIN results r ON r.job=v.job AND r.scenario=v.scenario
                WHERE v.job=? ORDER BY v.rank""",(job,)).fetchall()
        return [dict(id=r["scenario"],rank=r["rank"],training=json.loads(r["training"]),
                     validation=json.loads(r["payload"])) for r in rows]

    def ranking(self,owner,job,filters):
        row=self.row(owner,job)
        if row["status"]!="finished":
            raise HTTPException(409,"Finish the full optimization before ranking")
        return rank_scenarios(self.results(owner,job,0,MAX_SCENARIOS),self.validation(owner,job),filters)

    def final_result(self,owner,job):
        self.row(owner,job)
        with self.db() as db:
            saved=db.execute("SELECT payload FROM final_validation WHERE job=?",(job,)).fetchone()
        return json.loads(saved["payload"]) if saved else None

    def final_test(self,owner,job,request):
        with self.lock:
            row=self.row(owner,job)
            if self.final_result(owner,job) is not None:
                raise HTTPException(409,"Final validation is locked for this job")
            if row["status"]!="finished" or row["version"] not in (1,VERSION):
                raise HTTPException(409,"Finish a compatible optimization first")
            if request.start<=row["config"]["end"] or request.end<request.start or request.start%60 or request.end%60 or request.end-request.start>=32*86400:
                raise HTTPException(400,"Final interval must be strictly after selection, aligned to M1, at most 32 days")
            if request.advanced_run:
                with self.db() as db:
                    saved_run = db.execute(
                        "SELECT spec,report FROM advanced_runs WHERE job=? AND id=? AND status='finished'",
                        (job, request.advanced_run)).fetchone()
                    saved_training = db.execute(
                        "SELECT payload FROM results WHERE job=? AND scenario=?", (job,request.scenario)).fetchone()
                if not saved_run or not saved_training:
                    raise HTTPException(400,"Select a completed Advanced Selection scenario")
                advanced = json.loads(saved_run["report"])
                costs = request.costs if request.costs is not None else tuple(advanced["baseline"])
                oos = next((r["metrics"] for r in advanced["results"]
                            if r["id"] == request.scenario and tuple(r["costs"]) == costs), None)
                if oos is None:
                    raise HTTPException(400,"Selected scenario and costs require completed OOS")
                selected = dict(**json.loads(saved_training["payload"]), score=None, oos=oos)
                provenance = dict(advanced_run=request.advanced_run, costs=costs,
                                  selection_spec=json.loads(saved_run["spec"]))
            else:
                if request.costs is not None:
                    raise HTTPException(400,"Custom holdout costs require an Advanced Selection run")
                ranking=self.ranking(owner,job,request.filters)
                selected=next((r for r in ranking["rows"] if r["id"]==request.scenario),None)
                if selected is None:
                    raise HTTPException(400,"Select an eligible ranked scenario")
                provenance = {}
            if not BACKTEST_SLOT.acquire(blocking=False):
                raise HTTPException(409,"Another historical backtest is running")
            try:
                config=OptimizationConfig.model_validate(row["config"])
                _,data=self.load(config)
                if data!=row["data"]:
                    raise HTTPException(409,"Original historical snapshot changed")
                if request.end >= day_stamp(datetime.now(timezone.utc).date()):
                    raise HTTPException(400,"Final interval must contain only completed UTC days")
                bars=read_bars(self.history.path,request.start,request.end)
                # Refuse an unavailable or obviously partial interval. Weekends may
                # leave boundary gaps; expose actual coverage and require endpoints
                # within three calendar days of the requested bounds.
                if not bars or bars[0].time-request.start>3*86400 or request.end-bars[-1].time>3*86400:
                    raise HTTPException(400,"Final data unavailable or incomplete; download the requested dates first")
                if provenance:
                    config = config.model_copy(update=dict(zip(("spread","slippage","commission"), costs)))
                params=selected["parameters"]
                result=evaluate(bars,config,params,qualify(candidates(bars,params["range_bars"],config.pip_size),config,params),detail=True)
                payload=dict(**provenance,scenario=request.scenario,filters=None if provenance else request.filters.model_dump(),score=selected["score"],
                    selection_training=selected["metrics"],selection_oos=selected["oos"],parameters=params,
                    start=request.start,end=request.end,data=snapshot(bars),version=VERSION,result=result,
                    warning="Final holdout used once for this job; choosing another scenario after observing it invalidates independence.")
                with self.db() as db:
                    db.execute("INSERT INTO final_validation VALUES(?,?)",(job,json.dumps(payload)))
                return payload
            finally:
                BACKTEST_SLOT.release()

    def detail(self,owner,job,scenario,phase="training",center=None,limit=120):
        row = self.row(owner,job)
        with self.db() as db:
            table = "validation_results" if phase=="validation" else "results"
            saved = db.execute(f"SELECT payload FROM {table} WHERE job=? AND scenario=?",(job,scenario)).fetchone()
        if not saved:
            raise HTTPException(404,"Result not found")
        if row["version"] not in (1, VERSION):
            raise HTTPException(409,"Result uses a different engine version")
        if not BACKTEST_SLOT.acquire(blocking=False):
            raise HTTPException(409,"Pause or finish running backtests before inspecting trades")
        try:
            config = OptimizationConfig.model_validate(row["config"])
            bars,data = self.load(config)
            if data != row["data"]:
                raise HTTPException(409,"Historical snapshot changed")
            training,validation = self.split(bars,config)
            bars = validation if phase=="validation" else training
            if center is not None:
                times = [b.time for b in bars]
                index = bisect_left(times,center)
                first = max(0,min(index-limit//2,len(bars)-limit))
                return dict(candles=[asdict(b) for b in bars[first:first+limit]],
                            first=bars[0].time,last=bars[-1].time,phase=phase)
            params = json.loads(saved["payload"])["parameters"]
            signals = qualify(candidates(bars,params["range_bars"],config.pip_size),config,params)
            return evaluate(bars,config,params,signals,detail=True)
        finally:
            BACKTEST_SLOT.release()


def register(app,history,account,render_page):
    from typing import Literal
    from fastapi import Query
    jobs = OptimizationJobs(history)
    from .advanced_jobs import register_advanced
    register_advanced(app, jobs, account)

    @app.get("/historical/optimization",response_class=HTMLResponse)
    def page(request: Request):
        account(request)
        return render_page("optimization.html")

    @app.get("/historical/workflow/{stage}", response_class=HTMLResponse)
    def workflow(request: Request, stage: Literal["advanced","final","reports"]):
        account(request)
        titles = {"advanced": "Advanced Scenario Selection", "final": "Final Validation", "reports": "Reports"}
        page = render_page("optimization.html").replace('<body data-stage="optimization">', f'<body data-stage="{stage}">', 1)
        return page.replace("Range Breakout Optimization</", titles[stage] + "</")

    @app.get("/historical/workflow/{stage}/jobs")
    def workflow_jobs(request: Request, stage: Literal["advanced","final","reports"]):
        owner = account(request)
        conditions = {
            "advanced": "j.status='finished' AND json_extract(j.config,'$.validation_start') IS NOT NULL",
            "final": """j.status='finished' AND EXISTS (
                SELECT 1 FROM advanced_runs a WHERE a.job=j.id AND a.status='finished'
                AND json_array_length(a.report,'$.selected')>0)""",
            "reports": "j.done>0 AND j.status NOT IN ('running','pausing','stopping')",
        }
        with jobs.db() as db:
            rows = db.execute(f"""SELECT j.id,j.status,json_extract(j.config,'$.start') AS start,
                json_extract(j.config,'$.end') AS end FROM jobs j WHERE j.owner=? AND {conditions[stage]}
                ORDER BY j.rowid DESC""", (owner,)).fetchall()
        return [dict(row) for row in rows]

    @app.get("/historical/optimization/status")
    def status(request: Request,job: str|None=None):
        return dict(job=jobs.row(account(request),job),defaults=jobs.defaults(),dataset=history.info())

    @app.post("/historical/optimization/start")
    def start(request: Request,config: OptimizationConfig):
        return jobs.start(account(request),config)

    @app.get("/historical/optimization/{job}/results")
    def results(request: Request,job: str,offset: int=Query(0,ge=0),limit: int=Query(100,ge=1,le=MAX_SCENARIOS),
                sort: Literal["profit","drawdown","win_rate","trades"]="profit"):
        return jobs.results(account(request),job,offset,limit,sort)

    @app.get("/historical/optimization/{job}/result/{scenario}")
    def detail(request: Request,job: str,scenario: int,phase: Literal["training","validation"]="training"):
        return jobs.detail(account(request),job,scenario,phase)

    @app.get("/historical/optimization/{job}/validation")
    def validation(request: Request,job: str):
        return jobs.validation(account(request),job)

    @app.get("/historical/optimization/{job}/candles/{scenario}")
    def candles(request: Request,job: str,scenario: int,center: int=Query(...,ge=0),
                limit: int=Query(120,ge=20,le=300),phase: Literal["training","validation"]="training"):
        return jobs.detail(account(request),job,scenario,phase,center,limit)

    @app.post("/historical/optimization/{job}/ranking")
    def ranking(request: Request,job: str,filters: RankingFilters):
        return jobs.ranking(account(request),job,filters)

    @app.get("/historical/optimization/{job}/final")
    def final_result(request: Request,job: str):
        return jobs.final_result(account(request),job)

    @app.post("/historical/optimization/{job}/final")
    def final_test(request: Request,job: str,params: FinalRequest):
        return jobs.final_test(account(request),job,params)

    @app.get("/historical/optimization/{job}/report")
    def report(request: Request,job: str):
        owner = account(request)
        with jobs.lock:
            row = jobs.row(owner,job)
            if row["status"] in ("running","pausing","stopping"):
                raise HTTPException(409,"Pause or finish the job for a consistent report")
            return dict(job=row,training=jobs.results(owner,job,0,MAX_SCENARIOS),
                        validation=jobs.validation(owner,job),final=jobs.final_result(owner,job))

    @app.post("/historical/optimization/{job}/{action}")
    def action(request: Request,job: str,action: Literal["pause","resume","stop"]):
        return jobs.action(account(request),job,action)
