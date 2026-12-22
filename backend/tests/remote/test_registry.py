"""The registry writer (remote.registry) and its login check (remote.zot), decision 34, design/registry.md §2-§3.

Zot is faked: ``zot.login`` is replaced by a fake that checks the password against the htpasswd file the writer wrote
(as Zot does), so no test opens a connection. The real Zot checks are tests/registry_it (deploy/zot/check.sh).
Test data uses invented slugs only."""

from __future__ import annotations

import fcntl
import http.client
import inspect
import json
import logging
import os
import stat
from pathlib import Path

import bcrypt
import pytest
from django.apps import apps
from django.db import connection

from config.celery import app as celery_app
from fleet.models import Client, Server, SshEvent
from fleet.validators import RESERVED_SLUGS
from remote import registry, services, tasks, zot
from tests.fleet.conftest import make_client, make_release, make_server

REPO = Path(__file__).resolve().parents[3]
BASE = REPO / "deploy" / "zot" / "config.json"


class FakeZot:
    """Answers like Zot's /v2/: 200 when the password matches the account's current hash in htpasswd, 401 otherwise."""

    def __init__(self, directory: Path):
        self.directory = directory
        self.calls = 0
        self.down = False
        self.stale = False  # keeps answering with the hashes it read first (a Zot that never reloads)
        self.seen: dict[str, str] | None = None

    def login(self, username: str, password: bytes) -> bool:
        self.calls += 1
        if self.down:
            raise zot.ZotUnavailable("unreachable")
        entries = registry._read_htpasswd(self.directory)
        if self.stale:
            self.seen = self.seen if self.seen is not None else entries
            entries = self.seen
        digest = entries.get(username)
        return bool(digest) and bcrypt.checkpw(password, digest.encode())


@pytest.fixture
def zot_dir(tmp_path, settings, ssh_kek):
    directory = tmp_path / "zot-auth"
    directory.mkdir()
    settings.REGISTRY_AUTH_DIR = str(directory)
    settings.REGISTRY_INTERNAL_URL = "http://zot:5000"
    settings.REGISTRY_BASE_CONFIG = str(BASE)
    return directory


@pytest.fixture
def fake_zot(zot_dir, monkeypatch):
    fake = FakeZot(zot_dir)
    monkeypatch.setattr(zot, "login", fake.login)
    monkeypatch.setattr(registry, "LOGIN_WAIT", 0.3)
    monkeypatch.setattr(registry, "LOGIN_POLL", 0.01)
    return fake


def _generated(zot_dir: Path) -> dict:
    return json.loads((zot_dir / "config.json").read_text())


# --- refused before any file is touched ------------------------------------------------------------------------------


@pytest.mark.django_db
def test_every_call_is_refused_outside_the_ssh_worker(settings, tmp_path):
    settings.SSH_KEK = ""
    settings.REGISTRY_AUTH_DIR = str(tmp_path)
    settings.REGISTRY_INTERNAL_URL = "http://zot:5000"
    for call in (lambda: registry.set_password("client-a"), lambda: registry.revoke("client-a"), registry.sweep,
                 registry.sync_access):  # fmt: skip
        with pytest.raises(registry.RegistryRefused) as refused:
            call()
        assert refused.value.code in ("not_ssh_worker",)
    assert list(tmp_path.iterdir()) == []
    assert registry.configured() is False


@pytest.mark.django_db
def test_not_configured_and_missing_directory_are_refused(settings, ssh_kek, tmp_path):
    settings.REGISTRY_AUTH_DIR = ""
    with pytest.raises(registry.RegistryRefused) as refused:
        registry.sweep()
    assert refused.value.code in ("not_configured",)
    settings.REGISTRY_AUTH_DIR = str(tmp_path / "missing")
    with pytest.raises(registry.RegistryRefused) as refused:
        registry.sweep()
    assert refused.value.code in ("auth_dir_missing",)
    settings.REGISTRY_AUTH_DIR = str(tmp_path)
    settings.REGISTRY_INTERNAL_URL = ""
    assert registry.configured() is False


