"""Helpers for the deploy engine's tests. SSH is faked (tests/remote's autouse ``fake`` replaces remote.transport) and
the registry's login check is faked (tests/remote's ``fake_zot``): no test opens a connection. Neutral names only."""

from __future__ import annotations

import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.core.cache import cache
from django.utils import timezone

from audit.models import AuditEvent
from deployments import services
from deployments.models import Deployment
from fleet.models import Client
from monitoring.models import BackupRun, ServerHealth
from releases.models import ReleaseImage
from remote import deploy_jobs, registry, transport
from tests.fleet.conftest import make_client, make_release
from tests.rbac.conftest import owner, sign_in  # noqa: F401
from tests.remote.conftest import add_key, fake, ready_server, ssh_kek  # noqa: F401  (fixtures)
from tests.remote.test_registry import fake_zot, zot_dir  # noqa: F401  (fixtures)

clock = __import__("tests.accounts.conftest", fromlist=["clock"]).clock  # the shared fixture
PERMS = {"deploy.uat": "all", "clients.view": "all", "servers.view": "all"}


def line(step, status="ok", exit_code=0, **extra) -> str:
    return json.dumps({"step": step, "status": status, "exit_code": exit_code, "duration_ms": 5,
                       "output": "app=/opt/edtech/x", **extra})  # fmt: skip


def result(status, exit_code, version="v1.1.0", previous="v1.0.0", **extra) -> str:
    return json.dumps({"step": "result", "status": status, "version": version, "previous": previous,
                       "exit_code": exit_code, "dry_run": status == "dry-run", "output": "done", **extra})  # fmt: skip


DRY_OK = [line("preflight"), line("images", "planned"), line("migrate", "planned"), result("dry-run", 0)]
RUN_OK = [line("preflight"), line("backup"), line("switch"), line("verify"), line("prune"), result("deployed", 0)]


@pytest.fixture(autouse=True)
def sent(monkeypatch):
    """The ssh-worker's tasks are sent by name; here they are recorded, and the tests run them themselves."""
    calls = []
    monkeypatch.setattr(services, "_send", lambda name, pk: calls.append((name, str(pk))))
    return calls


@pytest.fixture(autouse=True)
def unthrottled(monkeypatch):
    from tests.rbac.conftest import Actor

    original = Actor.step_up

    def step_up(self, clock, purpose):
        cache.clear()
        original(self, clock, purpose)

    monkeypatch.setattr(Actor, "step_up", step_up)


@pytest.fixture
def seen(monkeypatch):
    """Records the passwords set_password hands out (to check revoke afterwards; the test's memory only)."""
    passwords = []
    original = registry.set_password

    def recording(slug):
        password = original(slug)
        passwords.append(password)
        return password

    monkeypatch.setattr(registry, "set_password", recording)
    return passwords


def mirrored(release, client):
    ReleaseImage.objects.get_or_create(release=release, app="backend", repository="edtech/edtech-backend",
                                       defaults={"digest": "sha256:" + "a" * 64})  # fmt: skip
    for app in ("frontend", "dashboard"):
        repository = f"edtech/edtech-{app}-{client.slug}"
        ReleaseImage.objects.create(release=release, app=app, client=client, repository=repository,
                                    digest="sha256:" + "b" * 64)  # fmt: skip


@pytest.fixture
def world(db, request):
    """An internal (staging) client with a ready server running v1.0.0, a fresh backup, and v1.1.0 mirrored."""
    for name in ("ssh_kek", "fake_zot"):
        request.getfixturevalue(name)
    now = timezone.now()
    old = make_release("v1.0.0", mirror_state="mirrored")
    release = make_release("v1.1.0", mirror_state="mirrored")
    client = make_client(kind=Client.Kind.INTERNAL, slug="client-a", domain="client-a.example.com")
    server = ready_server(client=client, installed_release=old, installed_recorded_at=now)
    add_key(server)
    mirrored(release, client)
    ServerHealth.objects.create(server=server, first_report_at=now - timedelta(days=3))
    BackupRun.objects.create(server=server, kind="nightly", stamp=now - timedelta(hours=2), ok=True, reported_at=now)
    return SimpleNamespace(client=client, server=server, release=release, old=old)


@pytest.fixture
def deployer(db, clock):
    return sign_in(clock, "deployer@example.test", PERMS)


def ask(actor, clock, world, *, servers=None, release=None, step_up=True):
    if step_up:
        actor.step_up(clock, "deploy.request")
    body = {"release": str((release or world.release).pk), "servers": [str(s.pk) for s in servers or [world.server]],
            "reason": "monthly update"}  # fmt: skip
    return actor.send("post", f"/api/clients/{world.client.pk}/deployments/", body)


def dry(ssh, deployment, lines=None, exit_status=0, lost=False):
    ssh.outcome = transport.Outcome(None if lost else exit_status, DRY_OK if lines is None else lines, lost, 5)
    deploy_jobs.dry_run(str(deployment.pk))
    return Deployment.objects.get(pk=deployment.pk)


def confirm(actor, clock, deployment, slug="client-a"):
    actor.step_up(clock, "deploy.confirm")
    return actor.send("post", f"/api/deployments/{deployment.pk}/confirm/", {"confirm": slug})


def to_queued(actor, clock, ssh, world) -> Deployment:
    response = ask(actor, clock, world)
    assert response.status_code == 202, response.content
    row = dry(ssh, Deployment.objects.get(pk=response.json()["deployments"][0]["id"]))
    assert confirm(actor, clock, row).status_code == 200
    assert actor.send("post", f"/api/deployments/{row.pk}/run/").status_code == 202
    return Deployment.objects.get(pk=row.pk)


def run(ssh, deployment, lines=None, exit_status=0, lost=False) -> Deployment:
    ssh.outcome = transport.Outcome(None if lost else exit_status, RUN_OK if lines is None else lines, lost, 5)
    deploy_jobs.run(str(deployment.pk))
    return Deployment.objects.get(pk=deployment.pk)


def events(action: str) -> list[AuditEvent]:
    return list(AuditEvent.objects.filter(action=action).order_by("seq"))
