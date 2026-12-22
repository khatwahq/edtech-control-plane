"""The GHCR mirror (decision 34; SECURITY_AND_PERMISSIONS.md §4.3 "Mirror rules"): releases.mirror (GitHub, skopeo)
and releases.mirroring (the rules), the task, the API, the host commands.

The network and skopeo are faked: ``http.client.HTTPSConnection`` answers from a table of (host, path), and
``releases.mirror.run`` is a fake skopeo over an in-memory registry. No test reaches GitHub, GHCR or a registry. The
real Zot's refusal of a tag overwrite by the ``mirror`` account (check V3) is tests/registry_it (deploy/zot/check.sh).
Every value is fake: the repository is ``example-owner/example-repo`` and every credential a sentinel."""

from __future__ import annotations

import base64
import hashlib
import http.client
import inspect
import json
import logging
import os
import stat
import subprocess
import tempfile
import time
from datetime import timedelta
from pathlib import Path

import pytest
from billiard.exceptions import SoftTimeLimitExceeded
from django.apps import apps
from django.conf import settings as django_settings
from django.core.management import CommandError, call_command
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from audit.models import AuditEvent
from config.celery import app as celery_app
from fleet.models import Client, Server
from notifications.models import Alert
from releases import mirror, mirroring, tasks
from releases.models import MirrorState, Release, ReleaseImage
from tests.fleet.conftest import make_client, make_server

from .conftest import REPO, SHA_A, sign_in

pytestmark = pytest.mark.django_db
OWNER = "example-owner"
TAG = "v1.2.0"
ASSET_ID = 4242
SIG_ID_OFFSET = 1000  # the release.json.sig asset's id: the release.json's plus this
SIGNED = "/sentinel-signed-path/release.json?sp=r&sig=sentinel"
GHCR_USER, GHCR_TOKEN = "sentinel-reader", "ghp_" + "S" * 36
MIRROR_PASSWORD = "sentinel-mirror-" + "m" * 27
GITHUB_TOKEN = "github_pat_" + "G" * 30


MANIFESTS: dict[str, bytes] = {}  # digest -> the manifest bytes the fake registry serves for it


def dig(name: str) -> str:
    """The digest of a made-up manifest named ``name``: sha256 of its bytes, as Zot and skopeo compute it."""
    body = f'{{"manifest":"{name}"}}'.encode()
    digest = "sha256:" + hashlib.sha256(body).hexdigest()
    MANIFESTS[digest] = body
    return digest


def entry(app: str, repo: str, digest: str, owner: str = OWNER) -> dict:
    return {"app": app, "image": f"ghcr.io/{owner}/{repo}", "digest": digest, "ref": f"ghcr.io/{owner}/{repo}@{digest}"}


def release_json(clients=("client-a",), *, tag=TAG, **override) -> dict:
    data = {
        "schema": 1,
        "version": tag,
        "stable": True,
        "git_sha": SHA_A,
        "images": {
            "backend": entry("backend", "edtech-backend", dig("backend")),
            "clients": {
                slug: {
                    "frontend": entry("frontend", f"edtech-frontend-{slug}", dig(f"frontend-{slug}")),
                    "dashboard": entry("dashboard", f"edtech-dashboard-{slug}", dig(f"dashboard-{slug}")),
                }
                for slug in clients
            },
        },
        "changelog_markdown": "<script>never stored</script>",
    }
    data.update(override)
    return data


class Answer:
    def __init__(self, status: int, body: bytes = b"", location: str | None = None):
        self.status, self.body, self.location = status, body, location

    def read(self, amount: int = -1) -> bytes:
        return self.body if amount < 0 else self.body[:amount]

    def getheader(self, name: str, default=None):
        return self.location if name == "Location" else default


class FakeGitHub:
    """api.github.com: the release by tag and its asset (a redirect to the release-asset host, which serves it)."""

    def __init__(self):
        self.requests: list[dict] = []
        self.routes: dict[tuple[str, str], Answer] = {}

    def serve(
        self,
        data: dict | bytes,
        *,
        tag: str = TAG,
        location: str | None = None,
        assets=None,
        sig: bytes | None = None,
        sig_location: str | None = None,
    ) -> bytes:
        """Serves the release ``tag`` with its release.json and, when ``sig`` is given, its release.json.sig (P10):
        each asset a redirect to the release-asset host, which serves its bytes."""
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        # each tag its own asset id and signed path (TAG's are the constants)
        asset_id = ASSET_ID if tag == TAG else ASSET_ID + 1 + len(self.routes)
        signed = SIGNED if tag == TAG else f"{SIGNED}&tag={tag}"
        if assets is None:
            assets = [{"name": "release.json", "id": asset_id, "size": len(body)}]
            if sig is not None:
                assets.append({"name": "release.json.sig", "id": asset_id + SIG_ID_OFFSET, "size": len(sig)})
        release = {"tag_name": tag, "draft": False, "prerelease": False, "assets": assets, "body": "<b>notes</b>"}
        self.routes[(mirror.API_HOST, f"/repos/{REPO}/releases/tags/{tag}")] = Answer(200, json.dumps(release).encode())
        target = location or f"https://{mirror.ASSET_HOST}{signed}"
        self.routes[(mirror.API_HOST, f"/repos/{REPO}/releases/assets/{asset_id}")] = Answer(302, b"", target)
        self.routes[(mirror.ASSET_HOST, signed)] = Answer(200, body)
        if sig is not None:
            sig_signed = f"{signed}&asset=sig"
            sig_target = sig_location or f"https://{mirror.ASSET_HOST}{sig_signed}"
            sig_path = f"/repos/{REPO}/releases/assets/{asset_id + SIG_ID_OFFSET}"
            self.routes[(mirror.API_HOST, sig_path)] = Answer(302, b"", sig_target)
            self.routes[(mirror.ASSET_HOST, sig_signed)] = Answer(200, sig)
        return body

    def connection_class(self):
        fake = self

        class Connection:
            def __init__(self, host, port=None, timeout=None, context=None):
                self.host, self.port, self.context = host, port, context

            def request(self, method, path, body=None, headers=None):
                fake.requests.append({"host": self.host, "port": self.port, "path": path, "headers": dict(headers)})
                self.path = path

            def getresponse(self):
                answer = fake.routes.get((self.host, self.path))
                if answer is None:
                    raise OSError("no fake route")
                return answer

            def close(self):
                pass

        return Connection