@pytest.mark.django_db
@pytest.mark.parametrize("slug", sorted(RESERVED_SLUGS))
def test_the_writer_refuses_every_reserved_name(fake_zot, zot_dir, slug):
    Client.objects.create(name="Row written around the API", slug=slug)  # whatever the database holds
    with pytest.raises(registry.RegistryRefused) as refused:
        registry.set_password(slug)
    assert refused.value.code in ("reserved_slug",)
    with pytest.raises(registry.RegistryRefused):
        registry.revoke(slug)
    assert not (zot_dir / "htpasswd").exists()
    registry.sync_access()
    repositories = _generated(zot_dir)["http"]["accessControl"]["repositories"]
    assert not any(slug in name.split("-", 2)[-1:] for name in repositories if name.endswith(f"-{slug}"))
    assert slug not in registry._read_htpasswd(zot_dir)


@pytest.mark.django_db
@pytest.mark.parametrize("slug", ["", "Client-A", "client_a", "a:b", "client-a\n", "x" * 64, None, b"client-a"])
def test_the_writer_refuses_a_malformed_slug(fake_zot, slug):
    with pytest.raises(registry.RegistryRefused) as refused:
        registry.set_password(slug)
    assert refused.value.code in ("invalid_slug",)


@pytest.mark.django_db
def test_set_password_refuses_an_unknown_or_archived_client(fake_zot, zot_dir):
    with pytest.raises(registry.RegistryRefused) as refused:
        registry.set_password("client-unknown")
    assert refused.value.code in ("client_not_found",)
    make_client(slug="client-old", status=Client.Status.ARCHIVED)
    with pytest.raises(registry.RegistryRefused) as refused:
        registry.set_password("client-old")
    assert refused.value.code in ("client_not_found",)
    assert not (zot_dir / "htpasswd").exists()


# --- the per-deploy password -----------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_set_password_writes_a_bcrypt_hash_and_returns_the_password_once_zot_accepts_it(fake_zot, zot_dir):
    make_client(slug="client-a")
    password = registry.set_password("client-a")
    assert isinstance(password, bytes) and len(password) == 43
    assert services._token(password) in (password,)  # what remote.services.deploy accepts as the frame's token line
    digest = registry._read_htpasswd(zot_dir)["client-a"]
    assert digest.startswith("$2b$06$") and bcrypt.checkpw(password, digest.encode())
    assert password.decode() not in (zot_dir / "htpasswd").read_text()
    assert set(registry._read_ages(zot_dir)) == {"client-a"}
    mode = stat.S_IMODE(os.stat(zot_dir / "htpasswd").st_mode)
    assert mode == 0o644  # Zot (another user) reads it; it holds hashes only
    assert sorted(p.name for p in zot_dir.iterdir()) == [".lock", "htpasswd", "password-ages.json"]  # no temp left
    assert registry.set_password("client-a") not in (password,)  # a new one per deploy


@pytest.mark.django_db
def test_set_password_keeps_every_other_line_untouched(fake_zot, zot_dir):
    make_client(slug="client-a")
    mirror_hash = bcrypt.hashpw(b"mirror-test-only-value", bcrypt.gensalt(4)).decode()
    (zot_dir / "htpasswd").write_text(f"mirror:{mirror_hash}\nclient-b:$2b$04$other\n")
    registry.set_password("client-a")
    entries = registry._read_htpasswd(zot_dir)
    assert entries["mirror"] == mirror_hash and entries["client-b"] == "$2b$04$other"


@pytest.mark.django_db
def test_a_password_zot_never_accepts_is_revoked_and_refused(fake_zot, zot_dir):
    make_client(slug="client-a")
    fake_zot.down = True
    with pytest.raises(registry.RegistryRefused) as refused:
        registry.set_password("client-a")
    assert refused.value.code in ("login_not_ready",)
    assert fake_zot.calls > 1  # bounded retries
    assert registry._read_ages(zot_dir) == {}
    assert registry._read_htpasswd(zot_dir)["client-a"].startswith("$2b$")  # a discarded hash, not the given one


@pytest.mark.django_db
def test_revoke_replaces_the_hash_and_checks_the_old_password_fails(fake_zot, zot_dir):
    make_client(slug="client-a")
    password = registry.set_password("client-a")
    before = registry._read_htpasswd(zot_dir)["client-a"]
    registry.revoke("client-a", password)
    after = registry._read_htpasswd(zot_dir)["client-a"]
    assert after != before and not bcrypt.checkpw(password, after.encode())
    assert registry._read_ages(zot_dir) == {}
    assert fake_zot.login("client-a", password) is False


