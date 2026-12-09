from contextlib import closing
from datetime import datetime
import math
from pathlib import Path
import sqlite3
import time

SOURCE = 'Biquote'
SYMBOL = 'XAUUSD'
INTERVAL = '1m'

def parse_bar(bar):
    if not isinstance(bar, dict) or type(bar.get('isOpen')) is not bool:
        raise ValueError('invalid candle state')
    stamp = bar.get('openTime')
    if not isinstance(stamp, str) or len(stamp) > 64:
        raise ValueError('invalid candle timestamp')
    try:
        dt = datetime.fromisoformat(stamp.replace('Z', '+00:00'))
    except (ValueError, OverflowError) as exc:
        raise ValueError('invalid candle timestamp') from exc
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError('candle timestamp must include a timezone')
    timestamp = int(dt.timestamp())
    if timestamp < 0 or timestamp % 60 != 0 or dt.microsecond:
        raise ValueError('invalid one-minute candle timestamp')
    prices = []
    for key in ('open', 'high', 'low', 'close'):
        raw = bar.get(key)
        if isinstance(raw, bool):
            raise ValueError('invalid candle price')
        try:
            number = float(raw)
        except (TypeError, ValueError, OverflowError):
            raise ValueError('invalid candle price') from None
        if not math.isfinite(number) or number <= 0:
            raise ValueError('invalid candle price')
        prices.append(number)
    op, high, low, close = prices
    if low > min(op, close) or high < max(op, close) or low > high:
        raise ValueError('inconsistent candle prices')
    volume = bar.get('tickVolume')
    if volume is not None:
        if isinstance(volume, bool):
            raise ValueError('invalid tick volume')
        try:
            numeric = float(volume)
        except (TypeError, ValueError, OverflowError):
            raise ValueError('invalid tick volume') from None
        if not math.isfinite(numeric) or not numeric.is_integer() or not 0 <= numeric < 2**63:
            raise ValueError('invalid tick volume')
        volume = int(numeric)
    return {'time': timestamp, 'open': op, 'high': high, 'low': low, 'close': close,
            'tick_volume': volume, 'is_open': int(bar['isOpen'])}

def parse_batch(bars, limit=300):
    # Biquote can return the requested closed candles plus one live candle.
    if not isinstance(bars, list) or len(bars) > limit + 1:
        raise ValueError('invalid candle collection')
    parsed = [parse_bar(b) for b in bars]
    if len(parsed) > limit and sum(b['is_open'] for b in parsed) != 1:
        raise ValueError('upstream exceeded candle limit without one open candle')
    return parsed

