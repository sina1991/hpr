"""Stage 2: exact UTC ranges, shared provider cache and immutable dataset snapshots."""
from collections import Counter
from queue import Queue
import threading
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import logging
import os
from pathlib import Path
import tempfile
import time
import re

import httpx
from .store import PipelineError, canonical
from .. import historical as legacy
from ..backtest.engine import Candle

LOG = logging.getLogger(__name__)
ENGINE = "historical-data-1"
FORMAT = "hpr-m1-jsonl-v1"
STAGE = "historical_data"
MAX_RANGE_DAYS = 366
HEX = re.compile(r"[0-9a-f]{64}")
JOB_ID = re.compile(r"[0-9a-f]{32}")


def utc_today():
    return datetime.now(timezone.utc).date()


def days(start, end):
    return [start + timedelta(days=i) for i in range((end-start).days)]


def normalize(symbol, source, start, end, holdout_start=None, holdout_end=None, csv_sha=None, confirmed=False):
    if symbol not in legacy.SYMBOLS or source not in {"dukascopy", "forexsb", "csv"}:
        raise PipelineError("Invalid market or source")
    if (holdout_start is None) != (holdout_end is None):
        raise PipelineError("Both holdout dates are required")
    segments = [("research", start, end)]
    if holdout_start is not None:
        segments.append(("holdout", holdout_start, holdout_end))
    for _, first, last in segments:
        if not date(2000,1,1) <= first < last <= utc_today().replace(day=1):
            raise PipelineError("Use a nonempty UTC date range ending no later than the first UTC day of this month (exclusive)")
    if sum((last-first).days for _,first,last in segments) > MAX_RANGE_DAYS:
        raise PipelineError("Combined range exceeds 366 days")
    if holdout_start is not None and not (holdout_end <= start or end <= holdout_start):
        raise PipelineError("Research and independent holdout must not overlap")
    if source == "csv":
        if not confirmed or not isinstance(csv_sha,str) or not HEX.fullmatch(csv_sha):
            raise PipelineError("Upload CSV and confirm symbol, M1 and UTC")
    elif csv_sha is not None or confirmed:
        raise PipelineError("CSV parameters are only valid for CSV")
    return dict(symbol=symbol, source=source, period="M1", timezone="UTC",
                price_side={"dukascopy":"bid","forexsb":"provider_unknown","csv":"uploaded_unknown"}[source],
                ranges={key:dict(start=first.isoformat(),end_exclusive=last.isoformat()) for key,first,last in segments},
                csv_sha=csv_sha)


def ranges(spec):
    return [(kind,date.fromisoformat(bounds["start"]),date.fromisoformat(bounds["end_exclusive"])) for kind,bounds in spec["ranges"].items()]


def job_dir(root, job, category):
    if not JOB_ID.fullmatch(job):
        raise PipelineError("Invalid job ID")
    return Path(root) / "research-pipeline" / category / job