@pytest.mark.django_db
def test_a_revoke_zot_does_not_apply_is_reported(fake_zot, zot_dir):
    make_client(slug="client-a")
    password = registry.set_password("client-a")
    fake_zot.stale = True
    fake_zot.seen = registry._read_htpasswd(zot_dir)
    with pytest.raises(registry.RegistryRefused) as refused:
        registry.revoke("client-a", password)
    assert refused.value.code in ("revoke_not_confirmed",)
    assert not bcrypt.checkpw(password, registry._read_htpasswd(zot_dir)["client-a"].encode())  # the file is revoked


@pytest.mark.django_db
def test_revoke_without_a_password_and_for_an_archived_client(fake_zot, zot_dir):
    client = make_client(slug="client-a")
    password = registry.set_password("client-a")
    client.status = Client.Status.ARCHIVED
    client.save(update_fields=["status"])
    registry.revoke("client-a")  # a deploy that was running when its client was archived still ends its password
    assert fake_zot.login("client-a", password) is False


@pytest.mark.django_db
def test_the_sweep_revokes_passwords_past_the_deadline_only(fake_zot, zot_dir):
    make_client(slug="client-a")
    make_client(slug="client-b")
    old = registry.set_password("client-a")
    fresh = registry.set_password("client-b")
    ages = registry._read_ages(zot_dir)
    ages["client-a"] -= registry.PASSWORD_MAX_AGE + 1
    ages["mirror"] = 0  # a reserved line is never swept
    registry._write_ages(zot_dir, ages)
    (zot_dir / "htpasswd").write_text((zot_dir / "htpasswd").read_text() + "mirror:$2b$04$keep\n")
    assert registry.sweep() == ["client-a"]
    assert fake_zot.login("client-a", old) is False and fake_zot.login("client-b", fresh) is True
    assert set(registry._read_ages(zot_dir)) == {"client-b"}
    assert registry._read_htpasswd(zot_dir)["mirror"] == "$2b$04$keep"
    assert registry.sweep() == []
    assert registry.PASSWORD_MAX_AGE in (25 * 60,)  # 2 x HEALTH_TIMEOUT (300 s) + 15 min, design/phase-3.md §5.2


@pytest.mark.django_db
def test_the_lock_is_exclusive(zot_dir):
    with registry._locked(zot_dir):
        fd = os.open(zot_dir / ".lock", os.O_RDWR)
        try:
            with pytest.raises(BlockingIOError):
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(fd)


def test_a_failed_write_leaves_the_old_file_and_no_temporary(tmp_path, monkeypatch):
    (tmp_path / "htpasswd").write_text("mirror:$2b$04$keep\n")

    def broken(*_args):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", broken)
    with pytest.raises(OSError):
        registry._write(tmp_path, "htpasswd", "nothing\n")
    assert [p.name for p in tmp_path.iterdir()] == ["htpasswd"]
    assert (tmp_path / "htpasswd").read_text() == "mirror:$2b$04$keep\n"


# --- the password goes nowhere but the caller -------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_the_password_is_never_logged_stored_or_an_ssh_event(fake_zot, zot_dir, caplog):
    caplog.set_level(logging.DEBUG)
    make_client(slug="client-a")
    password = registry.set_password("client-a")
    registry.sync_access()
    ages = registry._read_ages(zot_dir)
    ages["client-a"] -= registry.PASSWORD_MAX_AGE + 1
    registry._write_ages(zot_dir, ages)
    registry.sweep()
    registry.revoke("client-a", password)
    text = password.decode()
    assert caplog.records  # something was logged (the sweep, the sync), and none of it carries the password
    assert all(text not in record.getMessage() and text not in str(record.args) for record in caplog.records)
    assert SshEvent.objects.count() == 0  # guard: unscoped-ok: test
    with connection.cursor() as cursor:  # every table of every app: the password is in no row
        for model in apps.get_models():
            table = connection.ops.quote_name(model._meta.db_table)
            cursor.execute(f"SELECT * FROM {table}")  # noqa: S608 (table names from the models, not input)
            assert all(text not in repr(row) for row in cursor.fetchall()), model._meta.label
    for path in zot_dir.iterdir():
        assert text not in path.read_text(errors="replace"), path.name


