#!/usr/bin/env bash
# LOCAL OR CI TEST of the proxy-mode edge alone (deploy/edge/Caddyfile.proxy): the hop check that only host nginx
# passes (docs/SECURITY_AND_PERMISSIONS.md §2, "Shared server"). Never run on a server. It starts, on a private Docker
# network of its own:
#
#   - the panel's real edge image (deploy/edge), running Caddyfile.proxy with a throwaway PANEL_PROXY_SECRET made here;
#   - an echo upstream (the same image, another Caddyfile) answering as backend, spa and zot: it prints the
#     X-Forwarded-For, X-Forwarded-Proto and X-Panel-Proxy-Secret it received, so the test sees what Django would see;
#   - curl clients with fixed addresses: one is the trusted peer (what host nginx and EVERY other local process look
#     like in proxy mode: the same gateway address), one is not.
#
# and checks every case: no secret, a wrong one, the right one with a character more or less, an empty one, on the
# panel, hooks and registry hosts (each refused with 421 before the upstream); the right one (the forwarded address and
# scheme believed, the secret removed before the upstream); the allowlist on the forwarded address; an untrusted peer
# with the right secret (its forwarded headers still replaced); and an edge started with a missing or short secret
# (it refuses every request, the right one included).
#
# Then the body limits, with the repository's real files: Caddyfile.proxy, the three host nginx site templates in front
# of it, and the standalone Caddyfile. An expense's receipt upload takes 5 MB; every other route keeps its limit.
#
#   deploy/smoke/smoke-edge-proxy.sh
#
# Needs docker. Its containers and network carry the prefix below and are removed on exit, whatever happens. Exit 0 =
# every check passed; 1 = a check failed (the line says which); 2 = docker or the build failed.
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
prefix="control-plane-smoke-edge-$$"
image="$prefix-image"
net="$prefix-net"
curl_image="curlimages/curl:8.17.0@sha256:935d9100e9ba842cdb060de42472c7ca90cfe9a7c96e4dacb55e79e560b3ff40"
# Private test addresses (never a real host): the edge, the echo upstream, the trusted peer, an untrusted one.
edge_ip="10.251.7.2"
echo_ip="10.251.7.3"
trusted_ip="10.251.7.10"
untrusted_ip="10.251.7.11"
panel="panel.edge.smoke.test"
hooks="hooks.edge.smoke.test"
registry="registry.edge.smoke.test"
nginx_image="nginx:1.29-alpine@sha256:5616878291a2eed594aee8db4dade5878cf7edcb475e59193904b198d9b830de"
bodies="$(mktemp -d)"

fail() { echo "EDGE SMOKE FAILED: $1" >&2; exit 1; }
cleanup() {
    docker rm -f "$prefix-nginx" "$prefix-edge" "$prefix-echo" >/dev/null 2>&1 || true
    docker network rm "$net" >/dev/null 2>&1 || true
    docker image rm "$image" >/dev/null 2>&1 || true
    rm -rf "$bodies"
}
trap cleanup EXIT

# A throwaway secret, made here and never written to disk. The second one differs in its last character only.
secret="$(head -c 32 /dev/urandom | od -An -v -tx1 | tr -d ' \n')"
[ "${#secret}" -eq 64 ] || { echo "could not make a test secret" >&2; exit 2; }
last="${secret: -1}"; other_last=0; [ "$last" = 0 ] && other_last=1
near_miss="${secret%?}$other_last"
export PANEL_PROXY_SECRET="$secret"

echo "== 1. Build the edge image and start the edge, an echo upstream and the network"
docker build -q -t "$image" "$repo/deploy/edge" >/dev/null || exit 2
docker network create --subnet 10.251.7.0/24 "$net" >/dev/null || exit 2
# The echo upstream: answers on the three upstream ports with what reached it.
docker run -d --name "$prefix-echo" --network "$net" --ip "$echo_ip" \
    --network-alias backend --network-alias spa --network-alias zot --entrypoint sh "$image" -c '
cat > /tmp/Caddyfile <<"EOF"
{
	admin off
	auto_https off
}
http://:8000, http://:8080, http://:5000 {
	# Reads the whole body first (the expression needs it), so a limit in front of it always shows.
	@large expression `size({http.request.body}) > 1000000`
	header @large X-Large-Body yes
	respond "upstream port={http.request.local.port} xff=[{http.request.header.X-Forwarded-For}] proto=[{http.request.header.X-Forwarded-Proto}] secret=[{http.request.header.X-Panel-Proxy-Secret}]" 200
}
EOF
exec caddy run --config /tmp/Caddyfile --adapter caddyfile' >/dev/null || exit 2

