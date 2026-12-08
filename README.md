# HPR Phase 1 — independent XAUUSD 1-minute data service

Scope: **collector, durable SQLite, read-only internal API only**. No dashboard, indicators or trading logic.

## Install on Linux (Python 3.11+)

```bash
git clone --branch feat/phase1-gold-data https://github.com/sina1991/hpr.git
cd hpr
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
```

By default, the SQLite file is stored outside the repository at `$HOME/.local/share/hpr/xauusd.sqlite3`, or under `$XDG_DATA_HOME/hpr` if set. Override via `HPR_DB_PATH`; set the directory ownership for your service account. No real database, tokens, or secrets are committed. Set `HPR_BIQUOTE_TOKEN` to an environment secret if Biquote requires a Bearer token. Other options are documented in `.env.example`.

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

The HTTP service defaults to `127.0.0.1:8000`, not a public interface. The API reads SQLite only, never Biquote. `/api/v1/price` returns the **latest observed** close, timestamp, Biquote source and whether the candle is still open; it returns HTTP 404 if empty. `/api/v1/candles` selects the most recent matching candles, returns them oldest-to-newest, and supports `limit` (1..10000), `start_time`, `end_time`, `include_open`. The API history cap is unrelated to the 300-per-request upstream cap.

Each collector fetch sends `interval=1m` and a request `limit<=300` to `https://biquote.io/api/XAUUSD/ohlc`. New batches overlap stored history without duplicates. Backfill requests older UTC data using the upstream `to` parameter, stops if no older closed bars are returned, and stores its progress in SQLite. `HPR_BACKFILL_PAGES` (default 20) controls one-shot backfill work; periodic runs advance by one page per poll. SQLite can hold any number of rows subject to disk capacity. Empty gaps are never filled with fabricated candles. Open bars may update and close, closed bars cannot reopen. Closed bars may be corrected by later closed upstream values. The collector uses a Linux advisory lock to prevent duplicate workers.

## Market hours

The exact Biquote XAUUSD opening/closing times, holiday calendar and account-specific retention policy were **not independently verified**. Therefore the default market state in `/health` is `unknown`, not a made-up schedule. Unknown state permits ordinary polling. Once the source's actual trading schedule is confirmed, explicitly set `HPR_MARKET_TIMEZONE` (IANA zone), `HPR_MARKET_OPEN=HH:MM` (Sunday reopening), and `HPR_MARKET_CLOSE=HH:MM` (Friday close), e.g. through environment variables. The service treats Saturday and the closed parts of Friday/Sunday as normal weekly closure; no API error is inferred from missing candles. The configured window automatically accounts for DST but reports `schedule_verified=false`, as external holidays are not confirmed.

## Tests

```bash
python -m pytest -q
# Explicitly opt into one real Biquote request; never touches your SQLite:
HPR_LIVE_SMOKE=1 python -m pytest -q -m live
```

Mock-based tests cover overlaps, >300 stored records, malformed bars, persistence, provisional-to-closed transitions, API contract, market schedule, backfill and error reporting. Actual Biquote accessibility/pagination is unverified until running the optional live smoke test.

See `REFERENCE_BASELINES.md` for the pinned reference repositories and SHA values. No merge to `main` is performed.