def test_no_celery_task_takes_or_returns_a_password():
    for name in ("remote.tasks.registry_sweep", "remote.tasks.registry_sync"):
        task = celery_app.tasks[name]
        assert list(inspect.signature(task.run).parameters) == [], name  # no argument at all
        assert task.ignore_result is True
        assert inspect.signature(task.run).return_annotation in (None, "None")
    for name, task in celery_app.tasks.items():
        if name.startswith("celery."):
            continue
        parameters = inspect.signature(task.run).parameters
        assert not any("password" in p or "secret" in p for p in parameters), name
    assert "password" not in inspect.signature(registry.sweep).parameters  # the sweep never has one


def test_ssh_events_have_no_field_for_a_password():
    names = {field.name for field in SshEvent._meta.get_fields()}
    assert not any("password" in name or "stdin" in name for name in names)


# --- the generated access rules and retention ------------------------------------------------------------------------


@pytest.mark.django_db
def test_sync_writes_each_clients_three_repositories_and_nothing_else(fake_zot, zot_dir):
    make_client(slug="client-a")
    make_client(slug="client-b", status=Client.Status.SUSPENDED)
    make_client(slug="client-c", status=Client.Status.ARCHIVED)
    assert registry.sync_access() is True
    config = _generated(zot_dir)
    repositories = config["http"]["accessControl"]["repositories"]
    mirror = {"users": ["mirror"], "actions": ["read", "create"]}
    assert set(repositories) == {
        "**",
        "edtech/**",
        "edtech/edtech-backend",
        "edtech/edtech-frontend-client-a",
        "edtech/edtech-dashboard-client-a",
        "edtech/edtech-frontend-client-b",
        "edtech/edtech-dashboard-client-b",
    }
    both = {"users": ["client-a", "client-b"], "actions": ["read"]}
    assert repositories["edtech/edtech-backend"]["policies"] == [mirror, both]
    own = {"users": ["client-a"], "actions": ["read"]}
    assert repositories["edtech/edtech-frontend-client-a"]["policies"] == [mirror, own]
    assert repositories["**"]["policies"] == []
    for entry in repositories.values():
        assert entry["defaultPolicy"] == [] and entry["anonymousPolicy"] == []
    assert config["http"]["accessControl"]["adminPolicy"] == {"users": [], "actions": []}
    assert config["http"]["auth"]["htpasswd"]["path"] in ("/etc/zot/auth/htpasswd",)
    assert registry.sync_access() is False  # nothing changed: Zot is not made to reload


@pytest.mark.django_db
def test_archiving_a_client_removes_its_rules_and_its_account(fake_zot, zot_dir):
    client = make_client(slug="client-a")
    registry.set_password("client-a")
    (zot_dir / "htpasswd").write_text((zot_dir / "htpasswd").read_text() + "mirror:$2b$04$keep\n")
    registry.sync_access()
    client.status = Client.Status.ARCHIVED
    client.save(update_fields=["status"])
    assert registry.sync_access() is True
    assert not any("client-a" in name for name in _generated(zot_dir)["http"]["accessControl"]["repositories"])
    assert set(registry._read_htpasswd(zot_dir)) == {"mirror"}
    assert registry._read_ages(zot_dir) == {}


@pytest.mark.django_db
def test_retention_keeps_every_pinned_and_running_tag_before_the_last_five(fake_zot, zot_dir):
    client = make_client(slug="client-a", pinned_release=make_release("v1.2.3"))
    make_server(client=client, installed_release=make_release("v1.2.0"), installed_recorded_at="2026-12-01T00:00Z")
    make_server(
        client=client, installed_release=make_release("v0.9.0"), installed_recorded_at="2026-12-01T00:00Z",
        status=Server.Status.DECOMMISSIONED,
    )  # fmt: skip
    make_client(slug="client-b")
    registry.sync_access()
    policies = _generated(zot_dir)["storage"]["retention"]["policies"]
    by_repo = {policy["repositories"][0]: policy for policy in policies}
    base = {"mostRecentlyPushedCount": 5}
    for repo in ("edtech/edtech-backend", "edtech/edtech-frontend-client-a", "edtech/edtech-dashboard-client-a"):
        assert by_repo[repo]["keepTags"] == [{"patterns": [r"^v1\.2\.0$", r"^v1\.2\.3$"]}, base], repo
    assert "edtech/edtech-frontend-client-b" not in by_repo  # nothing pinned: the base policy applies
    assert policies[-1] == {
        "repositories": ["edtech/**"],
        "deleteReferrers": True,
        "deleteUntagged": True,
        "keepTags": [base],
    }  # fmt: skip  (last: Zot takes the first policy that matches a repository)


