"""Checks V1-V7 and V4b of design/registry.md §4 against a REAL, throwaway Zot (decision 34).

Started and removed by ``deploy/zot/check.sh``, which runs this module with:

    ZOT_TEST_URL          http://127.0.0.1:<port> of the throwaway Zot (loopback only)
    ZOT_TEST_AUTH_DIR     the host directory mounted as Zot's /etc/zot/auth (htpasswd and config.json live here)
    ZOT_TEST_BASE_CONFIG  deploy/zot/config.json with shorter GC and retention timings for the test
    ZOT_TEST_CONTAINER    the container's name (for `zot verify` inside it)

Skipped when ``ZOT_TEST_URL`` is unset, so CI stays offline. The only network peer is that loopback Zot. The panel's
real writer (``remote.registry``) writes every password and access rule; the ``mirror`` account's hash is written by
the test itself, as the mirror PR will. Every password is random, generated here, and never printed.
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import http.client
import io
import json
import os
import platform
import secrets
import subprocess
import tarfile
import time
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from rest_framework.exceptions import ValidationError

from fleet import services as fleet_services
from fleet.models import Client
from remote import registry
from tests.fleet.conftest import make_client, make_release

URL = os.environ.get("ZOT_TEST_URL", "")
AUTH_DIR = os.environ.get("ZOT_TEST_AUTH_DIR", "")
BASE_CONFIG = os.environ.get("ZOT_TEST_BASE_CONFIG", "")
CONTAINER = os.environ.get("ZOT_TEST_CONTAINER", "")

pytestmark = [
    pytest.mark.skipif(not URL, reason="throwaway Zot checks: run deploy/zot/check.sh (sets ZOT_TEST_URL)"),
    pytest.mark.django_db,
]

OCI_MANIFEST = "application/vnd.oci.image.manifest.v1+json"
OCI_CONFIG = "application/vnd.oci.image.config.v1+json"
OCI_LAYER = "application/vnd.oci.image.layer.v1.tar+gzip"
ARCH = {"arm64": "arm64", "aarch64": "arm64"}.get(platform.machine().lower(), "amd64")
SETTLE = 20.0  # seconds a change may take to reach Zot (it polls the files every second)
RESULTS: dict[str, str] = {}


# --- a tiny registry client (loopback only) ---------------------------------------------------------------------------


class Response:
    def __init__(self, status: int, headers: dict[str, str], body: bytes, cookies: dict[str, str]):
        self.status, self.headers, self.body, self.cookies = status, headers, body, cookies

    def json(self):
        return json.loads(self.body or b"null")


def _basic(user: str, password: bytes) -> dict[str, str]:
    return {"Authorization": "Basic " + base64.b64encode(user.encode() + b":" + password).decode()}


def call(method: str, path: str, *, auth=None, headers=None, body: bytes | None = None) -> Response:
    parts = urlsplit(URL)
    assert parts.hostname in ("127.0.0.1", "localhost", "::1")  # never anything but the throwaway Zot
    sent = {"Connection": "close", **(_basic(*auth) if auth else {}), **(headers or {})}
    for _ in range(50):  # the base config's rate limit answers 429 to a burst: wait and try again
        connection = http.client.HTTPConnection(parts.hostname, parts.port, timeout=30)
        try:
            connection.request(method, path, body=body, headers=sent)
            raw = connection.getresponse()
            data = raw.read()
            cookies = {}
            for name, value in raw.getheaders():
                if name.lower() == "set-cookie":
                    key, _, rest = value.partition("=")
                    cookies[key.strip()] = rest.split(";", 1)[0]
            response = Response(raw.status, {k.lower(): v for k, v in raw.getheaders()}, data, cookies)
        finally:
            connection.close()
        if response.status != 429:
            return response
        time.sleep(0.25)
    return response


def digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def layer(name: str, content: bytes) -> tuple[bytes, str]:
    """A real gzip'd tar layer with one file (so docker can pull it), and its uncompressed diff id."""
    tar_bytes = io.BytesIO()
    with tarfile.open(fileobj=tar_bytes, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        info = tarfile.TarInfo(name)
        info.size, info.mtime, info.mode = len(content), 0, 0o644
        tar.addfile(info, io.BytesIO(content))
    raw = tar_bytes.getvalue()
    return gzip.compress(raw, mtime=0), digest(raw)


def push_blob(repo: str, data: bytes, auth) -> Response:
    start = call("POST", f"/v2/{repo}/blobs/uploads/", auth=auth)
    if start.status != 202:
        return start
    location = start.headers["location"]
    location = urlsplit(location).path + ("?" + urlsplit(location).query if urlsplit(location).query else "")
    separator = "&" if "?" in location else "?"
    return call(
        "PUT",
        f"{location}{separator}digest={digest(data)}",
        auth=auth,
        headers={"Content-Type": "application/octet-stream", "Content-Length": str(len(data))},
        body=data,
    )


def image(*layers: tuple[bytes, str], label: str) -> tuple[bytes, bytes]:
    config = json.dumps(
        {
            "architecture": ARCH,
            "os": "linux",
            "config": {"Labels": {"check": label}},
            "rootfs": {"type": "layers", "diff_ids": [diff for _, diff in layers]},
        },
        sort_keys=True,
    ).encode()
    manifest = json.dumps(
        {
            "schemaVersion": 2,
            "mediaType": OCI_MANIFEST,
            "config": {"mediaType": OCI_CONFIG, "digest": digest(config), "size": len(config)},
            "layers": [{"mediaType": OCI_LAYER, "digest": digest(data), "size": len(data)} for data, _ in layers],
        },
        sort_keys=True,
    ).encode()
    return config, manifest


def push_image(repo: str, tag: str, auth, *layers: tuple[bytes, str], label: str = "") -> tuple[Response, str]:
    """Pushes the blobs and the manifest under ``tag``; returns the manifest PUT's response and its digest."""
    config, manifest = image(*layers, label=label or f"{repo}:{tag}")
    for data in (config, *(data for data, _ in layers)):
        pushed = push_blob(repo, data, auth)
        if pushed.status not in (201, 202):
            return pushed, digest(manifest)
    put = call("PUT", f"/v2/{repo}/manifests/{tag}", auth=auth, headers={"Content-Type": OCI_MANIFEST}, body=manifest)
    return put, digest(manifest)


def wait_until(check, timeout: float = SETTLE) -> bool:
    deadline = time.monotonic() + timeout
    while True:
        if check():
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.5)


