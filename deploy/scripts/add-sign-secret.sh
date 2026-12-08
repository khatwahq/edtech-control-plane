#!/usr/bin/env bash
# Adds SIGN_KEK, the key-encryption key of the features signing key (decision 36; docs/design/signer.md §3), to an
# EXISTING production env file (default: deploy/.env), once. A new install gets it from generate-secrets.sh instead.
# Run it on the server, as root, before the first update that contains the signer (deploy/RUNBOOK.md step 14b).
#
#   deploy/scripts/add-sign-secret.sh [path-to-env-file]
#
# - Already set: changes nothing (a SIGN_KEK is never replaced: the signing key stored under it would be lost).
# - Not set (no line, or an empty line): generated and appended; an empty line for it is removed first.
# - Prints the name only, never the value; the value never appears on a command line.
#
# Exit codes: 0 added or already set; 2 usage or environment problem (the file, a tool, a malformed line).
set -euo pipefail
umask 077

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
env_file="${1:-$(dirname "$script_dir")/.env}"

fail() { echo "ERROR: $2" >&2; exit "$1"; }

[ "$#" -le 1 ] || fail 2 "usage: $0 [path-to-env-file]"
[ -f "$env_file" ] && [ -r "$env_file" ] && [ -w "$env_file" ] || fail 2 "$env_file not found or not writable"
for tool in head base64 tr sed mktemp; do
    command -v "$tool" >/dev/null 2>&1 || fail 2 "the tool '$tool' is missing"
done

# shellcheck source=lib/env-file.sh
. "$script_dir/lib/env-file.sh"

# Sets ENV_VALUE to NAME's value (empty when no line sets it); a malformed line stops the script.
read_value() {
    local rc=0
    env_read "$env_file" "$1" || rc=$?
    [ "$rc" -ne 2 ] || fail 2 "$1 $ENV_PROBLEM"
}

read_value SIGN_KEK
if [ -n "$ENV_VALUE" ]; then
    echo "SIGN_KEK is already set; nothing was changed."
    exit 0
fi
read_value DATA_KEK
data_kek="$ENV_VALUE"
read_value SSH_KEK
ssh_kek="$ENV_VALUE"
ENV_VALUE=""
# 32 random bytes, canonical urlsafe base64 WITH padding (44 characters), the format vault.parse_kek accepts.
sign_kek="$(head -c 32 /dev/urandom | base64 | tr -d '\n' | tr '+/' '-_')"
[ "${#sign_kek}" -eq 44 ] && [ "$sign_kek" != "$data_kek" ] && [ "$sign_kek" != "$ssh_kek" ] \
    || fail 2 "could not generate SIGN_KEK"
unset data_kek ssh_kek

tmp="$(mktemp "$(dirname "$env_file")/.env.tmp.XXXXXX")"
trap 'rm -f "$tmp"' EXIT
sed -e '/^SIGN_KEK=$/d' "$env_file" > "$tmp"
# printf is a builtin: the value never appears on a command line
printf 'SIGN_KEK=%s\n' "$sign_kek" >> "$tmp"
unset sign_kek
chmod 0600 "$tmp"
mv "$tmp" "$env_file"
trap - EXIT
echo "Added (value not shown): SIGN_KEK"
echo "Copy SIGN_KEK to your offline password manager now, in two places (deploy/RUNBOOK.md step 10), before the"
echo "first signing; then make a new offline copy of $env_file."
