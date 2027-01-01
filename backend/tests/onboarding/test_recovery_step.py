"""The wizard's "recovery key" step: the company's one key by its fingerprint, and the servers sealed to it."""

from __future__ import annotations

import base64
import hashlib
import uuid
from datetime import datetime, timedelta

import pytest
from django.utils import timezone

from deployments.models import EnvCopyFetch, ServerPrepare, ServerPrepareStage
from envbackup.models import SealedCopy
from envbackup.services import configured_tag
from releases.models import Release
from tests.accounts.conftest import clock  # noqa: F401  (the shared fixture)
from tests.envbackup.conftest import public_key
from tests.fleet.conftest import make_release, make_server
from tests.rbac.conftest import sign_in

from .conftest import detail_url, make_client, start

pytestmark = pytest.mark.django_db
ONBOARD = {"clients.onboard": "all", "clients.view": "all"}


@pytest.fixture(autouse=True)
def key(settings):
    settings.ENV_BACKUP_RECIPIENT = public_key()


def sealed(actor, server, **summary) -> ServerPrepareStage:
    release = Release.objects.first() or make_release("v1.4.2")  # guard: unscoped-ok: test
    prepare = ServerPrepare.objects.create(  # guard: unscoped-ok: test
        server=server, client=server.client, release=release, requested_by=actor.user, state="ok"
    )
    now = timezone.now()
    return ServerPrepareStage.objects.create(  # guard: unscoped-ok: test
        prepare=prepare, name="env", started_at=now, finished_at=now,
        summary={"status": "ok", "sealed_sha256": "b" * 64, "sealed_to": configured_tag(), **summary},
    )  # fmt: skip


def step(actor, draft) -> dict:
    body = actor.get(detail_url(draft)).json()
    return {name: body[name] for name in ("recovery_key", "recovery_servers")}


def test_the_key_is_the_companys_and_is_shown_as_ssh_keygen_shows_it(clock, settings):  # noqa: F811
    actor = sign_in(clock, "partner@example.test", ONBOARD)
    wire = base64.b64decode(public_key().split()[1])
    shown = "SHA256:" + base64.b64encode(hashlib.sha256(wire).digest()).decode().rstrip("=")
    for name in ("one", "two"):  # the same for every client, and nothing to do for whoever onboards it
        draft = start(actor, make_client(slug=name, name=name))
        assert step(actor, draft) == {"recovery_key": {"fingerprint": shown}, "recovery_servers": []}
        rows = actor.get(f"{detail_url(draft)}checks/").json()["results"]
        assert [row["status"] for row in rows if "recovery_key" in row.values()] == ["ok"]
    for value, invalid in (("not a key", True), ("", False), (" ", False)):  # a wrong key is not "not set yet"
        settings.ENV_BACKUP_RECIPIENT = value
        assert step(actor, draft) == {"recovery_key": None, "recovery_servers": []}
        assert actor.get(detail_url(draft)).json()["recovery_key_invalid"] is invalid


def test_each_server_says_when_it_was_sealed_and_stored(clock, settings):  # noqa: F811
    boss = sign_in(clock, "boss@example.test", owner=True)
    client = make_client()
    draft = start(boss, client)
    done, fresh, old = (make_server(label=label, client=client, status="planned") for label in ("a", "b", "c"))
    unsaid = make_server(label="d", client=client, status="planned")
    earlier = sealed(boss, unsaid)  # a step from before the panel kept the key's tag
    earlier.summary.pop("sealed_to")
    earlier.save()
    make_server(label="gone", client=client, status="decommissioned")
    stage = sealed(boss, done)
    sealed(boss, fresh, sealed_sha256="")  # no key was set when it was prepared
    sealed(boss, old, sealed_to="other")  # to a key that is not the company's any more
    copy = SealedCopy.objects.create(  # guard: unscoped-ok: test
        client=client, server=done, number=1, armored="x", sha256="c" * 64, size=1, recipient_tag=configured_tag(),
        uploaded_by=boss.user,
    )  # fmt: skip
    rows = {row["label"]: (row["sealed_at"], row["stored_at"]) for row in step(boss, draft)["recovery_servers"]}
    assert set(rows) == {"a", "b", "c", "d"} and rows["b"] == rows["c"] == rows["d"] == (None, None)
    said = {row["label"]: (row["status"], row["sealed_with"]) for row in step(boss, draft)["recovery_servers"]}
    held = {"a": "current", "b": None, "c": "older", "d": None}
    assert said == {name: ("planned", key) for name, key in held.items()}
    near = timedelta(seconds=1)
    at, stored = (datetime.fromisoformat(one) for one in rows["a"])
    assert abs(at - stage.finished_at) < near and abs(stored - copy.created_at) < near
    settings.ENV_BACKUP_RECIPIENT = public_key(b"n" * 32)  # a new company key: nothing is sealed to it yet
    rows = {row["label"]: row for row in step(boss, draft)["recovery_servers"]}
    assert {row["sealed_at"] or row["stored_at"] for row in rows.values()} == {None}
    assert {name: row["sealed_with"] for name, row in rows.items()} == {**held, "a": "older"}


def test_the_servers_are_for_who_may_see_servers(clock):  # noqa: F811
    boss = sign_in(clock, "boss@example.test", owner=True)
    client = make_client()
    draft = start(boss, client)
    sealed(boss, make_server(label="a", client=client, status="planned"))
    partner = sign_in(clock, "partner@example.test", ONBOARD)
    shown = step(partner, draft)
    assert shown["recovery_servers"] == [] and shown["recovery_key"]
    reader = sign_in(clock, "reader@example.test", {**ONBOARD, "servers.view": "all"})
    assert [row["label"] for row in step(reader, draft)["recovery_servers"]] == ["a"]


def test_a_server_that_was_another_clients_says_nothing_of_that_time(clock):  # noqa: F811
    boss = sign_in(clock, "boss@example.test", owner=True)
    before, now = make_client(slug="one", name="one"), make_client(slug="two", name="two")
    server = make_server(label="a", client=before, status="planned")
    sealed(boss, server)
    SealedCopy.objects.create(  # guard: unscoped-ok: test
        client=before, server=server, number=1, armored="x", sha256="c" * 64, size=1, recipient_tag=configured_tag(),
        uploaded_by=boss.user,
    )  # fmt: skip
    EnvCopyFetch.objects.create(  # guard: unscoped-ok: test
        server=server, client=before, request=uuid.uuid4(), state="failed", reason="config",
        asked_at=timezone.now(), failing_since=timezone.now(),
    )  # fmt: skip
    server.client = now
    server.save()
    (row,) = step(boss, start(boss, now))["recovery_servers"]
    assert [row[name] for name in ("sealed_at", "sealed_with", "stored_at", "fetch_problem")] == [None] * 4
