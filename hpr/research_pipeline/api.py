"""Account-scoped read and handoff routes. Workers use PipelineStore directly."""
import os
from pathlib import Path
from typing import Literal
from datetime import date
from starlette.concurrency import run_in_threadpool
from ..historical import history_range, MAX_UPLOAD
from .historical_data import HistoricalPipeline, normalize, utc_today, verified_snapshot, ENGINE, STAGE
from fastapi import HTTPException, Request, Query
from fastapi.responses import HTMLResponse, FileResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from .catalog import catalog, inspect_grid
from .stages import BY_ID, registry
from .strategy_configuration import StrategyConfiguration, StrategyInput, defaults as strategy_defaults, ENGINE as STRATEGY_ENGINE, STAGE as STRATEGY_STAGE
from .store import PipelineStore, PipelineError, NotFound
from .execution import ExecutionConfiguration, ExecutionInput, ENGINE as EXECUTION_ENGINE, STAGE as EXECUTION_STAGE


from .optimization import TrainingOptimization, ENGINE as OPT_ENGINE, STAGE as OPT_STAGE
from .selection import ScenarioSelection, SelectionInput, ENGINE as SEL_ENGINE, STAGE as SEL_STAGE, METHODS, COMPONENTS
from .final_report import FinalReport
from .forward_paper import ForwardPaper, PaperInput, ENGINE as PAPER_ENGINE, STAGE as PAPER_STAGE
from .final_validation import FinalValidation, FinalInput, ENGINE as FINAL_ENGINE, STAGE as FINAL_STAGE
from .robustness import Robustness, RobustnessInput, ENGINE as ROB_ENGINE, STAGE as ROB_STAGE
from .oos import OutOfSample, OOSInput, ENGINE as OOS_ENGINE, STAGE as OOS_STAGE


