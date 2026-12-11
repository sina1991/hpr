"""Independent UTC M1 history, with atomic imports and a daily Dukascopy cache."""
from calendar import monthrange
from contextlib import closing
import csv
from datetime import date, datetime, time as day_time, timedelta, timezone
import io
import gzip
import logging
import lzma
import math
from pathlib import Path
import sqlite3
import struct
import threading
import time

import httpx

from .backtest.engine import Candle
from .storage import Store

SYMBOLS = {"XAUUSD": 1000, "EURUSD": 100000}
MAX_DAYS = 93
MAX_UPLOAD = 16 * 1024 * 1024
BACKTEST_SLOT = threading.BoundedSemaphore(1)
RECORD = struct.Struct(">IIIIIf")
FOREXSB_RECORD = struct.Struct("<7i")
LOGGER = logging.getLogger(__name__)


def history_range(months, today=None):
    if months not in (1, 3, 4):
        raise ValueError("Choose one, three or four months")
    today = today or datetime.now(timezone.utc).date()
    year, month = divmod(today.year * 12 + today.month - 1 - months, 12)
    return date(year, month + 1, min(today.day, monthrange(year, month + 1)[1])), today


def day_stamp(day):
    return int(datetime.combine(day, day_time(), timezone.utc).timestamp())


def decode_day(payload, symbol, day):
    if not payload:
        return []
    decoder = lzma.LZMADecompressor(format=lzma.FORMAT_AUTO, memlimit=64 * 1024 * 1024)
    raw = decoder.decompress(payload, max_length=1440 * RECORD.size + 1)
    if not decoder.eof or decoder.unused_data or len(raw) % RECORD.size or len(raw) > 1440 * RECORD.size:
        raise ValueError("Invalid Dukascopy M1 file")
    scale = SYMBOLS[symbol]
    result = []
    previous = -1
    for offset, op, close, low, high, volume in RECORD.iter_unpack(raw):
        if not 0 <= offset < 86400 or offset % 60 or offset <= previous or not math.isfinite(volume) or volume < 0:
            raise ValueError("Invalid Dukascopy record")
        previous = offset
        # Dukascopy may pad periods with a flat, zero-volume bar.
        if volume == 0 and op == close == low == high:
            continue
        bar = Candle(day_stamp(day) + offset, op / scale, high / scale, low / scale, close / scale)
        result.append((bar.time, bar.open, bar.high, bar.low, bar.close, None, 0))
    return result


def fetch_day(client, symbol, day):
    url = f"https://datafeed.dukascopy.com/datafeed/{symbol}/{day.year}/{day.month - 1:02d}/{day.day:02d}/BID_candles_min_1.bi5"
    for attempt in range(3):
        try:
            response = client.get(url)
            if response.status_code == 404:
                return []
            response.raise_for_status()
            return decode_day(response.content, symbol, day)
        except httpx.HTTPError as error:
            if attempt == 2:
                raise ValueError(f"Dukascopy load failed for {day}: {error}") from error
            time.sleep(2 ** attempt)



def decode_forexsb(payload, symbol, start, end):
    """The public ForexSB data app's little-endian M1 records include spread."""
    if payload.startswith(b"\x1f\x8b"):
        with gzip.GzipFile(fileobj=io.BytesIO(payload)) as stream:
            payload = stream.read(8 * 1024 * 1024 + 1)
    if not payload or len(payload) > 8 * 1024 * 1024 or len(payload) % FOREXSB_RECORD.size:
        raise ValueError("Invalid ForexSB M1 file")
    epoch = day_stamp(date(2000, 1, 1))
    previous = -1
    rows = []
    scale = SYMBOLS[symbol]
    lower, upper = day_stamp(start), day_stamp(end)
    for minute, op, high, low, close, volume, spread in FOREXSB_RECORD.iter_unpack(payload):
        stamp = epoch + minute * 60
        if minute <= previous or min(volume, spread) < 0:
            raise ValueError("Invalid ForexSB record")
        previous = minute
        if lower <= stamp < upper:
            bar = Candle(stamp, op / scale, high / scale, low / scale, close / scale)
            rows.append((bar.time, bar.open, bar.high, bar.low, bar.close, None, 0))
    if not rows:
        raise ValueError("ForexSB has no candles in the requested period")
    return rows


