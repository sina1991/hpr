"""Account-scoped read and handoff routes. Workers use PipelineStore directly."""
from pathlib import Path
from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, FileResponse
from pydantic import BaseModel, ConfigDict
from .stages import BY_ID, registry
from .store import PipelineStore, PipelineError, NotFound


class JobInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str


class HandoffInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    package_id: str
    destination: str


def register(app, root, account, render_page):
    store = PipelineStore(Path(root) / "research-pipeline.sqlite3")
    store.recover_interrupted()
    app.state.research_pipeline = store
    prefix = "/research-pipeline"
    assets = Path(__file__).parent

    def call(fn, *args):
        try:
            return fn(*args)
        except NotFound as exc:
            raise HTTPException(404, str(exc)) from exc
        except PipelineError as exc:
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
        if name not in {"page.js", "page.css"}:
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

    @app.post(prefix + "/api/jobs/{job}/handoff")
    def send(job: str, body: HandoffInput, request: Request):
        return call(store.send, account(request), job, body.package_id, body.destination)
