# Read-only source baselines (2026-12-08)

Target: `sina1991/hpr` was completely empty. Bootstrap first commit `cd42428c1dfa873ff101d8913ec37674b346c967` initialized `main` only because GitHub cannot create feature branches in a repository with no history. Feature code is on `feat/phase1-gold-data`; `main` has no implementation.

* `sina1991/30nA-Hybrid-architecture`, `main` SHA `00cea196d4ee162dbcb8b6ebde4fb35de32aa8b6`:
  * `market_data/collector.py` blob `e03878ec184341a3a06b1e009ef69ea303aa00ec`
  * `market_data/data.py` blob `35188199ff26ff04ba5954d242ee895044065153`
  * Read validation, HTTP limit, UPSERT, backfill, and `tests/test_technical_indicators.py` as a schedule regression reference; no indicators were imported.
* `sina1991/db-gold`, `master` SHA `ad23525564d701c9007fd25edc0ed2516715c4b2`:
  * `app/api/main.py` blob `63e1c0f3e55cd7568b7669c61781945479d77eeb`
  * Read `app/database/database.py`, `app/collector/biquote.py`, `app/collector/service.py` and `app/config.py`.

References were read-only and no repository other than `hpr` was written.