def record(check: str, result: str) -> None:
    RESULTS[check] = result
    print(f"\n[registry check] {check}: {result}")


# --- the panel's writer, pointed at the throwaway Zot ----------------------------------------------------------------


@pytest.fixture
def reg(settings):
    settings.SSH_KEK = "registry-checks-only"  # registry.py only asks whether this is the ssh-worker
    settings.REGISTRY_INTERNAL_URL = URL
    settings.REGISTRY_AUTH_DIR = AUTH_DIR
    settings.REGISTRY_BASE_CONFIG = BASE_CONFIG
    return registry


MIRROR_PASSWORD = secrets.token_urlsafe(32).encode()


@pytest.fixture
def mirror(reg):
    """The mirror account's hash, written as the mirror PR will write it (once; sync_access keeps it)."""
    directory = Path(AUTH_DIR)
    with reg._locked(directory):
        entries = reg._read_htpasswd(directory)
        if "mirror" not in entries:
            entries["mirror"] = reg._hash(MIRROR_PASSWORD)
            reg._write_htpasswd(directory, entries)
    auth = ("mirror", MIRROR_PASSWORD)
    assert wait_until(lambda: call("GET", "/v2/", auth=auth).status == 200)
    return auth


def clients(*slugs: str) -> list[Client]:
    return [make_client(slug=slug, name=f"Check {slug}") for slug in slugs]


def synced(reg) -> None:
    reg.sync_access()


SHARED = layer("shared.txt", b"a layer every image has\n")


