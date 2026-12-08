#!/usr/bin/env bash
# Adds the registry's `mirror` account to an EXISTING production env file (default: deploy/.env), once: the password
# for the worker (REGISTRY_MIRROR_PASSWORD) and its bcrypt hash for the ssh-worker (REGISTRY_MIRROR_HTPASSWD_HASH;
# decision 34, deploy/RUNBOOK.md step 18). A new install gets both from generate-secrets.sh instead. Run it on the
# server, as root, before the first update that contains the GHCR mirror.
#
#   deploy/scripts/add-mirror-secret.sh [path-to-env-file]
#
# - Both already set: changes nothing. Neither set (missing or empty lines): both are generated and appended; empty
#   lines for them are removed first. One without the other: refused (nothing is guessed; see the message).
# - Prints names only, never a value; the password reaches the bcrypt tool on stdin, never on a command line.
#
# Exit codes: 0 added or already set; 1 only one of the two is set; 2 usage or environment problem (the file, a tool).
set -euo pipefail
umask 077

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
env_file="${1:-$(dirname "$script_dir")/.env}"

fail() { echo "ERROR: $2" >&2; exit "$1"; }

[ "$#" -le 1 ] || fail 2 "usage: $0 [path-to-env-file]"
[ -f "$env_file" ] && [ -r "$env_file" ] && [ -w "$env_file" ] || fail 2 "$env_file not found or not writable"
for tool in head base64 tr grep sed mktemp; do
    command -v "$tool" >/dev/null 2>&1 || fail 2 "the tool '$tool' is missing"
done

# shellcheck source=lib/env-file.sh
. "$script_dir/lib/env-file.sh"
# shellcheck source=lib/mirror-secret.sh
. "$script_dir/lib/mirror-secret.sh"

is_set() {
    local rc=0
    env_read "$env_file" "$1" || rc=$?
    [ "$rc" -ne 2 ] || fail 2 "$1 $ENV_PROBLEM"
    [ "$rc" -eq 0 ] && [ -n "$ENV_VALUE" ]
}

password=0 hash=0
is_set REGISTRY_MIRROR_PASSWORD && password=1
is_set REGISTRY_MIRROR_HTPASSWD_HASH && hash=1
if [ "$password" -eq 1 ] && [ "$hash" -eq 1 ]; then
    echo "REGISTRY_MIRROR_PASSWORD and REGISTRY_MIRROR_HTPASSWD_HASH are already set; nothing was changed."
    exit 0
fi
if [ "$password" -ne "$hash" ]; then
    fail 1 "only one of REGISTRY_MIRROR_PASSWORD and REGISTRY_MIRROR_HTPASSWD_HASH is set. They are made together: delete
       both lines (nano $env_file), run this again, then restart the worker and the ssh-worker."
fi

mirror_secret_make || exit 2
tmp="$(mktemp "$(dirname "$env_file")/.env.tmp.XXXXXX")"
trap 'rm -f "$tmp"' EXIT
sed -e '/^REGISTRY_MIRROR_PASSWORD=$/d' -e '/^REGISTRY_MIRROR_HTPASSWD_HASH=$/d' "$env_file" > "$tmp"
# printf is a builtin: the values never appear on a command line
printf 'REGISTRY_MIRROR_PASSWORD=%s\n' "$MIRROR_PASSWORD" >> "$tmp"
printf "REGISTRY_MIRROR_HTPASSWD_HASH='%s'\n" "$MIRROR_HASH" >> "$tmp"
unset MIRROR_PASSWORD MIRROR_HASH
chmod 0600 "$tmp"
mv "$tmp" "$env_file"
trap - EXIT
echo "Added (values not shown): REGISTRY_MIRROR_PASSWORD REGISTRY_MIRROR_HTPASSWD_HASH"
echo "Make a new offline copy of $env_file (deploy/RUNBOOK.md step 10)."
