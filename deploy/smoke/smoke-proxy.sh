#!/usr/bin/env bash
# LOCAL SMOKE TEST of proxy mode (a developer machine with Docker Desktop; never a server). It runs the whole chain
#
#   simulated clients (fixed addresses) --HTTPS--> nginx (the panel's real site file) --> 127.0.0.1:PORT --> the
#   panel's edge (deploy/compose.prod.yml + deploy/compose.proxy.yml) --> gunicorn and the SPA
#
# and prints the evidence: the ports the panel stack publishes, the response headers over HTTPS (each security header
# once), the client addresses Django's login lockout keyed on, for two clients that both forge X-Forwarded-For, and
# that nothing but nginx gets through the loopback port: a peer on the panel's network and a process on the host that
# lack the hop secret (PANEL_PROXY_SECRET) are refused with 421, whatever they forge, and are never counted.
#
#   deploy/smoke/smoke-proxy.sh          run, print, then remove everything it started
#   deploy/smoke/smoke-proxy.sh --keep   leave the stacks running (remove them later with --down)
#   deploy/smoke/smoke-proxy.sh --down   remove the smoke stacks and their volumes
#
# Throwaway values only: a test env file and a self-signed certificate in a temporary directory. Needs docker,
# docker compose and openssl. Exit 0 = every check passed; 1 = a check failed (the line says which).
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
domain="panel.smoke.test"
port="${SMOKE_PANEL_PORT:-18090}"
curl_image="curlimages/curl:8.17.0@sha256:935d9100e9ba842cdb060de42472c7ca90cfe9a7c96e4dacb55e79e560b3ff40"
nginx_image="nginx:1.29-alpine@sha256:5616878291a2eed594aee8db4dade5878cf7edcb475e59193904b198d9b830de"
client_a="10.250.0.11"
client_b="10.250.0.12"

work="${SMOKE_DIR:-$(mktemp -d)}"
own_work=0; [ -n "${SMOKE_DIR:-}" ] || own_work=1
export SMOKE_DIR="$work"
panel() { docker compose --env-file "$work/.env" -f "$repo/deploy/compose.prod.yml" -f "$repo/deploy/compose.proxy.yml" "$@"; }
front() { docker compose -f "$repo/deploy/smoke/compose.smoke-nginx.yml" "$@"; }
fail() { echo "SMOKE FAILED: $1" >&2; exit 1; }

write_env() {
    umask 077
    cat >"$work/.env" <<EOF
PANEL_DOMAIN=$domain
HOOKS_DOMAIN=hooks.$domain
REGISTRY_DOMAIN=registry.$domain
PANEL_LOCAL_PORT=$port
DJANGO_SECRET_KEY=smoke-only-$(openssl rand -hex 32)
DATA_KEK=$(openssl rand -base64 32 | tr '+/' '-_')
POSTGRES_PASSWORD=$(openssl rand -hex 32)
POSTGRES_APP_PASSWORD=$(openssl rand -hex 32)
PANEL_PROXY_SECRET=$(openssl rand -hex 32)
SSH_KEK=$(openssl rand -base64 32 | tr '+/' '-_')
SIGN_KEK=$(openssl rand -base64 32 | tr '+/' '-_')
TELEGRAM_BOT_TOKEN=111111111:smoke-only-$(openssl rand -hex 16)
TELEGRAM_CHAT_ID=-1001
EOF
    # The registry mirror's password and its bcrypt hash, made the way a server gets them (python3 bcrypt or htpasswd).
    "$repo/deploy/scripts/add-mirror-secret.sh" "$work/.env" >/dev/null
}

down() {
    [ -f "$work/.env" ] || write_env
    mkdir -p "$work/tls" && touch "$work/panel.conf"
    front down --volumes --remove-orphans >/dev/null 2>&1 || true
    panel down --volumes --remove-orphans >/dev/null 2>&1 || true
    if [ "$own_work" = 1 ]; then rm -rf "$work"; fi
}

if [ "${1:-}" = "--down" ]; then down; echo "smoke stacks removed"; exit 0; fi
keep=0; [ "${1:-}" = "--keep" ] && keep=1
[ "$keep" = 1 ] || trap down EXIT

echo "== 1. The panel in proxy mode (work dir $work)"
write_env
# In the runbook's order: migrate before the services start (the ssh-worker writes Zot's configuration from the
# database at start, and Zot is healthy only after that).
panel build >/dev/null
panel run --rm migrate >/dev/null
panel up -d --wait >/dev/null