def seed(mirror_auth, slug: str, tag: str = "v1.0.0") -> dict[str, str]:
    """Pushes the client's frontend and dashboard image and the backend under ``tag``; returns the digests."""
    out = {}
    for repo in (f"edtech/edtech-frontend-{slug}", f"edtech/edtech-dashboard-{slug}"):
        own = layer("own.txt", f"{repo}:{tag}\n".encode())
        put, manifest = push_image(repo, tag, mirror_auth, SHARED, own)
        if put.status == 201:
            out[repo] = manifest
            out[repo + "#layer"] = digest(own[0])
    backend_layer = layer("backend.txt", f"backend {tag}\n".encode())
    put, manifest = push_image("edtech/edtech-backend", tag, mirror_auth, SHARED, backend_layer)
    if put.status == 201:
        out["edtech/edtech-backend"] = manifest
    return out


# --- V1: htpasswd changes apply without a restart --------------------------------------------------------------------


def test_v1_a_password_works_within_seconds_and_stops_after_revoke(reg, mirror):
    clients("it-alpha")
    synced(reg)
    started = time.monotonic()
    password = reg.set_password("it-alpha")  # returns only once Zot accepted it
    took = time.monotonic() - started
    assert call("GET", "/v2/", auth=("it-alpha", password)).status == 200
    started = time.monotonic()
    reg.revoke("it-alpha", password)  # returns only once Zot refuses it
    took_revoke = time.monotonic() - started
    assert call("GET", "/v2/", auth=("it-alpha", password)).status == 401
    record("V1", f"pass: accepted {took:.1f} s after the write, refused {took_revoke:.1f} s after the revoke")


# --- V2: accessControl changes apply without a restart ---------------------------------------------------------------


def test_v2_adding_and_archiving_a_client_applies_without_a_restart(reg, mirror):
    (beta,) = clients("it-beta")
    seed(mirror, "it-beta")
    # an account with a password but no access rule yet: logs in, reads nothing
    directory = Path(AUTH_DIR)
    config = json.loads((directory / "config.json").read_text())
    config["http"]["accessControl"]["repositories"] = {
        k: v for k, v in config["http"]["accessControl"]["repositories"].items() if "it-beta" not in k
    }
    with reg._locked(directory):
        reg._write(directory, "config.json", json.dumps(config))
    password = reg.set_password("it-beta")
    tags = "/v2/edtech/edtech-frontend-it-beta/tags/list"
    assert wait_until(lambda: call("GET", tags, auth=("it-beta", password)).status == 403)
    started = time.monotonic()
    synced(reg)  # the client's rules appear
    assert wait_until(lambda: call("GET", tags, auth=("it-beta", password)).status == 200)
    took = time.monotonic() - started
    beta.status = Client.Status.ARCHIVED
    beta.save(update_fields=["status"])
    started = time.monotonic()
    synced(reg)  # archived: its rules and its account go
    assert wait_until(lambda: call("GET", tags, auth=("it-beta", password)).status == 401)
    took_archive = time.monotonic() - started
    assert "it-beta" not in reg._read_htpasswd(directory)
    record("V2", f"pass: rules applied {took:.1f} s after the write; archive applied in {took_archive:.1f} s")


# --- V3: the mirror cannot overwrite a tag ---------------------------------------------------------------------------


def test_v3_the_mirror_creates_tags_but_cannot_overwrite_or_delete_one(reg, mirror):
    clients("it-gamma")
    synced(reg)
    first = layer("v3.txt", b"first\n")
    put, first_digest = push_image("edtech/edtech-backend", "v3.0.0", mirror, SHARED, first)
    assert put.status == 201
    second = layer("v3.txt", b"second\n")
    put, _ = push_image("edtech/edtech-backend", "v3.0.0", mirror, SHARED, second)
    assert put.status == 403
    got = call("GET", "/v2/edtech/edtech-backend/manifests/v3.0.0", auth=mirror, headers={"Accept": OCI_MANIFEST})
    assert got.status == 200 and digest(got.body) in (first_digest,)
    assert call("DELETE", f"/v2/edtech/edtech-backend/manifests/{first_digest}", auth=mirror).status == 403
    assert call("DELETE", "/v2/edtech/edtech-backend/manifests/v3.0.0", auth=mirror).status == 403
    put, _ = push_image("edtech/edtech-backend", "v3.0.1", mirror, SHARED, second)
    assert put.status == 201
    record("V3", "pass: overwrite of an existing tag 403, delete 403, a new tag 201; the tag kept its digest")