start_edge() { # the value of PANEL_PROXY_SECRET the edge gets (exported, never on a command line); the trusted peer
    docker rm -f "$prefix-edge" >/dev/null 2>&1 || true
    PANEL_PROXY_SECRET="$1" docker run -d --name "$prefix-edge" --network "$net" --ip "$edge_ip" \
        -e PANEL_PROXY_SECRET -e PANEL_PROXY_PEER="${2:-$trusted_ip}/32" -e PANEL_HSTS_SECONDS=300 \
        -e PANEL_ALLOWED_IPS="198.51.100.0/24 $untrusted_ip/32" -e HOOKS_DOMAIN="$hooks" -e REGISTRY_DOMAIN="$registry" \
        "$image" caddy run --config /etc/caddy/Caddyfile.proxy --adapter caddyfile >/dev/null || exit 2
    for _ in $(seq 1 40); do
        docker exec "$prefix-edge" wget -q -O /dev/null http://127.0.0.1:2080/ 2>/dev/null && return 0
        sleep 0.25
    done
    docker logs "$prefix-edge" >&2 || true
    fail "the edge did not start"
}

# One request: client address, then curl arguments. Prints "<status> <body>". The secret travels in a curl config
# read from stdin (never on a command line): the variable HEADER_SECRET, when set, is sent as X-Panel-Proxy-Secret
# (an empty one as an empty header: curl's "Name;" form).
request() {
    local ip="$1" out; shift
    out="$(
        if [ -z "${HEADER_SECRET+set}" ]; then :
        elif [ -z "$HEADER_SECRET" ]; then echo 'header = "X-Panel-Proxy-Secret;"'
        else printf 'header = "X-Panel-Proxy-Secret: %s"\n' "$HEADER_SECRET"; fi \
            | docker run --rm -i --network "$net" --ip "$ip" -v "$bodies:/bodies:ro" "$curl_image" -s -K - -w ' %{http_code}' "$@"
    )" || true
    printf '%s %s\n' "${out##* }" "${out% *}"
}
expect() { # description, expected status, expected text in the body (or ""), then the actual "<status> <body>"
    local what="$1" status="$2" text="$3" got="$4"
    local shown="${got%%$'\n'*}"  # an nginx error page is many lines: its first one says enough
    echo "$what: ${shown//$secret/<the secret>}"
    [ "${got%% *}" = "$status" ] || fail "$what: expected HTTP $status"
    [ -z "$text" ] || [[ "$got" == *"$text"* ]] || fail "$what: expected '$text' in the answer"
    [[ "$got" != *"$secret"* ]] || fail "$what: the secret came back in the answer"
}

start_edge "$secret"

echo "== 2. The trusted peer WITHOUT the right secret is refused (421), before the allowlist and the upstream"
forge=(-H "X-Forwarded-For: 198.51.100.7" -H "X-Forwarded-Proto: https")
for host in "$panel" "$hooks" "$registry"; do
    path=/api/health/; [ "$host" = "$hooks" ] && path=/hooks/report/; [ "$host" = "$registry" ] && path=/v2/
    expect "no secret, $host" 421 "Misdirected Request" \
        "$(unset HEADER_SECRET; request "$trusted_ip" "${forge[@]}" -H "Host: $host" "http://$edge_ip:8090$path")"
done
expect "empty secret" 421 "Misdirected Request" \
    "$(HEADER_SECRET="" request "$trusted_ip" "${forge[@]}" -H "Host: $panel" "http://$edge_ip:8090/api/health/")"
expect "wrong secret (last character)" 421 "Misdirected Request" \
    "$(HEADER_SECRET="$near_miss" request "$trusted_ip" "${forge[@]}" -H "Host: $panel" "http://$edge_ip:8090/api/health/")"
expect "the secret plus one character" 421 "Misdirected Request" \
    "$(HEADER_SECRET="${secret}0" request "$trusted_ip" "${forge[@]}" -H "Host: $panel" "http://$edge_ip:8090/api/health/")"
expect "the secret less one character" 421 "Misdirected Request" \
    "$(HEADER_SECRET="${secret%?}" request "$trusted_ip" "${forge[@]}" -H "Host: $panel" "http://$edge_ip:8090/api/health/")"
expect "a wildcard instead of the secret" 421 "Misdirected Request" \
    "$(HEADER_SECRET="*" request "$trusted_ip" "${forge[@]}" -H "Host: $panel" "http://$edge_ip:8090/api/health/")"

echo "== 3. The trusted peer WITH the secret: forwarded address and scheme believed, the secret removed"
# The control: the echo upstream does print the header when it receives one (so "secret=[]" below means removed).
expect "control: the echo upstream reached directly" 200 "secret=[echo-control-value]" \
    "$(HEADER_SECRET="echo-control-value" request "$trusted_ip" "http://$echo_ip:8000/")"