echo "== 2. Published ports of the panel stack (expected: edge on 127.0.0.1:$port only)"
docker ps --filter "label=com.docker.compose.project=control-plane-panel" --format '{{.Names}}\t{{.Ports}}' | sort
published="$(docker ps --filter "label=com.docker.compose.project=control-plane-panel" --format '{{.Ports}}' | tr ',' '\n' \
    | grep -oE '(\[[0-9a-f:]*\]|[0-9.]+):[0-9]+->' | sort -u | tr '\n' ' ')"
[ "$published" = "127.0.0.1:$port-> " ] || fail "unexpected published ports: $published"

# The hop secret of this run (throwaway, from the test env file): exported for the nginx render, sent from stdin by curl.
PANEL_PROXY_SECRET="$(sed -n 's/^PANEL_PROXY_SECRET=//p' "$work/.env")"
export PANEL_PROXY_SECRET
[ "${#PANEL_PROXY_SECRET}" -eq 64 ] || fail "no hop secret in the test env file"
secret_config() { printf 'header = "X-Panel-Proxy-Secret: %s"\n' "$PANEL_PROXY_SECRET"; }

echo "== 3. Host nginx stand-in: the real site file, plus the HTTPS listener certbot would add"
mkdir -p "$work/tls"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj "/CN=$domain" -keyout "$work/tls/key.pem" \
    -out "$work/tls/cert.pem" >/dev/null 2>&1
docker run --rm -e PANEL_DOMAIN="$domain" -e PANEL_LOCAL_PORT="$port" -e PANEL_PROXY_SECRET -v "$repo/deploy/nginx:/in:ro" \
    --entrypoint sh "$nginx_image" \
    -c "envsubst '\${PANEL_DOMAIN} \${PANEL_LOCAL_PORT} \${PANEL_PROXY_SECRET}' < /in/panel.conf.template" \
    | sed -e 's|listen 80;|listen 443 ssl;\n    ssl_certificate /etc/nginx/tls/cert.pem;\n    ssl_certificate_key /etc/nginx/tls/key.pem;|' \
          -e 's|http://127.0.0.1:|http://host.docker.internal:|' >"$work/panel.conf"
front up -d --wait >/dev/null
front exec -T nginx nginx -t 2>&1 | tail -1

client() { # address, curl arguments...
    local ip="$1"; shift
    docker run --rm --network control-plane-smoke-clients --ip "$ip" -v "$work:/w" "$curl_image" \
        -sk --resolve "$domain:443:10.250.0.10" "$@"
}

echo "== 4. Headers on HTTPS responses (each security header exactly once)"
for path in / /api/health/; do
    headers="$(client "$client_a" -o /dev/null -D - "https://$domain$path" | tr -d '\r')"
    echo "-- GET $path: $(echo "$headers" | head -1)"
    echo "$headers" | grep -iE '^(strict-transport-security|content-security-policy|x-content-type-options|referrer-policy|x-frame-options|permissions-policy|cross-origin-opener-policy|server):' | sort
    for name in strict-transport-security x-content-type-options referrer-policy; do
        count="$(echo "$headers" | grep -ic "^$name:" || true)"
        [ "$count" = 1 ] || fail "$name appears $count times on $path"
    done
    grep -qi '^content-security-policy:' <<<"$headers" || fail "no Content-Security-Policy on $path"
done

echo "== 5. Real client address and a forged X-Forwarded-For (Django's login lockout)"
panel exec -T backend python manage.py shell -c "
from django.utils import timezone
from accounts.models import StaffUser
user = StaffUser(email='smoke@example.test', name='Smoke', activated_at=timezone.now())
user.set_unusable_password()
user.save()" >/dev/null
login() { # client address, forged header
    client "$1" -c "/w/jar-$1" -b "/w/jar-$1" -o /dev/null "https://$domain/api/auth/csrf/"
    local token
    token="$(awk '$6 == "__Host-cp_csrftoken" { print $7 }' "$work/jar-$1")"
    client "$1" -b "/w/jar-$1" -o /dev/null -w '%{http_code}' -X POST "https://$domain/api/auth/login/" \
        -H "Content-Type: application/json" -H "X-CSRFToken: $token" -H "Referer: https://$domain/" \
        -H "X-Forwarded-For: $2" -H "X-Real-IP: $2" --data '{"email":"smoke@example.test","password":"wrong-password"}'
}
for i in 1 2 3; do echo "client A ($client_a), forging 10.9.$i.1: HTTP $(login "$client_a" "10.9.$i.1")"; done
echo "client B ($client_b), forging client A's address: HTTP $(login "$client_b" "$client_a")"
counted="$(panel exec -T backend python manage.py shell -c "
from accounts.models import LoginLock
for lock in LoginLock.objects.order_by('network'): print('counted', lock.network, lock.failures)" \
    | sed -n 's/^counted //p')"
