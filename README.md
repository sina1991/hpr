# HPR — Gold/USD and EUR/USD research

HPR provides a market-data collector, read-only API, and a research dashboard with Replay and Backtest.

برای کار روی داشبورد و استراتژی‌ها در شاخهٔ `hprtest`، از
[راهنمای ایجنت](AGENTS.md)، [راهنمای توسعهٔ استراتژی](docs/strategy-development-fa.md)
و [راهنمای استقرار HPR Test](docs/hprtest-fa.md) شروع کنید.
[راهنمای نصب داشبورد Gold و EUR/USD](docs/install-markets-fa.md) مسیر استقرار هر دو بازار را پوشش می‌دهد. بخش‌های انگلیسی زیر سابقهٔ نسخه‌های اولیه‌اند.

[راهنمای نصب و استفادهٔ HPR Historical Data](docs/hpr-historical-data-fa.md)

## Install on Linux (Python 3.11+)

```bash
git clone --branch feat/phase1-gold-data https://github.com/sina1991/hpr.git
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

## Historical backtest (v1.0.1 development)

Run offline against the existing `HPR_DB_PATH` (same default as collector).
No broker, network access, database writes or user accounts are involved.

```bash
python -m hpr backtest --help
python -m hpr backtest --strategy sma --fast 10 --slow 30 --strategy breakout --lookback 20 --capital 10000 --quantity 1 --spread 0.30 --slippage 0.05 --commission 0.10 > backtest-report.json
```

Cost values above are illustrative inputs, not measured broker costs. Defaults
for costs are zero. Quantity is fixed troy ounces, spread is full USD/oz,
slippage is adverse USD/oz per fill and commission is USD per fill.
Optional `--start` and `--end` are inclusive UTC Unix candle-open timestamps.
All matching closed candles are loaded in chronological order without the API
limit. Each strategy gets the same in-memory snapshot and separate simulated
capital. Reports contain parameters, data hash, gaps (including normal market
closures), trades, equity curve and metrics. JSON null profit factor indicates
no losing trades. Equity drawdown is sampled at candle closes; no intrabar
drawdown claim. Signals use only the current and earlier closed candles and
execute at the next observed open (possibly after a gap). Open positions are
liquidated at the final close; the last signal is not executed. The simulator
does not fabricate candles or model margin, leverage, stop orders, liquidity,
financing, or broker-specific execution. Results are hypothetical, not a
prediction of future returns.

To implement a custom strategy, create an independent class implementing
`on_bar(Candle) -> int` (target position -1 short, 0 flat, +1 long), and
pass a fresh instance to `hpr.backtest.run`. Register it in the CLI to expose
it to command-line users. Example SMA and breakout strategies are research
fixtures, not recommended trading systems.

### Spike / P-Gap detection (research stage)

```bash
python -m hpr scan-spike --min-body-ratio 0.6 --min-close-location 0.75 > spike-report.json
```

Three consecutive closed 1m candles A, B, C: bullish gap if C.low > A.high;
bearish gap if C.high < A.low. Equality is not a gap. Confirmation is at
C's close (C.time + 60). A discontinuity resets the window (including
weekends). No synthetic bars. All geometric gaps are reported, independently
of spike qualification. The middle candle must be directional, have a body
at least 60% of its range, and close in the directional outer 25% of its
range by default. These adjustable thresholds are HPR research assumptions,
not universal Al Brooks rules. Minimum gap defaults to zero USD/oz.
The detector operates incrementally on closed bars and can be reused in
historical replay or future live simulation. No entry, exit, broker or live
daemon is implemented by this detection stage. Immediate and pullback entry
variants remain separate future research tasks.

### Experimental spike entry comparison

```bash
python -m hpr backtest --strategy spike-immediate --strategy spike-pullback > spike-backtest.json
```

Immediate submits a market entry after confirmation. Pullback submits a resting
limit at the near P-Gap edge. Stops are based on C1 plus the configured buffer.
Each strategy has at most one position or pending entry.

### Live shadow replay (experimental)

```bash
python -m hpr paper-replay --strategy spike-immediate --strategy spike-pullback --start "$(date +%s)" --poll-seconds 10
```

Choose a fixed UTC timestamp with existing closed history if needed; an empty
selection exits with an error. This research command polls SQLite, recomputes
from the fixed start when data changes, and emits JSON lines. It retains an
open simulated position instead of liquidating at every refresh. Historical
corrections can revise results. This is a shadow replay, not durable forward-only
paper trading: it does not persist execution state, model live fills, or send
orders. Stop with Ctrl-C. Use --once for one snapshot.

### Browser research dashboard

```bash
python -m hpr dashboard --port 8765
```

The dashboard binds only to loopback and uses the same read-only SQLite
database. For remote access, forward the port over SSH from your computer:
`ssh -N -L 8765:127.0.0.1:8765 user@server`, then open
http://127.0.0.1:8765. Do not expose this unauthenticated dashboard directly
to the Internet. Choose a free port with `ss -ltn`. Historical and shadow
replay controls, candles, gap inspection, comparison, trade history and
JSON export are included. Date inputs are UTC. Each run is limited to
31 calendar days to bound memory and response size; use CLI for longer
ranges. No live orders and no changes to the collector.

### Modular dashboard workspace

The HPR workspace adopts the Overview/Slots/module-catalog pattern from
30nA-Hybrid-architecture (reference commit
`00cea196d4ee162dbcb8b6ebde4fb35de32aa8b6`). It does not import the
30nA account system, workers, database or execution modules.

Seven built-in modules: research settings, detection summary, candle chart,
comparison table, equity chart, gap events and trade history. Overview shows
pinned visible slots; Slots shows all enabled slots. Use the module catalog
to show/hide modules. Edit layout enables drag-and-drop, arrow buttons,
width cycling, lock and hide. Minimize collapses a slot without losing its
data. Layout is saved per browser origin using localStorage; no credentials
or trade data are saved there. Reset restores defaults. Each built-in
module currently has one slot; duplicate instances and server-shared
workspaces are not implemented. All result modules share the same research
snapshot, preserving consistency with CLI simulation. No database schema,
collector or Nginx changes are required.

### Fixed live chart

The permanent full-width live chart is visible in Overview and Slots
regardless of saved workspace settings. It polls the latest SQLite candles
every five seconds without running historical backtests, displays the
provisional candle separately, and marks confirmed P-Gaps using the same
closed-bar detector. Chart limits are 60–1000 displayed candles, not elapsed
clock time. Research entry/exit markers are shown only where their times
match the displayed candles; they are simulated observations, not orders.
The historical research chart remains a separate slot. Stale or failed
updates are labeled; no external market feed or fabricated ticks are used.

### Chart analysis tools and research help

Fixed live chart: candle, line and OHLC views; M1/M5/M15/H1 display aggregation
from the latest 1000 stored M1 rows; wheel/buttons zoom, mouse drag/buttons
pan, crosshair with OHLC and price, SMA20 of the selected display interval,
manual horizontal levels, expanded view (Escape closes), and Live/Reset.
Higher intervals are visual aggregation only, may contain incomplete buckets
or missing source minutes, and do not change M1 research signal rules.
Available history is bounded to 1000 M1 rows (so H1 history is limited).
Horizontal levels are session-only. The Persian research settings help
explains each field with an illustrative example.

### Market Replay (manual virtual clock)

Update the checkout and restart both hpr-collector and hpr-dashboard.
The collector creates the additive price_samples table on its next start.
Each successful latest poll records the observed provisional M1 close and
source candle timestamp when fresh; history imports/backfill never produce
samples. With the default 10-second poll interval, spacing is approximately
10 seconds plus request/backfill latency; no guarantee of exact 10s ticks.
Existing history is not reconstructed. Check /research/samples for coverage.

In the main chart Replay toolbar select a UTC start/end (up to seven days), or select a
start candle on the live chart, choose hybrid, M1, or recorded samples, and initialize.
Play/Pause/Step and 1x–120x speed control time. M1 reveals real open at open
time and real OHLC at close time, without invented intraminute movements.
Sample mode constructs OHLC only from observed samples, and confirms a bar
upon observing a subsequent minute. Sample-derived OHLC can differ from
official closed M1. No futures are returned to the browser. Both spike
strategies consume closed bars and execute at the next observed price.
Pre-start candles are chart context only, not strategy warmup.
The open/closed trades slot is updated each step, with JSON export.
No forced exit at end. Research ledger is stored separately beside the
market DB as replay-ledger.sqlite3 by default. Under systemd, the dashboard uses
the state directory configured via `HPR_REPLAY_LEDGER_DIR`.
A restart loses active in-memory sessions
but preserves their last recorded trades/positions. Maximum eight active
sessions, expire after one hour idle. No broker connections.

The main chart switches between live and replay data. Replay has candle/line/OHLC,
M1/M5/M15/H1 visual aggregation, SMA20, zoom, pan, crosshair, horizontal
levels, full-screen view and P-Gap/trade overlays. Reset View resets only
the chart viewport, not the virtual clock. Replay shows up to 1000 revealed
bars; no future bars are passed to the renderer.

### Replay order and trade inspection

In M1 and uncovered hybrid minutes, a resting limit fills at its order price
if the candle's executable extreme reaches it before the modeled expiry.
The fill is recorded at candle close. A stop beyond the entry can trigger in
that candle. A wick reaching TP in the entry candle does not by itself establish
that the target was reached after entry. Subsequent candles use both extremes
for active brackets, with SL first when both are touched and the order is unknown.
Covered hybrid minutes use recorded observations in timestamp order. No real orders.

Replay displays pending orders, order history, open and
closed trades, SL/TP, trigger time, net/gross P&L and commission, and
per-strategy realized/unrealized totals. Manual Close and Cancel pause
replay and execute at the latest known observation, not future data.
Closed trades can be inspected on the chart; historical window is capped
at 1000 revealed bars. Order ledger persists alongside trade ledger.
No actual broker orders are submitted.

### Public viewer and team activity

Keep the dashboard bound to loopback and keep HTTP Basic authentication on the
operator location. Give each colleague a separate htpasswd login. In that
authenticated Nginx location, add:

```nginx
proxy_set_header X-HPR-Operator $remote_user;
```

Inside the same TLS server, allow only the following exact public locations:

```nginx
location = /watch {
    auth_basic off;
    proxy_pass http://127.0.0.1:8765;
}
location = /watch/market {
    auth_basic off;
    proxy_pass http://127.0.0.1:8765;
}
location = /research/assets/activity.js {
    auth_basic off;
    proxy_pass http://127.0.0.1:8765;
}
location = /research/assets/dashboard.css {
    auth_basic off;
    proxy_pass http://127.0.0.1:8765;
}
```

The public view displays recent market candles. The authenticated dashboard's
«فعالیت همکاران» panel refreshes every three seconds. It shows recent activity
from the running dashboard process, including the operator, virtual clock, and
order and trade counts. It does not return replay session credentials. Replay
controls are scoped to the authenticated operator. Keep one dashboard worker
because both replay sessions and the team activity panel use process memory.
A replay advances while the operator's browser sends steps.

## HPR Research Pipeline

[معماری](docs/research-pipeline/ARCHITECTURE.md) · [نقشه توسعه](docs/research-pipeline/ROADMAP.md) · [تحویل فاز ۱](docs/research-pipeline/STAGE-01-HANDOFF.md) · [تحویل فاز ۲](docs/research-pipeline/STAGE-02-HANDOFF.md) · [تحویل فاز ۳](docs/research-pipeline/STAGE-03-HANDOFF.md) · [تحویل فاز ۴](docs/research-pipeline/STAGE-04-HANDOFF.md) · [تحویل فاز ۵](docs/research-pipeline/STAGE-05-HANDOFF.md) · [تحویل فاز ۶](docs/research-pipeline/STAGE-06-HANDOFF.md) · [تحویل فاز ۷](docs/research-pipeline/STAGE-07-HANDOFF.md) · [تحویل فاز ۸](docs/research-pipeline/STAGE-08-HANDOFF.md) · [تحویل فاز ۹](docs/research-pipeline/STAGE-09-HANDOFF.md) · [تحویل فاز ۱۰](docs/research-pipeline/STAGE-10-HANDOFF.md)

[راهنمای Final Report و تحویل مرحله ۱۱](docs/research-pipeline/STAGE-11-HANDOFF.md)

[راهنمای یکپارچه‌سازی Projects، نصب و بازگشت مرحله ۱۲](docs/research-pipeline/STAGE-12-HANDOFF.md)

[راهنمای Historical Data با ماه‌های کامل، تأیید اولیه و پژوهش مشترک](docs/research-pipeline/SHARED-HISTORICAL-DATA.md)

## Batch Research ۴ و ۵

[پیش‌نمایش و تأیید](docs/research-pipeline/BATCH-STAGE-04-HANDOFF.md) و [اجرا و بازیابی](docs/research-pipeline/BATCH-STAGE-05-HANDOFF.md) برای Grid روی Training با ۱۵۴ شناسه در Strategy Configuration. گردش کامل تکی فقط Range Breakout است. مقایسه گروه‌ها در مرحله ۶ باقی است.