def _rebuild(release, client, number, state, **fields):
    """A rebuild row as the mirror records it (GAP 8b); its pair is made-up bytes (nothing here reads it)."""
    from django.utils import timezone

    from releases.models import ReleaseRebuild, rebuild_tag

    digest = "sha256:" + f"{number:064x}"
    extra = {
        "accepted": {"accepted_by": None, "accepted_at": timezone.now()},
        "superseded": {"superseded_at": timezone.now()},
    }
    row = ReleaseRebuild(
        release=release, client=client, slug=client.slug, number=number, tag=rebuild_tag(release.tag, number),
        old_frontend_digest=digest, old_dashboard_digest=digest, new_frontend_digest=digest,
        new_dashboard_digest=digest, base_sha256="a" * 64, release_json_sha256=f"{number:064x}",
        release_json=b"{}", release_json_sig=b"sig", state=state, **{**extra.get(state, {}), **fields},
    )  # fmt: skip
    return row


@pytest.mark.django_db
def test_retention_keeps_the_derived_tags_of_pending_and_accepted_rebuilds_in_the_clients_own_repositories(
    fake_zot, zot_dir
):
    from tests.accounts.conftest import make_user

    who = make_user("owner-retention@example.test", owner=True)[0]
    pinned = make_release("v1.2.3")
    client = make_client(slug="client-a", pinned_release=pinned)
    other = make_release("v1.1.0")  # not needed by the client: its rebuilds are not kept by name
    _rebuild(pinned, client, 1, "accepted", accepted_by=who).save()
    _rebuild(pinned, client, 2, "superseded").save()
    _rebuild(pinned, client, 3, "pending").save()
    _rebuild(other, client, 1, "pending").save()
    registry.sync_access()
    policies = _generated(zot_dir)["storage"]["retention"]["policies"]
    by_repo = {policy["repositories"][0]: policy for policy in policies}
    base = {"mostRecentlyPushedCount": 5}
    for repo in ("edtech/edtech-frontend-client-a", "edtech/edtech-dashboard-client-a"):
        assert by_repo[repo]["keepTags"] == [
            {"patterns": [r"^v1\.2\.3$", r"^v1\.2\.3\-r1$", r"^v1\.2\.3\-r3$"]},
            base,
        ], repo
    assert by_repo["edtech/edtech-backend"]["keepTags"] == [{"patterns": [r"^v1\.2\.3$"]}, base]


def test_render_never_allows_default_or_anonymous_access():
    base = json.loads(BASE.read_text())
    base["http"]["accessControl"]["repositories"]["**"]["anonymousPolicy"] = ["read"]
    base["http"]["accessControl"]["repositories"]["edtech/**"]["defaultPolicy"] = ["read"]
    rendered = registry.render(base, {"client-a": set()})
    for entry in rendered["http"]["accessControl"]["repositories"].values():
        assert entry["defaultPolicy"] == [] and entry["anonymousPolicy"] == []
    assert base["http"]["accessControl"]["repositories"]["**"]["anonymousPolicy"] == ["read"]  # input untouched


def test_render_refuses_a_base_config_without_the_mirror_entry():
    base = json.loads(BASE.read_text())
    del base["http"]["accessControl"]["repositories"]["edtech/**"]
    with pytest.raises(registry.RegistryRefused) as refused:
        registry.render(base, {})
    assert refused.value.code in ("base_config_invalid",)


@pytest.mark.django_db
def test_sync_refuses_an_unreadable_base_config(fake_zot, zot_dir, settings, tmp_path):
    settings.REGISTRY_BASE_CONFIG = str(tmp_path / "missing.json")
    with pytest.raises(registry.RegistryRefused) as refused:
        registry.sync_access()
    assert refused.value.code in ("base_config_invalid",)
    settings.REGISTRY_BASE_CONFIG = ""
    with pytest.raises(registry.RegistryRefused) as refused:
        registry.sync_access()
    assert refused.value.code in ("not_configured",)


# --- the tasks -------------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_the_tasks_do_nothing_where_the_registry_is_not_configured(monkeypatch, settings):
    settings.SSH_KEK = ""
    called = []
    monkeypatch.setattr(registry, "sweep", lambda: called.append("sweep"))
    monkeypatch.setattr(registry, "sync_access", lambda: called.append("sync"))
    tasks.registry_sweep()
    tasks.registry_sync()
    tasks._sync_on_start()
    assert called == []


