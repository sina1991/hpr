#!/usr/bin/env bash
# Register this deployment in the shared login catalog.
set -euo pipefail

readonly login_ref=bde0e32657686c3fb14fd32359ec065248cd02c0
readonly registry_sha=c552dcfb1bfa9179cce5da8e2f6c9d57bb8466bfef423ff0b0163afb54d2e064

if [[ $# != 2 ]]; then
    printf 'Usage: %s <existing-catalog.sqlite3> <https://hpr-domain>\n' "$0" >&2
    exit 2
fi

if [[ ! -f $1 ]]; then
    printf 'Shared login catalog is missing. Provision shared login first.\n' >&2
    exit 1
fi

tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
curl --fail --silent --show-error --proto '=https' --max-time 60 \
    "https://raw.githubusercontent.com/sina1991/login/$login_ref/registry.py" \
    --output "$tmp/registry.py"
printf '%s  %s\n' "$registry_sha" "$tmp/registry.py" | sha256sum --check --status || {
    printf 'Shared login catalog utility failed its SHA-256 integrity check.\n' >&2
    exit 1
}
python3 "$tmp/registry.py" --db "$1" register hpr HPR "$2"
