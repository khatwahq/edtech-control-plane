#!/usr/bin/env bash
# Checks V1-V7 and V4b of docs/design/registry.md §4 against a THROWAWAY Zot (decision 34): starts one container with
# deploy/zot/config.json (shorter GC and retention timings), runs backend/tests/registry_it against it, and removes the
# container, its volume and its files at the end, whatever happened. Nothing else is touched: no other container, no
# other volume, no registry on the internet. Published on 127.0.0.1 only.
#
# A heavy job: run it inside a slot on a shared machine. From backend/, with the test settings' environment (the
# database for pytest-django, as for any backend test) and the venv active:
#
#   ../deploy/zot/check.sh
#
# The image: ZOT_IMAGE, by default the one pinned in deploy/compose.prod.yml (docker pulls it if it is not present).
# Offline, without that image: ZOT_BINARY=<the release's zot-linux-<arch> binary, checksum verified> and
# ZOT_RUNNER_IMAGE=<any local glibc image> run the same release binary instead (it is what the image contains).
# ZOT_TEST_DOCKER=1 also runs the docker login/pull part of V5 (with a throwaway DOCKER_CONFIG).
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
compose="$repo/deploy/compose.prod.yml"
run_id="$(LC_ALL=C tr -dc 'a-z0-9' </dev/urandom | head -c 10 || true)"
name="zot-check-$run_id"
volume="zot-check-$run_id-data"
work="$(mktemp -d "${TMPDIR:-/tmp}/zot-check.XXXXXX")"

cleanup() {
    docker rm -f "$name" >/dev/null 2>&1 || true
    docker volume rm -f "$volume" >/dev/null 2>&1 || true
    rm -rf "$work"
}
trap cleanup EXIT

if [ -z "${ZOT_IMAGE:-}" ]; then
    ZOT_IMAGE="$(sed -nE 's/^[[:space:]]+image:[[:space:]]+(ghcr\.io\/project-zot\/[^[:space:]]+)$/\1/p' "$compose" | head -n 1)"
fi

mkdir -p "$work/auth"
chmod 0755 "$work" "$work/auth"
# The base config with timings a test can wait for: GC every 5 s, no delay before untagged blobs and old tags go.
python3 - "$here/config.json" "$work/base.json" <<'PY'
import json, sys
config = json.load(open(sys.argv[1]))
storage = config["storage"]
storage["gcDelay"], storage["gcInterval"] = "1s", "5s"
storage["retention"]["delay"] = "1s"
json.dump(config, open(sys.argv[2], "w"), indent=2)
PY
cp "$work/base.json" "$work/auth/config.json"
: >"$work/auth/htpasswd"
chmod 0644 "$work/auth/config.json" "$work/auth/htpasswd"

docker volume create "$volume" >/dev/null
if [ -n "${ZOT_BINARY:-}" ]; then
    : "${ZOT_RUNNER_IMAGE:?set ZOT_RUNNER_IMAGE with ZOT_BINARY}"
    echo "zot: the release binary $(basename "$ZOT_BINARY") in $ZOT_RUNNER_IMAGE"
    docker run -d --name "$name" --user 0:0 -p 127.0.0.1::5000 \
        -v "$ZOT_BINARY:/usr/local/bin/zot:ro" -v "$work/auth:/etc/zot/auth:ro" -v "$volume:/var/lib/registry" \
        --entrypoint /usr/local/bin/zot "$ZOT_RUNNER_IMAGE" serve /etc/zot/auth/config.json >/dev/null
else
    echo "zot: $ZOT_IMAGE"
    docker run -d --name "$name" -p 127.0.0.1::5000 \
        -v "$work/auth:/etc/zot/auth:ro" -v "$volume:/var/lib/registry" \
        "$ZOT_IMAGE" serve /etc/zot/auth/config.json >/dev/null
fi
if [ "$(docker inspect -f '{{.State.Running}}' "$name")" != "true" ]; then
    echo "zot exited at once; its log:" >&2
    docker logs "$name" 2>&1 | tail -n 40 >&2
    exit 1
fi
port="$(docker port "$name" 5000/tcp | head -n 1 | sed -E 's/.*:([0-9]+)$/\1/')"
url="http://127.0.0.1:$port"

for _ in $(seq 1 60); do
    code="$(curl -s -o /dev/null -w '%{http_code}' "$url/v2/" || true)"
    [ "$code" = "401" ] && break
    sleep 0.5
done
if [ "${code:-}" != "401" ]; then
    echo "zot did not start (last answer: ${code:-none}); its log:" >&2
    docker logs "$name" 2>&1 | tail -n 40 >&2
    exit 1
fi
# the healthcheck deploy/compose.prod.yml runs
# The release binary mode mounts it as /usr/local/bin/zot; the image names it by architecture (zot-linux-amd64|arm64).
if [ -n "${ZOT_BINARY:-}" ]; then zot_bin=/usr/local/bin/zot; else zot_bin="/usr/local/bin/zot-linux-${ZOT_ARCH:-amd64}"; fi
if docker exec "$name" "$zot_bin" healthcheck /etc/zot/auth/config.json >/dev/null 2>&1; then
    echo "zot healthcheck: ok"
else
    echo "zot healthcheck: FAILED" >&2
    exit 1
fi

status=0
ZOT_TEST_URL="$url" ZOT_TEST_AUTH_DIR="$work/auth" ZOT_TEST_BASE_CONFIG="$work/base.json" ZOT_TEST_CONTAINER="$name" \
    python -m pytest -q -p no:cacheprovider -s "$repo/backend/tests/registry_it" "$@" || status=$?
if [ "$status" -ne 0 ]; then
    echo "--- zot log (last 60 lines; Zot never logs the Authorization header) ---" >&2
    docker logs "$name" 2>&1 | tail -n 60 >&2
fi
# ZOT_CHECK_LOG=<file>: keep Zot's whole log there (it holds usernames and paths, never a password)
if [ -n "${ZOT_CHECK_LOG:-}" ]; then
    docker logs "$name" >"$ZOT_CHECK_LOG" 2>&1 || true
fi
exit "$status"