class OptimizationStart(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OptimizationAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["pause","resume","stop"]


class JobInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str


class ArchiveInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    archived: bool


class HandoffInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    package_id: str
    destination: str


class VersionConfirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_sha256: str
    confirmed: bool = False
    expected_active: str | None = None


class HistoricalInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str = "XAUUSD"
    source: str = "dukascopy"
    start: date
    end_exclusive: date
    holdout_start: date | None = None
    holdout_end_exclusive: date | None = None
    csv_sha: str | None = None
    confirmed: bool = False

    oos_start: date | None = None
    min_daily_coverage_pct: float = Field(80, ge=50, le=100)
    max_daily_gap_minutes: int = Field(240, ge=0, le=720)

    def normalized(self):
        spec = normalize(self.symbol,self.source,self.start,self.end_exclusive,
                         self.holdout_start,self.holdout_end_exclusive,self.csv_sha,self.confirmed)
        if self.oos_start is not None:
            if not self.start < self.oos_start < self.end_exclusive or (self.end_exclusive-self.start).days > 93:
                raise PipelineError("OOS must split the research period, which may span at most 93 days")
            if self.holdout_start and (self.holdout_end_exclusive-self.holdout_start).days > 93:
                raise PipelineError("Holdout may span at most 93 days")
            spec["quality_plan"] = dict(oos_start=self.oos_start.isoformat(),
                thresholds=dict(min_daily_coverage_pct=self.min_daily_coverage_pct,
                                max_daily_gap_minutes=self.max_daily_gap_minutes,
                                min_candles=1000,min_weekdays=3,min_eligible_windows=100))
        return spec


def register(app, root, account, render_page, histories):
    shared = os.environ.get("HPR_PIPELINE_SHARED") == "1"
    if shared and os.environ.get("HPR_REQUIRE_ACCOUNT") != "1":
        raise RuntimeError("Shared research requires gateway authentication")
    store = PipelineStore(Path(root) / "research-pipeline.sqlite3", shared=shared)
    store.recover_interrupted()
    app.state.research_pipeline = store
    history = HistoricalPipeline(root,store,histories)
    app.state.historical_pipeline = history
    strategy = StrategyConfiguration(root, store)
    app.state.strategy_configuration = strategy
    execution = ExecutionConfiguration(root, store, strategy)
    app.state.execution_configuration = execution
    optimization = TrainingOptimization(root, store)
    app.state.training_optimization = optimization
    selection = ScenarioSelection(root,store,optimization)
    app.state.scenario_selection = selection
    oos = OutOfSample(root,store,selection,optimization)
    app.state.out_of_sample = oos
    robustness = Robustness(root,store,oos)
    app.state.robustness = robustness
    final_validation = FinalValidation(root,store,robustness)
    app.state.final_validation = final_validation
    paper = ForwardPaper(root,store,final_validation,history)
    app.state.forward_paper = paper
    def verify_dataset(owner, job, package):
        for descriptor in package["payload"]["partitions"].values():
            verified_snapshot(root, job, descriptor)

    report = FinalReport(store, {
        (STAGE, ENGINE): verify_dataset,
        (STRATEGY_STAGE, STRATEGY_ENGINE): strategy.verify_package,
        (EXECUTION_STAGE, EXECUTION_ENGINE): execution.verify_package,
        (OPT_STAGE, OPT_ENGINE): optimization.verify_package,
        (SEL_STAGE, SEL_ENGINE): selection.verify_package,
        (OOS_STAGE, OOS_ENGINE): oos.verify_package,
        (ROB_STAGE, ROB_ENGINE): robustness.verify_package,
        (FINAL_STAGE, FINAL_ENGINE): final_validation.verify_package,
        (PAPER_STAGE, PAPER_ENGINE): paper.verify_package,
    }, optimization, oos, robustness, final_validation, paper)
    app.state.final_report = report
    prefix = "/research-pipeline"
    assets = Path(__file__).parent

    def call(fn, *args):
        try:
            return fn(*args)
        except NotFound as exc:
            raise HTTPException(404, str(exc)) from exc
        except (PipelineError, ValueError, UnicodeError) as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.get(prefix + "/", response_class=HTMLResponse)
    def home(request: Request):
        account(request)
        return render_page("research_pipeline/page.html")

    @app.get(prefix + "/stages/{stage}", response_class=HTMLResponse)
    def stage_page(stage: str, request: Request):
        account(request)
        if stage not in BY_ID:
            raise HTTPException(404)
        return render_page("research_pipeline/page.html")

    @app.get(prefix + "/assets/{name}")
    def asset(name: str, request: Request):
        account(request)
        if name not in {"page.js", "page.css", "historical.js", "strategy.js", "execution.js", "optimization.js", "selection.js", "oos.js", "robustness.js", "final_validation.js", "forward_paper.js", "final_report.js"}:
            raise HTTPException(404)
        return FileResponse(assets / name)

    @app.get(prefix + "/api/stages")
    def stages(request: Request):
        account(request)
        return registry()

    @app.get(prefix + "/api/jobs")
    def jobs(request: Request):
        return store.jobs(account(request))

    @app.post(prefix + "/api/jobs", status_code=201)
    def create(body: JobInput, request: Request):
        return call(store.create_job, account(request), body.name)

    @app.get(prefix + "/api/jobs/{job}")
    def overview(job: str, request: Request):
        return call(store.overview, account(request), job)

    @app.get(prefix + "/api/jobs/{job}/packages/{package}")
    def package(job: str, package: str, request: Request):
        return call(store.package, account(request), job, package)

    @app.post(prefix + "/api/jobs/{job}/packages/{package}/archive")
    def archive(job: str, package: str, body: ArchiveInput, request: Request):
        return call(store.archive_package, account(request), job, package, body.archived)

    @app.post(prefix + "/api/jobs/{job}/handoff")
    def send(job: str, body: HandoffInput, request: Request):
        owner = account(request)
        package = call(store.package,owner,job,body.package_id)
        if package["stage"]==STAGE and package["engine_version"]==ENGINE:
            if package["payload"].get("quality_plan") and package["decision"] != "passed":
                raise HTTPException(409, "Resolve historical data quality in this job before sending")
            for descriptor in package["payload"]["partitions"].values():
                call(verified_snapshot,root,job,descriptor)
        if package["stage"]==STRATEGY_STAGE and package["engine_version"]==STRATEGY_ENGINE:
            call(strategy.verify_package,owner,job,package)
        if package["stage"]==EXECUTION_STAGE and package["engine_version"]==EXECUTION_ENGINE:
            call(execution.verify_package,owner,job,package)
        if package["stage"]==OPT_STAGE and package["engine_version"]==OPT_ENGINE:
            call(optimization.verify_package,owner,job,package)
        if package["stage"]==SEL_STAGE and package["engine_version"]==SEL_ENGINE:
            call(selection.verify_package,owner,job,package)
        if package["stage"]==OOS_STAGE and package["engine_version"]==OOS_ENGINE:
            call(oos.verify_package,owner,job,package)
        if package["stage"]==ROB_STAGE and package["engine_version"]==ROB_ENGINE:
            call(robustness.verify_package,owner,job,package)
        if package["stage"]==FINAL_STAGE and package["engine_version"]==FINAL_ENGINE:
            call(final_validation.verify_package,owner,job,package)
        if package["stage"]==PAPER_STAGE and package["engine_version"]==PAPER_ENGINE:
            call(paper.verify_package,owner,job,package)
        return call(store.send, owner, job, body.package_id, body.destination)

    @app.get(prefix + "/api/jobs/{job}/audit")
    def research_audit(job: str, request: Request):
        return call(store.audit, account(request), job)

    @app.get(prefix + "/api/historical/defaults")
    def historical_defaults(request: Request):
        account(request)
        today = utc_today().replace(day=1)
        start,end = history_range(3,today)
        prior,_ = history_range(1,start)
        one,_ = history_range(1,today)
        return dict(start=start,end_exclusive=end,holdout_start=prior,holdout_end_exclusive=start,one_month_start=one,quality_preflight=shared,shared_workspace=shared)

    @app.get(prefix + "/api/historical/versions")
    def dataset_versions(request: Request):
        return call(history.versions.catalog, account(request))

    @app.post(prefix + "/api/jobs/{job}/historical/versions/{package}/propose")
    def propose_version(job: str, package: str, request: Request):
        return call(history.versions.propose, account(request), job, package)

    @app.post(prefix + "/api/historical/versions/{version}/activate")
    def activate_version(version: str, body: VersionConfirmation, request: Request):
        return call(history.versions.activate, account(request), version, body.expected_sha256, body.confirmed, body.expected_active)

    @app.post(prefix + "/api/jobs/{job}/historical/versions/{version}/start")
    def start_version(job: str, version: str, body: VersionConfirmation, request: Request):
        return call(history.start_version, account(request), job, version, body.expected_sha256, body.confirmed)

    @app.post(prefix + "/api/jobs/{job}/historical/preview")
    def historical_preview(job: str, body: HistoricalInput, request: Request):
        owner = account(request)
        return call(history.preview,owner,job,call(body.normalized))

    @app.post(prefix + "/api/jobs/{job}/historical/start")
    def historical_start(job: str, body: HistoricalInput, request: Request):
        owner = account(request)
        if shared and body.oos_start is None:
            raise HTTPException(422, "Set the OOS boundary before preparing historical data")
        return call(history.start,owner,job,call(body.normalized))

    @app.post(prefix + "/api/jobs/{job}/historical/{run}/resume")
    def historical_resume(job: str,run: str,request: Request):
        return call(history.resume,account(request),job,run)

    @app.post(prefix + "/api/jobs/{job}/historical/upload")
    async def historical_upload(job: str,request: Request):
        owner = account(request)
        call(store.overview,owner,job)
        if request.headers.get("content-type") != "text/csv":
            raise HTTPException(415,"CSV content required")
        data = bytearray()
        async for part in request.stream():
            if len(data)+len(part)>MAX_UPLOAD:
                raise HTTPException(413,"CSV limit is 16 MiB")
            data.extend(part)
        return await run_in_threadpool(call,history.upload,owner,job,bytes(data))


    from .batch import Batches
    from .batch_agent import install_recovery
    batches = Batches(root, store, final_validation, paper)
    install_recovery(app, batches)

    @app.post(prefix + "/api/jobs/{job}/batch/{action}")
    def batch_action(job: str, action: str, body: dict, request: Request):
        return call(batches.action, account(request), job, action, body)

    @app.get(prefix + "/api/jobs/{job}/strategy/catalog")
    def strategy_catalog(job: str, request: Request):
        return call(catalog, root, store, account(request), job)

    @app.post(prefix + "/api/strategy/grid")
    def strategy_grid(body: dict, request: Request):
        account(request)
        return call(inspect_grid, body)

    @app.get(prefix + "/api/strategy/defaults")
    def strategy_default_settings(request: Request):
        account(request)
        return strategy_defaults()

    @app.post(prefix + "/api/jobs/{job}/strategy/preview")
    def strategy_preview(job: str, body: StrategyInput, request: Request):
        return call(strategy.preview,account(request),job,body.normalized())

    @app.post(prefix + "/api/jobs/{job}/strategy/start")
    def strategy_start(job: str, body: StrategyInput, request: Request):
        return call(strategy.start,account(request),job,body.normalized())

    @app.post(prefix + "/api/jobs/{job}/strategy/{run}/resume")
    def strategy_resume(job: str, run: str, request: Request):
        return call(strategy.resume,account(request),job,run)


    @app.get(prefix + "/api/jobs/{job}/execution/defaults")
    def execution_defaults(job: str, request: Request):
        return call(execution.defaults,account(request),job)

    @app.post(prefix + "/api/jobs/{job}/execution/preview")
    def execution_preview(job: str, body: ExecutionInput, request: Request):
        return call(execution.preview,account(request),job,body.normalized())

    @app.post(prefix + "/api/jobs/{job}/execution/start")
    def execution_start(job: str, body: ExecutionInput, request: Request):
        return call(execution.start,account(request),job,body.normalized())

    @app.post(prefix + "/api/jobs/{job}/execution/{run}/resume")
    def execution_resume(job: str, run: str, request: Request):
        return call(execution.resume,account(request),job,run)

    @app.post(prefix + "/api/jobs/{job}/optimization/start")
    def optimization_start(job: str, body: OptimizationStart, request: Request):
        return call(optimization.start,account(request),job)

    @app.post(prefix + "/api/jobs/{job}/optimization/{run}/action")
    def optimization_action(job: str, run: str, body: OptimizationAction, request: Request):
        return call(optimization.action,account(request),job,run,body.action)

    @app.get(prefix + "/api/jobs/{job}/optimization/{run}/results")
    def optimization_results(job: str,run: str,request: Request,offset: int=Query(0,ge=0),limit: int=Query(50,ge=1,le=200),sort: str="id"):
        return call(optimization.results,account(request),job,run,offset,limit,sort)

    @app.get(prefix + "/api/jobs/{job}/optimization/{run}/details/{scenario}")
    def optimization_detail(job: str,run: str,scenario: int,request: Request):
        return call(optimization.detail,account(request),job,run,scenario)

    @app.get(prefix + "/api/jobs/{job}/optimization/{run}/report")
    def optimization_report(job: str,run: str,request: Request):
        return call(optimization.report,account(request),job,run)

    @app.get(prefix + "/api/jobs/{job}/optimization/{run}/export")
    def optimization_export(job: str,run: str,request: Request,format: Literal["json","csv"]="json"):
        content=call(optimization.export,account(request),job,run,format)
        return StreamingResponse(content,media_type="application/json" if format=="json" else "text/csv",headers={"Content-Disposition":f'attachment; filename="HPR-optimization-{run}.{format}"'})

    @app.get(prefix + "/api/selection/defaults")
    def selection_defaults(request: Request):
        account(request)
        return dict(config=SelectionInput().normalized(),methods=METHODS,components=COMPONENTS)

    @app.post(prefix + "/api/jobs/{job}/selection/start")
    def selection_start(job: str,body: SelectionInput,request: Request):
        return call(selection.start,account(request),job,body)

    @app.post(prefix + "/api/jobs/{job}/selection/{run}/action")
    def selection_action(job: str,run: str,body: OptimizationAction,request: Request):
        return call(selection.action,account(request),job,run,body.action)

    @app.get(prefix + "/api/jobs/{job}/selection/{run}/results")
    def selection_results(job: str,run: str,request: Request,method: str="candidates",mode: Literal["fixed_volume","initial_risk","equity_risk"]="initial_risk",offset: int=Query(0,ge=0),limit: int=Query(50,ge=1,le=200)):
        return call(selection.page,account(request),job,run,method,mode,offset,limit)

    @app.get(prefix + "/api/jobs/{job}/selection/{run}/export")
    def selection_export(job: str,run: str,request: Request,format: Literal["json","csv"]="json"):
        content=call(selection.export,account(request),job,run,format)
        return StreamingResponse(content,media_type="application/json" if format=="json" else "text/csv",headers={"Content-Disposition":f'attachment; filename="HPR-selection-{run}.{format}"'})

    @app.get(prefix + "/api/jobs/{job}/oos/preview")
    def oos_preview(job: str,request: Request):
        return call(oos.preview,account(request),job)

    @app.post(prefix + "/api/jobs/{job}/oos/start")
    def oos_start(job: str,body: OOSInput,request: Request):
        return call(oos.start,account(request),job,body)

    @app.post(prefix + "/api/jobs/{job}/oos/{run}/action")
    def oos_action(job: str,run: str,body: OptimizationAction,request: Request):
        return call(oos.action,account(request),job,run,body.action)

    @app.get(prefix + "/api/jobs/{job}/oos/{run}/results")
    def oos_results(job: str,run: str,request: Request,offset: int=Query(0,ge=0),limit: int=Query(50,ge=1,le=200),
                    view: Literal["all","passed","failed","exploratory"]="all",method: str="",mode: Literal["","initial_risk","equity_risk","fixed_volume"]=""):
        if method and method not in METHODS:raise HTTPException(422,"Unknown method")
        return call(oos.page,account(request),job,run,offset,limit,view,method,mode)

    @app.get(prefix + "/api/jobs/{job}/oos/{run}/details/{scenario}")
    def oos_detail(job: str,run: str,scenario: int,request: Request):
        return call(oos.detail,account(request),job,run,scenario)

    @app.get(prefix + "/api/jobs/{job}/oos/{run}/export")
    def oos_export(job: str,run: str,request: Request,format: Literal["json","csv"]="json"):
        content=call(oos.export,account(request),job,run,format)
        return StreamingResponse(content,media_type="application/json" if format=="json" else "text/csv",headers={"Content-Disposition":f'attachment; filename="HPR-OOS-{run}.{format}"'})

    @app.get(prefix + "/api/jobs/{job}/robustness/preview")
    def robust_preview(job: str,request: Request):
        return call(robustness.preview,account(request),job)

    @app.post(prefix + "/api/jobs/{job}/robustness/start")
    def robust_start(job: str,body: RobustnessInput,request: Request):
        return call(robustness.start,account(request),job,body)

    @app.post(prefix + "/api/jobs/{job}/robustness/{run}/action")
    def robust_action(job: str,run: str,body: OptimizationAction,request: Request):
        return call(robustness.action,account(request),job,run,body.action)

    @app.get(prefix + "/api/jobs/{job}/robustness/{run}/results")
    def robust_results(job: str,run: str,request: Request,offset: int=Query(0,ge=0),limit: int=Query(50,ge=1,le=200),view: Literal["all","passed","failed"]="all"):
        return call(robustness.page,account(request),job,run,offset,limit,view)

    @app.get(prefix + "/api/jobs/{job}/robustness/{run}/details/{scenario}")
    def robust_detail(job: str,run: str,scenario: int,request: Request):
        return call(robustness.detail,account(request),job,run,scenario)

    @app.get(prefix + "/api/jobs/{job}/robustness/{run}/export")
    def robust_export(job: str,run: str,request: Request,format: Literal["json","csv"]="json"):
        content=call(robustness.export,account(request),job,run,format)
        return StreamingResponse(content,media_type="application/json" if format=="json" else "text/csv",headers={"Content-Disposition":f'attachment; filename="HPR-Robustness-{run}.{format}"'})

    @app.get(prefix + "/api/jobs/{job}/final-validation/preview")
    def final_preview(job: str,request: Request):
        return call(final_validation.preview,account(request),job)

    @app.post(prefix + "/api/jobs/{job}/final-validation/start")
    def final_start(job: str,body: FinalInput,request: Request):
        return call(final_validation.start,account(request),job,body)

    @app.post(prefix + "/api/jobs/{job}/final-validation/{run}/action")
    def final_action(job: str,run: str,body: OptimizationAction,request: Request):
        return call(final_validation.action,account(request),job,run,body.action)

    @app.get(prefix + "/api/jobs/{job}/final-validation/{run}/result")
    def final_result(job: str,run: str,request: Request):
        return call(final_validation.result,account(request),job,run)

    @app.get(prefix + "/api/jobs/{job}/final-validation/{run}/trades")
    def final_trades(job: str,run: str,request: Request,offset: int=Query(0,ge=0),limit: int=Query(50,ge=1,le=200)):
        return call(final_validation.trades,account(request),job,run,offset,limit)

    @app.get(prefix + "/api/jobs/{job}/final-validation/{run}/export")
    def final_export(job: str,run: str,request: Request,format: Literal["json","csv"]="json"):
        content=call(final_validation.export,account(request),job,run,format)
        return StreamingResponse(content,media_type="application/json" if format=="json" else "text/csv",headers={"Content-Disposition":f'attachment; filename="HPR-Final-Validation-{run}.{format}"'})

    @app.get(prefix + "/api/jobs/{job}/paper/preview")
    def paper_preview(job: str,request: Request):
        return call(paper.preview,account(request),job)

    @app.post(prefix + "/api/jobs/{job}/paper/upload")
    async def paper_upload(job: str,request: Request):
        owner=account(request)
        content=bytearray()
        async for chunk in request.stream():
            content.extend(chunk)
            if len(content)>MAX_UPLOAD:raise HTTPException(413,"CSV exceeds 16 MiB")
        return await run_in_threadpool(call,paper.upload,owner,job,bytes(content))

    @app.post(prefix + "/api/jobs/{job}/paper/start")
    def paper_start(job: str,body: PaperInput,request: Request):
        return call(paper.start,account(request),job,body)

    @app.post(prefix + "/api/jobs/{job}/paper/{run}/action")
    def paper_action(job: str,run: str,body: OptimizationAction,request: Request):
        return call(paper.action,account(request),job,run,body.action)

    @app.get(prefix + "/api/jobs/{job}/paper/{run}/result")
    def paper_result(job: str,run: str,request: Request):
        return call(paper.result,account(request),job,run)

    @app.get(prefix + "/api/jobs/{job}/paper/{run}/ledger/{kind}")
    def paper_ledger(job: str,run: str,kind: Literal["trades","orders","signals"],request: Request,offset: int=Query(0,ge=0),limit: int=Query(50,ge=1,le=200)):
        return call(paper.ledger,account(request),job,run,kind,offset,limit)

    @app.get(prefix + "/api/jobs/{job}/paper/{run}/export")
    def paper_export(job: str,run: str,request: Request,format: Literal["json","csv"]="json"):
        content=call(paper.export,account(request),job,run,format)
        return StreamingResponse(content,media_type="application/json" if format=="json" else "text/csv",headers={"Content-Disposition":f'attachment; filename="HPR-Paper-{run}.{format}"'})

    @app.post(prefix + "/api/jobs/{job}/report/start")
    def report_start(job: str, body: OptimizationStart, request: Request):
        return call(report.start,account(request),job)

    @app.get(prefix + "/api/jobs/{job}/report")
    def report_read(job: str,request: Request):
        return call(report.result,account(request),job)

    @app.get(prefix + "/api/jobs/{job}/report/trades/{period}")
    def report_trades(job: str,period: Literal["Holdout","Paper"],request: Request,offset: int=Query(0,ge=0),limit: int=Query(50,ge=1,le=200)):
        return call(report.ledger,account(request),job,period,offset,limit)

    @app.get(prefix + "/api/jobs/{job}/report/export")
    def report_export(job: str, request: Request, format: Literal["json","csv"]="json"):
        content=call(report.export,account(request),job,format)
        return StreamingResponse(content,media_type="application/json" if format=="json" else "text/csv",headers={"Content-Disposition":f'attachment; filename="HPR-Report-{job}.{format}"'})