class FakeSkopeo:
    """skopeo over an in-memory registry {(repository, tag): digest}; records each argv and env, and the auth file as
    it was during the call (its mode, its directory's mode, its content)."""

    def __init__(self):
        self.registry: dict[tuple[str, str], str] = {}
        self.calls: list[dict] = []
        self.corrupt: set[str] = set()  # repositories whose copy stores another digest
        self.refuse_push = False  # Zot answers 403 to a push (an overwrite by an account without `update`)

    @staticmethod
    def _target(arg: str) -> tuple[str, str]:
        assert arg.startswith("docker://zot:5000/"), arg
        repository, tag = arg.removeprefix("docker://zot:5000/").rsplit(":", 1)
        return repository, tag

    def run(self, argv, *, env, timeout):
        authfile = Path(argv[argv.index("--authfile") + 1])
        self.calls.append(
            {
                "argv": list(argv),
                "env": dict(env),
                "auth_mode": stat.S_IMODE(authfile.stat().st_mode),
                "dir_mode": stat.S_IMODE(authfile.parent.stat().st_mode),
                "auth": json.loads(authfile.read_text()),
                "authfile": authfile,
            }
        )
        assert argv[:3] == [mirror.SKOPEO, "--policy", str(mirror.POLICY)]
        if argv[3] == "inspect":
            digest = self.registry.get(self._target(argv[-1]))
            if digest is None:
                return mirror.Ran(1, b"", b"reading manifest: manifest unknown")
            return mirror.Ran(0, self._manifest(digest), b"")
        assert argv[3] == "copy"
        source, target = argv[-2], self._target(argv[-1])
        if self.refuse_push:
            return mirror.Ran(1, b"", b"denied: 403")
        digest = source.rsplit("@", 1)[1]
        stored = dig("tampered") if target[0] in self.corrupt else digest
        self.registry[target] = stored
        Path(argv[argv.index("--digestfile") + 1]).write_text(stored + "\n")
        return mirror.Ran(0, b"", b"")

    @staticmethod
    def _manifest(digest: str) -> bytes:
        return MANIFESTS[digest]

    def copies(self) -> list[dict]:
        return [call for call in self.calls if call["argv"][3] == "copy"]


@pytest.fixture
def github(monkeypatch, fake_github):
    fake = FakeGitHub()
    monkeypatch.setattr(http.client, "HTTPSConnection", fake.connection_class())
    return fake


@pytest.fixture
def skopeo(monkeypatch):
    fake = FakeSkopeo()
    monkeypatch.setattr(mirror, "run", fake.run)
    return fake


@pytest.fixture
def configured(settings, monkeypatch, github, skopeo):
    settings.REGISTRY_INTERNAL_URL = "http://zot:5000"
    monkeypatch.setenv(mirror.MIRROR_PASSWORD_ENV, MIRROR_PASSWORD)
    monkeypatch.setenv(mirror.GHCR_USERNAME_ENV, GHCR_USER)
    monkeypatch.setenv(mirror.GHCR_TOKEN_ENV, GHCR_TOKEN)
    monkeypatch.setenv("RELEASES_GITHUB_TOKEN", GITHUB_TOKEN)
    return github, skopeo


def make_release(tag: str = TAG, **fields) -> Release:
    defaults = {"commit_sha": SHA_A, "html_url": f"https://github.com/{REPO}/releases/tag/{tag}"}
    return Release.objects.create(tag=tag, **{**defaults, **fields})


def events(action: str) -> list[AuditEvent]:
    return list(AuditEvent.objects.filter(action=action).order_by("seq"))


def open_alerts(kind: str) -> list[Alert]:
    return list(Alert.objects.filter(kind=kind, resolved_at__isnull=True))


# --- the whole run ----------------------------------------------------------------------------------------------------


def test_a_release_is_copied_by_digest_and_recorded(configured):
    github, skopeo = configured
    client = make_client(slug="client-a")
    body = github.serve(release_json(("client-a", "client-x")))  # client-x is not one of the panel's clients
    row = make_release()
    outcome = mirroring.run(row.pk)
    assert (outcome.copied, outcome.present, outcome.skipped_clients) == (3, 0, 1)
    copies = skopeo.copies()
    assert [c["argv"][-1] for c in copies] == [  # the backend first, then each client's two images
        f"docker://zot:5000/edtech/edtech-backend:{TAG}",
        f"docker://zot:5000/edtech/edtech-frontend-client-a:{TAG}",
        f"docker://zot:5000/edtech/edtech-dashboard-client-a:{TAG}",
    ]
    for call in copies:
        argv = call["argv"]
        assert {"--all", "--preserve-digests", "--src-tls-verify=true", "--dest-tls-verify=false"} <= set(argv)
        assert argv[-2].startswith(f"docker://ghcr.io/{OWNER}/") and "@sha256:" in argv[-2]
    assert not any("client-x" in arg for call in skopeo.calls for arg in call["argv"])  # nothing of it is copied
    row.refresh_from_db()
    assert row.mirror_state == MirrorState.MIRRORED and row.mirrored_at is not None
    # guard: not-a-secret: a test compares fake values and fixed codes
    assert row.release_json_sha256 == hashlib.sha256(body).hexdigest()
    images = {i.repository: (i.app, i.client_id, i.digest) for i in ReleaseImage.objects.filter(release=row)}
    assert images == {
        "edtech/edtech-backend": ("backend", None, dig("backend")),
        "edtech/edtech-frontend-client-a": ("frontend", client.pk, dig("frontend-client-a")),
        "edtech/edtech-dashboard-client-a": ("dashboard", client.pk, dig("dashboard-client-a")),
    }
    (event,) = events("release.mirrored")
    assert event.outcome == "success" and event.actor_label == "system"
    assert event.details["tag"] == TAG and event.details["copied"] == 3 and event.details["skipped_clients"] == 1
    assert sorted(event.details["repositories"]) == sorted(images)
    assert sorted(event.details["digests"]) == sorted(d for _, _, d in images.values())
    assert all(isinstance(v, (str, int, bool, list)) for v in event.details.values())  # flat
    # the auth file existed only during the run, 0600 in a 0700 directory, and is gone
    # guard: not-a-secret: a test compares fake values and fixed codes
    assert {c["auth_mode"] for c in skopeo.calls} == {0o600} and {c["dir_mode"] for c in skopeo.calls} == {0o700}
    assert not any(c["authfile"].exists() or c["authfile"].parent.exists() for c in skopeo.calls)


def test_a_second_run_leaves_identical_tags_and_copies_nothing(configured):
    github, skopeo = configured
    make_client(slug="client-a")
    github.serve(release_json())
    row = make_release()
    mirroring.run(row.pk)
    skopeo.calls.clear()
    outcome = mirroring.run(row.pk)
    assert (outcome.copied, outcome.present) == (0, 3) and skopeo.copies() == []
    assert ReleaseImage.objects.filter(release=row).count() == 3


def test_skopeo_gets_its_own_env_and_the_panels_policy_and_registries_files(configured):
    github, skopeo = configured
    github.serve(release_json(()))
    mirroring.run(make_release().pk)
    for call in skopeo.calls:
        env = call["env"]
        assert set(env) == {"PATH", "HOME", "TMPDIR", "XDG_RUNTIME_DIR", "CONTAINERS_REGISTRIES_CONF", "LC_ALL"}
        # guard: not-a-secret: a test compares fake values and fixed codes
        assert env["HOME"] == str(call["authfile"].parent) and env["CONTAINERS_REGISTRIES_CONF"] == str(
            mirror.REGISTRIES_CONF
        )
    policy = json.loads(mirror.POLICY.read_text())
    assert policy["default"] == [{"type": "reject"}]  # skopeo itself refuses a source that is not ghcr.io
    assert set(policy["transports"]) == {"docker"} and set(policy["transports"]["docker"]) == {"ghcr.io"}
    assert "unqualified-search-registries = []" in mirror.REGISTRIES_CONF.read_text()