def fetch_forexsb(client, symbol, start, end):
    url = f"https://data.forexsb.com/datafeed/data/dukascopy/{symbol}1.lb.gz"
    response = client.get(url, headers={"X-Client": "data-app"})
    response.raise_for_status()
    return decode_forexsb(response.content, symbol, start, end)


def csv_stamp(value):
    value = value.strip()
    if value.isdecimal():
        stamp = int(value)
        if stamp >= 10**12:
            if stamp % 1000:
                raise ValueError("Fractional timestamp")
            stamp //= 1000
        return stamp
    parsed = datetime.fromisoformat(value.replace(".", "-", 2) if value[:10].count(".") == 2 else value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    if parsed.utcoffset() != timedelta(0) or parsed.microsecond:
        raise ValueError("CSV timestamps must be UTC")
    return int(parsed.timestamp())


def parse_csv(payload, now=None):
    """ForexSB MetaTrader CSV, or named timestamp/OHLC CSV (UTC)."""
    now = int(time.time()) if now is None else now
    text = payload.decode("utf-8-sig")
    try:
        dialect = csv.Sniffer().sniff("\n".join(text.splitlines()[:20]), delimiters=",;\t")
    except csv.Error as error:
        raise ValueError("Invalid CSV delimiter") from error
    records = csv.reader(io.StringIO(text), dialect)
    first = next(records, None)
    if not first:
        raise ValueError("CSV is empty")
    names = [name.strip().lower().strip("<>") for name in first]
    has_header = all(name in names for name in ("open", "high", "low", "close"))
    if not has_header:
        from itertools import chain
        records = chain([first], records)
    rows = {}
    for index, row in enumerate(records, 2 if has_header else 1):
        if not row or not any(row):
            continue
        try:
            if has_header:
                values = dict(zip(names, row, strict=True))
                stamp = values.get("timestamp") or values.get("datetime") or " ".join((values.get("date", ""), values.get("time", ""))).strip()
                prices = [float(values[key]) for key in ("open", "high", "low", "close")]
                volume = values.get("tick_volume") or values.get("tickvol")
                volume = int(volume) if volume else None
            else:
                if " " in row[0].strip() or "T" in row[0]:
                    stamp, prices_start = row[0], 1
                else:
                    stamp, prices_start = " ".join(row[:2]), 2
                prices = [float(value) for value in row[prices_start:prices_start+4]]
                # ForexSB's generic volume column has no verified tick-count contract.
                volume = None
            bar = Candle(csv_stamp(stamp), *prices, tick_volume=volume)
            if bar.time + 60 > now:
                raise ValueError("Candle is not closed")
            record = (bar.time, bar.open, bar.high, bar.low, bar.close, bar.tick_volume, 0)
            if bar.time in rows and rows[bar.time] != record:
                raise ValueError("Conflicting duplicate candle")
            rows[bar.time] = record
        except (ValueError, KeyError, TypeError, OverflowError) as error:
            raise ValueError(f"CSV row {index}: {error}") from error
    if not rows:
        raise ValueError("CSV has no closed candles")
    return sorted(rows.values())


class HistoricalData:
    def __init__(self, path, symbol, source):
        self.path = Path(path)
        self.symbol = symbol
        self.source = source
        self.store = Store(self.path)
        self.lock = threading.Lock()
        self.job = {"status": "idle"}
        with closing(self.store.connect()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS historical_days (day TEXT PRIMARY KEY, bars INTEGER NOT NULL)")

    def info(self):
        first, last, count = self.store.bounds()
        with closing(self.store.connect()) as db:
            empty = [row[0] for row in db.execute("SELECT day FROM historical_days WHERE bars=0 ORDER BY day")]
            known = db.execute("SELECT count(*) FROM historical_days").fetchone()[0]
        return dict(symbol=self.symbol, source=self.source, period="M1", price_side={"dukascopy": "bid", "forexsb": "provider", "csv": "uploaded"}[self.source], first=first, last=last, count=count, cached_days=known, empty_days=empty, job=self.job.copy())

    def save(self, rows, days=()):
        with closing(self.store.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            for row in rows:
                existing = db.execute("SELECT time,open,high,low,close,tick_volume,is_open FROM candles WHERE time=?", (row[0],)).fetchone()
                if existing is not None and tuple(existing) != tuple(row):
                    raise ValueError(f"Conflicting candle at UTC timestamp {row[0]}; existing history preserved")
                if existing is None:
                    db.execute("INSERT INTO candles VALUES(?,?,?,?,?,?,?)", row)
            db.executemany("INSERT INTO historical_days VALUES(?,?)", days)

    def start_download(self, months):
        start, end = history_range(months)
        if self.source not in ("dukascopy", "forexsb"):
            raise ValueError("Select an automatic data source")
        if not self.lock.acquire(blocking=False):
            raise ValueError("A historical import is already running")
        self.job = {"status": "running", "start": day_stamp(start), "end": day_stamp(end) - 60, "done": 0, "total": (end-start).days}
        try:
            threading.Thread(target=self.download, args=(start, end), daemon=True).start()
        except Exception:
            self.lock.release()
            raise
        return self.job.copy()

    def download(self, start, end):
        try:
            with closing(self.store.connect()) as db:
                cached = {row[0] for row in db.execute("SELECT day FROM historical_days")}
            rows, days = [], []
            with httpx.Client(timeout=30, follow_redirects=False) as client:
                forexsb_rows = {}
                if self.source == "forexsb" and any((start + timedelta(days=i)).isoformat() not in cached for i in range((end-start).days)):
                    for row in fetch_forexsb(client, self.symbol, start, end):
                        day = datetime.fromtimestamp(row[0], timezone.utc).date().isoformat()
                        forexsb_rows.setdefault(day, []).append(row)
                for offset in range((end-start).days):
                    day = start + timedelta(days=offset)
                    if day.isoformat() not in cached:
                        bars = fetch_day(client, self.symbol, day) if self.source == "dukascopy" else forexsb_rows.get(day.isoformat(), [])
                        rows.extend(bars)
                        days.append((day.isoformat(), len(bars)))
                    self.job = dict(self.job, done=offset+1)
            if not rows:
                with closing(self.store.connect()) as db:
                    existing = db.execute("SELECT 1 FROM candles WHERE time>=? AND time<? LIMIT 1", (day_stamp(start), day_stamp(end))).fetchone()
                if existing is None:
                    raise ValueError("No historical candles returned in the requested period")
            self.save(rows, days)
            self.job = dict(self.job, status="finished")
        except (ValueError, OSError, sqlite3.Error, lzma.LZMAError, httpx.HTTPError, ImportError) as error:
            self.job = dict(self.job, status="failed", error=str(error))
        except Exception:
            LOGGER.exception("Historical download failed")
            self.job = dict(self.job, status="failed", error="Download failed; see service log")
        finally:
            self.lock.release()

    def import_csv(self, payload):
        if self.source != "csv":
            raise ValueError("Select CSV to import a file")
        if not self.lock.acquire(blocking=False):
            raise ValueError("A historical import is already running")
        try:
            rows = parse_csv(payload)
            self.save(rows)
            return self.info()
        finally:
            self.lock.release()


def create_historical_app(directory, root_path=""):
    from .dashboard import create_app
    root = Path(directory).expanduser().resolve()

    def market_app(symbol, source, suffix):
        data = HistoricalData(root / f"{symbol.lower()}-{source}" / "candles.sqlite3", symbol, source)
        return create_app(data.path, historical=data, root_path=root_path.rstrip("/") + suffix,
                          historical_root=root_path)

    app = market_app("XAUUSD", "dukascopy", "")
    for symbol, source, suffix in (("XAUUSD", "csv", "/csv"), ("XAUUSD", "forexsb", "/forexsb"),
                                   ("EURUSD", "dukascopy", "/eurusd"), ("EURUSD", "forexsb", "/eurusd-forexsb"),
                                   ("EURUSD", "csv", "/eurusd-csv")):
        app.mount(suffix, market_app(symbol, source, suffix))
    return app