def immutable_write(directory, content, suffix):
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    checksum = sha256(content).hexdigest()
    path = directory / (checksum + suffix)
    if not path.exists():
        fd, name = tempfile.mkstemp(dir=directory)
        try:
            with os.fdopen(fd,"wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(name,0o400)
            try:
                os.link(name,path)
            except FileExistsError:
                pass
            fd_dir = os.open(directory,os.O_RDONLY)
            try:
                os.fsync(fd_dir)
            finally:
                os.close(fd_dir)
        finally:
            os.unlink(name)
    if sha256(path.read_bytes()).hexdigest() != checksum:
        raise PipelineError("Stored artifact checksum mismatch")
    return checksum


def read_artifact(root, job, category, checksum, suffix):
    if not isinstance(checksum,str) or not HEX.fullmatch(checksum):
        raise PipelineError("Invalid artifact checksum")
    path = job_dir(root,job,category) / (checksum + suffix)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise PipelineError("Dataset artifact is missing or unreadable") from exc
    if sha256(raw).hexdigest() != checksum:
        raise PipelineError("Dataset artifact checksum mismatch")
    return raw


def verified_snapshot(root, job, descriptor):
    """Server-only integrity reader. Consumers must select the authorized partition."""
    if descriptor.get("format") != FORMAT:
        raise PipelineError("Unsupported snapshot format")
    raw = read_artifact(root,job,"snapshots",descriptor["sha256"],".jsonl")
    if len(raw) != descriptor["bytes"] or len(raw.splitlines()) != descriptor["count"]:
        raise PipelineError("Snapshot size or count mismatch")
    return raw


def cache_state(history, start, end, include_rows=False):
    """Consistent counts and day markers; never infer cache coverage from first/last alone."""
    with closing(history.store.connect()) as db:
        db.execute("BEGIN")
        markers = dict(db.execute("SELECT day,bars FROM historical_days WHERE day>=? AND day<?",
                                  (start.isoformat(),end.isoformat())))
        bounds=(legacy.day_stamp(start),legacy.day_stamp(end))
        if include_rows:
            rows = [tuple(r) for r in db.execute("""SELECT time,open,high,low,close,tick_volume,is_open FROM candles
                            WHERE time>=? AND time<? ORDER BY time""",bounds)]
            counts = Counter(datetime.fromtimestamp(row[0],timezone.utc).date().isoformat() for row in rows)
        else:
            rows = None
            counts = dict(db.execute("""SELECT date(time,'unixepoch'),count(*) FROM candles
                             WHERE time>=? AND time<? GROUP BY date(time,'unixepoch')""",bounds))
    missing = [d.isoformat() for d in days(start,end) if d.isoformat() not in markers]
    inconsistent = sorted(d for d,n in markers.items() if counts.get(d,0) != n)
    result = dict(total_days=(end-start).days,cached_days=len(markers),missing_days=missing,
                  inconsistent_days=inconsistent,count=sum(counts.values()),empty_days=sorted(d for d,n in markers.items() if n==0))
    return (result,rows) if include_rows else result


def snapshot(root, job, kind, start, end, rows, coverage, source):
    previous = None
    gaps = missing_minutes = 0
    largest_gap = 0
    counts = Counter()
    data = bytearray()
    for t,o,h,l,c,v,is_open in rows:
        bar = Candle(t,o,h,l,c,v)
        if is_open != 0 or not legacy.day_stamp(start) <= t < legacy.day_stamp(end) or (previous is not None and t <= previous):
            raise PipelineError("Snapshot contains invalid, open or unordered candle")
        if previous is not None and t-previous > 60:
            gap = (t-previous)//60-1
            gaps += 1
            missing_minutes += gap
            largest_gap = max(largest_gap,gap)
        previous = t
        counts[datetime.fromtimestamp(t,timezone.utc).date().isoformat()] += 1
        data.extend((canonical([bar.time,bar.open,bar.high,bar.low,bar.close,bar.tick_volume])+"\n").encode())
    empty = [d.isoformat() for d in days(start,end) if not counts[d.isoformat()]]
    weekday_empty = [d for d in empty if date.fromisoformat(d).weekday() < 5]
    issues = []
    if not rows:
        issues.append("No closed candles")
    if coverage.get("missing_days") or coverage.get("inconsistent_days"):
        issues.append("Daily cache coverage is incomplete or inconsistent")
    if weekday_empty:
        issues.append("Full weekday without candles; verify holidays/source coverage")
    # Market-calendar gaps, weekend gaps and within-day holes are reported, not silently imputed.
    checksum = immutable_write(job_dir(root,job,"snapshots"),bytes(data),".jsonl")
    return dict(partition=kind,format=FORMAT,sha256=checksum,bytes=len(data),count=len(rows),
                start=start.isoformat(),end_exclusive=end.isoformat(),first=rows[0][0] if rows else None,last=rows[-1][0] if rows else None,
                total_days=(end-start).days,days_with_bars=len(counts),empty_days=empty,weekday_empty_days=weekday_empty,
                internal_gaps=gaps,internal_missing_minutes=missing_minutes,largest_gap_minutes=largest_gap,
                leading_missing_minutes=(rows[0][0]-legacy.day_stamp(start))//60 if rows else None,
                trailing_missing_minutes=(legacy.day_stamp(end)-60-rows[-1][0])//60 if rows else None,
                coverage_basis="user_declared_csv" if source=="csv" else "provider_daily_cache",
                issues=issues,quality="insufficient_data" if issues else "passed")


class HistoricalPipeline:
    def __init__(self, root, store, histories):
        from .dataset_versions import DatasetVersions
        self.root = Path(root)
        self.store = store
        self.versions = DatasetVersions(root, store)
        self.histories = histories
        self.queue = Queue()
        self.worker = None
        self.guard = threading.Lock()
        with store.tx() as db:
            db.execute("CREATE TABLE IF NOT EXISTS historical_cooldowns(source TEXT PRIMARY KEY, retry_at INTEGER NOT NULL)")

    def enqueue(self, owner, job, run):
        # A daemon worker permits service restart while a provider cooldown is active.
        # Registry recovery marks unfinished runs paused on the next startup.
        with self.guard:
            self.queue.put((owner,job,run))
            if self.worker is None or not self.worker.is_alive():
                self.worker = threading.Thread(target=self.work,daemon=True,name="hpr-history")
                self.worker.start()

    def work(self):
        while True:
            task = self.queue.get()
            try:
                self.run(*task)
            finally:
                self.queue.task_done()

    def upload(self, owner, job, content):
        self.store.overview(owner,job)
        if not content or len(content)>legacy.MAX_UPLOAD:
            raise PipelineError("CSV must be between 1 byte and 16 MiB")
        # Parse before accepting. A private content-addressed file is retained for restart.
        rows = legacy.parse_csv(content)
        checksum = immutable_write(job_dir(self.root,job,"uploads"),content,".csv")
        return {"sha256":checksum,"count":len(rows),"first":rows[0][0],"last":rows[-1][0]}

    def preview(self, owner, job, spec):
        self.store.overview(owner,job)
        result = {}
        if spec["source"] == "csv":
            raw = read_artifact(self.root,job,"uploads",spec["csv_sha"],".csv")
            rows = legacy.parse_csv(raw)
            for key,first,last in ranges(spec):
                selected = [r for r in rows if legacy.day_stamp(first)<=r[0]<legacy.day_stamp(last)]
                result[key] = dict(total_days=(last-first).days,cached_days=None,count=len(selected),missing_days=[],inconsistent_days=[],
                                   coverage_basis="user_declared_csv")
        else:
            history = self.histories[(spec["symbol"],spec["source"])]
            result = {key:cache_state(history,first,last) for key,first,last in ranges(spec)}
        return result

    def start(self, owner, job, spec):
        self.store.overview(owner,job)
        if spec["source"] == "csv":
            read_artifact(self.root,job,"uploads",spec["csv_sha"],".csv")
        result = self.store.reserve(owner,job,STAGE,spec,ENGINE)
        if not result["duplicate"]:
            self.enqueue(owner,job,result["run"])
        return result

    def start_version(self, owner, job, version_id, expected_sha256, confirmed):
        result = self.versions.bind(owner, job, version_id, expected_sha256, confirmed)
        if not result["duplicate"]:
            self.enqueue(owner, job, result["run"])
        return result

    def resume(self, owner, job, run_id):
        row = self.store.run(owner,job,run_id)
        if row["stage"] != STAGE or row["engine_version"] != ENGINE:
            raise PipelineError("Not a compatible Historical Data execution")
        run = self.store.resume(owner,job,run_id)
        self.enqueue(owner,job,run)
        return run

    def retry_at(self, source):
        with self.store.tx() as db:
            r = db.execute("SELECT retry_at FROM historical_cooldowns WHERE source=?",(source,)).fetchone()
            return r[0] if r else 0

    def set_cooldown(self, source, deadline):
        with self.store.tx() as db:
            db.execute("INSERT INTO historical_cooldowns VALUES (?,?) ON CONFLICT(source) DO UPDATE SET retry_at=max(retry_at,excluded.retry_at)",(source,deadline))

    def wait(self, seconds):
        time.sleep(seconds)

    def download_request(self, history, action, day, progress):
        for attempt in range(1,6):
            until = max(self.retry_at(history.source), history.job.get("retry_at") or 0)
            if until > time.time():
                progress(phase="waiting_retry",retry_at=until,retry_day=day,retry_attempt=attempt,retry_limit=5)
                self.wait(max(0,until-time.time()))
            progress(phase="downloading")
            try:
                value = action()
                progress(phase="downloading",retry_at=None,retry_day=None,retry_attempt=None,http_status=None)
                return value
            except httpx.HTTPError as error:
                delay = legacy.retry_delay(error,attempt)
                if delay is None:
                    raise
                deadline = int(time.time()+delay+1)
                self.set_cooldown(history.source,deadline)
                status = error.response.status_code if isinstance(error,httpx.HTTPStatusError) else None
                progress(phase="waiting_retry",retry_at=deadline,retry_day=day,retry_attempt=attempt,retry_limit=5,http_status=status)
                if attempt==5:
                    raise

    def acquire(self, history, spec, progress):
        progress(phase="waiting_for_cache")
        with history.lock:
            total = sum((last-first).days for _,first,last in ranges(spec))
            states = [cache_state(history,a,b) for _,a,b in ranges(spec)]
            if any(s["inconsistent_days"] for s in states):
                raise PipelineError("Existing cached day count mismatch; history preserved")
            done = sum(s["cached_days"] for s in states)
            reused = done
            progress(phase="downloading",total=total,done=done,reused_days=reused)
            if done == total:
                return {key:cache_state(history,first,last,True) for key,first,last in ranges(spec)}
            with httpx.Client(timeout=30,follow_redirects=False) as client:
                for _,start,end in ranges(spec):
                    state = cache_state(history,start,end)
                    pending = [date.fromisoformat(d) for d in state["missing_days"]]
                    fetch_rows = {}
                    first_available = last_available = None
                    if history.source=="forexsb" and pending:
                        fetched = self.download_request(history,lambda:legacy.fetch_forexsb(client,history.symbol,start,end),"ForexSB",progress)
                        for row in fetched:
                            d = datetime.fromtimestamp(row[0],timezone.utc).date()
                            fetch_rows.setdefault(d,[]).append(row)
                        if fetch_rows:
                            first_available,last_available=min(fetch_rows),max(fetch_rows)
                    for day in pending:
                        if history.source=="dukascopy":
                            rows = self.download_request(history,lambda:legacy.fetch_day(client,history.symbol,day),day.isoformat(),progress)
                        else:
                            # ForexSB is a rolling file; never mark unavailable leading/trailing weekdays as empty.
                            if not first_available or not first_available<=day<=last_available:
                                if day.weekday()<5 or not first_available or min(abs((day-first_available).days),abs((day-last_available).days))>2:
                                    continue
                            rows = fetch_rows.get(day,[])
                        history.save(rows,[(day.isoformat(),len(rows))])
                        done+=1
                        progress(phase="downloading",done=done)
            return {key:cache_state(history,first,last,True) for key,first,last in ranges(spec)}

    def quality_report(self,spec,acquired):
        from .execution import partition_quality
        plan=spec["quality_plan"]
        research=spec["ranges"]["research"]
        split=date.fromisoformat(plan["oos_start"])
        parts=[("training","research",date.fromisoformat(research["start"]),split),
               ("oos","research",split,date.fromisoformat(research["end_exclusive"]))]
        if "holdout" in spec["ranges"]:
            hold=spec["ranges"]["holdout"]
            parts.append(("holdout","holdout",date.fromisoformat(hold["start"]),date.fromisoformat(hold["end_exclusive"])))
        result={}
        for name,source,begin,finish in parts:
            a,b=legacy.day_stamp(begin),legacy.day_stamp(finish)
            candles=[Candle(*row[:6]) for row in acquired[source][1] if a<=row[0]<b]
            result[name]=partition_quality(candles,a,b,plan["thresholds"],120,detail_gaps=True)
        return result

    def run(self, owner, job, run):
        ident,attempt,spec=run["id"],run["attempt"],run["parameters"]
        state={}
        def progress(**changes):
            state.update(changes)
            self.store.checkpoint(owner,job,ident,attempt,state)
        try:
            progress(phase="preparing")
            if "data_version" in spec:
                payload = self.versions.materialize(owner, job, run)
                progress(phase="completed", data_version=spec["data_version"])
                self.store.finish(owner, job, ident, attempt, payload, "passed")
                return
            if spec["source"]=="csv":
                rows=legacy.parse_csv(read_artifact(self.root,job,"uploads",spec["csv_sha"],".csv"))
                acquired={key:({},[r for r in rows if legacy.day_stamp(first)<=r[0]<legacy.day_stamp(last)]) for key,first,last in ranges(spec)}
            else:
                acquired=self.acquire(self.histories[(spec["symbol"],spec["source"])],spec,progress)
            progress(phase="snapshot")
            partitions={}
            for key,first,last in ranges(spec):
                coverage,rows=acquired[key]
                partitions[key]=snapshot(self.root,job,key,first,last,rows,coverage,spec["source"])
            decision="passed" if all(p["quality"]=="passed" for p in partitions.values()) else "insufficient_data"
            payload=dict(dataset_version=1,symbol=spec["symbol"],source=spec["source"],period="M1",timezone="UTC",
                         price_side=spec["price_side"],csv_sha=spec["csv_sha"],partitions=partitions,
                         holdout_policy="reserved_not_for_optimization" if "holdout" in partitions else "not_reserved",
                         quality_scope="structural_and_daily_coverage_only")
            if spec.get("quality_plan"):
                reports=self.quality_report(spec,acquired)
                payload.update(quality_plan=spec["quality_plan"],quality_reports=reports,
                               quality_scope="locked_training_oos_holdout_utc_weekday")
                if any(report["decision"]!="passed" for report in reports.values()):
                    decision="insufficient_data"
            progress(phase="completed",retry_at=None)
            self.store.finish(owner,job,ident,attempt,payload,decision)
        except Exception as exc:
            LOG.exception("Historical pipeline attempt failed")
            try:
                self.store.interrupt(owner,job,ident,attempt,"failed",str(exc)[:500])
            except PipelineError:
                # A stale worker cannot overwrite another attempt.
                pass