# --- rule 1: release.json is re-fetched; the row is not trusted -------------------------------------------------------


def test_a_forged_release_row_is_not_trusted(configured):
    """web can write the Release row (and here, forged image rows): the mirror reads only the tag from it and copies
    what GitHub's release.json lists, then records GitHub's digests over the forged ones."""
    github, skopeo = configured
    client = make_client(slug="client-a")
    github.serve(release_json())
    row = make_release(commit_sha="f" * 40, html_url="https://github.com/attacker/repo/releases/tag/v1.2.0")
    ReleaseImage.objects.create(
        release=row, app="backend", repository="edtech/edtech-backend", digest="sha256:" + "e" * 64
    )
    ReleaseImage.objects.create(
        release=row, app="frontend", client=client, repository="edtech/edtech-frontend-client-a", digest=dig("evil")
    )
    mirroring.run(row.pk)
    paths = [r["path"] for r in github.requests if r["host"] == mirror.API_HOST]
    assert paths[0] == f"/repos/{REPO}/releases/tags/{TAG}"  # the repository from the env, the tag from the row
    sources = sorted(c["argv"][-2] for c in skopeo.copies())
    assert "e" * 64 not in " ".join(sources) and dig("evil") not in " ".join(sources)
    assert sources == sorted(
        f"docker://ghcr.io/{OWNER}/{repo}@{dig(name)}"
        for repo, name in [
            ("edtech-backend", "backend"),
            ("edtech-frontend-client-a", "frontend-client-a"),
            ("edtech-dashboard-client-a", "dashboard-client-a"),
        ]
    )
    # guard: not-a-secret: a test compares fake values and fixed codes
    assert ReleaseImage.objects.get(release=row, repository="edtech/edtech-backend").digest == dig("backend")


def test_a_release_json_that_changed_since_the_first_mirror_is_refused(configured):
    github, skopeo = configured
    github.serve(release_json(()))
    row = make_release()
    mirroring.run(row.pk)
    github.serve(release_json((), git_sha="c" * 40))  # GitHub now serves another file for the same tag
    skopeo.calls.clear()
    with pytest.raises(mirroring.Refused) as refused:
        mirroring.run(row.pk)
    # guard: not-a-secret: a test compares fake values and fixed codes
    assert refused.value.code == "release_json_changed" and skopeo.calls == []
    assert open_alerts(mirroring.REFUSED_ALERT)[0].severity == "critical"


def test_a_forged_sha256_on_the_row_refuses_the_run_before_any_copy(configured):
    github, skopeo = configured
    github.serve(release_json(()))
    row = make_release(release_json_sha256="0" * 64)
    with pytest.raises(mirroring.Refused, match="release_json_changed"):
        mirroring.run(row.pk)
    assert skopeo.calls == []


def test_the_download_follows_one_redirect_to_the_asset_host_without_the_token(configured):
    github, _ = configured
    github.serve(release_json(()))
    mirroring.run(make_release().pk)
    api = [r for r in github.requests if r["host"] == mirror.API_HOST]
    asset = [r for r in github.requests if r["host"] == mirror.ASSET_HOST]
    # guard: not-a-secret: a test compares fake values and fixed codes
    assert all(r["headers"]["Authorization"] == f"Bearer {GITHUB_TOKEN}" for r in api)
    assert len(asset) == 1 and asset[0]["path"] == SIGNED and asset[0]["port"] == 443
    assert "Authorization" not in asset[0]["headers"]
    assert {r["host"] for r in github.requests} <= set(mirror.OUTBOUND_HOSTS)


@pytest.mark.parametrize(
    "location",
    [
        "https://evil.example.test/release.json",
        f"http://{mirror.ASSET_HOST}{SIGNED}",
        f"https://{mirror.ASSET_HOST}:8443{SIGNED}",
        f"https://user@{mirror.ASSET_HOST}{SIGNED}",
        None,
    ],
)
def test_a_redirect_anywhere_else_is_refused(configured, location):
    github, skopeo = configured
    github.serve(release_json(()), location=location or "")
    if location is None:
        github.routes[(mirror.API_HOST, f"/repos/{REPO}/releases/assets/{ASSET_ID}")] = Answer(302, b"", None)
    with pytest.raises(mirror.MirrorError, match="redirect"):
        mirroring.run(make_release().pk)
    assert {r["host"] for r in github.requests} == {mirror.API_HOST} and skopeo.calls == []


@pytest.mark.parametrize(
    ("assets", "code"),
    [
        ([], "no_release_json"),
        ([{"name": "release.json", "id": ASSET_ID, "size": 0}], "no_release_json"),
        ([{"name": "release.json", "id": ASSET_ID, "size": mirror.MAX_RELEASE_JSON + 1}], "release_json_too_large"),
        ([{"name": "release.json", "id": "1", "size": 10}], "no_release_json"),
        ([{"name": "release.json", "id": ASSET_ID, "size": 10}] * 2, "no_release_json"),
    ],
)
def test_a_release_without_one_usable_release_json_is_not_mirrored(configured, assets, code):
    github, skopeo = configured
    github.serve(release_json(()), assets=assets)
    with pytest.raises(mirror.MirrorError, match=code):
        mirroring.run(make_release().pk)
    assert skopeo.calls == []


# --- rule 2: only the platform's namespace and the expected repositories ------------------------------------------