expect "right secret, panel /api/" 200 "xff=[198.51.100.7, $trusted_ip] proto=[https] secret=[]" \
    "$(HEADER_SECRET="$secret" request "$trusted_ip" "${forge[@]}" -H "Host: $panel" "http://$edge_ip:8090/api/health/")"
expect "right secret, panel SPA" 200 "port=8080" \
    "$(HEADER_SECRET="$secret" request "$trusted_ip" "${forge[@]}" -H "Host: $panel" "http://$edge_ip:8090/")"
expect "right secret, hooks" 200 "secret=[]" \
    "$(HEADER_SECRET="$secret" request "$trusted_ip" "${forge[@]}" -H "Host: $hooks" "http://$edge_ip:8090/hooks/report/")"
expect "right secret, registry" 200 "secret=[]" \
    "$(HEADER_SECRET="$secret" request "$trusted_ip" "${forge[@]}" -H "Host: $registry" "http://$edge_ip:8090/v2/")"
expect "right secret, a forwarded address outside the allowlist" 403 "Forbidden" \
    "$(HEADER_SECRET="$secret" request "$trusted_ip" -H "X-Forwarded-For: 203.0.113.9" -H "Host: $panel" \
        "http://$edge_ip:8090/api/health/")"

echo "== 4. An untrusted peer with the right secret still cannot choose its address or scheme"
expect "untrusted peer, right secret" 200 "xff=[$untrusted_ip] proto=[http] secret=[]" \
    "$(HEADER_SECRET="$secret" request "$untrusted_ip" "${forge[@]}" -H "Host: $panel" "http://$edge_ip:8090/api/health/")"

echo "== 5. An edge started with a missing or short secret refuses every request, the same value included"
for bad in "" "${secret:0:31}"; do
    start_edge "$bad"
    expect "edge secret of ${#bad} characters, sending it" 421 "Misdirected Request" \
        "$(HEADER_SECRET="$bad" request "$trusted_ip" "${forge[@]}" -H "Host: $panel" "http://$edge_ip:8090/api/health/")"
    expect "edge secret of ${#bad} characters, sending none" 421 "Misdirected Request" \
        "$(unset HEADER_SECRET; request "$trusted_ip" "${forge[@]}" -H "Host: $panel" "http://$edge_ip:8090/api/health/")"
done

# --- body limits ------------------------------------------------------------------------------------------------------
for size in 15000 17000 31000 33000 63000 67000 250000 260000 900000 1100000 2000000 5300000 6400000; do
    head -c "$size" /dev/zero | tr '\0' a >"$bodies/$size"
done
chmod -R a+rX "$bodies"
receipts=/api/finance/expenses/00000000-0000-4000-8000-000000000042/receipts/
payment_receipts=/api/finance/payments/00000000-0000-4000-8000-000000000042/receipts/
sent="$secret"  # the hop secret each request below carries
# description, expected status, client address, base URL, host, path, size, more curl arguments
body() {
    local what="$1" status="$2" ip="$3" base="$4" host="$5" path="$6" size="$7"; shift 7
    expect "$what: $size bytes to $host$path" "$status" "" "$(HEADER_SECRET="$sent" request "$ip" "$@" \
        -H "Host: $host" -H "Content-Type: application/octet-stream" --data-binary "@/bodies/$size" "$base$path")"
}
limits() { # what stands in front, client address, base URL, more curl arguments for every request
    local what="$1" ip="$2" base="$3"; shift 3
    body "$what" 200 "$ip" "$base" "$panel" "$receipts" 5300000 "$@"
    body "$what" 413 "$ip" "$base" "$panel" "$receipts" 6400000 "$@"
    body "$what" 200 "$ip" "$base" "$panel" "$payment_receipts" 5300000 "$@"
    body "$what" 413 "$ip" "$base" "$panel" "$payment_receipts" 6400000 "$@"
    body "$what, PUT" 413 "$ip" "$base" "$panel" "$receipts" 2000000 "$@" -X PUT
    body "$what" 200 "$ip" "$base" "$panel" /api/finance/expenses/ 900000 "$@"
    local path
    for path in / /api/finance/expenses/ "${receipts}00000000-0000-4000-8000-000000000043/withdraw/" \
        "${receipts}x" "/x$receipts" /api/finance/expenses/not-an-id/receipts/ \
        /api/finance/invoices/00000000-0000-4000-8000-000000000042/receipts/; do
        body "$what" 413 "$ip" "$base" "$panel" "$path" 2000000 "$@"
    done
    body "$what" 200 "$ip" "$base" "$hooks" /hooks/report/ 63000 "$@"
    body "$what" 413 "$ip" "$base" "$hooks" /hooks/report/ 67000 "$@"
    for path in /hooks/monthly/ /hooks/sales/; do
        body "$what" 200 "$ip" "$base" "$hooks" "$path" 31000 "$@"
        body "$what" 413 "$ip" "$base" "$hooks" "$path" 33000 "$@"
    done
    body "$what" 200 "$ip" "$base" "$hooks" /hooks/sales-totals/ 15000 "$@"
    body "$what" 413 "$ip" "$base" "$hooks" /hooks/sales-totals/ 17000 "$@"
    body "$what" 200 "$ip" "$base" "$hooks" /hooks/learning/ 250000 "$@"
    body "$what" 413 "$ip" "$base" "$hooks" /hooks/learning/ 260000 "$@"
    body "$what" 200 "$ip" "$base" "$registry" /v2/ 900000 "$@"
    body "$what" 413 "$ip" "$base" "$registry" /v2/ 2000000 "$@"
}