def test_v3b_a_rebuild_goes_under_its_derived_tag_and_the_client_pulls_it_by_digest(reg, mirror):
    """GAP 8b: Zot takes ``<version>-r<N>`` as a tag from the ``mirror`` account (create, no update), the version tag
    keeps its digest, and the client pulls the rebuilt image by digest through its own repository."""
    clients("it-rebuild")
    synced(reg)
    repo = "edtech/edtech-frontend-it-rebuild"
    old = layer("rb.txt", b"old build\n")
    put, old_digest = push_image(repo, "v8.0.0", mirror, SHARED, old)
    assert put.status == 201
    new = layer("rb.txt", b"rebuilt\n")
    put, new_digest = push_image(repo, "v8.0.0-r1", mirror, SHARED, new)
    assert put.status == 201 and new_digest not in (old_digest,)
    put, _ = push_image(repo, "v8.0.0-r1", mirror, SHARED, layer("rb.txt", b"another\n"))
    assert put.status == 403  # the derived tag is as immutable as the version tag
    got = call("GET", f"/v2/{repo}/manifests/v8.0.0", auth=mirror, headers={"Accept": OCI_MANIFEST})
    assert got.status == 200 and digest(got.body) in (old_digest,)
    tags = call("GET", f"/v2/{repo}/tags/list", auth=mirror).json()["tags"]
    assert sorted(tags) == ["v8.0.0", "v8.0.0-r1"]
    password = reg.set_password("it-rebuild")
    try:
        auth = ("it-rebuild", password)
        pulled = call("GET", f"/v2/{repo}/manifests/{new_digest}", auth=auth, headers={"Accept": OCI_MANIFEST})
        assert pulled.status == 200 and digest(pulled.body) in (new_digest,)
    finally:
        reg.revoke("it-rebuild", password)
    record("V3b", "pass: <version>-r<N> is a tag Zot takes (201, then 403 on overwrite); the client pulls it by digest")


# --- V4 and V4b: one client cannot reach another's images ------------------------------------------------------------


def test_v4_a_client_lists_and_pulls_only_its_own_repositories(reg, mirror):
    clients("it-delta", "it-epsilon")
    synced(reg)
    seed(mirror, "it-delta")
    other = seed(mirror, "it-epsilon")
    password = reg.set_password("it-delta")
    auth = ("it-delta", password)
    try:
        catalog = call("GET", "/v2/_catalog", auth=auth)
        assert catalog.status == 200
        assert sorted(catalog.json()["repositories"]) == [
            "edtech/edtech-backend",
            "edtech/edtech-dashboard-it-delta",
            "edtech/edtech-frontend-it-delta",
        ]
        for repo in ("edtech/edtech-frontend-it-epsilon", "edtech/edtech-dashboard-it-epsilon"):
            assert call("GET", f"/v2/{repo}/tags/list", auth=auth).status == 403
            assert call("GET", f"/v2/{repo}/manifests/v1.0.0", auth=auth).status == 403
            assert call("GET", f"/v2/{repo}/manifests/{other[repo]}", auth=auth).status == 403
            assert call("GET", f"/v2/{repo}/blobs/{other[repo + '#layer']}", auth=auth).status == 403
        for repo in ("edtech/edtech-backend", "edtech/edtech-frontend-it-delta"):
            pulled = call("GET", f"/v2/{repo}/manifests/v1.0.0", auth=auth, headers={"Accept": OCI_MANIFEST})
            assert pulled.status == 200
    finally:
        reg.revoke("it-delta", password)
    record("V4", "pass: _catalog lists the backend and its own two repositories; every other client's path is 403")