@pytest.mark.django_db
def test_the_tasks_run_in_the_ssh_worker(fake_zot, monkeypatch):
    called = []
    monkeypatch.setattr(registry, "sweep", lambda: called.append("sweep"))
    monkeypatch.setattr(registry, "sync_access", lambda: called.append("sync"))
    tasks.registry_sweep()
    tasks.registry_sync()
    tasks._sync_on_start()
    assert called == ["sweep", "sync", "sync"]


@pytest.mark.django_db
def test_a_failed_sync_at_start_never_stops_the_worker(fake_zot, monkeypatch, caplog):
    def broken():
        raise registry.RegistryRefused("base_config_invalid")

    monkeypatch.setattr(registry, "sync_access", broken)
    tasks._sync_on_start()
    assert "RegistryRefused" in caplog.text


def test_the_registry_tasks_go_to_the_ssh_queue_and_beat_runs_them(settings):
    router = celery_app.amqp.router
    for name in ("remote.tasks.registry_sweep", "remote.tasks.registry_sync"):
        assert router.route({}, name)["queue"].name == "ssh"
    schedule = {entry["task"]: entry["schedule"] for entry in settings.CELERY_BEAT_SCHEDULE.values()}
    assert schedule["remote.tasks.registry_sweep"] == 60
    assert schedule["remote.tasks.registry_sync"] == 600


# --- the login check: internal addresses only, the status only ------------------------------------------------------


@pytest.mark.parametrize("url", ["http://zot:5000", "http://zot:5000/", "http://127.0.0.1:41234", "http://[::1]:5000"])
def test_the_login_check_accepts_internal_addresses(settings, url):
    settings.REGISTRY_INTERNAL_URL = url
    assert zot.endpoint()[1] in (5000, 41234)


@pytest.mark.parametrize(
    "url",
    [
        "https://zot:5000",
        "http://registry.example.test",
        "http://203.0.113.5:5000",
        "http://10.0.0.5:5000",
        "http://user:pw@zot:5000",
        "http://zot:5000/v2/",
        "http://zot:5000?x=1",
        "http://zot:notaport",
        "ftp://zot",
    ],
)
def test_the_login_check_refuses_anything_but_an_internal_address(settings, url):
    settings.REGISTRY_INTERNAL_URL = url
    with pytest.raises(zot.ZotUnavailable) as refused:
        zot.endpoint()
    assert refused.value.reason == "not_internal"


def test_the_login_check_needs_an_address(settings):
    settings.REGISTRY_INTERNAL_URL = ""
    with pytest.raises(zot.ZotUnavailable) as refused:
        zot.login("client-a", b"x" * 20)
    assert refused.value.reason == "not_configured"


class _FakeConnection:
    status = 200
    raises: Exception | None = None
    sent: list = []

    def __init__(self, host, port, timeout):
        self.host, self.port = host, port

    def request(self, method, path, headers):
        if self.raises is not None:
            raise self.raises
        _FakeConnection.sent.append((self.host, self.port, method, path, headers))

    def getresponse(self):
        return type("R", (), {"status": self.status})()

    def close(self):
        pass


@pytest.mark.parametrize(("status", "expected"), [(200, True), (401, False)])
def test_the_login_check_reads_the_status_only(settings, monkeypatch, status, expected):
    settings.REGISTRY_INTERNAL_URL = "http://zot:5000"
    monkeypatch.setattr(http.client, "HTTPConnection", _FakeConnection)
    monkeypatch.setattr(_FakeConnection, "status", status)
    monkeypatch.setattr(_FakeConnection, "sent", [])
    assert zot.login("client-a", b"p" * 20) is expected
    ((host, port, method, path, headers),) = _FakeConnection.sent
    assert (host, port, method, path) == ("zot", 5000, "GET", "/v2/")
    assert headers["Authorization"].startswith("Basic ")


