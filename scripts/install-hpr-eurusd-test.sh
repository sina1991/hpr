#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
if [[ $EUID != 0 || $repo != /opt/hpr-eurusd-test || ! -d /run/systemd/system || $# != 1 ]]; then
    printf 'Run as root from /opt/hpr-eurusd-test with the EURUSD Collector SQLite path.\n' >&2
    exit 2
fi
source=$(realpath -e -- "$1")
if [[ ! -f $source || $source != /* || $source == *[!a-zA-Z0-9._/-]* ]]; then
    printf 'Expected an absolute SQLite path without spaces or shell characters.\n' >&2
    exit 2
fi
exec 9>/run/lock/hpr-eurusd-test-install.lock
flock 9

unit=/etc/systemd/system/hpr-eurusd-test.service
if [[ -f $unit ]] && ! grep -Fxq 'Description=HPR Test EURUSD paper replay' "$unit"; then
    printf 'An unmanaged hpr-eurusd-test.service already exists.\n' >&2
    exit 1
fi
if ! systemctl is-active --quiet hpr-eurusd-test.service && [[ -n $(ss -H -ltn 'sport = :8769') ]]; then
    printf 'Port 8769 is already in use.\n' >&2
    exit 1
fi
install -d -m 0700 /var/lib/hpr-eurusd-test
python3 - "$source" <<'PY'
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile

source = Path(sys.argv[1])
target = Path("/var/lib/hpr-eurusd-test/eurusd.sqlite3")
if target.is_symlink() or (target.exists() and target.samefile(source)):
    raise SystemExit("EURUSD replay requires its own SQLite file.")
with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as live:
    if live.execute("SELECT 1 FROM candles WHERE is_open=0 LIMIT 1").fetchone() is None:
        raise SystemExit("EURUSD Collector has no closed candles.")
    if live.execute("SELECT 1 FROM price_samples LIMIT 1").fetchone() is None:
        raise SystemExit("EURUSD Collector has no recorded price samples.")
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        staging = Path(temp) / target.name
        with closing(sqlite3.connect(staging)) as copied:
            live.backup(copied)
        staging.replace(target)
PY
python3 -m venv "$repo/.venv"
"$repo/.venv/bin/python" -m pip install -r "$repo/requirements.txt"
printf 'HPR_LIVE_DB_PATH=%s\n' "$source" > /etc/hpr-eurusd-test.env
systemd-analyze verify "$repo/deployment/hpr-eurusd-test.service"
install -m 0644 "$repo/deployment/hpr-eurusd-test.service" "$unit"
systemctl daemon-reload
systemctl enable hpr-eurusd-test.service
systemctl restart hpr-eurusd-test.service
for attempt in {1..20}; do
    if curl -fsS --max-time 2 http://127.0.0.1:8769/research/status; then
        exit 0
    fi
    sleep 1
done
printf 'See journalctl -u hpr-eurusd-test -n 40.\n' >&2
exit 1
