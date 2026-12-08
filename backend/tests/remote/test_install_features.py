"""``remote.install_features`` (PR 3h; design/phase-3.md §3.6): ``features install`` with the signed file on stdin,
with the network faked (``conftest.fake``). The literal command, the bytes from the database on stdin and nowhere else,
the same channel checks as a deploy, the file belonging to the server's client, and one audit event per call."""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import timedelta

import pytest
from django.utils import timezone

from audit.models import AuditEvent
from features.models import FeatureFile, SigningRequest
from fleet import services as fleet
from fleet.models import Server
from remote import services as remote
from remote import transport

from .conftest import add_key, make_client, ready_server

pytestmark = pytest.mark.django_db
CONTENT = b'{\n  "format": "edtech-features/1",\n  "payload": "test-only",\n  "signature": "test-only"\n}\n'


def make_file(client, content=CONTENT, version=1_800_000_000) -> FeatureFile:
    request = SigningRequest.objects.create(client=client, kind="renewal", state="signed")  # guard: unscoped-ok: test
    now = timezone.now()
    return FeatureFile.objects.create(  # guard: unscoped-ok: test setup
        client=client, version=version, issued_at=now, expires_at=now + timedelta(days=30), enabled=["a"],
        request=request, content=content, sha256=hashlib.sha256(content).hexdigest(), signer_fingerprint="x",
    )  # fmt: skip


@pytest.fixture
def target(ssh_kek):
    server = ready_server()
    add_key(server)
    return server, make_file(server.client)


def _events():
    fleet.chain_ssh_events()
    return list(AuditEvent.objects.filter(action="remote.command_run").order_by("seq"))


def test_it_sends_the_literal_command_and_the_file_on_stdin(target, fake, caplog):
    caplog.set_level(logging.DEBUG)
    server, file = target
    fake.outcome = transport.Outcome(0, [json.dumps({"step": "features", "status": "installed"})], False, 7)
    result = remote.install_features(server.pk, file.pk)
    assert result.exit_status == 0
    (call,) = fake.calls
    assert call["command"] == "features install" and call["username"] == "edtech-ops"
    assert call["stdin"] in (CONTENT,)
    (event,) = _events()
    assert event.details == {"command": "install_features", "version": str(file.version), "exit_status": 0,
                             "lost": False, "duration_ms": 7}  # fmt: skip
    stored = json.dumps([row.details for row in AuditEvent.objects.all()])
    assert "test-only" not in stored and "test-only" not in caplog.text


def test_a_file_of_another_client_is_refused_before_any_connection(target, fake):
    server, _ = target
    other = make_file(make_client(slug="client-b", domain="client-b.example.com"))
    with pytest.raises(remote.RemoteRefused) as caught:
        remote.install_features(server.pk, other.pk)
    assert caught.value.code in ("file_not_for_server",) and fake.calls == []
    assert _events()[0].details["refusal"] == "file_not_for_server"


def test_a_file_over_the_platforms_limit_is_refused(target, fake):
    server, _ = target
    big = make_file(server.client, content=b"x" * 65_537, version=1_800_000_001)
    with pytest.raises(remote.RemoteRefused) as caught:
        remote.install_features(server.pk, big.pk)
    assert caught.value.code in ("file_too_large",) and fake.calls == []


def test_an_unknown_file_is_refused(target, fake):
    import uuid

    server, _ = target
    with pytest.raises(remote.RemoteRefused) as caught:
        remote.install_features(server.pk, uuid.uuid4())
    assert caught.value.code in ("file_not_found",) and fake.calls == []


@pytest.mark.parametrize(
    ("change", "code"),
    [({"host_hold_until": "soon"}, "host_hold"), ({"ssh_host_key_fingerprint": ""}, "host_key_unknown"),
     ({"status": "decommissioned"}, "server_archived")],
)  # fmt: skip
def test_the_channel_checks_of_a_deploy_apply(target, fake, change, code):
    server, file = target
    if change.get("host_hold_until") == "soon":
        change = {"host_hold_until": timezone.now() + timedelta(minutes=30)}
    Server.objects.filter(pk=server.pk).update(**change)
    with pytest.raises(remote.RemoteRefused) as caught:
        remote.install_features(server.pk, file.pk)
    assert caught.value.code in (code,) and fake.calls == []


def test_outside_the_ssh_worker_it_is_refused(fake, settings, db):
    server = ready_server()
    file = make_file(server.client)
    settings.SSH_KEK = ""
    with pytest.raises(remote.RemoteRefused) as caught:
        remote.install_features(server.pk, file.pk)
    assert caught.value.code in ("not_ssh_worker",) and fake.calls == []


def test_a_lost_session_is_returned_as_lost(target, fake):
    server, file = target
    fake.outcome = transport.Outcome(None, [], True, 120_000)
    result = remote.install_features(server.pk, file.pk)
    assert result.lost and result.exit_status is None and len(fake.calls) == 1