echo "== 6. Both Caddyfiles are valid"
for file in Caddyfile Caddyfile.proxy; do
    docker run --rm -e PANEL_PROXY_SECRET -e PANEL_PROXY_PEER="$trusted_ip/32" -e PANEL_HSTS_SECONDS=300 \
        -e PANEL_ALLOWED_IPS="0.0.0.0/0 ::/0" -e PANEL_DOMAIN="$panel" -e HOOKS_DOMAIN="$hooks" -e REGISTRY_DOMAIN="$registry" \
        "$image" caddy validate --config "/etc/caddy/$file" --adapter caddyfile 2>&1 | grep -x "Valid configuration" \
        || fail "caddy validate refused $file"
done

echo "== 7. Body limits of the proxy-mode edge"
start_edge "$secret"
limits "edge" "$trusted_ip" "http://$edge_ip:8090" "${forge[@]}"

echo "== 8. The host nginx sites in front of it (the real templates; nginx shares the edge's loopback, as on a server)"
start_edge "$secret" 127.0.0.1
PANEL_PROXY_SECRET="$secret" docker run -d --name "$prefix-nginx" --network "container:$prefix-edge" \
    -e PANEL_PROXY_SECRET -e PANEL_LOCAL_PORT=8090 -e PANEL_DOMAIN="$panel" -e HOOKS_DOMAIN="$hooks" \
    -e REGISTRY_DOMAIN="$registry" -v "$repo/deploy/nginx:/in:ro" --entrypoint sh "$nginx_image" -c '
rm -f /etc/nginx/conf.d/*
for site in panel hooks registry; do
    envsubst "\${PANEL_DOMAIN} \${HOOKS_DOMAIN} \${REGISTRY_DOMAIN} \${PANEL_LOCAL_PORT} \${PANEL_PROXY_SECRET}" \
        < "/in/$site.conf.template" > "/etc/nginx/conf.d/$site.conf"
done
exec nginx -g "daemon off;"' >/dev/null || exit 2
for _ in $(seq 1 40); do docker exec "$prefix-nginx" sh -c 'test -s /run/nginx.pid' 2>/dev/null && break; sleep 0.25; done
docker exec "$prefix-nginx" nginx -t 2>&1 | grep "test is successful" || { docker logs "$prefix-nginx" >&2; fail "nginx -t"; }
for path in /api/health/ "$receipts"; do # the upload's own location sends the same headers as every other route
    expect "through nginx, $path" 200 "xff=[$untrusted_ip, 127.0.0.1] proto=[http] secret=[]" \
        "$(unset HEADER_SECRET; request "$untrusted_ip" "${forge[@]}" -X POST -H "Host: $panel" "http://$edge_ip$path")"
done
limits "nginx" "$untrusted_ip" "http://$edge_ip"
docker rm -f "$prefix-nginx" >/dev/null

echo "== 9. Body limits of the standalone edge (deploy/edge/Caddyfile, over plain HTTP here: no certificate is asked for)"
docker rm -f "$prefix-edge" >/dev/null
docker run -d --name "$prefix-edge" --network "$net" --ip "$edge_ip" -e PANEL_HSTS_SECONDS=300 \
    -e PANEL_ALLOWED_IPS="0.0.0.0/0 ::/0" -e PANEL_DOMAIN="http://$panel" -e HOOKS_DOMAIN="http://$hooks" \
    -e REGISTRY_DOMAIN="http://$registry" "$image" >/dev/null || exit 2
for _ in $(seq 1 40); do docker exec "$prefix-edge" wget -q -O /dev/null http://127.0.0.1:2080/ 2>/dev/null && break; sleep 0.25; done
sent=""  # there is no hop here, so no secret to remove
limits "standalone edge" "$trusted_ip" "http://$edge_ip"

echo "EDGE SMOKE PASSED"
