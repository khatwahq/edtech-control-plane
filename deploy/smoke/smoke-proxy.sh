#!/usr/bin/env bash
# LOCAL SMOKE TEST of proxy mode (a developer machine with Docker Desktop; never a server). It runs the whole chain
#
#   simulated clients (fixed addresses) --HTTPS--> nginx (the panel's real site file) --> 127.0.0.1:PORT --> the
#   panel's edge (deploy/compose.prod.yml + deploy/compose.proxy.yml) --> gunicorn and the SPA
#
# and prints the evidence: the ports the panel stack publishes, the response headers over HTTPS (each security header
# once), and the client addresses Django's login lockout keyed on, for two clients that both forge X-Forwarded-For.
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
EOF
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
panel up -d --build --wait >/dev/null
panel run --rm migrate >/dev/null

echo "== 2. Published ports of the panel stack (expected: edge on 127.0.0.1:$port only)"
docker ps --filter "label=com.docker.compose.project=control-plane-panel" --format '{{.Names}}\t{{.Ports}}' | sort
published="$(docker ps --filter "label=com.docker.compose.project=control-plane-panel" --format '{{.Ports}}' | tr ',' '\n' \
    | grep -oE '(\[[0-9a-f:]*\]|[0-9.]+):[0-9]+->' | sort -u | tr '\n' ' ')"
[ "$published" = "127.0.0.1:$port-> " ] || fail "unexpected published ports: $published"

echo "== 3. Host nginx stand-in: the real site file, plus the HTTPS listener certbot would add"
mkdir -p "$work/tls"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj "/CN=$domain" -keyout "$work/tls/key.pem" \
    -out "$work/tls/cert.pem" >/dev/null 2>&1
docker run --rm -e PANEL_DOMAIN="$domain" -e PANEL_LOCAL_PORT="$port" -v "$repo/deploy/nginx:/in:ro" \
    --entrypoint sh "$nginx_image" -c "envsubst '\${PANEL_DOMAIN} \${PANEL_LOCAL_PORT}' < /in/panel.conf.template" \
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
docker run --rm --network control-plane-panel-web --ip "$rogue" -v "$work:/w" "$curl_image" -s -c /w/jar-rogue \
    -b /w/jar-rogue -o /dev/null -H "Host: $domain" -H "X-Forwarded-Proto: https" "http://edge:8090/api/auth/csrf/"
token="$(awk '$6 == "__Host-cp_csrftoken" { print $7 }' "$work/jar-rogue")"
# Its X-Forwarded-Proto and X-Forwarded-For are replaced by the edge: Django sees plain HTTP and redirects (301)
# before any view runs, and no address of the attacker's choosing is ever counted.
code="$(docker run --rm --network control-plane-panel-web --ip "$rogue" -v "$work:/w" "$curl_image" -s -b /w/jar-rogue \
    -o /dev/null -w '%{http_code}' -X POST "http://edge:8090/api/auth/login/" \
    -H "Host: $domain" -H "X-Forwarded-Proto: https" -H "Content-Type: application/json" -H "X-CSRFToken: $token" \
    -H "Referer: https://$domain/" -H "X-Forwarded-For: 10.9.9.9, 1.2.3.4" \
    --data '{"email":"smoke@example.test","password":"wrong-password"}')"
echo "rogue peer $rogue, forging X-Forwarded-For 10.9.9.9, 1.2.3.4 and X-Forwarded-Proto https: HTTP $code"
[ "$code" = 301 ] || fail "the untrusted peer's forged X-Forwarded-Proto was believed (HTTP $code)"
after="$(panel exec -T backend python manage.py shell -c "
from accounts.models import LoginLock
for lock in LoginLock.objects.order_by('network'): print('counted', lock.network, lock.failures)" \
    | sed -n 's/^counted //p')"
echo "failures counted per network (LoginLock), unchanged:"; echo "$after"
[ "$after" = "$counted" ] || fail "the untrusted peer's request was counted"

echo "SMOKE PASSED"
