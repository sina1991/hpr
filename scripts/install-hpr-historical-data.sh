#!/usr/bin/env bash
set -Eeuo pipefail

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
[[ $EUID == 0 && $repo == /opt/hpr-historical-data && -d /run/systemd/system ]] || {
    printf 'Run as root from /opt/hpr-historical-data on a systemd host.\n' >&2
    exit 1
}
exec 9>/run/lock/hpr-historical-data-install.lock
flock 9
unit=/etc/systemd/system/hpr-historical-data.service
if [[ -f $unit ]] && ! grep -Fxq 'Description=HPR Historical Data dashboard' "$unit"; then
    printf 'An unmanaged hpr-historical-data.service already exists.\n' >&2
    exit 1
fi
if ! systemctl is-active --quiet hpr-historical-data.service && [[ -n $(ss -H -ltn 'sport = :8769') ]]; then
    printf 'Port 8769 is already in use.\n' >&2
    exit 1
fi
python3 -m venv "$repo/.venv"
"$repo/.venv/bin/python" -m pip install -r "$repo/requirements.txt"
chmod o+x "$repo"
systemd-analyze verify "$repo/deployment/hpr-historical-data.service"
install -m 0644 "$repo/deployment/hpr-historical-data.service" "$unit"
systemctl daemon-reload
systemctl enable hpr-historical-data.service
systemctl restart hpr-historical-data.service
for attempt in {1..20}; do
    if curl -fsS --max-time 2 http://127.0.0.1:8769/historical/status 2>/dev/null; then
        PYTHONPATH="$repo" "$repo/.venv/bin/python" "$repo/scripts/verify-hpr-research-pipeline.py"
        printf '\nHPR Historical Data is ready on loopback.\n'
        exit 0
    fi
    sleep 1
done
printf 'HPR Historical Data did not become ready. See journalctl -u hpr-historical-data -n 40.\n' >&2
exit 1