def _with_client_entry(app: str, value: dict) -> dict:
    data = release_json()
    data["images"]["clients"]["client-a"][app] = value
    return data


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (release_json(images={"backend": entry("backend", "edtech-backend", "sha256:" + "1" * 64, owner="attacker")}),
         "foreign_ref"),
        (release_json(images={"backend": {**entry("backend", "edtech-backend", "sha256:" + "1" * 64),
                                          "ref": "docker.io/library/edtech-backend@sha256:" + "1" * 64}}),
         "foreign_ref"),
        (release_json(images={"backend": entry("backend", "other-image", "sha256:" + "1" * 64)}), "foreign_ref"),
        (release_json(images={"backend": {**entry("backend", "edtech-backend", "sha256:" + "1" * 64),
                                          "ref": f"ghcr.io/{OWNER}/edtech-backend:latest"}}), "foreign_ref"),
        (_with_client_entry("frontend", entry("frontend", "edtech-frontend-client-b", "sha256:" + "2" * 64)),
         "foreign_ref"),
        (_with_client_entry("dashboard", entry("dashboard", "edtech-frontend-client-a", "sha256:" + "2" * 64)),
         "foreign_ref"),
        (release_json(images={"backend": {**entry("backend", "edtech-backend", "sha256:" + "1" * 64),
                                          "digest": "sha256:" + "3" * 64}}), "digest_disagrees"),
        (release_json(images={"backend": entry("backend", "edtech-backend", "sha256:" + "1" * 64),
                              "clients": {"../x": {}}}), "foreign_ref"),
    ],
    ids=["other-owner", "other-registry", "other-repository", "by-tag", "other-clients-repository",
         "frontend-as-dashboard", "digest-disagrees", "slug-path"],
)  # fmt: skip
def test_a_ref_outside_the_namespace_or_the_repositories_is_refused_with_a_critical_alert(configured, data, code):
    github, skopeo = configured
    make_client(slug="client-a")
    github.serve(data)
    row = make_release()
    with pytest.raises(mirroring.Refused) as refused:
        mirroring.run(row.pk)
    # guard: not-a-secret: a test compares fake values and fixed codes
    assert refused.value.code == code and refused.value.integrity
    assert skopeo.copies() == []  # nothing was copied: the whole run is refused before any copy
    row.refresh_from_db()
    assert row.mirror_state == MirrorState.REFUSED and not ReleaseImage.objects.filter(release=row).exists()
    (alert,) = open_alerts(mirroring.REFUSED_ALERT)
    assert alert.severity == "critical" and TAG in alert.text and code in alert.text
    (event,) = events("release.mirror_refused")
    # guard: not-a-secret: a test compares fake values and fixed codes
    assert event.outcome == "refused" and event.details["refusal"] == code and event.details["integrity"] is True
    assert "attacker" not in json.dumps(event.details) and "docker.io" not in json.dumps(event.details)


@pytest.mark.parametrize(
    ("override", "code"),
    [
        ({"version": "v9.9.9"}, "not_this_release"),
        ({"stable": False}, "not_this_release"),
        ({"schema": 2}, "invalid_release_json"),
        ({"images": []}, "invalid_release_json"),
    ],
)
def test_a_release_json_for_another_version_or_of_another_shape_is_refused(configured, override, code):
    github, skopeo = configured
    github.serve(release_json(**override))
    with pytest.raises(mirroring.Refused, match=code):
        mirroring.run(make_release().pk)
    assert skopeo.calls == []


def test_an_archived_or_reserved_client_is_not_mirrored(configured):
    github, skopeo = configured
    make_client(slug="client-a", status=Client.Status.ARCHIVED)
    github.serve(release_json(("client-a",)))
    outcome = mirroring.run(make_release().pk)
    assert outcome.skipped_clients == 1 and [c["argv"][-1].split("/")[-1] for c in skopeo.copies()] == [
        f"edtech-backend:{TAG}"
    ]


# --- rule 3: by digest, read back, never an overwrite -----------------------------------------------------------------


def test_a_digest_mismatch_after_the_copy_is_refused(configured):
    github, skopeo = configured
    github.serve(release_json(()))
    skopeo.corrupt.add("edtech/edtech-backend")
    row = make_release()
    with pytest.raises(mirroring.Refused) as refused:
        mirroring.run(row.pk)
    # guard: not-a-secret: a test compares fake values and fixed codes
    assert refused.value.code == "digest_mismatch" and refused.value.repository == "edtech/edtech-backend"
    assert refused.value.digest in (dig("tampered"),)
    row.refresh_from_db()
    assert row.mirror_state == MirrorState.REFUSED and not ReleaseImage.objects.filter(release=row).exists()
    assert open_alerts(mirroring.REFUSED_ALERT)[0].severity == "critical"
    (event,) = events("release.mirror_refused")
    assert event.details["repository"] == "edtech/edtech-backend" and event.details["digest"] == dig("tampered")


def test_an_existing_tag_with_another_digest_is_never_overwritten(configured):
    github, skopeo = configured
    github.serve(release_json(()))
    skopeo.registry[("edtech/edtech-backend", TAG)] = dig("older-build")
    with pytest.raises(mirroring.Refused, match="tag_exists"):
        mirroring.run(make_release().pk)
    assert skopeo.copies() == []  # no push was even tried
    assert skopeo.registry[("edtech/edtech-backend", TAG)] == dig("older-build")
    assert open_alerts(mirroring.REFUSED_ALERT)[0].severity == "critical"


def test_a_push_zot_refuses_is_not_a_success(configured):
    """The mirror account has no `update` right, so Zot answers 403 to an overwrite (V3). If Zot refuses a push and the
    tag is absent, the run failed; if the tag holds another digest by then, it is refused."""
    github, skopeo = configured
    github.serve(release_json(()))
    skopeo.refuse_push = True
    row = make_release()
    with pytest.raises(mirror.MirrorError, match="copy_failed"):
        mirroring.run(row.pk)
    row.refresh_from_db()
    assert row.mirror_state == MirrorState.FAILED
    assert open_alerts(mirroring.FAILED_ALERT)[0].severity == "warning" and not open_alerts(mirroring.REFUSED_ALERT)
    (event,) = events("release.mirror_refused")
    assert event.details["refusal"] == "copy_failed" and event.details["integrity"] is False


def test_a_tag_written_by_someone_else_during_the_copy_is_refused(configured, monkeypatch):
    github, skopeo = configured
    github.serve(release_json(()))
    skopeo.refuse_push = True  # Zot refuses the push: the tag now holds another digest

    def racing_run(argv, *, env, timeout):
        if argv[3] == "copy":
            skopeo.registry[("edtech/edtech-backend", TAG)] = dig("racing")
        return skopeo.run(argv, env=env, timeout=timeout)

    monkeypatch.setattr(mirror, "run", racing_run)
    with pytest.raises(mirroring.Refused, match="digest_mismatch"):
        mirroring.run(make_release().pk)
    assert open_alerts(mirroring.REFUSED_ALERT)[0].severity == "critical"


def test_a_later_success_resolves_the_failure_alert(configured):
    github, skopeo = configured
    github.serve(release_json(()))
    skopeo.refuse_push = True
    row = make_release()
    with pytest.raises(mirror.MirrorError):
        mirroring.run(row.pk)
    skopeo.refuse_push = False
    mirroring.run(row.pk)
    assert not open_alerts(mirroring.FAILED_ALERT)


# --- refused before any network -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("change", "code"),
    [
        (lambda m, s: m.delenv(mirror.MIRROR_PASSWORD_ENV), "not_configured"),
        (lambda m, s: m.setenv(mirror.MIRROR_PASSWORD_ENV, "short"), "not_configured"),
        (lambda m, s: m.delenv(mirror.GHCR_TOKEN_ENV), "not_configured"),  # a user without a token
        (lambda m, s: m.setenv(mirror.GHCR_TOKEN_ENV, "bad token\n"), "not_configured"),
        (lambda m, s: setattr(s, "REGISTRY_INTERNAL_URL", ""), "not_configured"),
        (lambda m, s: setattr(s, "REGISTRY_INTERNAL_URL", "https://registry.example.test"), "not_configured"),
        (lambda m, s: setattr(s, "REGISTRY_INTERNAL_URL", "http://registry.example.test:5000"), "not_configured"),
        (lambda m, s: m.delenv("RELEASES_GITHUB_REPO"), "not_configured"),
    ],
    ids=["no-password", "bad-password", "user-without-token", "bad-token", "no-zot", "public-zot", "dotted-zot",
         "no-repository"],
)  # fmt: skip
def test_a_missing_or_bad_setting_stops_before_any_connection(configured, monkeypatch, settings, change, code):
    github, skopeo = configured
    github.serve(release_json(()))
    change(monkeypatch, settings)
    row = make_release()
    with pytest.raises(mirror.MirrorError, match=code):
        mirroring.run(row.pk)
    assert github.requests == [] and skopeo.calls == []
    row.refresh_from_db()
    assert row.mirror_state == MirrorState.FAILED


