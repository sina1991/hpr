"""Approved shared data versions. Active pointers never select data for a running job."""
import json
import time

from .historical_data import ENGINE, STAGE, immutable_write, job_dir, verified_snapshot
from .store import PipelineError, NotFound, canonical, digest


class DatasetVersions:
    def __init__(self, root, store):
        self.root, self.store = root, store

    def scope(self, owner):
        return "shared" if self.store.shared else owner

    def _version(self, db, owner, version_id):
        row = db.execute("SELECT * FROM dataset_versions WHERE id=? AND scope=?",
                         (version_id, self.scope(owner))).fetchone()
        if row is None:
            raise NotFound("Dataset version not found")
        result = dict(row)
        result["manifest"] = json.loads(result["manifest"])
        if digest(result["manifest"]) != result["sha256"] or result["id"] != result["sha256"]:
            raise PipelineError("Dataset version manifest integrity mismatch")
        return result

    def _checked_package(self, db, owner, version):
        self.store._job(db, owner, version["source_job"])
        p = self.store._package(db, version["source_job"], version["package_id"])
        manifest = version["manifest"]
        if (p["sha256"] != manifest["package_sha256"] or p["payload"] != manifest["dataset"]
                or p["decision"] != "passed" or p["engine_version"] != ENGINE):
            raise PipelineError("Dataset version package mismatch")
        return p

    def propose(self, owner, job, package_id):
        p = self.store.package(owner, job, package_id)
        payload = p["payload"]
        reports = payload.get("quality_reports", {})
        required = {"training", "oos"} | ({"holdout"} if "holdout" in payload.get("partitions", {}) else set())
        if ((p["stage"], p["type"], p["engine_version"], p["decision"]) != (STAGE, "dataset", ENGINE, "passed")
                or not payload.get("quality_plan") or not required.issubset(reports)
                or any(reports[k]["decision"] != "passed" for k in required)):
            raise PipelineError("A version requires passed Training, OOS and reserved Holdout quality reports")
        if payload.get("data_version"):
            raise PipelineError("This package already consumes a version; propose its original dataset")
        for descriptor in payload["partitions"].values():
            verified_snapshot(self.root, job, descriptor)
        manifest = dict(version=1, source_job=job, package_id=p["id"], package_sha256=p["sha256"],
                        engine_version=p["engine_version"], dataset=payload)
        checksum = digest(manifest)
        with self.store.tx() as db:
            self.store._job(db, owner, job)
            db.execute("INSERT OR IGNORE INTO dataset_versions VALUES (?,?,?,?,?,?,?)",
                       (checksum, self.scope(owner), job, p["id"], canonical(manifest), checksum, int(time.time())))
            self.store.record(db, job, owner, "dataset:propose", checksum)
            return self._version(db, owner, checksum)

    def catalog(self, owner):
        with self.store.tx() as db:
            versions = [self._version(db, owner, r[0]) for r in db.execute(
                "SELECT id FROM dataset_versions WHERE scope=? ORDER BY created_at DESC,rowid DESC", (self.scope(owner),))]
            active = [dict(r) for r in db.execute("SELECT symbol,source,version_id FROM dataset_active WHERE scope=?", (self.scope(owner),))]
        return dict(versions=versions, active=active)

    def activate(self, owner, version_id, expected_sha256, confirmed, expected_active):
        if confirmed is not True:
            raise PipelineError("Explicit dataset activation confirmation is required")
        with self.store.tx() as db:
            v = self._version(db, owner, version_id)
            if v["sha256"] != expected_sha256:
                raise PipelineError("Dataset version hash mismatch")
            p = self._checked_package(db, owner, v)
            for descriptor in p["payload"]["partitions"].values():
                verified_snapshot(self.root, v["source_job"], descriptor)
            data = p["payload"]
            key = (self.scope(owner), data["symbol"], data["source"])
            old = db.execute("SELECT version_id FROM dataset_active WHERE scope=? AND symbol=? AND source=?", key).fetchone()
            current = old[0] if old else None
            if current == version_id:
                return dict(duplicate=True, version_id=version_id)
            if current != expected_active:
                raise PipelineError("Active data changed; review the catalog and confirm again")
            db.execute("INSERT INTO dataset_active VALUES (?,?,?,?) ON CONFLICT(scope,symbol,source) DO UPDATE SET version_id=excluded.version_id", (*key, version_id))
            self.store.record(db, v["source_job"], owner, "dataset:activate", version_id)
        return dict(duplicate=False, version_id=version_id)

    def bind(self, owner, job, version_id, expected_sha256, confirmed):
        if confirmed is not True:
            raise PipelineError("Confirm the exact dataset version before starting")
        # An atomic reserve hook checks the active pointer and pins the same immutable version.
        with self.store.tx() as db:
            v = self._version(db, owner, version_id)
            p = self._checked_package(db, owner, v)
            # Keep source/range metadata for existing cross-job Holdout leakage guards.
            source_run = self.store._run(db, owner, v["source_job"], p["run_id"])
            params = dict(source_run["parameters"], data_version=dict(id=version_id, sha256=expected_sha256))
        def pin(db, run):
            v = self._version(db, owner, version_id)
            if v["sha256"] != expected_sha256:
                raise PipelineError("Dataset version hash mismatch")
            p = self._checked_package(db, owner, v)
            data = p["payload"]
            active = db.execute("SELECT version_id FROM dataset_active WHERE scope=? AND symbol=? AND source=?",
                                (self.scope(owner), data["symbol"], data["source"])).fetchone()
            if active is None or active[0] != version_id:
                raise PipelineError("Selected version is not active; review the catalog")
            if db.execute("SELECT 1 FROM runs WHERE job_id=? AND id!=?", (job, run)).fetchone():
                raise PipelineError("Pin a version in a new research job before any execution")
            db.execute("INSERT INTO dataset_bindings VALUES (?,?,?)", (job, version_id, run))
            self.store.record(db, job, owner, "dataset:pin", version_id)
        return self.store.reserve(owner, job, STAGE, params, ENGINE, on_new=pin)

    def materialize(self, owner, job, run):
        """Data worker only. Consumers continue reading authorized job-local partitions."""
        ref = run["parameters"]["data_version"]
        with self.store.tx() as db:
            self.store._job(db, owner, job)
            binding = db.execute("SELECT version_id,run_id FROM dataset_bindings WHERE job_id=?", (job,)).fetchone()
            if binding is None or tuple(binding) != (ref["id"], run["id"]):
                raise PipelineError("Dataset binding mismatch")
            v = self._version(db, owner, ref["id"])
            if v["sha256"] != ref["sha256"]:
                raise PipelineError("Pinned dataset hash mismatch")
            p = self._checked_package(db, owner, v)
        payload = p["payload"]
        for descriptor in payload["partitions"].values():
            raw = verified_snapshot(self.root, v["source_job"], descriptor)
            immutable_write(job_dir(self.root, job, "snapshots"), raw, ".jsonl")
        # No active-pointer lookup here: restart/resume always uses the originally pinned data.
        return dict(payload, data_version=ref)
