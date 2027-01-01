#!/usr/bin/env bash
# Checks the production env file (default: deploy/.env) WITHOUT printing any value. Says OK, or names each problem.
#
#   deploy/scripts/check-env.sh [path-to-env-file]
#
# The file is read as text, never sourced or executed.
# Exit codes: 0 OK; 1 something must be fixed (listed); 2 the file is missing or unreadable.
set -euo pipefail

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
env_file="${1:-$(dirname "$script_dir")/.env}"

if [ ! -f "$env_file" ] || [ ! -r "$env_file" ]; then
    echo "ERROR: $env_file not found or not readable. Run deploy/scripts/generate-secrets.sh first (as root)." >&2
    exit 2
fi

problems=0
problem() { echo "FIX: $1"; problems=$((problems + 1)); }

# shellcheck source=lib/env-file.sh
. "$script_dir/lib/env-file.sh"

# The value of NAME, read by the shared reader (lib/env-file.sh, also used by env-value.sh and backup.sh): one pair of
# surrounding quotes removed. Returns 1 when no line sets NAME, 2 when the line is malformed (reported once, below).
value_of() {
    local rc=0
    env_read "$env_file" "$1" || rc=$?
    printf '%s' "$ENV_VALUE"
    return "$rc"
}

# Every line that sets a name, read once here: a malformed one is a problem of its own (the reader names it).
while read -r name; do
    rc=0
    env_read "$env_file" "$name" || rc=$?
    [ "$rc" -ne 2 ] || problem "$name $ENV_PROBLEM"
    # The shared-server runbook reads these three as plain text (env-value.sh): no quotes.
    if [ "$rc" -eq 0 ] && [ "$ENV_QUOTED" -eq 1 ] \
        && { [ "$name" = PANEL_DOMAIN ] || [ "$name" = PANEL_LOCAL_PORT ] || [ "$name" = PANEL_PROXY_SECRET ]; }; then
        problem "$name is written in quotes; write it without quotes"
    fi
done < <(sed -nE 's/^[[:space:]]*(export[[:space:]]+)?([A-Za-z_][A-Za-z0-9_]*)=.*/\2/p' "$env_file" | sort -u)
unset name rc

mode="$(stat -c '%a' "$env_file" 2>/dev/null || stat -f '%Lp' "$env_file")"
[ "$mode" = "600" ] || problem "$env_file has mode $mode; run: chmod 600 $env_file"

for name in DJANGO_SECRET_KEY DATA_KEK DATA_KEK_ID SSH_KEK SIGN_KEK POSTGRES_PASSWORD POSTGRES_APP_PASSWORD PANEL_DOMAIN HOOKS_DOMAIN REGISTRY_DOMAIN EMAIL_HOST EMAIL_HOST_USER \
    EMAIL_HOST_PASSWORD DEFAULT_FROM_EMAIL TELEGRAM_BOT_TOKEN TELEGRAM_CHAT_ID REGISTRY_MIRROR_PASSWORD REGISTRY_MIRROR_HTPASSWD_HASH; do
    rc=0
    v="$(value_of "$name")" || rc=$?
    if [ "$rc" -eq 1 ]; then
        problem "$name is missing from the file (add the line $name=...)"
    elif [ "$rc" -eq 0 ] && [ -z "$v" ]; then
        problem "$name is empty"
    fi
done
unset v

secret_key="$(value_of DJANGO_SECRET_KEY || true)"
if [ -n "$secret_key" ] && [ "${#secret_key}" -lt 50 ]; then problem "DJANGO_SECRET_KEY is too short (50+ characters)"; fi
data_kek="$(value_of DATA_KEK || true)"
if [ -n "$data_kek" ] && ! [[ "$data_kek" =~ ^[A-Za-z0-9_-]{43}=$ ]]; then
    problem "DATA_KEK is not 32 bytes of urlsafe base64 (44 characters ending in '=')"
fi
# SSH_KEK (phase 3 PR 3e): the per-server SSH keys; given to the ssh-worker only. Same format, never DATA_KEK's value.
ssh_kek="$(value_of SSH_KEK || true)"
if [ -n "$ssh_kek" ] && ! [[ "$ssh_kek" =~ ^[A-Za-z0-9_-]{43}=$ ]]; then
    problem "SSH_KEK is not 32 bytes of urlsafe base64 (44 characters ending in '=')"