def test_anonymous_ghcr_reads_need_no_credential(configured, monkeypatch):
    github, skopeo = configured
    monkeypatch.delenv(mirror.GHCR_USERNAME_ENV)
    monkeypatch.delenv(mirror.GHCR_TOKEN_ENV)
    github.serve(release_json(()))
    mirroring.run(make_release().pk)
    # guard: not-a-secret: a test compares fake values and fixed codes
    assert all(set(call["auth"]["auths"]) == {"zot:5000"} for call in skopeo.calls)


@pytest.mark.parametrize(
    ("fields", "code"), [({"withdrawn": True}, "withdrawn"), ({"integrity_alert": True}, "tag_moved")]
)
def test_a_withdrawn_or_moved_release_is_not_mirrored(configured, fields, code):
    github, skopeo = configured
    github.serve(release_json(()))
    with pytest.raises(mirroring.Refused, match=code) as refused:
        mirroring.run(make_release(**fields).pk)
    assert not refused.value.integrity and github.requests == [] and skopeo.calls == []
    assert not open_alerts(mirroring.REFUSED_ALERT)


# --- no credential anywhere -------------------------------------------------------------------------------------------


def _forms(*values: str) -> list[str]:
    forms = list(values)
    forms.append(base64.b64encode(f"{GHCR_USER}:{GHCR_TOKEN}".encode()).decode())
    forms.append(base64.b64encode(f"mirror:{MIRROR_PASSWORD}".encode()).decode())
    return forms


def test_no_credential_reaches_an_argv_a_log_an_event_a_task_or_the_database(configured, caplog):
    github, skopeo = configured
    caplog.set_level(logging.DEBUG)
    make_client(slug="client-a")
    github.serve(release_json())
    row = make_release()
    mirroring.run(row.pk)
    skopeo.corrupt.add("edtech/edtech-frontend-client-a")
    other = make_release("v1.3.0")
    github.serve(release_json(tag="v1.3.0"), tag="v1.3.0")
    with pytest.raises(mirroring.Refused):
        mirroring.run(other.pk)
    secrets = _forms(GHCR_TOKEN, MIRROR_PASSWORD, GITHUB_TOKEN)
    assert all(secrets[-2] in json.dumps(call["auth"]) for call in skopeo.calls)  # only the auth file holds them
    for call in skopeo.calls:  # the auth file holds them; argv (ps) and the env never do
        text = " ".join(call["argv"]) + json.dumps(call["env"])
        assert not any(secret in text for secret in secrets), call["argv"]
    assert caplog.records
    for record in caplog.records:
        text = record.getMessage() + str(record.args)
        assert not any(secret in text for secret in secrets)
    for event in AuditEvent.objects.all():
        assert not any(secret in json.dumps(event.details) for secret in secrets)
    with connection.cursor() as cursor:  # every table of every app
        for model in apps.get_models():
            table = connection.ops.quote_name(model._meta.db_table)
            cursor.execute(f"SELECT * FROM {table}")  # noqa: S608 (table names from the models, not input)
            rows = repr(cursor.fetchall())
            assert not any(secret in rows for secret in secrets), model._meta.label


def test_an_error_carries_a_fixed_code_only(configured, monkeypatch):
    github, _ = configured
    github.serve(release_json(()))

    def failing(argv, *, env, timeout):
        return mirror.Ran(1, b"", f"unauthorized: {GHCR_TOKEN} https://ghcr.io/v2/".encode())

    monkeypatch.setattr(mirror, "run", failing)
    with pytest.raises(mirror.MirrorError) as failed:
        mirroring.run(make_release().pk)
    assert str(failed.value) == "registry_unreadable" and GHCR_TOKEN not in repr(failed.value)


def test_the_task_takes_the_release_id_only_and_returns_nothing(configured):
    task = celery_app.tasks["releases.tasks.mirror_release"]
    # guard: not-a-secret: a test compares fake values and fixed codes
    assert list(inspect.signature(task.run).parameters) == ["release_id"]
    assert task.ignore_result is True and inspect.signature(task.run).return_annotation in (None, "None")
    assert celery_app.amqp.router.route({}, "releases.tasks.mirror_release")["queue"].name == "celery"
    github, skopeo = configured
    github.serve(release_json(()))
    row = make_release()
    assert tasks.mirror_release(str(row.pk)) is None
    row.refresh_from_db()
    assert row.mirror_state == MirrorState.MIRRORED
    skopeo.corrupt.add("edtech/edtech-backend")
    assert tasks.mirror_release(str(make_release("v1.3.0").pk)) is None  # refused: recorded, not raised


def test_the_mirror_session_removes_its_directory_when_a_step_fails(configured, monkeypatch):
    seen = []
    with pytest.raises(RuntimeError), mirror.session() as skopeo:
        seen.append(skopeo.authfile)
        assert stat.S_IMODE(skopeo.authfile.stat().st_mode) == 0o600
        raise RuntimeError("boom")
    assert not seen[0].exists() and not seen[0].parent.exists()


def test_the_real_runner_uses_an_argv_list_without_a_shell(monkeypatch):
    seen = {}

    def fake_run(argv, **kwargs):
        seen.update(argv=argv, **kwargs)
        return subprocess.CompletedProcess(argv, 0, b"", b"")

    monkeypatch.setattr(subprocess, "run", fake_run)
    ran = mirror.run(["/usr/bin/skopeo", "--version"], env={"PATH": "/usr/bin"}, timeout=5)
    assert ran.returncode == 0 and isinstance(seen["argv"], list) and "shell" not in seen
    assert seen["stdin"] is subprocess.DEVNULL and seen["timeout"] == 5 and seen["env"] == {"PATH": "/usr/bin"}

    def timing_out(argv, **kwargs):
        raise subprocess.TimeoutExpired(argv, 5)

    monkeypatch.setattr(subprocess, "run", timing_out)
    assert mirror.run(["/usr/bin/skopeo"], env={}, timeout=5).returncode == 124

    def missing(argv, **kwargs):
        raise FileNotFoundError(argv[0])

    monkeypatch.setattr(subprocess, "run", missing)
    with pytest.raises(mirror.MirrorError, match="skopeo_missing"):
        mirror.run(["/usr/bin/skopeo"], env={}, timeout=5)


