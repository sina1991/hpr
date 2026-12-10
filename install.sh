#!/usr/bin/env bash
# Install a reviewed HPR checkout as local systemd services on Ubuntu.
set -Eeuo pipefail

fail() { printf '%s\n' "$*" >&2; exit 1; }

upgrade_from=
if [[ ${1:-} == --upgrade-from ]]; then
    [[ ${2:-} =~ ^[0-9a-f]{40}$ ]] || fail 'Pass the full currently installed SHA after --upgrade-from.'
    upgrade_from=$2
    shift 2
fi
login_args=()
if [[ $# != 0 ]]; then
    [[ $# == 4 && $1 == --shared-login ]] ||
        fail 'Usage: sudo bash install.sh [--upgrade-from SHA] [--shared-login DOMAIN ACME_EMAIL OPERATOR_EMAIL]'
    login_args=("$2" "$3" "$4")
fi
[[ $EUID == 0 ]] || fail 'Run this installer with sudo.'
. /etc/os-release
[[ $ID == ubuntu && -d /run/systemd/system ]] || fail 'Ubuntu with active systemd is required.'
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
sha=$(git -c safe.directory="$repo" -C "$repo" rev-parse HEAD)
[[ $sha =~ ^[0-9a-f]{40}$ ]] || fail 'Cannot determine the checkout SHA.'
git -c safe.directory="$repo" -C "$repo" diff --quiet HEAD -- || fail 'Commit or discard tracked changes before installing.'

exec 9>/run/lock/hpr-data-install.lock
flock 9

root=/opt/hpr-data
release="$root/releases/$sha"
config=/etc/hpr-data
state=/var/lib/hpr-data
if [[ -L $root/current ]]; then
    installed=$(readlink "$root/current")
    [[ $installed == "$release" || ( -n $upgrade_from && $installed == "$root/releases/$upgrade_from" ) ]] || fail 'A different HPR release is installed. Preserve its state and review the upgrade first.'
elif [[ -e $root/current ]]; then
    fail 'Unexpected HPR current path.'
elif [[ -n $upgrade_from ]]; then
    fail 'No installed HPR release found for upgrade.'
fi

if ! systemctl is-active --quiet hpr-api.service; then
    python3 - <<'PORT'
import socket
with socket.socket() as listener:
    try:
        listener.bind(("127.0.0.1", 18080))
    except OSError:
        raise SystemExit("Port 18080 is occupied. Stop the previous manual HPR API before installing.")
PORT
fi

apt-get update
apt-get install -y python3-venv ca-certificates curl
install -d -m 0755 "$root/releases"
if [[ ! -f $release/.dependencies-installed ]]; then
    install -d -m 0755 "$release"
    git -c safe.directory="$repo" -C "$repo" archive "$sha" | tar -xf - -C "$release"
    python3 -m venv "$release/.venv"
    "$release/.venv/bin/python" -m pip install -r "$release/requirements.txt"
    touch "$release/.dependencies-installed"
fi
"$release/.venv/bin/python" -c 'import fastapi, httpx, uvicorn' || fail 'Incomplete dependency installation. Remove the failed release directory before retrying.'

if ! id hpr-data >/dev/null 2>&1; then
    useradd --system --user-group --home-dir "$state" --shell /usr/sbin/nologin hpr-data
fi
install -d -m 0700 -o hpr-data -g hpr-data "$state"
install -d -m 0700 "$config"
if [[ ! -f $config/config.env ]]; then
    (umask 077; cat >"$config/config.env" <<'ENV'
HPR_DB_PATH=/var/lib/hpr-data/xauusd.sqlite3
HPR_API_HOST=127.0.0.1
HPR_API_PORT=18080
ENV
    )
fi

ln -sfn "$release" "$root/current"
for unit in hpr-api.service hpr-collector.service; do
    install -m 0644 "$release/deployment/$unit" "/etc/systemd/system/$unit"
done
systemctl daemon-reload
systemctl enable --now hpr-collector.service hpr-api.service
if [[ -n $upgrade_from ]]; then
    systemctl restart hpr-collector.service hpr-api.service
fi
for attempt in {1..30}; do
    if systemctl is-active --quiet hpr-api.service &&
       systemctl is-active --quiet hpr-collector.service &&
       curl --fail --silent --max-time 2 http://127.0.0.1:18080/health >/dev/null; then
        printf 'HPR API is ready on http://127.0.0.1:18080\n'
        if (( ${#login_args[@]} )); then
            bash "$release/scripts/install-login.sh" "${login_args[@]}"
        fi
        exit 0
    fi
    sleep 1
done
fail 'HPR API did not become ready. See journalctl -u hpr-api -u hpr-collector.'