@pytest.mark.parametrize(("status", "raises"), [(429, None), (500, None), (200, OSError("refused"))])
def test_the_login_check_reports_anything_else_without_the_password(settings, monkeypatch, status, raises):
    settings.REGISTRY_INTERNAL_URL = "http://zot:5000"
    monkeypatch.setattr(http.client, "HTTPConnection", _FakeConnection)
    monkeypatch.setattr(_FakeConnection, "status", status)
    monkeypatch.setattr(_FakeConnection, "raises", raises)
    with pytest.raises(zot.ZotUnavailable) as refused:
        zot.login("client-a", b"secret-value-for-test")
    assert "secret-value-for-test" not in repr(refused.value)
    assert refused.value.reason in ("status_429", "status_500", "unreachable")


# --- the mirror's htpasswd line (the mirror PR, decision 34) ---------------------------------------------------------


def _mirror_hash(password: bytes = b"mirror-test-password-not-real") -> str:
    return bcrypt.hashpw(password, bcrypt.gensalt(rounds=4)).decode()


@pytest.mark.django_db
def test_sync_sets_the_mirror_line_from_the_hash_in_the_env_and_restores_it_after_a_rebuild(
    fake_zot, zot_dir, monkeypatch
):
    make_client(slug="client-a")
    first = _mirror_hash()
    monkeypatch.setenv(registry.MIRROR_HASH_ENV, first)
    assert registry.sync_access() is True
    assert registry._read_htpasswd(zot_dir)["mirror"] == first
    password = registry.set_password("client-a")  # a client's line next to it is untouched by the next syncs
    client_line = registry._read_htpasswd(zot_dir)["client-a"]
    assert registry.sync_access() is False  # nothing changed: no write
    # a rebuild: zot-auth is empty again; the ssh-worker's sync at start writes the line back
    for path in zot_dir.iterdir():
        if path.name != ".lock":
            path.unlink()
    assert registry.sync_access() is True
    assert registry._read_htpasswd(zot_dir) == {"mirror": first}
    # a line someone changed is set back; a new hash in the env replaces the old one
    registry._write_htpasswd(zot_dir, {"mirror": _mirror_hash(b"another"), "client-a": client_line})
    assert registry.sync_access() is True
    assert registry._read_htpasswd(zot_dir) == {"mirror": first, "client-a": client_line}
    second = _mirror_hash(b"rotated-mirror-test-password")
    monkeypatch.setenv(registry.MIRROR_HASH_ENV, second)
    registry.sync_access()
    assert registry._read_htpasswd(zot_dir)["mirror"] == second
    assert bcrypt.checkpw(b"rotated-mirror-test-password", registry._read_htpasswd(zot_dir)["mirror"].encode())
    registry.revoke("client-a", password)


@pytest.mark.django_db
def test_the_worker_start_restores_the_mirror_line(fake_zot, zot_dir, monkeypatch):
    digest = _mirror_hash()
    monkeypatch.setenv(registry.MIRROR_HASH_ENV, digest)
    monkeypatch.setattr(registry, "configured", lambda: True)
    tasks._sync_on_start()
    # guard: not-a-secret: a test compares fake values and fixed codes
    assert registry._read_htpasswd(zot_dir)["mirror"] == digest


@pytest.mark.django_db
@pytest.mark.parametrize("value", ["", "not-a-bcrypt-hash", "$1$md5$crypt", "$2b$06$short"])
def test_an_unset_or_malformed_mirror_hash_leaves_the_line_as_it_is(fake_zot, zot_dir, monkeypatch, caplog, value):
    kept = _mirror_hash()
    registry._write_htpasswd(zot_dir, {"mirror": kept})
    monkeypatch.setenv(registry.MIRROR_HASH_ENV, value)
    caplog.set_level(logging.DEBUG)
    registry.sync_access()
    assert registry._read_htpasswd(zot_dir)["mirror"] == kept
    if value:
        assert any(registry.MIRROR_HASH_ENV in record.getMessage() for record in caplog.records)
        assert all(value not in record.getMessage() for record in caplog.records)


@pytest.mark.django_db
def test_the_mirror_hash_never_makes_a_client_account(fake_zot, zot_dir, monkeypatch):
    monkeypatch.setenv(registry.MIRROR_HASH_ENV, _mirror_hash())
    make_client(slug="client-a")
    registry.sync_access()
    config = _generated(zot_dir)
    for pattern, entry in config["http"]["accessControl"]["repositories"].items():
        for policy in entry["policies"]:
            if "mirror" in policy["users"]:
                assert policy["users"] == ["mirror"] and policy["actions"] == ["read", "create"], pattern