fi
if [ -n "$ssh_kek" ] && [ "$ssh_kek" = "$data_kek" ]; then
    problem "SSH_KEK must differ from DATA_KEK (one key per purpose)"
fi
# SIGN_KEK (decision 36): the features signing key's KEK; given to the signer only. Same format, its own value.
sign_kek="$(value_of SIGN_KEK || true)"
if [ -n "$sign_kek" ] && ! [[ "$sign_kek" =~ ^[A-Za-z0-9_-]{43}=$ ]]; then
    problem "SIGN_KEK is not 32 bytes of urlsafe base64 (44 characters ending in '=')"
fi
if [ -n "$sign_kek" ] && { [ "$sign_kek" = "$data_kek" ] || [ "$sign_kek" = "$ssh_kek" ]; }; then
    problem "SIGN_KEK must differ from DATA_KEK and SSH_KEK (one key per purpose)"
fi
# The video service's two credentials: the reading one is the backend's, the account-wide one the ssh-worker's only.
video_read="$(value_of VSTREAM_ACCOUNT_KEY || true)"
if [ -n "$video_read" ] && [ "$video_read" = "$(value_of VSTREAM_ADMIN_KEY || true)" ]; then
    problem "VSTREAM_ACCOUNT_KEY must differ from VSTREAM_ADMIN_KEY (a separate key with the scope analytics:read only)"
fi
unset video_read
hold_minutes="$(value_of FEATURES_HOLD_MINUTES || true)"
if [ -n "$hold_minutes" ] && ! { [[ "$hold_minutes" =~ ^[1-9][0-9]{1,3}$ ]] && [ "$hold_minutes" -ge 60 ] && [ "$hold_minutes" -le 1440 ]; }; then
    problem "FEATURES_HOLD_MINUTES must be a number of minutes from 60 to 1440 (empty = 60)"
fi
suspend_hold_minutes="$(value_of FEATURES_SUSPEND_HOLD_MINUTES || true)"
if [ -n "$suspend_hold_minutes" ] && ! { [[ "$suspend_hold_minutes" =~ ^[1-9][0-9]{1,3}$ ]] && [ "$suspend_hold_minutes" -ge 15 ] && [ "$suspend_hold_minutes" -le 1440 ]; }; then
    problem "FEATURES_SUSPEND_HOLD_MINUTES must be a number of minutes from 15 to 1440 (empty = 15)"
fi
unset secret_key data_kek ssh_kek sign_kek hold_minutes suspend_hold_minutes
# The registry's `mirror` account (decision 34): the password (the worker's) and its bcrypt hash (the ssh-worker's),
# made together by generate-secrets.sh or add-mirror-secret.sh. Whether the hash matches the password is not checked
# here (no bcrypt tool is required); a mismatch shows as the mirror's `unauthorized` (deploy/RUNBOOK.md).
mirror_password="$(value_of REGISTRY_MIRROR_PASSWORD || true)"
if [ -n "$mirror_password" ] && ! [[ "$mirror_password" =~ ^[A-Za-z0-9_-]{43}$ ]]; then
    problem "REGISTRY_MIRROR_PASSWORD is not 43 characters of urlsafe base64 (run deploy/scripts/add-mirror-secret.sh on a file without it)"
fi
mirror_hash="$(value_of REGISTRY_MIRROR_HTPASSWD_HASH || true)"
if [ -n "$mirror_hash" ] && ! [[ "$mirror_hash" =~ ^\$2[aby]\$(0[4-9]|[12][0-9]|3[01])\$[./A-Za-z0-9]{53}$ ]]; then
    problem "REGISTRY_MIRROR_HTPASSWD_HASH is not a bcrypt hash written in single quotes ('\$2b\$06\$...')"
fi
unset mirror_password mirror_hash
# The GHCR credential of the mirror (OPEN_QUESTIONS.md Q4): both or neither; read-only packages scope.
ghcr_user="$(value_of GHCR_USERNAME || true)"
ghcr_token="$(value_of GHCR_TOKEN || true)"
ghcr_end="$(value_of GHCR_TOKEN_EXPIRES || true)"
if [ -n "$ghcr_end" ] && ! [[ "$ghcr_end" =~ ^20[0-9]{2}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$ ]]; then
    problem "GHCR_TOKEN_EXPIRES must be a date like 2027-03-31"
