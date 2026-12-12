"""Durable job, attempt, immutable package and handoff registry.

All mutations are serialized using SQLite transactions. Worker methods are
internal, not exposed to browser clients.
"""
import json
import hashlib
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from .stages import BY_ID, STAGES, DECISIONS, destination

SCHEMA_VERSION = 1


class PipelineError(ValueError):
    pass


class NotFound(PipelineError):
    pass


def canonical(value):
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    except (ValueError, TypeError) as exc:
        raise PipelineError("Invalid JSON value") from exc


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def ident():
    return uuid.uuid4().hex


def decoded(row):
    result = dict(row)
    for field in ("parameters", "inputs", "payload", "progress"):
        if field in result:
            result[field] = json.loads(result[field])
    return result


class PipelineStore:
    def __init__(self, path, *, shared=False):
        self.shared = shared
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.tx() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY, owner TEXT NOT NULL, name TEXT NOT NULL, created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id), stage TEXT NOT NULL,
                    fingerprint TEXT NOT NULL, parameters TEXT NOT NULL, inputs TEXT NOT NULL,
                    schema_version INTEGER NOT NULL, engine_version TEXT NOT NULL,
                    status TEXT NOT NULL, attempt INTEGER NOT NULL, progress TEXT NOT NULL DEFAULT '{}',
                    error TEXT, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
                    UNIQUE(job_id, stage, fingerprint)
                );
                CREATE TABLE IF NOT EXISTS packages (
                    id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id), run_id TEXT NOT NULL UNIQUE REFERENCES runs(id),
                    stage TEXT NOT NULL, type TEXT NOT NULL, schema_version INTEGER NOT NULL,
                    engine_version TEXT NOT NULL, decision TEXT NOT NULL, payload TEXT NOT NULL,
                    sha256 TEXT NOT NULL, created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS handoffs (
                    job_id TEXT NOT NULL REFERENCES jobs(id), destination TEXT NOT NULL,
                    package_id TEXT NOT NULL REFERENCES packages(id), created_at INTEGER NOT NULL,
                    PRIMARY KEY(job_id, destination)
                );
                CREATE TABLE IF NOT EXISTS package_archives (
                    actor TEXT NOT NULL, package_id TEXT NOT NULL REFERENCES packages(id),
                    archived_at INTEGER NOT NULL,
                    PRIMARY KEY(actor, package_id)
                );
                CREATE TABLE IF NOT EXISTS pipeline_audit (
                    id INTEGER PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id),
                    actor TEXT NOT NULL, action TEXT NOT NULL, reference TEXT NOT NULL, at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS pipeline_audit_job ON pipeline_audit(job_id,id);
                CREATE INDEX IF NOT EXISTS jobs_owner ON jobs(owner, created_at);
                CREATE TABLE IF NOT EXISTS dataset_versions (
                    id TEXT PRIMARY KEY, scope TEXT NOT NULL,
                    source_job TEXT NOT NULL REFERENCES jobs(id),
                    package_id TEXT NOT NULL REFERENCES packages(id),
                    manifest TEXT NOT NULL, sha256 TEXT NOT NULL, created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS dataset_active (
                    scope TEXT NOT NULL, symbol TEXT NOT NULL, source TEXT NOT NULL,
                    version_id TEXT NOT NULL REFERENCES dataset_versions(id),
                    PRIMARY KEY(scope,symbol,source)
                );
                CREATE TABLE IF NOT EXISTS dataset_bindings (
                    job_id TEXT PRIMARY KEY REFERENCES jobs(id),
                    version_id TEXT NOT NULL REFERENCES dataset_versions(id),
                    run_id TEXT NOT NULL UNIQUE REFERENCES runs(id)
                );
            """)

    @contextmanager
    def tx(self):
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def recover_interrupted(self):
        with self.tx() as db:
            db.execute("UPDATE runs SET status='paused',error='Service interrupted; resume required',updated_at=? WHERE status='running'", (int(time.time()),))

    def _job(self, db, owner, job):
        row = db.execute("SELECT id,name,created_at,owner AS created_by FROM jobs WHERE id=? AND (owner=? OR ?)", (job, owner, self.shared)).fetchone()
        if row is None:
            raise NotFound("Research job not found")
        return dict(row)

    def create_job(self, owner, name):
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 120:
            raise PipelineError("Name must contain 1–120 characters")
        with self.tx() as db:
            job = ident()
            db.execute("INSERT INTO jobs VALUES (?,?,?,?)", (job, owner, name.strip(), int(time.time())))
            return self._job(db, owner, job)

    def jobs(self, owner):
        with self.tx() as db:
            return [dict(r) for r in db.execute("SELECT id,name,created_at,owner AS created_by FROM jobs WHERE owner=? OR ? ORDER BY created_at DESC,id", (owner,self.shared))]

    def record(self, db, job, actor, action, reference):
        db.execute("INSERT INTO pipeline_audit(job_id,actor,action,reference,at) VALUES (?,?,?,?,?)",
                   (job, actor, action, reference, int(time.time())))

    def audit(self, actor, job):
        with self.tx() as db:
            self._job(db, actor, job)
            return [dict(row) for row in db.execute(
                "SELECT actor,action,reference,at FROM pipeline_audit WHERE job_id=? ORDER BY id DESC LIMIT 100", (job,))]

    def _inputs(self, db, job, stage):
        rows = db.execute("""SELECT p.id,p.sha256 FROM handoffs h JOIN packages p ON p.id=h.package_id
                             WHERE h.job_id=? AND h.destination=?""", (job, stage))
        return [{"id": r["id"], "sha256": self._package(db, job, r["id"])["sha256"]} for r in rows]

    def incoming(self, owner, job, stage):
        """Read only the already-selected package for a consumer stage."""
        with self.tx() as db:
            self._job(db, owner, job)
            rows = db.execute("SELECT package_id FROM handoffs WHERE job_id=? AND destination=?", (job, stage))
            return [self._package(db, job, row["package_id"]) for row in rows]

    def _sent(self, db, job, stage):
        return db.execute("""SELECT 1 FROM handoffs h JOIN packages p ON p.id=h.package_id
                             WHERE h.job_id=? AND p.stage=?""", (job, stage)).fetchone() is not None

    def reserve(self, owner, job, stage, parameters, engine_version, *, on_new=None):
        if stage not in BY_ID or not isinstance(parameters, dict) or not isinstance(engine_version, str) or not engine_version.strip():
            raise PipelineError("Invalid stage, parameters or engine version")
        with self.tx() as db:
            self._job(db, owner, job)
            inputs = self._inputs(db, job, stage)
            if stage != STAGES[0].id and not inputs:
                raise PipelineError("Required input package has not been sent")
            fp = digest(dict(stage=stage, parameters=parameters, inputs=inputs, schema_version=SCHEMA_VERSION, engine_version=engine_version))
            old = db.execute("SELECT * FROM runs WHERE job_id=? AND stage=? AND fingerprint=?", (job,stage,fp)).fetchone()
            if old:
                return {"duplicate": True, "run": decoded(old)}
            if stage == "historical_data" and db.execute("SELECT 1 FROM dataset_bindings WHERE job_id=?", (job,)).fetchone():
                raise PipelineError("Dataset version is pinned; create a new research job")
            if self.shared and db.execute("SELECT 1 FROM runs WHERE job_id=? AND stage=? AND status='running'", (job,stage)).fetchone():
                raise PipelineError("This stage already has a running request")
            if self._sent(db, job, stage):
                raise PipelineError("Stage lineage is locked; create a new research job")
            if stage in {"oos","robustness","final_validation","forward_paper"} and db.execute("SELECT 1 FROM runs WHERE job_id=? AND stage=?", (job,stage)).fetchone():
                raise PipelineError(({"oos":"OOS","robustness":"Robustness","final_validation":"Final validation","forward_paper":"Forward Paper"}[stage])+" is locked to the original request")
            now = int(time.time())
            run = ident()
            db.execute("""INSERT INTO runs (id,job_id,stage,fingerprint,parameters,inputs,schema_version,engine_version,status,attempt,created_at,updated_at)
                          VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                       (run,job,stage,fp,canonical(parameters),canonical(inputs),SCHEMA_VERSION,engine_version,"running",1,now,now))
            self.record(db, job, owner, "start", run)
            if on_new is not None:
                on_new(db, run)  # Internal reservation hook; same atomic transaction.
            return {"duplicate": False, "run": self._run(db, owner, job, run)}

    def _run(self, db, owner, job, run):
        self._job(db, owner, job)
        row = db.execute("SELECT * FROM runs WHERE id=? AND job_id=?", (run,job)).fetchone()
        if row is None:
            raise NotFound("Execution not found")
        return decoded(row)

    def run(self, owner, job, run):
        with self.tx() as db:
            return self._run(db, owner, job, run)

    def _active(self, db, owner, job, run, attempt):
        row = self._run(db, owner, job, run)
        if row["status"] != "running" or row["attempt"] != attempt:
            raise PipelineError("Execution attempt is no longer active")
        return row

    def checkpoint(self, owner, job, run, attempt, progress):
        if not isinstance(progress, dict):
            raise PipelineError("Progress must be an object")
        with self.tx() as db:
            self._active(db, owner, job, run, attempt)
            db.execute("UPDATE runs SET progress=?,updated_at=? WHERE id=?", (canonical(progress), int(time.time()), run))

    def interrupt(self, owner, job, run, attempt, status, error=None):
        if status not in {"paused","failed","stopped"}:
            raise PipelineError("Invalid interruption")
        with self.tx() as db:
            self._active(db, owner, job, run, attempt)
            self.record(db, job, owner, status, run)
            db.execute("UPDATE runs SET status=?,error=?,updated_at=? WHERE id=?", (status,error,int(time.time()),run))

    def resume(self, owner, job, run):
        with self.tx() as db:
            row = self._run(db, owner, job, run)
            if row["status"] not in {"paused","failed","stopped"} or self._sent(db, job, row["stage"]):
                raise PipelineError("Execution cannot be resumed")
            if self.shared and db.execute("SELECT 1 FROM runs WHERE job_id=? AND stage=? AND status='running'", (job,row["stage"])).fetchone():
                raise PipelineError("This stage already has a running request")
            db.execute("UPDATE runs SET status='running',attempt=attempt+1,error=NULL,updated_at=? WHERE id=?", (int(time.time()),run))
            self.record(db, job, owner, "resume", run)
            return self._run(db, owner, job, run)

    def finish(self, owner, job, run, attempt, payload, decision="not_evaluated", *, on_finish=None):
        if decision not in DECISIONS or not isinstance(payload, dict):
            raise PipelineError("Invalid package or scientific decision")
        with self.tx() as db:
            row = self._active(db, owner, job, run, attempt)
            if self._sent(db, job, row["stage"]):
                raise PipelineError("Stage lineage has already been locked")
            if on_finish is not None:
                on_finish(db)  # Atomic worker-only guard before publication.
            package = ident()
            now = int(time.time())
            content = dict(type=BY_ID[row["stage"]].output, schema_version=row["schema_version"], engine_version=row["engine_version"],
                           decision=decision, payload=payload, fingerprint=row["fingerprint"])
            db.execute("INSERT INTO packages VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                       (package,job,run,row["stage"],content["type"],row["schema_version"],row["engine_version"],decision,canonical(payload),digest(content),now))
            db.execute("UPDATE runs SET status='completed',error=NULL,updated_at=? WHERE id=?", (now,run))
            self.record(db, job, owner, "finish", package)
            return self._package(db, job, package)

    def _package(self, db, job, package):
        row = db.execute("SELECT * FROM packages WHERE job_id=? AND id=?", (job,package)).fetchone()
        if row is None:
            raise NotFound("Package not found")
        result = decoded(row)
        run = db.execute("SELECT fingerprint,inputs FROM runs WHERE id=?", (result["run_id"],)).fetchone()
        content = {key: result[key] for key in ("type","schema_version","engine_version","decision","payload")}
        content["fingerprint"] = run["fingerprint"]
        if digest(content) != result["sha256"]:
            raise PipelineError("Package integrity check failed")
        result["inputs"] = json.loads(run["inputs"])
        return result

    def package(self, owner, job, package):
        with self.tx() as db:
            self._job(db, owner, job)
            return self._package(db, job, package)

    def send(self, owner, job, package, target):
        with self.tx() as db:
            self._job(db, owner, job)
            p = self._package(db, job, package)
            if p["stage"] == "historical_data" and p["payload"].get("quality_plan") and p["decision"] != "passed":
                raise PipelineError("Resolve historical data quality in this job before sending")
            if target not in BY_ID or destination(p["stage"], p["decision"]) != target:
                raise PipelineError("Package is not eligible for this destination")
            old = db.execute("SELECT package_id FROM handoffs WHERE job_id=? AND destination=?", (job,target)).fetchone()
            if old and old["package_id"] == package:
                return {"duplicate": True, "destination": target}
            if old or self._sent(db, job, p["stage"]):
                raise PipelineError("Lineage is already locked")
            if db.execute("SELECT 1 FROM handoffs WHERE job_id=? AND destination='final_report'", (job,)).fetchone():
                raise PipelineError("Research has already reached its final report")
            db.execute("INSERT INTO handoffs VALUES (?,?,?,?)", (job,target,package,int(time.time())))
            self.record(db, job, owner, "send:"+target, package)
            db.execute("UPDATE runs SET status='stopped',error='Alternative lineage selected',updated_at=? WHERE job_id=? AND stage=? AND status='running'", (int(time.time()),job,p["stage"]))
            return {"duplicate": False, "destination": target}

    def archive_package(self, actor, job, package_id, archived):
        """Personal display preference; preserve the immutable package and handoffs."""
        with self.tx() as db:
            self._job(db, actor, job)
            self._package(db, job, package_id)
            if archived:
                db.execute("INSERT OR IGNORE INTO package_archives VALUES (?,?,?)",
                           (actor, package_id, int(time.time())))
            else:
                db.execute("DELETE FROM package_archives WHERE actor=? AND package_id=?", (actor, package_id))
        return {"archived": archived}

    def overview(self, owner, job):
        with self.tx() as db:
            info = self._job(db, owner, job)
            handoffs = {r["destination"]: r["package_id"] for r in db.execute("SELECT * FROM handoffs WHERE job_id=?", (job,))}
            archived = {r["package_id"] for r in db.execute(
                """SELECT a.package_id FROM package_archives a JOIN packages p ON p.id=a.package_id
                   WHERE a.actor=? AND p.job_id=?""", (owner, job))}
            closed = "final_report" in handoffs
            stages = []
            for stage in STAGES:
                incoming = [self._package(db, job, handoffs[stage.id])] if stage.id in handoffs else []
                runs = [decoded(r) for r in db.execute("SELECT * FROM runs WHERE job_id=? AND stage=? ORDER BY created_at DESC,rowid DESC", (job,stage.id))]
                outgoing = []
                for r in db.execute("SELECT id FROM packages WHERE job_id=? AND stage=? ORDER BY created_at DESC,rowid DESC", (job,stage.id)):
                    p = self._package(db, job, r["id"])
                    needs_correction = stage.id == "historical_data" and p["payload"].get("quality_plan") and p["decision"] != "passed"
                    target = None if needs_correction else destination(stage.id, p["decision"])
                    sent = handoffs.get(target) == p["id"]
                    p.update(destination=target, status="completed" if stage.id == "final_report" else "sent" if sent else "ready_to_send" if target and target not in handoffs and not self._sent(db,job,stage.id) and not closed else "not_eligible")
                    p["archived"] = p["id"] in archived
                    outgoing.append(p)
                status = "sent" if any(p["status"] == "sent" for p in outgoing) else runs[0]["status"] if runs else "ready" if incoming or (stage == STAGES[0] and not closed) else "awaiting_input"
                stages.append(dict(id=stage.id,status=status,incoming=incoming,outgoing=outgoing,runs=runs))
            return dict(job=info, stages=stages)
