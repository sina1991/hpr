#!/usr/bin/env bash
set -Eeuo pipefail

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
[[ $EUID == 0 && $repo == /opt/hpr-eurousd && -d /run/systemd/system ]] || {
    printf 'Run as root from /opt/hpr-eurousd on a systemd host.\n' >&2
    exit 1
}
exec 9>/run/lock/hpr-eurousd-install.lock
flock 9

unit=/etc/systemd/system/hpr-eurousd@.service
if [[ -e $unit ]] && ! grep -Fxq 'Description=HPR EUR/USD %i' "$unit"; then
    printf 'An unmanaged hpr-eurousd unit exists.\n' >&2
    exit 1
fi

if ! id hpr-eurousd >/dev/null 2>&1; then
    useradd --system --user-group --home-dir /var/lib/hpr-eurousd \
        --shell /usr/sbin/nologin hpr-eurousd
fi
python3 -m venv "$repo/.venv"
"$repo/.venv/bin/python" -m pip install -r "$repo/requirements.txt"
systemd-analyze verify "$repo/deployment/hpr-eurousd@.service"
install -m 0644 "$repo/deployment/hpr-eurousd@.service" "$unit"
systemctl daemon-reload
services=(hpr-eurousd@collect.service hpr-eurousd@api.service hpr-eurousd@dashboard.service)
systemctl enable "${services[@]}"
systemctl restart "${services[0]}"
# Store initializes the market schema before the collector contacts the upstream.
for attempt in {1..20}; do
    [[ -f /var/lib/hpr-eurousd/eurusd.sqlite3 ]] && break
    sleep 1
done
systemctl restart "${services[@]:1}"
for attempt in {1..30}; do
    if curl -fsS --max-time 2 http://127.0.0.1:18081/health >/dev/null 2>&1 &&
       curl -fsS --max-time 2 http://127.0.0.1:8768/research/status 2>/dev/null; then
        printf '\nHPR EUR/USD services are ready on loopback.\n'
        exit 0
    fi
    sleep 1
done
printf 'HPR EUR/USD did not become ready. See journalctl -u "hpr-eurousd@*".\n' >&2
exit 1
