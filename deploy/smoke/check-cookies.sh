#!/usr/bin/env bash
# Checks, against a RUNNING panel over HTTPS, that its cookies are host-only and that HSTS is on (RUNBOOK step 14):
#
#   deploy/smoke/check-cookies.sh https://<panel domain> [--cacert FILE] [--resolve HOST:PORT:ADDRESS]
#
# It sends three GET requests, with no credential and no cookie: "/", "/api/health/" and "/api/auth/csrf/" (the last one
# always sets the CSRF cookie, so there is at least one cookie to check). It changes nothing on the panel.
#
# Every response must carry Strict-Transport-Security with a max-age above 0. Every Set-Cookie must
#   - have a name starting with __Host- (the browser then enforces the next three itself),
#   - have no Domain= attribute (host-only: never sent to another name under the same domain),
#   - have Path=/ exactly,
#   - have Secure.
# At least one Set-Cookie must be seen. Cookie values are never printed: only names and attributes.
#
# --cacert and --resolve are passed to curl, for a local test against the edge's internal CA (RUNBOOK, appendix
# "Testing the cookie check locally"). Nothing else is passed: certificates are always verified.
#
# Exit codes: 0 every check passed; 1 a check failed (each FAIL line says which); 2 usage, curl missing, or a request
# that got no answer at all.
set -euo pipefail
export LC_ALL=C

usage() { echo "usage: $0 https://<domain> [--cacert FILE] [--resolve HOST:PORT:ADDRESS]" >&2; exit 2; }

[ "$#" -ge 1 ] || usage
base="${1%/}"
shift
[[ "$base" =~ ^https://[a-z0-9.-]+(:[0-9]{1,5})?$ ]] || usage
curl_opts=()
resolve_pattern='^[a-z0-9.-]+:[0-9]{1,5}:([0-9.]+|\[[0-9a-fA-F:]+\])$'
while [ "$#" -gt 0 ]; do
    case "$1" in
        --cacert) [ "$#" -ge 2 ] && [ -r "$2" ] || usage; curl_opts+=(--cacert "$2"); shift 2 ;;
        --resolve) [ "$#" -ge 2 ] && [[ "$2" =~ $resolve_pattern ]] || usage
            curl_opts+=(--resolve "$2"); shift 2 ;;
        *) usage ;;
    esac
done
command -v curl >/dev/null 2>&1 || { echo "cookie check: curl is not installed" >&2; exit 2; }

problems=0
cookies=0
fail() { echo "FAIL $1"; problems=$((problems + 1)); }

for path in / /api/health/ /api/auth/csrf/; do
    if ! headers="$(curl -sS --proto '=https' --max-time 15 -o /dev/null -D - ${curl_opts[@]+"${curl_opts[@]}"} "$base$path")"; then
        echo "cookie check: no answer from $base$path (is the stack running, and the name and certificate right?)"
        exit 2
    fi
    headers="$(tr -d '\r' <<<"$headers")"
    status="$(head -1 <<<"$headers" | cut -d' ' -f2)"
    hsts="$(grep -i '^strict-transport-security:' <<<"$headers" || true)"
    age="$(grep -ioE 'max-age=[0-9]+' <<<"$hsts" | head -1 | cut -d= -f2 || true)"
    if [ "$(grep -c . <<<"$hsts" || true)" -ne 1 ]; then
        fail "$path (HTTP $status): Strict-Transport-Security must appear exactly once"
    elif [ -z "$age" ] || [ "$age" -eq 0 ]; then
        fail "$path (HTTP $status): Strict-Transport-Security has no max-age above 0"
    else
        echo "OK   $path (HTTP $status): Strict-Transport-Security max-age=$age"
    fi

    while IFS= read -r line; do
        [ -n "$line" ] || continue
        cookies=$((cookies + 1))
        value="${line#*:}"
        name="$(sed -E 's/^[[:space:]]*//; s/=.*//' <<<"$value")"
        # The attributes after the first ";", one per line, without spaces; the value is dropped here.
        attributes="$(tr ';' '\n' <<<"${value#*;}" | sed -E 's/^[[:space:]]+//; s/[[:space:]]+$//')"
        [ "$value" != "${value#*;}" ] || attributes=""
        bad=0
        case "$name" in
            __Host-*) ;;
            *) fail "$path: cookie $name has no __Host- prefix"; bad=1 ;;
        esac
        if grep -qi '^domain=' <<<"$attributes"; then fail "$path: cookie $name has a Domain= attribute"; bad=1; fi
        if ! grep -qx 'Path=/' <<<"$attributes" || grep -i '^path=' <<<"$attributes" | grep -qvx 'Path=/'; then
            fail "$path: cookie $name does not have exactly Path=/"
            bad=1
        fi
        if ! grep -qix 'secure' <<<"$attributes"; then fail "$path: cookie $name is not Secure"; bad=1; fi
        if [ "$bad" -eq 0 ]; then
            echo "OK   $path: cookie $name ($(grep -v '^$' <<<"$attributes" | grep -viE '^(expires|max-age)=' | paste -sd ';' - | sed 's/;/; /g'))"
        fi
    done < <(grep -i '^set-cookie:' <<<"$headers" || true)
done

[ "$cookies" -gt 0 ] || fail "no Set-Cookie seen at all (/api/auth/csrf/ should set the CSRF cookie)"

if [ "$problems" -eq 0 ]; then
    echo "cookie check: PASSED ($cookies cookie(s), HSTS on every response)"
    exit 0
fi
echo "cookie check: FAILED ($problems problem(s))"
exit 1