class Store:
    def __init__(self, path, *, read_only=False):
        self.path = Path(path).expanduser().resolve()
        self.read_only = read_only
        if read_only:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with closing(self.connect()) as db, db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS candles (
                    time INTEGER PRIMARY KEY, open REAL NOT NULL, high REAL NOT NULL,
                    low REAL NOT NULL, close REAL NOT NULL, tick_volume INTEGER,
                    is_open INTEGER NOT NULL CHECK(is_open IN (0,1))
                );
                CREATE TABLE IF NOT EXISTS price_samples (
                    observed_at INTEGER PRIMARY KEY,
                    source_time INTEGER NOT NULL,
                    price REAL NOT NULL,
                    is_open INTEGER NOT NULL CHECK(is_open IN (0,1)),
                    source TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS collector_status (
                    key TEXT PRIMARY KEY, value TEXT NOT NULL
                );
            ''')

    def connect(self):
        db = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=10) if self.read_only else sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA busy_timeout=10000')
        return db

    def set_status(self, key, value):
        with closing(self.connect()) as db, db:
            db.execute('INSERT INTO collector_status(key,value) VALUES(?,?) '
                       'ON CONFLICT(key) DO UPDATE SET value=excluded.value', (key, str(value)))

    def status(self):
        with closing(self.connect()) as db, db:
            return dict(db.execute('SELECT key,value FROM collector_status').fetchall())

    def save_bars(self, bars, historical=False, observed_at=None):
        parsed = parse_batch(bars)
        if historical:
            parsed = [b for b in parsed if not b['is_open']]
        latest_open = max((b['time'] for b in parsed if b['is_open']), default=None)
        changed = 0
        with closing(self.connect()) as db, db:
            for b in parsed:
                if b['is_open'] and b['time'] != latest_open:
                    continue
                changed += db.execute('''
                    INSERT INTO candles(time,open,high,low,close,tick_volume,is_open)
                    VALUES(:time,:open,:high,:low,:close,:tick_volume,:is_open)
                    ON CONFLICT(time) DO UPDATE SET
                        open=excluded.open,high=excluded.high,low=excluded.low,
                        close=excluded.close,tick_volume=excluded.tick_volume,is_open=excluded.is_open
                    WHERE (candles.is_open=1 OR excluded.is_open=0)
                      AND (candles.open IS NOT excluded.open OR candles.high IS NOT excluded.high
                        OR candles.low IS NOT excluded.low OR candles.close IS NOT excluded.close
                        OR candles.tick_volume IS NOT excluded.tick_volume
                        OR candles.is_open IS NOT excluded.is_open)
                ''', b).rowcount
            if not historical and observed_at is not None and parsed:
                latest = max(parsed, key=lambda b: (b['time'], b['is_open']))
                # Record real observations only; no fabricated samples during stale/closed periods.
                if latest['is_open'] and 0 <= observed_at-latest['time'] < 120:
                    db.execute("INSERT OR IGNORE INTO price_samples VALUES(?,?,?,?,?)",
                               (observed_at,latest['time'],latest['close'],1,SOURCE))
            if not historical:
                db.execute("INSERT INTO collector_status(key,value) VALUES('last_success',?) "
                           "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(time.time()),))
                db.execute("INSERT INTO collector_status(key,value) VALUES('error','') "
                           "ON CONFLICT(key) DO UPDATE SET value='' ")
        return changed

    def bounds(self):
        with closing(self.connect()) as db, db:
            row = db.execute('SELECT MIN(time),MAX(time),COUNT(*) FROM candles WHERE is_open=0').fetchone()
            return row[0], row[1], row[2]

    def count(self):
        with closing(self.connect()) as db, db:
            return db.execute('SELECT count(*) FROM candles').fetchone()[0]

    @staticmethod
    def _render(row):
        return {**dict(row), 'is_open': bool(row['is_open'])}

    def latest(self, *, closed_only=False):
        with closing(self.connect()) as db, db:
            where = 'WHERE is_open=0 ' if closed_only else ''
            row = db.execute('SELECT * FROM candles ' + where + 'ORDER BY time DESC LIMIT 1').fetchone()
            return self._render(row) if row else None

    def candles(self, limit=100, start_time=None, end_time=None, include_open=True):
        if type(limit) is not int or limit < 1 or limit > 10000:
            raise ValueError('invalid limit')
        if type(include_open) is not bool:
            raise ValueError('invalid include_open')
        for value in (start_time, end_time):
            if value is not None and (type(value) is not int or not 0 <= value < 2**63):
                raise ValueError('invalid time')
        if start_time is not None and end_time is not None and start_time > end_time:
            raise ValueError('start_time must be less than or equal to end_time')
        clauses, params = [], []
        if not include_open:
            clauses.append('is_open=0')
        if start_time is not None:
            clauses.append('time>=?'); params.append(start_time)
        if end_time is not None:
            clauses.append('time<=?'); params.append(end_time)
        where = ' WHERE ' + ' AND '.join(clauses) if clauses else ''
        with closing(self.connect()) as db, db:
            rows = db.execute('SELECT * FROM candles' + where + ' ORDER BY time DESC LIMIT ?', (*params, limit)).fetchall()
        return [self._render(row) for row in reversed(rows)]
