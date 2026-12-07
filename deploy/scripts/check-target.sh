#!/usr/bin/env bash
# Checks a client server from the outside, the way the panel's probe will see it (docs/design/observability.md §2.1;
# deploy/ONBOARDING-FIRST-SERVER.md step 2). Run it on YOUR computer, before and after the server is set up:
#
#   deploy/scripts/check-target.sh <domain> <server-ip>
#
# <domain> is the client's platform domain (the panel's Client "Domain", for example example.org); <server-ip> is the
# address recorded on the panel's Server (an IPv4 or IPv6 literal). For each of the four names the platform's certificate
# covers (<domain>, www.<domain>, api.<domain>, dashboard.<domain>; platform SERVER_CONTRACT.md §3) it checks:
#
#   dns     the name's A record (AAAA for an IPv6 address) is exactly <server-ip>
#   tls     an HTTPS connection to <server-ip>:443 for that name (curl, the name pinned to the address) gets a
#           certificate that verifies for that name; one that expires within 14 days (openssl) is a WARN
#   health  (api.<domain> only) GET https://api.<domain>/api/health/ at <server-ip>, no redirect followed, answers
#           {"status": "ok"}
#
# Read-only: DNS queries, TLS handshakes and one GET without any credential. It changes nothing anywhere and sends no
# token, cookie or password. Needs dig, openssl and curl.
#
# Exit codes: 0 every check passed (WARN lines allowed); 1 a check failed (FAIL lines say which); 2 usage or a missing
# tool.
set -euo pipefail
export LC_ALL=C

usage() { echo "usage: $0 <domain> <server-ip>" >&2; exit 2; }
[ "$#" -eq 2 ] || usage
domain="$1"
ip="$2"
[[ "$domain" =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$ ]] || usage
octet='(25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])'
if [[ "$ip" =~ ^$octet\.$octet\.$octet\.$octet$ ]]; then
    record=A
    connect="$ip:443"
    resolve_addr="$ip"
elif [[ "$ip" =~ ^[0-9a-f:]+$ && "$ip" == *:*:* ]]; then
    record=AAAA
    connect="[$ip]:443"
    resolve_addr="[$ip]"
else
    usage
fi
for tool in dig openssl curl; do
    command -v "$tool" >/dev/null 2>&1 || { echo "check-target: $tool is not installed" >&2; exit 2; }
done

bounded() { # a time limit when coreutils timeout is there (macOS may not have it)
    if command -v timeout >/dev/null 2>&1; then timeout 20 "$@"; else "$@"; fi
}

problems=0
fail() { echo "FAIL $1"; problems=$((problems + 1)); }

for name in "$domain" "www.$domain" "api.$domain" "dashboard.$domain"; do
    # dns: only the address lines (a CNAME on the way is fine); exactly the server's address.
    answers="$(bounded dig +short +time=5 +tries=1 "$record" "$name" 2>/dev/null | grep -E '^[0-9a-f.:]+$' | sort -u || true)"
    if [ "$answers" = "$ip" ]; then
        echo "OK   dns    $name $record $ip"
    elif [ -z "$answers" ]; then
        fail "dns    $name has no $record record (it must point at $ip)"
    else
        fail "dns    $name $record is $(paste -sd ' ' - <<<"$answers"), not only $ip"
    fi

    # tls: straight to the address with the name pinned to it; curl verifies the chain and the name (no -k, ever).
    if ! bounded curl -sS --proto '=https' --max-time 10 -o /dev/null --resolve "$name:443:$resolve_addr" \
        "https://$name/" 2>/dev/null; then
        fail "tls    $name at $ip: no certificate that verifies for this name (or no answer on 443)"
        continue
    fi
    # The expiry date of the certificate served for that name (read only; the verification was curl's).
    cert="$(bounded openssl s_client -connect "$connect" -servername "$name" </dev/null 2>/dev/null || true)"
    until="$(openssl x509 -noout -enddate <<<"$cert" 2>/dev/null | cut -d= -f2 || true)"
    if [ -z "$until" ]; then
        echo "WARN tls    $name certificate verifies, but its expiry date could not be read"
    elif openssl x509 -noout -checkend 1209600 <<<"$cert" >/dev/null 2>&1; then
        echo "OK   tls    $name certificate verifies, valid until $until"
    else
        echo "WARN tls    $name certificate verifies but expires within 14 days ($until)"
    fi
done

# health: the probe's API request (no redirect followed, no credential), with the name pinned to the address.
body="$(bounded curl -sS --proto '=https' --max-time 10 --max-filesize 4096 --resolve "api.$domain:443:$resolve_addr" \
    "https://api.$domain/api/health/" 2>/dev/null || true)"
if [[ "$body" =~ \"status\"[[:space:]]*:[[:space:]]*\"ok\" ]]; then
    echo "OK   health https://api.$domain/api/health/ answers status ok"
else
    fail "health https://api.$domain/api/health/ does not answer {\"status\": \"ok\"} at $ip"
fi

if [ "$problems" -eq 0 ]; then
    echo "check-target: PASSED ($domain at $ip)"
    exit 0
fi
echo "check-target: FAILED ($problems problem(s))"
exit 1
