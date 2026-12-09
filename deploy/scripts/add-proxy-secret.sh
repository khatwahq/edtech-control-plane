#!/usr/bin/env bash
# Adds PANEL_PROXY_SECRET, proxy mode's hop secret (docs/SECURITY_AND_PERMISSIONS.md §2, "Shared server"), to a
# production env file (default: deploy/.env), once. Host nginx sends it on every request; the panel's edge refuses every
# request without it. Run it on the shared server, as root (deploy/RUNBOOK-shared-server.md, step 5 or "The hop
# secret"). Unused on a standalone server.
#
#   deploy/scripts/add-proxy-secret.sh [path-to-env-file]
#
# - Already set: changes nothing (the nginx site files carry the same value; replacing it is the runbook's rotation).
# - Not set (no line, or an empty line): 32 random bytes as 64 hex characters (what `openssl rand -hex 32` gives),
#   appended; an empty line for it is removed first.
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
for tool in head od tr sed mktemp; do
    command -v "$tool" >/dev/null 2>&1 || fail 2 "the tool '$tool' is missing"
done

# shellcheck source=lib/env-file.sh
. "$script_dir/lib/env-file.sh"

rc=0
env_read "$env_file" PANEL_PROXY_SECRET || rc=$?
[ "$rc" -ne 2 ] || fail 2 "PANEL_PROXY_SECRET $ENV_PROBLEM"
if [ -n "$ENV_VALUE" ]; then
    ENV_VALUE=""
    echo "PANEL_PROXY_SECRET is already set; nothing was changed."
    exit 0
fi

# 32 random bytes from the kernel's CSPRNG, as 64 lowercase hex characters.
secret="$(head -c 32 /dev/urandom | od -An -v -tx1 | tr -d ' \n')"
[[ "$secret" =~ ^[0-9a-f]{64}$ ]] || fail 2 "could not generate PANEL_PROXY_SECRET"

tmp="$(mktemp "$(dirname "$env_file")/.env.tmp.XXXXXX")"
trap 'rm -f "$tmp"' EXIT
sed -e '/^PANEL_PROXY_SECRET=$/d' "$env_file" > "$tmp"
# printf is a builtin: the value never appears on a command line
printf 'PANEL_PROXY_SECRET=%s\n' "$secret" >> "$tmp"
unset secret
chmod 0600 "$tmp"
mv "$tmp" "$env_file"
trap - EXIT
echo "Added (value not shown): PANEL_PROXY_SECRET"
echo "It goes into the panel's nginx site files next (deploy/RUNBOOK-shared-server.md); then make a new offline copy of"
echo "$env_file."
