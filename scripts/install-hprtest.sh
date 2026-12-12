#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
[[ $EUID == 0 && $repo == /root/hprtest && -d /run/systemd/system ]] || {
    printf 'Run as root from /root/hprtest on a systemd host.\n' >&2
    exit 1
}
exec 9>/run/lock/hprtest-install.lock
flock 9

unit=/etc/systemd/system/hprtest.service
if [[ -f $unit ]] && ! grep -Fxq 'Description=HPR test research dashboard' "$unit"; then
    printf 'An unmanaged hprtest.service already exists.\n' >&2
    exit 1
fi

if ! systemctl is-active --quiet hprtest.service && [[ -n $(ss -H -ltn 'sport = :8767') ]]; then
    printf 'Port 8767 is already in use.\n' >&2
    exit 1
fi

python3 -m venv "$repo/.venv"
"$repo/.venv/bin/python" -m pip install -r "$repo/requirements.txt"
install -d -m 0700 /var/lib/hprtest
python3 - <<'PY'
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile

for source in map(Path, ("/var/lib/hpr-data/xauusd.sqlite3", "/var/lib/hpr-eurousd/eurusd.sqlite3")):
    target = Path("/var/lib/hprtest") / source.name
    if target.is_symlink() or (target.exists() and source.exists() and target.samefile(source)):
        raise SystemExit(f"HPR test data must be an independent SQLite file: {target}")
    if target.exists():
        continue
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        staging = Path(temp) / target.name
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as live:
            with closing(sqlite3.connect(staging)) as copied:
                live.backup(copied)
                copied.execute("SELECT count(*) FROM candles").fetchone()
        staging.rename(target)
PY

systemd-analyze verify "$repo/deployment/hprtest.service"
install -m 0644 "$repo/deployment/hprtest.service" "$unit"
systemctl daemon-reload
systemctl enable hprtest.service
systemctl restart hprtest.service
for attempt in {1..20}; do
    if curl -fsS --max-time 2 http://127.0.0.1:8767/research/chart?limit=30 >/dev/null 2>&1 &&
       curl -fsS --max-time 2 http://127.0.0.1:8767/research/status 2>/dev/null &&
       curl -fsS --max-time 2 'http://127.0.0.1:8767/research/status?symbol=EURUSD' 2>/dev/null; then
        printf '\nHPR test is ready on loopback.\n'
        exit 0
    fi
    sleep 1
done
printf 'HPR test did not become ready. See journalctl -u hprtest -n 40.\n' >&2
exit 1
