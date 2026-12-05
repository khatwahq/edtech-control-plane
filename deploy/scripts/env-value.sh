#!/usr/bin/env bash
# Prints ONE non-secret value from deploy/.env, for the shared-server runbook (deploy/RUNBOOK-shared-server.md):
#
#   deploy/scripts/env-value.sh NAME [DEFAULT]
#
# NAME is one of PANEL_DOMAIN, PANEL_LOCAL_PORT (the only names the runbook reads; secrets are never printed).
# The file is read as text, never sourced. The value is printed exactly as written, without a newline. Anything the
# runbook could misread stops instead of being guessed at: the line written twice, a quote (" or ') or a carriage
# return (a file saved with Windows line endings) in the value. A missing line or an empty value prints DEFAULT when
# one is given, otherwise it stops too.
# Exit codes: 0 printed; 1 STOP (the message on stderr names the line to fix); 2 usage, or the file is missing.
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
env_file="$(dirname "$script_dir")/.env"
name="${1:-}"

case "$name" in
    PANEL_DOMAIN | PANEL_LOCAL_PORT) ;;
    *) echo "usage: $0 PANEL_DOMAIN|PANEL_LOCAL_PORT [DEFAULT]" >&2; exit 2 ;;
esac
if [ ! -f "$env_file" ] || [ ! -r "$env_file" ]; then
    echo "STOP: $env_file not found or not readable" >&2
    exit 2
fi

stop() { echo "STOP: $name in $env_file $1; fix that line with nano, then run this block again" >&2; exit 1; }

lines="$(grep -c "^$name=" "$env_file" || true)"
[ "$lines" -le 1 ] || stop "is written on $lines lines (keep exactly one)"
value="$(grep "^$name=" "$env_file" | cut -d= -f2- || true)"
case "$value" in
    *\"* | *\'*) stop "contains a quote (write the value without quotes)" ;;
    *$'\r'*) stop "ends in a carriage return (the file was saved with Windows line endings)" ;;
esac
if [ -z "$value" ]; then
    [ -n "${2:-}" ] || stop "is missing or empty"
    value="$2"
fi
printf '%s' "$value"