elif [[ "$ghcr_end" =~ -02-3|-02-29|-(04|06|09|11)-31$ ]] \
    && ! { [[ "$ghcr_end" = *-02-29 ]] && [ $((${ghcr_end%%-*} % 4)) -eq 0 ]; }; then   # 2000 to 2099: every 4th year
    problem "GHCR_TOKEN_EXPIRES: this day does not exist"
fi
if [ -n "$ghcr_user$ghcr_token" ]; then
    if [ -z "$ghcr_user" ] || [ -z "$ghcr_token" ]; then
        problem "GHCR_USERNAME and GHCR_TOKEN are set together, or both left empty"
    fi
    if [ -n "$ghcr_user" ] && ! [[ "$ghcr_user" =~ ^[A-Za-z0-9]([A-Za-z0-9-]{0,38})$ ]]; then
        problem "GHCR_USERNAME must be a GitHub user name (letters, digits and '-')"
    fi
    if [ -n "$ghcr_token" ] && ! [[ "$ghcr_token" =~ ^[A-Za-z0-9_]{20,255}$ ]]; then
        problem "GHCR_TOKEN is not a GitHub token (letters, digits and '_')"
    fi
    if [ -z "$ghcr_end" ]; then
        echo "NOTE: GHCR_TOKEN_EXPIRES is empty: the panel cannot warn before the GHCR token ends."
    fi
else
    echo "NOTE: GHCR_USERNAME and GHCR_TOKEN are empty: the mirror reads GHCR anonymously (public packages only)."
fi
unset ghcr_user ghcr_token ghcr_end
if [ "$(value_of POSTGRES_PASSWORD || true)" = "$(value_of POSTGRES_APP_PASSWORD || true)" ]; then
    problem "POSTGRES_APP_PASSWORD must differ from POSTGRES_PASSWORD"
fi
app_user="$(value_of POSTGRES_APP_USER || true)"
if [ -n "$app_user" ] && ! [[ "$app_user" =~ ^[a-z_][a-z0-9_]{0,62}$ ]]; then
    problem "POSTGRES_APP_USER must be a lowercase name (letters, digits, underscore)"
fi

domain="$(value_of PANEL_DOMAIN || true)"
if [ -n "$domain" ] && ! [[ "$domain" =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$|^localhost$ ]]; then
    problem "PANEL_DOMAIN must be a lowercase hostname only, like cp.example.com (no https://, no slash, no port)"
fi

hooks="$(value_of HOOKS_DOMAIN || true)"
if [ -n "$hooks" ] && ! [[ "$hooks" =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$|^localhost$ ]]; then
    problem "HOOKS_DOMAIN must be a lowercase hostname only, like hooks.cp.example.com (no https://, no slash, no port)"
fi
if [ -n "$hooks" ] && [ "$hooks" = "$domain" ]; then
    problem "HOOKS_DOMAIN must differ from PANEL_DOMAIN"
fi

registry="$(value_of REGISTRY_DOMAIN || true)"
if [ -n "$registry" ] && ! [[ "$registry" =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$|^localhost$ ]]; then
    problem "REGISTRY_DOMAIN must be a lowercase hostname only, like registry.cp.example.com (no https://, no slash, no port)"
fi
if [ -n "$registry" ] && { [ "$registry" = "$domain" ] || [ "$registry" = "$hooks" ]; }; then
    problem "REGISTRY_DOMAIN must differ from PANEL_DOMAIN and HOOKS_DOMAIN"
fi

allowed="$(value_of PANEL_ALLOWED_IPS || true)"
if [ -n "$allowed" ]; then
    octet='(25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])'
    ipv4="^$octet\.$octet\.$octet\.$octet(/(3[0-2]|[12]?[0-9]))?\$"
    ipv6='^[0-9a-fA-F:]*:[0-9a-fA-F:]*(/(12[0-8]|1[01][0-9]|[1-9]?[0-9]))?$'
    for entry in $allowed; do
        if ! [[ "$entry" =~ $ipv4 || "$entry" =~ $ipv6 ]]; then
            problem "PANEL_ALLOWED_IPS: '$entry' is not an address or CIDR range (separate entries with spaces, not commas)"
        fi
    done