def test_v4b_no_digest_reaches_another_clients_image_through_an_own_path(reg, mirror):
    clients("it-zeta", "it-eta")
    synced(reg)
    seed(mirror, "it-zeta")
    other = seed(mirror, "it-eta")
    password = reg.set_password("it-zeta")
    auth = ("it-zeta", password)
    try:
        for own in ("edtech/edtech-frontend-it-zeta", "edtech/edtech-dashboard-it-zeta", "edtech/edtech-backend"):
            for repo in ("edtech/edtech-frontend-it-eta", "edtech/edtech-dashboard-it-eta"):
                for method in ("GET", "HEAD"):
                    blob = call(method, f"/v2/{own}/blobs/{other[repo + '#layer']}", auth=auth)
                    assert blob.status == 404, (own, repo, method, blob.status)
                    manifest = call(method, f"/v2/{own}/manifests/{other[repo]}", auth=auth)
                    assert manifest.status == 404, (own, repo, method, manifest.status)
    finally:
        reg.revoke("it-zeta", password)
    record("V4b digest", "pass: another client's layer and manifest digests answer 404 through every own path")


def test_v4b_a_client_cannot_push_delete_or_tag(reg, mirror):
    clients("it-theta")
    synced(reg)
    pushed = seed(mirror, "it-theta")
    password = reg.set_password("it-theta")
    auth = ("it-theta", password)
    repo = "edtech/edtech-frontend-it-theta"
    try:
        assert call("POST", f"/v2/{repo}/blobs/uploads/", auth=auth).status == 403
        assert call("POST", "/v2/edtech/edtech-backend/blobs/uploads/", auth=auth).status == 403
        got = call("GET", f"/v2/{repo}/manifests/v1.0.0", auth=auth, headers={"Accept": OCI_MANIFEST})
        assert got.status == 200
        retag = call(
            "PUT", f"/v2/{repo}/manifests/v9.9.9", auth=auth, headers={"Content-Type": OCI_MANIFEST}, body=got.body
        )
        assert retag.status == 403
        assert call("DELETE", f"/v2/{repo}/manifests/{pushed[repo]}", auth=auth).status == 403
        assert call("DELETE", f"/v2/{repo}/manifests/v1.0.0", auth=auth).status == 403
    finally:
        reg.revoke("it-theta", password)
    record("V4b write", "pass: a client's push, re-tag and delete are 403, on its own repositories too")


def test_v4b_anonymous_access_is_refused():
    assert call("GET", "/v2/").status == 401
    assert call("GET", "/v2/_catalog").status == 401
    assert call("GET", "/v2/edtech/edtech-backend/tags/list").status == 401
    assert call("GET", "/v2/", auth=("nobody", b"wrong-password-0000")).status == 401
    record("V4b anonymous", "pass: anonymous /v2/, _catalog and tags/list are 401")


def test_v4b_a_revoked_password_fails_even_with_a_session(reg, mirror):
    clients("it-iota")
    synced(reg)
    seed(mirror, "it-iota")
    password = reg.set_password("it-iota")
    ui = {"X-ZOT-API-CLIENT": "zot-ui"}  # Zot's UI header: the only way to get a session cookie
    login = call("GET", "/v2/_catalog", auth=("it-iota", password), headers=ui)
    assert login.status == 200
    session = login.cookies.get("session", "")
    reg.revoke("it-iota", password)
    assert call("GET", "/v2/_catalog", auth=("it-iota", password)).status == 401
    assert call("GET", "/v2/_catalog", auth=("it-iota", password), headers=ui).status == 401
    # what the edge lets through: it drops the UI header and every cookie (deploy/edge/Caddyfile), so a session cookie
    # alone reaches Zot, and grants nothing
    assert call("GET", "/v2/_catalog", headers={"Cookie": f"session={session}"}).status == 401
    raw = call("GET", "/v2/_catalog", headers={"Cookie": f"session={session}", **ui}).status if session else 0
    record(
        "V4b session",
        "pass behind the edge: after the revoke the password is 401, with or without the UI header, and a session "
        f"cookie without the UI header is 401. Zot directly, with the UI header and the cookie: {raw} "
        f"({'the session outlives the revoke; the edge strips both' if raw == 200 else 'refused'})",
    )


