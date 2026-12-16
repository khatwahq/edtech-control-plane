"""``remote.rotate_features`` (GAP 7; platform FEATURES_INSTALL.md "Key rotation"): ``features rotate`` with a Mac
rotation and its paired file on one stdin, with the network faked (``conftest.fake``). The literal command, the two
byte strings from the database verbatim with no separator, the server's own client only, the file the rotation's pair,
the installer's framing checked before any connection, and one audit event per call (never stdin). Test-only bytes."""

from __future__ import annotations

import hashlib
import json
from datetime import timedelta

import pytest
from django.utils import timezone

from audit.models import AuditEvent
from features.models import MacRotation
from fleet import services as fleet
from remote import services as remote
from remote import transport
from tests.accounts.conftest import make_user

from .conftest import add_key, make_client, ready_server
from .test_install_features import make_file

pytestmark = pytest.mark.django_db
ROTATION = b'{\n  "format": "edtech-features-rotation/1",\n  "payload": "test-only-r",\n  "signature": "test-only"\n}\n'
PAIRED = b'{\n  "format": "edtech-features/1",\n  "payload": "test-only-f",\n  "signature": "test-only"\n}\n'


def make_rotation(client, file, content=ROTATION) -> MacRotation:
    now = timezone.now()
    return MacRotation.objects.create(  # guard: unscoped-ok: test setup
        client=client, request=file.request, uploaded_by=make_user(f"u{file.version}@example.test")[0],
        old_fingerprint="sha256:" + "a" * 64, new_fingerprint="sha256:" + "b" * 64, issued_at=now, not_before=now,
        expires_at=now + timedelta(days=6), content=content, sha256=hashlib.sha256(content).hexdigest(), state="signed",
    )  # fmt: skip


@pytest.fixture
def target(ssh_kek):
    server = ready_server()
    add_key(server)
    file = make_file(server.client, content=PAIRED)
    return server, file, make_rotation(server.client, file)


def _events():
    fleet.chain_ssh_events()
    return list(AuditEvent.objects.filter(action="remote.command_run").order_by("seq"))


def test_it_sends_the_literal_command_and_both_files_verbatim_on_one_stdin(target, fake):
    server, file, rotation = target
    fake.outcome = transport.Outcome(0, [json.dumps({"step": "features", "kind": "rotation"})], False, 7)
    result = remote.rotate_features(server.pk, rotation.pk, file.pk)
    assert result.exit_status == 0
    (call,) = fake.calls
    assert call["command"] == "features rotate" and call["username"] == "edtech-ops"
    assert call["stdin"] == ROTATION + PAIRED
    (event,) = _events()
    assert event.details == {"command": "rotate_features", "version": str(file.version), "exit_status": 0,
                             "lost": False, "duration_ms": 7}  # fmt: skip
    assert "test-only" not in json.dumps([row.details for row in AuditEvent.objects.all()])


def test_another_clients_rotation_is_refused_before_any_connection(target, fake):
    server, _, _ = target
    other = make_client(slug="client-b", domain="client-b.example.com")
    file = make_file(other, content=PAIRED, version=1_800_000_005)
    with pytest.raises(remote.RemoteRefused) as caught:
        remote.rotate_features(server.pk, make_rotation(other, file, ROTATION.replace(b"-r", b"-b")).pk, file.pk)
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert caught.value.code == "file_not_for_server" and fake.calls == []
    assert _events()[0].details["refusal"] == "file_not_for_server"


def test_a_file_that_is_not_the_rotations_pair_is_refused(target, fake):
    server, _, rotation = target
    other_file = make_file(server.client, content=PAIRED, version=1_800_000_006)
    with pytest.raises(remote.RemoteRefused) as caught:
        remote.rotate_features(server.pk, rotation.pk, other_file.pk)
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert caught.value.code == "file_not_the_pair" and fake.calls == []


def test_a_rotation_without_the_installers_framing_is_never_sent(target, fake):
    server, file, rotation = target
    MacRotation.objects.filter(pk=rotation.pk).update(content=ROTATION.rstrip(b"\n"))
    with pytest.raises(remote.RemoteRefused) as caught:
        remote.rotate_features(server.pk, rotation.pk, file.pk)
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert caught.value.code == "rotation_framing" and fake.calls == []


def test_outside_the_ssh_worker_it_is_refused(target, fake, settings):
    server, file, rotation = target
    settings.SSH_KEK = ""
    with pytest.raises(remote.RemoteRefused) as caught:
        remote.rotate_features(server.pk, rotation.pk, file.pk)
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert caught.value.code == "not_ssh_worker" and fake.calls == []
