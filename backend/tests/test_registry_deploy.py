"""The registry's deploy files (decision 34; docs/design/registry.md §2): Zot in compose.prod.yml, its base config in
git, the edge's site block in both modes and the host-nginx template. Static checks of the files as committed."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
COMPOSE = REPO / "deploy" / "compose.prod.yml"
PROXY = REPO / "deploy" / "compose.proxy.yml"
BASE = REPO / "deploy" / "zot" / "config.json"
CADDY = REPO / "deploy" / "edge" / "Caddyfile"
CADDY_PROXY = REPO / "deploy" / "edge" / "Caddyfile.proxy"
NGINX = REPO / "deploy" / "nginx" / "registry.conf.template"

pytestmark = pytest.mark.skipif(not COMPOSE.is_file(), reason="only backend/ is mounted here")


def _service(compose: str, name: str) -> str:
    match = re.search(rf"^  {re.escape(name)}:\n(.*?)(?=^  [a-z][a-z-]*:\n|^[a-z]|\Z)", compose, re.M | re.S)
    assert match, name
    return match.group(1)


def test_zot_is_pinned_internal_and_reads_its_auth_volume_read_only():
    compose = COMPOSE.read_text()
    zot = _service(compose, "zot")
    assert re.search(r"image: ghcr\.io/project-zot/zot:v2\.1\.24-nonroot@sha256:[0-9a-f]{64}\n", zot)
    assert "networks: [registry]" in zot and "ports:" not in zot
    assert "- zot-auth:/etc/zot/auth:ro" in zot and "- zot-data:/var/lib/registry" in zot
    assert 'command: ["serve", "/etc/zot/auth/config.json"]' in zot
    assert 'user: "65532:65532"' in zot and "read_only: true" in zot and "cpus:" in zot
    assert re.search(r"registry:\n    internal: true", compose)
    assert re.search(r"^  zot-data:$", compose, re.M) and re.search(r"^  zot-auth:$", compose, re.M)


def test_only_the_ssh_worker_writes_the_auth_volume():
    compose = COMPOSE.read_text()
    worker = _service(compose, "ssh-worker")
    assert "- zot-auth:/var/lib/zot-auth " in worker  # read-write: the one writer
    assert "- ./zot/config.json:/etc/zot-base/config.json:ro" in worker
    assert "REGISTRY_INTERNAL_URL: http://zot:5000" in worker and "registry]" in worker
    for name in ("backend", "worker", "beat", "migrate", "edge", "spa", "postgres", "redis"):
        block = _service(compose, name)
        assert "zot-auth" not in block, name
    for name in ("backend", "beat", "migrate", "edge", "spa", "postgres", "redis"):
        assert "REGISTRY_INTERNAL_URL" not in _service(compose, name), name
    assert "REGISTRY_DOMAIN: ${REGISTRY_DOMAIN:?" in _service(compose, "edge")
    assert "registry:\n    name: control-plane-panel-registry" in PROXY.read_text()


def test_the_base_config_allows_nobody_by_default_and_keeps_five_tags():
    config = json.loads(BASE.read_text())
    access = config["http"]["accessControl"]
    assert set(access["repositories"]) == {"**", "edtech/**"}
    for entry in access["repositories"].values():
        assert entry["defaultPolicy"] == [] and entry["anonymousPolicy"] == []
    assert access["repositories"]["**"]["policies"] == []
    assert access["repositories"]["edtech/**"]["policies"] == [{"users": ["mirror"], "actions": ["read", "create"]}]
    assert access["adminPolicy"] == {"users": [], "actions": []}
    assert config["http"]["auth"] in ({"htpasswd": {"path": "/etc/zot/auth/htpasswd"}, "failDelay": 1},)  # no API keys
    assert "extensions" not in config  # no UI, no search, no sync: nothing reaches out, nothing extra listens
    storage = config["storage"]
    assert storage["gc"] is True and storage["dedupe"] is True
    (policy,) = storage["retention"]["policies"]
    assert policy["repositories"] == ["edtech/**"] and policy["keepTags"] == [{"mostRecentlyPushedCount": 5}]
    assert config["http"]["ratelimit"]["rate"] > 0


@pytest.mark.parametrize("path", [CADDY, CADDY_PROXY])
def test_the_edge_serves_the_registry_api_only_without_the_allowlist_sessions_or_large_bodies(path):
    text = path.read_text()
    if path is CADDY:
        start = text.index("{$REGISTRY_DOMAIN} {")
        block = text[start:]
    else:
        start = text.index("@registry host {$REGISTRY_DOMAIN}")
        block = text[start : text.index("\n\t\t}\n", text.index("handle @registry")) + 4]
    assert "reverse_proxy /v2/* zot:5000" in block and "respond 404" in block
    assert "request_header -X-Zot-Api-Client" in block and "request_header -Cookie" in block
    assert re.search(r"max_size 1MB", block)
    assert "remote_ip" not in block and "client_ip" not in block and "PANEL_ALLOWED_IPS" not in block


def test_the_host_nginx_template_rate_limits_and_serves_v2_only():
    text = NGINX.read_text()
    assert "limit_req_zone $binary_remote_addr zone=control_plane_registry" in text
    assert "limit_req zone=control_plane_registry" in text and "client_max_body_size 1m;" in text
    assert "server_name ${REGISTRY_DOMAIN};" in text and "location /v2/ {" in text and "return 404;" in text
    assert set(re.findall(r"\$\{([A-Z_]+)\}", text)) == {"REGISTRY_DOMAIN", "PANEL_LOCAL_PORT", "PANEL_PROXY_SECRET"}


def test_htpasswd_is_never_committed():
    ignored = (REPO / ".gitignore").read_text().splitlines()
    assert "htpasswd" in ignored and "htpasswd.*" in ignored
    assert not list((REPO / "deploy").rglob("htpasswd*"))


def test_the_worker_reaches_zot_internally_to_mirror_and_holds_the_mirror_credentials_alone():
    """The mirror PR (decision 34): the worker pushes to zot on the internal `registry` network, never through the
    edge, and is the one service with the GHCR credential and the mirror password; the ssh-worker has the hash only."""
    compose = COMPOSE.read_text()
    worker = _service(compose, "worker")
    assert "networks: [data, egress, registry]" in worker
    assert "REGISTRY_INTERNAL_URL: http://zot:5000" in worker and "PANEL_SERVICE: worker" in worker
    assert "<<: *backend_env" in worker
    for name in ("GHCR_USERNAME", "GHCR_TOKEN"):
        assert f"{name}: ${{{name}:-}}" in worker, name
    assert "REGISTRY_MIRROR_PASSWORD: ${REGISTRY_MIRROR_PASSWORD:?" in worker
    assert "REGISTRY_MIRROR_HTPASSWD_HASH" not in worker
    ssh_worker = _service(compose, "ssh-worker")
    assert "REGISTRY_MIRROR_HTPASSWD_HASH: ${REGISTRY_MIRROR_HTPASSWD_HASH:?" in ssh_worker
    anchors = compose.split("\nservices:\n", 1)[0]
    for block in (anchors, ssh_worker, *(_service(compose, n) for n in ("backend", "beat", "migrate", "edge", "zot"))):
        for name in ("GHCR_", "REGISTRY_MIRROR_PASSWORD", "PANEL_SERVICE"):
            assert not re.search(rf"^\s+{name}", block, re.M), name
    for name in ("backend", "beat", "migrate", "edge", "zot"):
        assert "REGISTRY_MIRROR_HTPASSWD_HASH" not in _service(compose, name), name
