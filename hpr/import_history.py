"""One-time read-only migration from a legacy Biquote EURUSD SQLite snapshot."""
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

from .storage import Store, parse_bar

REQUIRED = {"time", "open", "high", "low", "close"}
UPSERT = """
INSERT INTO candles(time,open,high,low,close,tick_volume,is_open)
VALUES(:time,:open,:high,:low,:close,:tick_volume,:is_open)
ON CONFLICT(time) DO UPDATE SET
  open=excluded.open, high=excluded.high, low=excluded.low,
  close=excluded.close, tick_volume=COALESCE(excluded.tick_volume,candles.tick_volume),
  is_open=0
WHERE candles.is_open=1
"""


def import_history(source, destination, *, assume_closed=False, dry_run=False):
    source = Path(source).expanduser().resolve(strict=True)
    destination = Path(destination).expanduser().resolve()
    if source == destination or (destination.exists() and source.samefile(destination)):
        raise ValueError("source and destination must be different files")
    stats = dict(scanned=0, closed=0, skipped_open=0, changed=0,
                 first_time=None, last_time=None, dry_run=dry_run)
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=10)) as src:
        src.row_factory = sqlite3.Row
        src.execute("BEGIN")
        columns = {r[1] for r in src.execute("PRAGMA table_info(candles)")}
        if not REQUIRED <= columns:
            raise ValueError("source must contain candles(time,open,high,low,close)")
        has_state = "is_open" in columns
        if not has_state and not assume_closed:
            raise ValueError("source has no is_open column; use --assume-closed only for verified closed-only legacy data")
        # Legacy db-gold did not store is_open; its collector writes closed bars only.
        volume_col = "tick_volume" if "tick_volume" in columns else "NULL AS tick_volume"
        state_col = "is_open" if has_state else "0 AS is_open"
        rows = src.execute("SELECT time,open,high,low,close," + volume_col + "," +
                           state_col + " FROM candles ORDER BY time")

        def iterate(target=None):
            previous = None
            for row in rows:
                stats["scanned"] += 1
                stamp = row["time"]
                if type(stamp) is not int or stamp < 0 or stamp % 60:
                    raise ValueError("legacy candle time must be nonnegative UTC Unix seconds aligned to 1 minute")
                if previous is not None and stamp <= previous:
                    raise ValueError("duplicate or non-increasing source timestamp")
                previous = stamp
                if type(row["is_open"]) is not int or row["is_open"] not in (0, 1):
                    raise ValueError("invalid legacy candle state")
                try:
                    iso = datetime.fromtimestamp(stamp, timezone.utc).isoformat()
                except (ValueError, OSError, OverflowError) as exc:
                    raise ValueError("invalid legacy candle time") from exc
                candle = parse_bar(dict(openTime=iso, open=row["open"], high=row["high"],
                                        low=row["low"], close=row["close"],
                                        tickVolume=row["tick_volume"],
                                        isOpen=bool(row["is_open"])))
                if candle["is_open"]:
                    stats["skipped_open"] += 1
                    continue
                stats["closed"] += 1
                if stats["first_time"] is None:
                    stats["first_time"] = stamp
                stats["last_time"] = stamp
                if target is not None:
                    stats["changed"] += target.execute(UPSERT, candle).rowcount

        if dry_run:
            iterate()
        else:
            store = Store(destination)
            # Entire import is atomic and cannot mark the collector as online.
            # Existing closed HPR rows take precedence over a legacy snapshot.
            with closing(store.connect()) as dst, dst:
                dst.execute("BEGIN IMMEDIATE")
                iterate(dst)
    return stats