echo "failures counted per network (LoginLock):"; echo "$counted"
[ "$counted" = "$client_a/32 3
$client_b/32 1" ] || fail "the lockout did not key on the real client addresses"

echo "== 6. A peer the edge does not trust cannot choose its address (straight to the edge, forging the header)"
gateway="$(docker network inspect control-plane-panel-web --format '{{(index .IPAM.Config 0).Gateway}}')"
echo "trusted peer (PANEL_PROXY_PEER) = the web network's gateway: $gateway"
# A free address on the same network, whatever PANEL_WEB_SUBNET says (the network is always a /24: check-env.sh).
rogue="${gateway%.*}.200"
rogue_curl() { secret_config | docker run --rm -i --network control-plane-panel-web --ip "$rogue" -v "$work:/w" "$curl_image" -K - "$@"; }
# Without the hop secret it is refused outright, before Django.
code="$(docker run --rm --network control-plane-panel-web --ip "$rogue" "$curl_image" -s -o /dev/null -w '%{http_code}' \
    -H "Host: $domain" -H "X-Forwarded-Proto: https" -H "X-Forwarded-For: 10.9.9.9" "http://edge:8090/api/health/")"
echo "rogue peer $rogue without the hop secret: HTTP $code"
[ "$code" = 421 ] || fail "a peer without the hop secret was not refused (HTTP $code)"
# Even WITH the secret (were it to leak), the peer rule still holds: the edge trusts forwarded headers from the gateway
# only.
rogue_curl -s -c /w/jar-rogue -b /w/jar-rogue -o /dev/null -H "Host: $domain" -H "X-Forwarded-Proto: https" \
    "http://edge:8090/api/auth/csrf/"
token="$(awk '$6 == "__Host-cp_csrftoken" { print $7 }' "$work/jar-rogue")"
# Its X-Forwarded-Proto and X-Forwarded-For are replaced by the edge: Django sees plain HTTP and redirects (301)
# before any view runs, and no address of the attacker's choosing is ever counted.
code="$(rogue_curl -s -b /w/jar-rogue -o /dev/null -w '%{http_code}' -X POST "http://edge:8090/api/auth/login/" \
    -H "Host: $domain" -H "X-Forwarded-Proto: https" -H "Content-Type: application/json" -H "X-CSRFToken: $token" \
    -H "Referer: https://$domain/" -H "X-Forwarded-For: 10.9.9.9, 1.2.3.4" \
    --data '{"email":"smoke@example.test","password":"wrong-password"}')"
echo "rogue peer $rogue with the hop secret, forging X-Forwarded-For 10.9.9.9, 1.2.3.4 and X-Forwarded-Proto https: HTTP $code"
[ "$code" = 301 ] || fail "the untrusted peer's forged X-Forwarded-Proto was believed (HTTP $code)"

echo "== 7. A process on the host without the hop secret (it reaches the loopback port as nginx does) is refused"
local_login() { # curl config on stdin (or none): a login attempt forging an address and HTTPS
    curl -s -K - -o /dev/null -w '%{http_code}' -X POST "http://127.0.0.1:$port/api/auth/login/" \
        -H "Host: $domain" -H "X-Forwarded-Proto: https" -H "X-Forwarded-For: 10.9.8.7" -H "X-Real-IP: 10.9.8.7" \
        -H "Content-Type: application/json" -H "Referer: https://$domain/" \
        --data '{"email":"smoke@example.test","password":"wrong-password"}'
}
code="$(local_login </dev/null)"
echo "no hop secret, forging X-Forwarded-For 10.9.8.7: HTTP $code"
[ "$code" = 421 ] || fail "a local process without the hop secret was not refused (HTTP $code)"
code="$(printf 'header = "X-Panel-Proxy-Secret: %s"\n' "$(openssl rand -hex 32)" | local_login)"
echo "a wrong hop secret, forging X-Forwarded-For 10.9.8.7: HTTP $code"
[ "$code" = 421 ] || fail "a local process with a wrong hop secret was not refused (HTTP $code)"
code="$(secret_config | curl -s -K - -o /dev/null -w '%{http_code}' -H "Host: $domain" -H "X-Forwarded-Proto: https" \
    "http://127.0.0.1:$port/api/health/")"
echo "the right hop secret (the runbook's own health check): HTTP $code"
[ "$code" = 200 ] || fail "the loopback port refused the right hop secret (HTTP $code)"

after="$(panel exec -T backend python manage.py shell -c "
from accounts.models import LoginLock
for lock in LoginLock.objects.order_by('network'): print('counted', lock.network, lock.failures)" \
    | sed -n 's/^counted //p')"
echo "failures counted per network (LoginLock), unchanged:"; echo "$after"
[ "$after" = "$counted" ] || fail "a request without the hop secret, or an untrusted peer's, was counted"

echo "SMOKE PASSED"
