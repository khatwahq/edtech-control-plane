#!/usr/bin/env bash
# Prints ONE non-secret value from deploy/.env, for the shared-server runbook (deploy/RUNBOOK-shared-server.md):
#
#   deploy/scripts/env-value.sh NAME [DEFAULT]
#
# NAME is one of PANEL_DOMAIN, PANEL_LOCAL_PORT, HOOKS_DOMAIN, REGISTRY_DOMAIN (the public names the runbook reads;
# secrets are never printed: the runbook reads PANEL_PROXY_SECRET into a shell variable with lib/env-file.sh's env_read).
# The file is read by the shared reader (lib/env-file.sh), never sourced. The value is printed exactly as written,
# without a newline. Anything the runbook could misread stops instead of being guessed at: every malformed line the
# reader reports (the line written twice, leading spaces or "export", a carriage return, a comment after the value),
# and a value in quotes (check-env.sh asks for these two names without quotes too). PANEL_LOCAL_PORT must be a port
# number from 1000 to 65535, as check-env.sh requires. A missing line or an empty value prints DEFAULT when one is
# given, otherwise it stops too.
# Exit codes: 0 printed; 1 STOP (the message on stderr names the line to fix); 2 usage, or the file is missing.
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
env_file="$(dirname "$script_dir")/.env"
name="${1:-}"
# shellcheck source=lib/env-file.sh
. "$script_dir/lib/env-file.sh"

case "$name" in
    PANEL_DOMAIN | PANEL_LOCAL_PORT | HOOKS_DOMAIN | REGISTRY_DOMAIN) ;;
    *) echo "usage: $0 PANEL_DOMAIN|PANEL_LOCAL_PORT|HOOKS_DOMAIN|REGISTRY_DOMAIN [DEFAULT]" >&2; exit 2 ;;
esac
if [ ! -f "$env_file" ] || [ ! -r "$env_file" ]; then
    echo "STOP: $env_file not found or not readable" >&2
    exit 2
fi

stop() { echo "STOP: $name in $env_file $1; fix that line with nano, then run this block again" >&2; exit 1; }

rc=0
env_read "$env_file" "$name" || rc=$?
[ "$rc" -ne 2 ] || stop "$ENV_PROBLEM"
[ "$ENV_QUOTED" -eq 0 ] || stop "is written in quotes (write the value without quotes)"
value="$ENV_VALUE"
if [ -z "$value" ]; then
    [ -n "${2:-}" ] || stop "is missing or empty"
    value="$2"
fi
if [ "$name" = PANEL_LOCAL_PORT ] && ! { [[ "$value" =~ ^[1-9][0-9]{3,4}$ ]] && [ "$value" -le 65535 ]; }; then
    stop "is not a port number from 1000 to 65535"
fi
printf '%s' "$value"
