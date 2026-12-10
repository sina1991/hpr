#!/usr/bin/env bash
# Keep the already tested dashboard running on loopback under systemd.
set -Eeuo pipefail

fail() { printf '%s\n' "$*" >&2; exit 1; }
[[ $EUID == 0 && -d /run/systemd/system ]] || fail 'Run as root on a host with systemd.'
[[ $# -le 1 ]] || fail 'Usage: sudo bash scripts/install-research-service.sh [EXISTING_SQLITE_PATH]'
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
unit=/etc/systemd/system/hpr-research.service
if [[ -e $unit ]] && ! grep -Fxq '# Managed by HPR install-research-service.sh' "$unit"; then
    fail 'An unmanaged hpr-research.service already exists.'
fi
account=${SUDO_USER:-root}
installed_db=
if [[ -f $unit ]]; then
    installed_account=$(sed -n 's/^User=//p' "$unit")
    account=${installed_account:-$account}
    installed_db=$(sed -n 's/^Environment="HPR_DB_PATH=\([^"]*\)"$/\1/p' "$unit")
fi
home=$(getent passwd "$account" | cut -d: -f6)
[[ -n $home ]] || fail 'Cannot determine the dashboard account home.'
checkout="$repo"
python="$checkout/.venv/bin/python"
collector_db=/var/lib/hpr-data/xauusd.sqlite3
default_db="$home/.local/share/hpr-preview/xauusd.sqlite3"
[[ -f $default_db ]] || default_db=$collector_db
db=$(realpath -e -- "${1:-${installed_db:-$default_db}}") ||
    fail 'The existing HPR SQLite file was not found.'
live_db=$db
if runuser -u "$account" -- test -r "$collector_db"; then
    live_db=$collector_db
fi

# The values below are substituted into a systemd unit.
for value in "$account" "$checkout" "$python" "$db" "$live_db"; do
    [[ $value =~ ^[a-zA-Z0-9_./-]+$ ]] || fail 'Unsupported character in service account or path.'
done
[[ -f $db && -f $checkout/hpr/dashboard.py ]] &&
    runuser -u "$account" -- test -r "$db" ||
    fail 'The service account must be able to read the existing dashboard database.'
if ! systemctl is-active --quiet hpr-research.service &&
   [[ -n $(ss -H -ltn 'sport = :8766') ]]; then
    fail 'Port 8766 is busy. Stop the foreground dashboard with Ctrl+C and retry.'
fi

python3 -m venv "$checkout/.venv"
"$python" -m pip install -r "$checkout/requirements.txt"

staging=$(mktemp -d)
trap 'rm -rf -- "$staging"' EXIT
sed -e "s|@USER@|$account|g" -e "s|@CHECKOUT@|$checkout|g" \
    -e "s|@PYTHON@|$python|g" -e "s|@DATABASE@|$db|g" -e "s|@LIVE_DATABASE@|$live_db|g" \
    "$repo/deployment/hpr-research.service" > "$staging/hpr-research.service"
systemd-analyze verify "$staging/hpr-research.service"
install -m 0644 "$staging/hpr-research.service" "$unit"
systemctl daemon-reload
systemctl enable hpr-research.service
systemctl restart hpr-research.service
for attempt in {1..20}; do
    if systemctl is-active --quiet hpr-research.service &&
       curl -fsS --max-time 2 http://127.0.0.1:8766/research/status; then
        printf '\nHPR research is ready and enabled at boot.\n'
        exit 0
    fi
    sleep 1
done
fail 'The dashboard did not become ready. See journalctl -u hpr-research -n 40.'
