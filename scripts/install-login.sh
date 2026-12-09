#!/usr/bin/env bash
# Attach an installed local HPR service to the pinned shared login release.
set -Eeuo pipefail
umask 077

readonly repository=https://github.com/sina1991/login.git
readonly login_ref=d8f643db2ecd9082c438c85e5038906f9e67326f

if [[ ($# != 0 && $# != 1 && $# != 3) || $EUID != 0 ]]; then
    printf 'Usage: sudo bash scripts/install-login.sh [DOMAIN [ACME_EMAIL OPERATOR_EMAIL]]\n' >&2
    exit 2
fi

if [[ $# == 0 ]]; then set -- x.30na.top; fi

work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
git init -q "$work/repository"
git -C "$work/repository" fetch -q --depth=1 "$repository" "$login_ref"
actual=$(git -C "$work/repository" rev-parse 'FETCH_HEAD^{commit}')
if [[ $actual != "$login_ref" ]]; then
    printf 'Shared login checkout does not match the pinned commit.\n' >&2
    exit 1
fi

mkdir "$work/source"
git -C "$work/repository" archive "$actual" | tar -xf - -C "$work/source"
bash "$work/source/install.sh" "$@" --hpr