fi

# The same shapes the backend requires at startup (config/settings/prod.py); the values are never printed.
bot_token="$(value_of TELEGRAM_BOT_TOKEN || true)"
if [ -n "$bot_token" ] && ! [[ "$bot_token" =~ ^[0-9]{5,16}:[A-Za-z0-9_-]{30,64}$ ]]; then
    problem "TELEGRAM_BOT_TOKEN is not a bot token (digits, a colon, then 30-64 letters, digits, '-' or '_')"
fi
chat_id="$(value_of TELEGRAM_CHAT_ID || true)"
if [ -n "$chat_id" ] && ! [[ "$chat_id" =~ ^(-?[0-9]{1,20}|@[A-Za-z][A-Za-z0-9_]{4,31})$ ]]; then
    problem "TELEGRAM_CHAT_ID must be a numeric chat id (like -1001234567890) or @channelname"
fi
unset bot_token chat_id

# SMTP: the shapes Django reads at startup (config/settings/base.py: EMAIL_PORT an integer, EMAIL_USE_TLS a boolean; it
# refuses to start otherwise), and a sender that is an address. The values are never printed.
email_port="$(value_of EMAIL_PORT || true)"
if [ -n "$email_port" ] && ! { [[ "$email_port" =~ ^[1-9][0-9]{0,4}$ ]] && [ "$email_port" -le 65535 ]; }; then
    problem "EMAIL_PORT must be a port number (empty = 587, STARTTLS)"
fi
email_tls="$(value_of EMAIL_USE_TLS || true)"
email_tls="$(printf '%s' "$email_tls" | tr '[:upper:]' '[:lower:]')"
case "$email_tls" in
    "" | true | 1 | yes | on) ;;
    false | 0 | no | off) echo "NOTE: EMAIL_USE_TLS is off: the SMTP login would cross the network unencrypted. Keep it on." ;;
    *) problem "EMAIL_USE_TLS must be true or false (empty = true)" ;;
esac
from_email="$(value_of DEFAULT_FROM_EMAIL || true)"
address='[^[:space:]@<>]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+'
bare="^$address\$"
named="^[^<>]*<$address>\$"
if [ -n "$from_email" ] && ! [[ "$from_email" =~ $bare || "$from_email" =~ $named ]]; then
    problem "DEFAULT_FROM_EMAIL must be an address, like panel@example.com or Control plane <panel@example.com>"
fi
unset email_port email_tls from_email address bare named

repo="$(value_of RELEASES_GITHUB_REPO || true)"
if [ -z "$repo" ]; then
    echo "NOTE: RELEASES_GITHUB_REPO is empty: the daily release poll will record 'not_configured'."
elif ! [[ "$repo" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]]; then
    problem "RELEASES_GITHUB_REPO must be owner/name"
fi

# The release key (P10; optional, PUBLIC: not a secret): the one allowed_signers line a server pins at
# /etc/edtech/release_signers, so the mirror verifies release.json.sig before storing it. Written in single quotes
# (the line holds double quotes). Empty: the mirror stores a signature unverified and refuses a re-published
# release.json (deploy/RUNBOOK.md, "The GHCR mirror").
signers="$(value_of RELEASE_SIGNERS || true)"
signers_re='^edtech-release namespaces="edtech-release-v1" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI[A-Za-z0-9+/]{43}$'
if [ -z "$signers" ]; then
    echo "NOTE: RELEASE_SIGNERS is empty: the mirror stores release signatures unverified and refuses a re-published release.json."
elif ! [[ "$signers" =~ $signers_re ]]; then
    problem "RELEASE_SIGNERS must be one line, in single quotes: 'edtech-release namespaces=\"edtech-release-v1\" ssh-ed25519 <base64>' (the platform's scripts/server/release-signing.pub as an allowed_signers line)"
fi
unset signers signers_re