# --- who may ask, and the API ---------------------------------------------------------------------------------------


@pytest.fixture
def manager(db, clock):
    return sign_in(clock, "releases.manager@example.test", {"releases.manage": "all"})


def test_a_releases_manager_queues_a_mirror_and_it_is_audited(manager, django_capture_on_commit_callbacks, monkeypatch):
    sent = []
    monkeypatch.setattr(tasks.mirror_release, "delay", lambda release_id: sent.append(release_id))
    row = make_release()
    with django_capture_on_commit_callbacks(execute=True):
        response = manager.send("post", f"/api/releases/{row.pk}/mirror/", {})
    assert response.status_code == 202, response.content
    assert response.json()["queued"] is True and response.json()["release"]["mirror_state"] == ""
    assert sent == [str(row.pk)]
    (event,) = events("release.mirror_requested")
    assert event.details == {"release_id": str(row.pk), "tag": TAG} and event.actor_id == manager.user.pk


@pytest.mark.parametrize("held", [None, "releases.view", "servers.manage"])
def test_only_releases_manage_may_ask_for_a_mirror(clock, held, monkeypatch):
    sent = []
    monkeypatch.setattr(tasks.mirror_release, "delay", lambda release_id: sent.append(release_id))
    actor = sign_in(clock, f"m-{held or 'none'}@example.test", {held: "all"} if held else {})
    row = make_release()
    response = actor.send("post", f"/api/releases/{row.pk}/mirror/", {})
    assert response.status_code in (403, 404) and sent == []


def test_a_withdrawn_release_is_not_queued(manager, monkeypatch):
    sent = []
    monkeypatch.setattr(tasks.mirror_release, "delay", lambda release_id: sent.append(release_id))
    row = make_release(withdrawn=True)
    response = manager.send("post", f"/api/releases/{row.pk}/mirror/", {})
    assert response.status_code == 409 and response.json()["code"] == "withdrawn" and sent == []
    assert manager.send("post", f"/api/releases/{row.pk}/mirror/", {"x": 1}).status_code == 400


# --- the host commands ------------------------------------------------------------------------------------------------


def test_mirror_release_runs_as_the_host_and_prints_counts_only(configured, capsys):
    github, _ = configured
    github.serve(release_json(()))
    make_release()
    call_command("mirror_release", TAG)
    out = capsys.readouterr().out
    assert out.strip() == f"mirrored {TAG}: images=1 copied=1 present=0 skipped_clients=0"
    assert events("release.mirrored")[0].actor_label == "host"
    with pytest.raises(CommandError, match="no such release"):
        call_command("mirror_release", "v9.9.9")


def test_mirror_release_reports_a_refusal_by_its_code(configured):
    github, skopeo = configured
    github.serve(release_json(()))
    skopeo.registry[("edtech/edtech-backend", TAG)] = dig("older-build")
    make_release()
    with pytest.raises(CommandError, match=r"REFUSED by a mirror rule .*: tag_exists"):
        call_command("mirror_release", TAG)


def test_mirror_needed_covers_every_pinned_and_running_tag_and_nothing_else(configured, capsys):
    pinned, running, both, idle = (make_release(t) for t in ("v1.0.0", "v1.1.0", "v1.2.0", "v1.3.0"))
    gone_pin, gone_server, retired = (make_release(t) for t in ("v0.1.0", "v0.2.0", "v0.3.0"))
    a = make_client(slug="client-a", pinned_release=pinned)
    b = make_client(slug="client-b", pinned_release=both)
    make_client(slug="client-c", pinned_release=gone_pin, status=Client.Status.ARCHIVED)
    make_server(client=a, installed_release=running, status=Server.Status.READY, installed_recorded_at=_now())
    make_server(client=b, installed_release=both, status=Server.Status.READY, installed_recorded_at=_now())
    make_server(client=a, installed_release=retired, status=Server.Status.DECOMMISSIONED, installed_recorded_at=_now())
    make_server(client=a, installed_release=gone_server, archived_at=_now(), installed_recorded_at=_now())
    assert [r.tag for r in mirroring.needed()] == ["v1.0.0", "v1.1.0", "v1.2.0"]
    assert idle.tag not in [r.tag for r in mirroring.needed()]
    call_command("mirror_needed", "--list")
    assert capsys.readouterr().out.split() == ["v1.0.0", "v1.1.0", "v1.2.0"]
    github, _ = configured
    for tag in ("v1.0.0", "v1.1.0", "v1.2.0"):
        github.serve(release_json((), tag=tag), tag=tag)
    call_command("mirror_needed")
    out = capsys.readouterr().out
    assert out.count(": mirrored") == 3
    assert {e.details["tag"] for e in events("release.mirrored")} == {"v1.0.0", "v1.1.0", "v1.2.0"}


def test_mirror_needed_goes_on_after_a_failure_and_exits_non_zero(configured, capsys):
    a = make_client(slug="client-a", pinned_release=make_release("v1.0.0"))
    make_server(client=a, installed_release=make_release("v1.1.0"), installed_recorded_at=_now())
    github, _ = configured
    github.serve(release_json((), tag="v1.1.0"), tag="v1.1.0")  # v1.0.0 has no route: a network failure
    with pytest.raises(CommandError, match="1 of 2 release"):
        call_command("mirror_needed")
    out = capsys.readouterr().out
    assert "v1.0.0: NOT mirrored (network)" in out and "v1.1.0: mirrored" in out


def test_mirror_needed_with_nothing_needed(configured, capsys):
    make_release()
    call_command("mirror_needed")
    assert "nothing needed" in capsys.readouterr().out


# --- the review notes of PR #54 (hardening) ---------------------------------------------------------------------------
# 1. one run at a time: a second run is refused while one is under way, and a run that started before another's
#    success never moves ``mirrored`` back to ``failed``; 3. the soft time limit is a recorded failure, and the sweep
#    fails a run the hard limit killed and removes the auth file directory it left, nothing else; 4. a refusal's alert
#    is per cause.

BACKEND = ("edtech/edtech-backend", TAG)


def _during_the_copy(monkeypatch, skopeo, action):
    """Runs ``action`` once, when the run under test reaches its first copy (its mark is held by then)."""
    original, fired = skopeo.run, []

    def run(argv, *, env, timeout):
        if argv[3] == "copy" and not fired:
            fired.append(True)
            action()
        return original(argv, env=env, timeout=timeout)

    monkeypatch.setattr(mirror, "run", run)
    return fired


# --- PR #54 review note 1: one run at a time ---------------------------------------------------------------------


