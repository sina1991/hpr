# HPR Phase 1 — independent XAUUSD 1-minute data service

Scope: **collector, durable SQLite, read-only internal API only**. No dashboard, indicators or trading logic.

## Install on Linux (Python 3.11+)

```bash
git clone --branch v1.0.0 https://github.com/sina1991/hpr.git
cd hpr
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
```

By default, the SQLite file is stored outside the repository at `$HOME/.local/share/hpr/xauusd.sqlite3`, or under `$XDG_DATA_HOME/hpr` if set. Override via `HPR_DB_PATH`; set the directory ownership for your service account. No real database, tokens, or secrets are committed. Set `HPR_BIQUOTE_TOKEN` to an environment secret if Biquote requires a Bearer token. Other options are documented in `.env.example`.

## Optional: seed historical data from the previous VPS database

Use only a verified XAUUSD 1-minute Biquote source. Stop the new HPR Collector
until the one-time import completes. Leave the existing producer untouched.
A SQLite online backup produces a consistent snapshot even if its writer is active;
do not simply copy a live WAL-mode database.

```bash
export LEGACY_DB=/absolute/path/to/old/xauusd.db
export SNAPSHOT="$HOME/hpr-history-snapshot.sqlite3"
python3 - <<'PYBACKUP'
import os, sqlite3
from pathlib import Path
from contextlib import closing
source = Path(os.environ["LEGACY_DB"]).resolve(strict=True)
dest = Path(os.environ["SNAPSHOT"]).expanduser().resolve()
if source == dest or dest.exists():
    raise SystemExit("Choose a new snapshot path outside the repository")
with closing(sqlite3.connect(source.as_uri()+"?mode=ro", uri=True)) as src, closing(sqlite3.connect(dest)) as dst:
    src.backup(dst)
PYBACKUP
```

If the old and new systems are on separate VPSs, transfer only the snapshot
securely (for example via SCP) to a private path on the new VPS. Never commit
the snapshot or a real database to Git.

```bash
# Run from the new HPR checkout after activating its virtual environment.
export HPR_DB_PATH="$HOME/.local/share/hpr/xauusd.sqlite3"
python -m hpr import-history --source "$SNAPSHOT" --dry-run
python -m hpr import-history --source "$SNAPSHOT"
```

The source must contain a candles table with UTC Unix seconds in `time`, OHLC,
and optionally `tick_volume` and `is_open`. If `is_open` is absent, HPR refuses
to import by default. For the verified db-gold closed-only schema, add
`--assume-closed` to both commands. Do not use that flag unless the old collector
actually stores only closed candles.

Migration validates every record, skips provisional candles, inserts all valid
closed history without a 300-row storage cap, preserves existing closed HPR
records on overlap, and rolls back the entire import on invalid data. Re-running
it is safe and does not update the last successful Biquote poll timestamp.
The source is read-only; the snapshot is never used by HPR after import.
Run the independent Collector and API as below. A persistent catch-up cursor
attempts to bridge a stale imported history and the newest upstream page when
the API supports older data; if it cannot make progress it stops without
fabricating candles.

## Start collector and API

```bash
# One-time bootstrapping (300 candle max per upstream request)
python -m hpr collect --once
# Ongoing collection (first shell)
python -m hpr collect
# Local read-only API (second shell)
python -m hpr api

curl -s http://127.0.0.1:8000/health
curl -s http://127.0.0.1:8000/api/v1/price
curl -s 'http://127.0.0.1:8000/api/v1/candles?limit=500&include_open=false'
curl -s 'http://127.0.0.1:8000/api/v1/candles?start_time=1794000000&end_time=1794010000&limit=1000'
```

The HTTP service defaults to `127.0.0.1:8000`, not a public interface. The API opens SQLite in read-only mode, never creates a database, and never contacts Biquote. Start the collector or import history first. `/api/v1/price` returns the **latest observed** close, timestamp, Biquote source and whether the candle is still open; it returns HTTP 404 if empty. `/api/v1/candles` selects the most recent matching candles, returns them oldest-to-newest, and supports `limit` (1..10000), `start_time`, `end_time`, `include_open`. The API history cap is unrelated to the 300-per-request upstream cap.

Each collector fetch sends `interval=1m` and a request `limit<=300` to `https://biquote.io/api/XAUUSD/ohlc`. Biquote can return one additional open candle beyond the requested limit; the client accepts that only if the extra-sized response contains exactly one open candle. Outgoing requests remain capped at 300. New batches overlap stored history without duplicates. Backfill requests older UTC data using the upstream `to` parameter, stops if no older closed bars are returned, and stores its progress in SQLite. `HPR_BACKFILL_PAGES` (default 20) controls one-shot backfill work; periodic runs advance by one page per poll. SQLite can hold any number of rows subject to disk capacity. Empty gaps are never filled with fabricated candles. Open bars may update and close, closed bars cannot reopen. Closed bars may be corrected by later closed upstream values. The collector uses a Linux advisory lock to prevent duplicate workers.

## Market hours

The [Biquote API reference](https://api.biquote.io/docs/) distinguishes market closure from API errors but does not establish the exact XAUUSD session timetable. The exact Biquote XAUUSD opening/closing times, holiday calendar and account-specific retention policy were **not independently verified**. Therefore the default market state in `/health` is `unknown`, not a made-up schedule. Unknown state permits ordinary polling. Once the source's actual trading schedule is confirmed, explicitly set `HPR_MARKET_TIMEZONE` (IANA zone), `HPR_MARKET_OPEN=HH:MM` (Sunday reopening), and `HPR_MARKET_CLOSE=HH:MM` (Friday close), e.g. through environment variables. The service treats Saturday and the closed parts of Friday/Sunday as normal weekly closure; no API error is inferred from missing candles. The configured window automatically accounts for DST but reports `schedule_verified=false`, as external holidays are not confirmed.

## Tests

```bash
python -m pytest -q
# Explicitly opt into one real Biquote request; never touches your SQLite:
HPR_LIVE_SMOKE=1 python -m pytest -q -m live
```

Mock-based tests cover overlaps, >300 stored records, malformed bars, persistence, provisional-to-closed transitions, API contract, market schedule, backfill and error reporting. Actual Biquote accessibility/pagination is unverified until running the optional live smoke test.

See `REFERENCE_BASELINES.md` for the pinned reference repositories and SHA values. No merge to `main` is performed.

## پیش‌نمایش اتصال به ورود مشترک (v1.1.0-rc.1)

ابزار آزمایشی `scripts/login-catalog.sh` پروژهٔ HPR را در فهرست موجود
مخزن `sina1991/login` ثبت می‌کند. ابزار ثبت از commit ثابت دریافت می‌شود
و قبل از اجرا با SHA-256 بررسی می‌شود. ثبت تکراری با همان URL تغییری
ایجاد نمی‌کند. اگر فهرست وجود نداشته باشد، دستور با خطا متوقف می‌شود.

این دستور برای آزمون محلی فهرست است. احراز هویت OIDC و پنل روی میزبان
هنوز آماده نیستند. API را روی loopback نگه دارید.

```bash
bash scripts/login-catalog.sh /path/to/test-catalog.sqlite3 https://hpr.example.com
```

[راهنمای فارسی نصب آزمایشی روی Ubuntu](docs/install-ubuntu-fa.md)

برای اجرای ماندگار روی Ubuntu و نصب آزمایشی ورود مشترک، از
[راهنمای فارسی نصب](docs/install-ubuntu-fa.md) استفاده کنید.