def test_v4b_the_mirror_reads_and_writes_nothing_outside_edtech(reg, mirror):
    clients("it-kappa")
    synced(reg)
    data = layer("x.txt", b"outside\n")
    put, _ = push_image("other/thing", "v1.0.0", mirror, data)
    assert put.status == 403
    assert call("GET", "/v2/other/thing/tags/list", auth=mirror).status == 403
    assert call("GET", "/v2/library/alpine/manifests/latest", auth=mirror).status == 403
    catalog = call("GET", "/v2/_catalog", auth=mirror)
    assert catalog.status == 200 and all(r.startswith("edtech/") for r in catalog.json()["repositories"])
    record("V4b mirror", "pass: the mirror's push and read outside edtech/ are 403; its catalog lists edtech/ only")


def test_v4b_a_client_slug_mirror_is_refused(reg, mirror):
    for name in sorted(registry.RESERVED_SLUGS):
        with pytest.raises(registry.RegistryRefused) as refused:
            reg.set_password(name)
        assert refused.value.code in ("reserved_slug",)
    with pytest.raises(ValidationError) as invalid:  # refused before any actor or session check
        fleet_services.create_client(None, data={"name": "Mirror", "slug": "mirror"})
    assert "reserved" in str(invalid.value.detail["slug"][0])
    assert not Client.objects.filter(slug="mirror").exists()  # guard: unscoped-ok: test
    assert call("GET", "/v2/", auth=mirror).status == 200  # the real mirror account is untouched
    record("V4b reserved", "pass: the writer and client creation refuse 'mirror' and every reserved name")


# --- V6: retention and garbage collection ----------------------------------------------------------------------------


def test_v6_retention_keeps_five_plus_the_pinned_tag_and_gc_frees_the_rest(reg, mirror):
    (lam,) = clients("it-lambda")
    lam.pinned_release = make_release("v6.0.0")
    lam.save(update_fields=["pinned_release"])
    synced(reg)  # the pinned tag goes in front of "the last 5", before anything is pushed (GC runs every 5 s here)
    time.sleep(3)  # Zot polls its config file every second
    repo = "edtech/edtech-frontend-it-lambda"
    shared = layer("shared-v6.txt", b"shared by every tag\n")
    own_layers = {}
    for n in range(7):
        tag = f"v6.0.{n}"
        own = layer("v6.txt", f"{tag}\n".encode())
        put, _ = push_image(repo, tag, mirror, shared, own)
        assert put.status == 201
        own_layers[tag] = digest(own[0])
        time.sleep(1.1)  # distinct push times

    def tags():
        listed = call("GET", f"/v2/{repo}/tags/list", auth=mirror)
        return sorted(listed.json().get("tags") or []) if listed.status == 200 else None

    expected = ["v6.0.0", "v6.0.2", "v6.0.3", "v6.0.4", "v6.0.5", "v6.0.6"]
    # Zot's scheduler visits one repository per GC round (about 20 s apart here), so with every repository the
    # earlier checks left, this repository's turn can take minutes
    assert wait_until(lambda: tags() == expected, timeout=900), tags()
    gone = own_layers["v6.0.1"]
    assert wait_until(lambda: call("GET", f"/v2/{repo}/blobs/{gone}", auth=mirror).status == 404, timeout=900)
    assert call("GET", f"/v2/{repo}/blobs/{digest(shared[0])}", auth=mirror).status == 200
    for tag in expected:
        assert call("GET", f"/v2/{repo}/blobs/{own_layers[tag]}", auth=mirror).status == 200
    on_disk = ""
    if CONTAINER:
        listing = subprocess.run(
            ["docker", "exec", CONTAINER, "ls", f"/var/lib/registry/{repo}/blobs/sha256/"],
            capture_output=True, text=True, timeout=60, check=False,
        )  # fmt: skip
        if listing.returncode == 0:
            assert gone.split(":", 1)[1] not in listing.stdout
            assert digest(shared[0]).split(":", 1)[1] in listing.stdout
            on_disk = "; the removed tag's layer file is gone from the volume"
    record("V6", f"pass: v6.0.1 removed, the pinned v6.0.0 and the last 5 kept, its own layer freed{on_disk}")


