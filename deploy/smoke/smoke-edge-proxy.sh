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

fail() { echo "EDGE SMOKE FAILED: $1" >&2; exit 1; }
cleanup() {
    docker rm -f "$prefix-edge" "$prefix-echo" >/dev/null 2>&1 || true
    docker network rm "$net" >/dev/null 2>&1 || true
    docker image rm "$image" >/dev/null 2>&1 || true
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
	respond "upstream port={http.request.local.port} xff=[{http.request.header.X-Forwarded-For}] proto=[{http.request.header.X-Forwarded-Proto}] secret=[{http.request.header.X-Panel-Proxy-Secret}]" 200
}
EOF
exec caddy run --config /tmp/Caddyfile --adapter caddyfile' >/dev/null || exit 2

start_edge() { # the value of PANEL_PROXY_SECRET the edge gets (exported, never on a command line)
    docker rm -f "$prefix-edge" >/dev/null 2>&1 || true
    PANEL_PROXY_SECRET="$1" docker run -d --name "$prefix-edge" --network "$net" --ip "$edge_ip" \
        -e PANEL_PROXY_SECRET -e PANEL_PROXY_PEER="$trusted_ip/32" -e PANEL_HSTS_SECONDS=300 \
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
            | docker run --rm -i --network "$net" --ip "$ip" "$curl_image" -s -K - -w ' %{http_code}' "$@"
    )" || true
    printf '%s %s\n' "${out##* }" "${out% *}"
}
expect() { # description, expected status, expected text in the body (or ""), then the actual "<status> <body>"
    local what="$1" status="$2" text="$3" got="$4"
    echo "$what: ${got//$secret/<the secret>}"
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

echo "EDGE SMOKE PASSED"