# Panel self-update (decision 53): the host's folders must exist before the worker can mount them.
self_update="$(value_of PANEL_SELF_UPDATE || true)"
case "$self_update" in
    "" | false) ;;
    true)
        if [ ! -d /var/lib/cp-update/inbox ] || [ ! -d /var/lib/cp-update/outbox ]; then
            problem "PANEL_SELF_UPDATE=true needs the host's folders: run deploy/host/install-cp-update.sh first"
        fi
        ;;
    *) problem "PANEL_SELF_UPDATE must be empty, false or true" ;;
esac
unset self_update

panel_mode="$(value_of PANEL_MODE || true)"
case "$panel_mode" in
    "" | standalone | proxy) ;;
    *) problem "PANEL_MODE must be empty, standalone or proxy" ;;
esac
# The hop secret (proxy mode only; docs/SECURITY_AND_PERMISSIONS.md §2, "Shared server"): host nginx sends it on every
# request and the edge refuses every request without it. Required in proxy mode, 32 to 256 characters of [A-Za-z0-9_-]
# (they need no quoting in nginx, Caddy or an env file), not a repeated pattern; unused on a standalone server.
proxy_secret="$(value_of PANEL_PROXY_SECRET || true)"
if [ "$panel_mode" = proxy ]; then
    if [ -z "$proxy_secret" ]; then
        problem "PANEL_PROXY_SECRET is required with PANEL_MODE=proxy (make one: openssl rand -hex 32)"
    # (length tested apart: a {32,256} bound is past the regex repeat limit of some platforms)
    elif ! [[ "$proxy_secret" =~ ^[A-Za-z0-9_-]+$ ]] || [ "${#proxy_secret}" -lt 32 ] || [ "${#proxy_secret}" -gt 256 ]; then
        problem "PANEL_PROXY_SECRET must be 32 to 256 letters, digits, '-' or '_' (make one: openssl rand -hex 32)"
    elif [ "$(printf '%s' "$proxy_secret" | fold -w1 | sort -u | wc -l)" -lt 10 ]; then
        problem "PANEL_PROXY_SECRET is not random enough (fewer than 10 different characters; make one: openssl rand -hex 32)"
    fi
elif [ -n "$proxy_secret" ]; then
    echo "NOTE: PANEL_PROXY_SECRET is set but unused: it matters only with PANEL_MODE=proxy."
fi
unset proxy_secret
local_port="$(value_of PANEL_LOCAL_PORT || true)"
if [ -n "$local_port" ] && ! { [[ "$local_port" =~ ^[1-9][0-9]{3,4}$ ]] && [ "$local_port" -le 65535 ]; }; then
    problem "PANEL_LOCAL_PORT must be a port number from 1000 to 65535 (default 8090)"
fi
subnet="$(value_of PANEL_WEB_SUBNET || true)"
gateway="$(value_of PANEL_WEB_GATEWAY || true)"
if [ -n "$subnet$gateway" ]; then
    if ! [[ "$subnet" =~ ^([0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3})\.0/24$ ]]; then
        problem "PANEL_WEB_SUBNET must be a /24 ending in .0/24, like 172.30.247.0/24 (set it together with PANEL_WEB_GATEWAY)"
    elif [ "$gateway" != "${BASH_REMATCH[1]}.1" ]; then
        problem "PANEL_WEB_GATEWAY must be the .1 address of PANEL_WEB_SUBNET (${BASH_REMATCH[1]}.1)"
    fi
fi

workers="$(value_of GUNICORN_WORKERS || true)"
if [ -n "$workers" ] && ! [[ "$workers" =~ ^[1-8]$ ]]; then problem "GUNICORN_WORKERS must be a number from 1 to 8"; fi

# A "$" is allowed only inside a single-quoted value (compose would read it as a variable otherwise).
if grep -vE "^[A-Z_]+='[^']*'$" < <(grep -v '^[[:space:]]*#' "$env_file" | grep -F '$' || true) >/dev/null; then
    problem "a value contains \"\$\" outside single quotes; put that value in single quotes ('like this')"
fi

if [ "$problems" -eq 0 ]; then
    echo "OK: $env_file is complete."
    exit 0
fi
echo "$problems problem(s). Edit the file (nano $env_file) and run this check again."
exit 1