# --- V7: one htpasswd file only ---------------------------------------------------------------------------------------


def test_v7_zot_reads_one_htpasswd_file_only(reg):
    if not CONTAINER:
        pytest.skip("needs ZOT_TEST_CONTAINER")
    directory = Path(AUTH_DIR)
    base = json.loads(Path(BASE_CONFIG).read_text())
    two = json.loads(json.dumps(base))
    two["http"]["auth"]["htpasswd"] = {"path": ["/etc/zot/auth/htpasswd", "/etc/zot/auth/htpasswd-mirror"]}
    (directory / "verify-two.json").write_text(json.dumps(two))
    (directory / "verify-one.json").write_text(json.dumps(base))
    try:
        one = subprocess.run(
            ["docker", "exec", CONTAINER, "zot", "verify", "/etc/zot/auth/verify-one.json"],
            capture_output=True, text=True, timeout=60, check=False,
        )  # fmt: skip
        many = subprocess.run(
            ["docker", "exec", CONTAINER, "zot", "verify", "/etc/zot/auth/verify-two.json"],
            capture_output=True, text=True, timeout=60, check=False,
        )  # fmt: skip
    finally:
        (directory / "verify-two.json").unlink()
        (directory / "verify-one.json").unlink()
    assert one.returncode == 0, one.stderr[-500:]
    assert many.returncode != 0
    record("V7", "fail (as expected from Zot's source): one htpasswd path only; a list of files is refused by verify")


# --- V5 (part): docker login with the password on stdin, then a pull -------------------------------------------------


@pytest.mark.skipif(os.environ.get("ZOT_TEST_DOCKER") != "1", reason="docker login/pull: ZOT_TEST_DOCKER=1")
def test_v5_part_docker_login_on_stdin_and_pull(reg, mirror, tmp_path):
    clients("it-mu")
    synced(reg)
    seed(mirror, "it-mu", tag="v5.0.0")
    password = reg.set_password("it-mu")
    host = urlsplit(URL).netloc
    env = {**os.environ, "DOCKER_CONFIG": str(tmp_path)}  # a throwaway docker config: the user's is never touched
    (tmp_path / "config.json").write_text("{}")
    reference = f"{host}/edtech/edtech-frontend-it-mu:v5.0.0"
    try:
        login = subprocess.run(
            ["docker", "login", host, "--username", "it-mu", "--password-stdin"],
            input=password + b"\n", capture_output=True, timeout=120, env=env, check=False,
        )  # fmt: skip
        assert login.returncode == 0, login.stderr.decode(errors="replace")[-500:]
        pull = subprocess.run(["docker", "pull", reference], capture_output=True, timeout=300, env=env, check=False)
        assert pull.returncode == 0, pull.stderr.decode(errors="replace")[-500:]
        denied = subprocess.run(
            ["docker", "pull", f"{host}/edtech/edtech-frontend-it-nu:v5.0.0"],
            capture_output=True, timeout=300, env=env, check=False,
        )  # fmt: skip
        assert denied.returncode != 0
    finally:
        reg.revoke("it-mu", password)
        subprocess.run(["docker", "logout", host], capture_output=True, timeout=60, env=env, check=False)
        subprocess.run(["docker", "rmi", "-f", reference], capture_output=True, timeout=120, check=False)
    record("V5 (part)", "pass: docker login --password-stdin and docker pull work; deploy.sh itself not run here")


def test_zz_summary():
    """Prints every result once more, in order, for the PR body and registry.md §4."""
    print("\n[registry checks]")
    for check, result in RESULTS.items():
        print(f"  {check}: {result}")