def test_a_second_run_is_refused_while_one_is_under_way(configured, monkeypatch):
    github, skopeo = configured
    github.serve(release_json(()))
    row = make_release()
    refused = []

    def second_run():
        with pytest.raises(mirroring.Refused, match="mirror_running") as exc:
            mirroring.run(row.pk)
        refused.append(exc.value)
        row.refresh_from_db()
        assert row.mirror_state == MirrorState.NONE and row.mirror_run_id is not None  # the first run's mark stays

    fired = _during_the_copy(monkeypatch, skopeo, second_run)
    mirroring.run(row.pk)
    assert fired and refused and not refused[0].integrity
    row.refresh_from_db()
    assert row.mirror_state == MirrorState.MIRRORED
    assert row.mirror_run_id is None and row.mirror_started_at is None  # the mark is cleared when the run ends
    assert len(skopeo.copies()) == 1  # the second run copied nothing
    (event,) = events("release.mirror_refused")
    assert event.details["refusal"] == "mirror_running" and event.details["integrity"] is False
    assert not open_alerts(mirroring.FAILED_ALERT) and not open_alerts(mirroring.REFUSED_ALERT)


def test_a_run_that_started_before_a_success_never_moves_mirrored_back_to_failed(configured, monkeypatch):
    """Run A starts; it outlives the stale window (as a hard-killed run would); run B succeeds meanwhile; then A
    fails. The release stays mirrored and no warning opens."""
    github, skopeo = configured
    github.serve(release_json(()))
    row = make_release()
    original = skopeo.run
    state = {"b_started": False, "a_failing": False}

    def racing(argv, *, env, timeout):
        if argv[3] == "copy" and not state["b_started"]:
            state["b_started"] = True
            old = timezone.now() - mirroring.STALE_AFTER - timedelta(minutes=1)
            Release.objects.filter(pk=row.pk).update(mirror_started_at=old)  # guard: unscoped-ok: a test's setup
            mirroring.run(row.pk)  # run B: takes the stale mark and succeeds
            row.refresh_from_db()
            assert row.mirror_state == MirrorState.MIRRORED
            state["a_failing"] = True
            return mirror.Ran(1, b"", b"denied: 403")  # run A's copy fails ...
        if state["a_failing"] and argv[3] == "inspect":
            return mirror.Ran(1, b"", b"connection refused")  # ... and so does its read-back: a failure
        return original(argv, env=env, timeout=timeout)

    monkeypatch.setattr(mirror, "run", racing)
    with pytest.raises(mirror.MirrorError, match="registry_unreadable"):
        mirroring.run(row.pk)  # run A
    row.refresh_from_db()
    assert row.mirror_state == MirrorState.MIRRORED and row.mirror_run_id is None
    assert not open_alerts(mirroring.FAILED_ALERT)
    refusals = [e.details["refusal"] for e in events("release.mirror_refused")]
    assert refusals == ["registry_unreadable"]  # A's failure is audited, but changes nothing


def test_a_run_outliving_the_sweep_records_nothing_over_the_sweep(configured, monkeypatch):
    """A host command has no time limit: if it outlives the stale window the sweep fails it; its late success is then
    ``superseded`` and does not overwrite what a later run may record."""
    github, skopeo = configured
    github.serve(release_json(()))
    row = make_release()

    def swept():
        later = timezone.now() + mirroring.STALE_AFTER + timedelta(minutes=1)
        assert mirroring.sweep(now=later) == 1

    _during_the_copy(monkeypatch, skopeo, swept)
    with pytest.raises(mirror.MirrorError, match="superseded"):
        mirroring.run(row.pk)
    row.refresh_from_db()
    assert row.mirror_state == MirrorState.FAILED and row.mirror_run_id is None
    assert [e.details["refusal"] for e in events("release.mirror_refused")] == ["no_result", "superseded"]
    assert not events("release.mirrored")


def test_a_swept_run_still_raises_the_critical_alert_when_a_later_run_recorded_another_release_json(
    configured, monkeypatch
):
    """The review of #62: run A outlives the sweep; run B records a rewritten release.json; A's late finish must open
    the critical ``release_json_changed`` alert, not end as a quiet ``superseded``."""
    github, skopeo = configured
    github.serve(release_json(()))
    row = make_release()

    def swept_then_rewritten():
        later = timezone.now() + mirroring.STALE_AFTER + timedelta(minutes=1)
        assert mirroring.sweep(now=later) == 1
        # run B (after the sweep) recorded another file
        Release.objects.filter(pk=row.pk).update(release_json_sha256="b" * 64)  # guard: unscoped-ok: a test's setup

    _during_the_copy(monkeypatch, skopeo, swept_then_rewritten)
    with pytest.raises(mirroring.Refused, match="release_json_changed"):
        mirroring.run(row.pk)
    critical = open_alerts(mirroring.REFUSED_ALERT)
    assert len(critical) == 1 and "release_json_changed" in critical[0].text
    row.refresh_from_db()
    assert row.mirror_state == MirrorState.FAILED and row.release_json_sha256 == "b" * 64  # B's record kept


def test_the_api_refuses_a_mirror_request_while_a_run_is_under_way(manager, monkeypatch):
    sent = []
    monkeypatch.setattr(tasks.mirror_release, "delay", lambda release_id: sent.append(release_id))
    row = make_release()
    Release.objects.filter(pk=row.pk).update(  # guard: unscoped-ok: a test's setup
        mirror_run_id="00000000-0000-4000-8000-000000000001", mirror_started_at=timezone.now()
    )
    response = manager.send("post", f"/api/releases/{row.pk}/mirror/", {})
    assert response.status_code == 409 and response.json()["code"] == "mirror_running" and sent == []
    # a mark past the stale window is a killed run: a new request is accepted
    old = timezone.now() - mirroring.STALE_AFTER - timedelta(minutes=1)
    Release.objects.filter(pk=row.pk).update(mirror_started_at=old)  # guard: unscoped-ok: a test's setup
    assert manager.send("post", f"/api/releases/{row.pk}/mirror/", {}).status_code == 202


def test_a_mark_and_its_start_are_set_together():
    row = make_release()
    with pytest.raises(IntegrityError), transaction.atomic():
        # guard: unscoped-ok: a test's setup
        Release.objects.filter(pk=row.pk).update(mirror_run_id="00000000-0000-4000-8000-000000000002")


# --- PR #54 review note 3: the soft time limit, the sweep, the stale directories --------------------------------


def test_the_task_has_a_soft_time_limit_below_the_hard_one():
    task = celery_app.tasks["releases.tasks.mirror_release"]
    assert task.soft_time_limit == mirroring.SOFT_LIMIT.total_seconds()
    assert task.time_limit == mirroring.HARD_LIMIT.total_seconds()
    assert 0 < task.soft_time_limit < task.time_limit <= 30 * 60
    assert mirroring.STALE_AFTER > mirroring.HARD_LIMIT


def test_the_soft_time_limit_is_a_recorded_failure_and_the_auth_file_is_removed(configured, monkeypatch):
    github, skopeo = configured
    github.serve(release_json(()))
    row = make_release()
    seen = []

    def slow(argv, *, env, timeout):
        seen.append(Path(argv[argv.index("--authfile") + 1]))
        if argv[3] == "copy":
            raise SoftTimeLimitExceeded()  # what Celery raises in the task at its soft time limit
        return skopeo.run(argv, env=env, timeout=timeout)

    monkeypatch.setattr(mirror, "run", slow)
    assert tasks.mirror_release(str(row.pk)) is None  # recorded, not raised
    row.refresh_from_db()
    assert row.mirror_state == MirrorState.FAILED and row.mirror_run_id is None and row.mirror_started_at is None
    (alert,) = open_alerts(mirroring.FAILED_ALERT)
    assert alert.severity == "warning" and "time_limit" in alert.text
    (event,) = events("release.mirror_refused")
    assert event.details["refusal"] == "time_limit" and event.details["integrity"] is False
    assert seen and not seen[0].exists() and not seen[0].parent.exists()


def test_an_unexpected_error_is_recorded_and_clears_the_mark(configured, monkeypatch):
    github, _ = configured
    github.serve(release_json(()))
    row = make_release()

    def broken(*args, **kwargs):
        raise RuntimeError("a bug")

    monkeypatch.setattr(mirroring, "_copy_all", broken)
    with pytest.raises(RuntimeError):
        mirroring.run(row.pk)
    row.refresh_from_db()
    assert row.mirror_state == MirrorState.FAILED and row.mirror_run_id is None
    assert events("release.mirror_refused")[0].details["refusal"] == "error"


def _own_dir(base: Path, name: str, *, age: float) -> Path:
    path = base / name
    path.mkdir(mode=0o700)
    (path / "auth.json").write_text("{}")
    then = time.time() - age
    os.utime(path, (then, then))
    return path


def test_the_sweep_fails_a_killed_run_and_removes_only_the_mirrors_stale_directories(monkeypatch, tmp_path):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    stale_age = mirroring.STALE_AFTER.total_seconds() + 60
    killed = make_release("v1.0.0")
    live = make_release("v1.1.0")
    now = timezone.now()
    Release.objects.filter(pk=killed.pk).update(  # guard: unscoped-ok: a test's setup
        mirror_run_id="00000000-0000-4000-8000-000000000003",
        mirror_started_at=now - mirroring.STALE_AFTER - timedelta(minutes=1),
    )
    Release.objects.filter(pk=live.pk).update(  # guard: unscoped-ok: a test's setup
        mirror_run_id="00000000-0000-4000-8000-000000000004", mirror_started_at=now - timedelta(minutes=10)
    )
    old_own = _own_dir(tmp_path, "edtech-mirror-abcd_123", age=stale_age)
    fresh_own = _own_dir(tmp_path, "edtech-mirror-efgh4567", age=60)
    other = _own_dir(tmp_path, "mirror-ijkl8901", age=stale_age)  # the old prefix: not this module's name now
    longer = _own_dir(tmp_path, "edtech-mirror-abcd12345", age=stale_age)  # not mkdtemp's 8 characters
    target = _own_dir(tmp_path, "elsewhere", age=stale_age)
    link = tmp_path / "edtech-mirror-link0000"
    link.symlink_to(target, target_is_directory=True)
    plain = tmp_path / "edtech-mirror-file0000"
    plain.write_text("x")
    os.utime(plain, (time.time() - stale_age,) * 2)

    assert tasks.mirror_sweep() is None
    killed.refresh_from_db()
    live.refresh_from_db()
    assert killed.mirror_state == MirrorState.FAILED and killed.mirror_run_id is None
    assert live.mirror_state == MirrorState.NONE and live.mirror_run_id is not None  # still within its limit
    (alert,) = open_alerts(mirroring.FAILED_ALERT)
    assert alert.severity == "warning" and "v1.0.0" in alert.text and "no_result" in alert.text
    (event,) = events("release.mirror_refused")
    assert event.actor_label == "system" and event.details["refusal"] == "no_result"
    assert event.details["release_id"] == str(killed.pk)
    assert not old_own.exists()
    assert fresh_own.exists() and other.exists() and longer.exists() and target.exists() and link.is_symlink()
    assert plain.exists() and (target / "auth.json").exists()
    assert mirroring.sweep() == 0  # nothing left to fail


def test_after_the_sweep_a_new_run_is_accepted(configured):
    github, _ = configured
    github.serve(release_json(()))
    row = make_release()
    Release.objects.filter(pk=row.pk).update(  # guard: unscoped-ok: a test's setup
        mirror_run_id="00000000-0000-4000-8000-000000000005",
        mirror_started_at=timezone.now() - mirroring.STALE_AFTER - timedelta(minutes=1),
    )
    mirroring.sweep()
    mirroring.run(row.pk)
    row.refresh_from_db()
    assert row.mirror_state == MirrorState.MIRRORED and not open_alerts(mirroring.FAILED_ALERT)


def test_the_sweep_is_on_beat():
    entry = django_settings.CELERY_BEAT_SCHEDULE["releases-mirror-sweep"]
    assert entry["task"] == "releases.tasks.mirror_sweep" and entry["schedule"] <= 5 * 60
    assert celery_app.amqp.router.route({}, "releases.tasks.mirror_sweep")["queue"].name == "celery"


def test_a_run_directory_has_the_prefix_the_cleaner_removes(configured):
    with mirror.session() as session:
        assert mirror._OWN_DIRECTORY.fullmatch(session.directory.name)


# --- PR #54 review note 4: one alert per cause ------------------------------------------------------------------


def test_two_refusal_causes_open_two_critical_alerts(configured):
    github, skopeo = configured
    github.serve(release_json(()))
    skopeo.registry[BACKEND] = dig("older-build")
    row = make_release()
    with pytest.raises(mirroring.Refused, match="tag_exists"):
        mirroring.run(row.pk)
    # guard: unscoped-ok: a test's setup (the file recorded by an earlier mirror differs from GitHub's now)
    Release.objects.filter(pk=row.pk).update(release_json_sha256="f" * 64)
    with pytest.raises(mirroring.Refused, match="release_json_changed"):
        mirroring.run(row.pk)
    with pytest.raises(mirroring.Refused, match="release_json_changed"):
        mirroring.run(row.pk)  # the same cause again: the same alert, seen twice
    alerts = sorted(open_alerts(mirroring.REFUSED_ALERT), key=lambda a: a.text)
    assert len(alerts) == 2 and {a.severity for a in alerts} == {"critical"}
    assert "release_json_changed" in alerts[0].text and "tag_exists" in alerts[1].text
    assert alerts[0].times_seen == 2 and alerts[1].times_seen == 1
    assert Alert.objects.filter(kind=mirroring.REFUSED_ALERT).count() == 2


def _now():
    from django.utils import timezone

    return timezone.now()


@pytest.mark.parametrize(
    "stderr",
    [
        b"reading manifest: manifest unknown",
        b"name unknown: repository name not known to registry",
        b"reading manifest latest in reg/edtech/new: repository name not known to registry",  # skopeo 1.18, BUG-5
    ],
)
def test_a_target_the_registry_never_stored_reads_as_absent(stderr):
    assert mirror._ABSENT.search(stderr)


def test_a_real_read_failure_is_not_absent():
    assert not mirror._ABSENT.search(b"unauthorized: authentication required")
