"""The server access list (owner decision O4; fleet.access_keys): people's PUBLIC keys. The keys here are made of
fixed bytes: nobody holds a private half."""

import base64
import struct

import pytest
from django.core import mail

from audit import services as audit
from audit.models import AuditEvent
from fleet import access_keys
from fleet.exceptions import Invalid
from fleet.models import AccessKey, AccessKeyPlacement
from rbac import catalog
from tests.accounts.conftest import make_user
from tests.rbac.conftest import sign_in

from .conftest import make_server

pytestmark = pytest.mark.django_db
URL = "/api/server-access/"


def line(kind: str, *parts: bytes) -> str:
    fields = (kind.encode(), *parts)
    return f"{kind} {base64.b64encode(b''.join(struct.pack('>I', len(p)) + p for p in fields)).decode()}"


def ed(byte: bytes = b"k") -> str:
    return line("ssh-ed25519", byte * 32)


def rsa(bits: int) -> str:
    return line("ssh-rsa", b"\x01\x00\x01", b"\x00" + (1 << (bits - 1)).to_bytes(bits // 8, "big"))


@pytest.fixture
def boss(clock):
    return sign_in(clock, "access@example.test", {access_keys.PERMISSION: "all"})


def add(actor, clock, *, name="Sara", key=None, step_up=True):
    if step_up:
        actor.step_up(clock, access_keys.PURPOSE)
    return actor.send("post", URL, {"name": name, "public_key": key or ed()})


# --- what is a key ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        ed(), rsa(3072), rsa(4096), line("ecdsa-sha2-nistp256", b"nistp256", b"\x04" + b"x" * 64),
        line("ecdsa-sha2-nistp521", b"nistp521", b"\x04" + b"x" * 132),
    ],
)  # fmt: skip
def test_the_platforms_key_types_are_read_and_the_comment_is_dropped(text):
    parsed = access_keys.parse(f"  {text} sara@laptop work\n")
    assert parsed.line == text and parsed.kind == text.split()[0] and parsed.fingerprint.startswith("SHA256:")


@pytest.mark.parametrize(
    ("text", "code"),
    [
        ("", "not_a_public_key"),
        ("hello", "not_a_public_key"),
        ("ssh-ed25519", "not_a_public_key"),
        ("ssh-ed25519 AAAA", "not_a_public_key"),
        (ed()[:-4], "not_a_public_key"),
        (ed() + "\n" + ed(b"m"), "not_a_public_key"),
        ('command="id" ' + ed(), "not_a_public_key"),
        (ed().replace("ssh-ed25519", "ssh-rsa"), "not_a_public_key"),
        (line("ssh-ed25519", b"k" * 31), "not_a_public_key"),
        (line("ssh-ed25519", b"k" * 32, b"more"), "not_a_public_key"),
        (line("ecdsa-sha2-nistp256", b"nistp384", b"\x04" + b"x" * 64), "not_a_public_key"),
        (ed() + " سارة", "not_a_public_key"),
        (rsa(2048), "weak_key"),
        (line("sk-ssh-ed25519@openssh.com", b"k" * 32, b"ssh:"), "key_type"),
        (line("ssh-dss", b"p"), "key_type"),
        ("-----BEGIN OPENSSH PRIVATE KEY-----", "private_key"),
    ],
)
def test_anything_else_is_refused_with_its_reason(text, code):
    with pytest.raises(Invalid) as refused:
        access_keys.parse(text)
    assert refused.value.code in (code,)


# --- the list --------------------------------------------------------------------------------------------------------


def test_add_list_and_remove(boss, clock, django_capture_on_commit_callbacks):
    owner, _secret = make_user("owner-told@example.test", owner=True)
    with django_capture_on_commit_callbacks(execute=True):
        response = add(boss, clock, key=ed() + " sara@laptop")
    assert response.status_code == 201, response.content
    row = response.json()
    assert (row["name"], row["type"], row["servers"], row["removed_at"]) == ("Sara", "ssh-ed25519", [], None)
    assert boss.get(URL).json() == {"keys": [row], "removed": []}
    assert any(owner.email in message.to and "Sara" in message.subject for message in mail.outbox)

    server = make_server(label="srv-access")
    access_keys.record_placements(server.pk, [row["id"]])
    access_keys.record_placements(server.pk, [row["id"]])  # a second run
    assert AccessKeyPlacement.objects.count() == 1  # guard: unscoped-ok: test
    placed = [{"id": str(server.pk), "label": "srv-access"}]
    assert boss.get(URL).json()["keys"][0]["servers"] == placed

    boss.step_up(clock, access_keys.PURPOSE)
    gone = boss.send("post", f"{URL}{row['id']}/remove/", {})
    assert gone.status_code == 200 and gone.json()["servers"] == placed and gone.json()["removed_at"]
    listed = boss.get(URL).json()
    assert listed["keys"] == [] and listed["removed"][0]["servers"] == placed  # it still stands there
    assert not access_keys.any_listed() and access_keys.listed_lines() == []
    assert AccessKey.objects.count() == 1  # guard: unscoped-ok: test
    assert boss.send("post", f"{URL}{row['id']}/remove/", {}).status_code == 404

    kinds = ("server_access.added", "server_access.removed")
    events = AuditEvent.objects.filter(action__in=kinds, outcome=audit.SUCCESS).order_by("seq")
    details = [event.details for event in events]
    assert [d["servers"] for d in details] == [0, 1] and "Sara" not in str(details)


def test_a_key_removed_can_be_listed_again_but_never_twice(boss, clock):
    first = add(boss, clock).json()
    twice = add(boss, clock, name="Somebody else")
    assert twice.status_code == 409 and twice.json()["code"] == "already_listed"
    boss.step_up(clock, access_keys.PURPOSE)
    assert boss.send("post", f"{URL}{first['id']}/remove/", {}).status_code == 200
    assert add(boss, clock).status_code == 201


def test_the_recovery_key_and_a_private_key_are_refused_and_not_kept(boss, clock, settings):
    settings.ENV_BACKUP_RECIPIENT = ed(b"r") + " recovery"
    refused = add(boss, clock, key=ed(b"r"), step_up=False)
    assert refused.status_code == 400 and refused.json()["code"] == "recovery_key"
    refused = add(boss, clock, key="-----BEGIN OPENSSH PRIVATE KEY-----\nAAAA\n", step_up=False)
    assert refused.status_code == 400 and refused.json()["code"] == "private_key"
    assert "AAAA" not in refused.content.decode()
    assert not AccessKey.objects.exists()  # guard: unscoped-ok: test


def test_every_change_needs_the_permission_and_a_step_up(boss, clock):
    assert catalog.get(access_keys.PERMISSION).dangerous
    refused = add(boss, clock, step_up=False)
    assert refused.status_code == 403 and refused.json()["purpose"] == access_keys.PURPOSE
    row = add(boss, clock).json()
    refused = boss.send("post", f"{URL}{row['id']}/remove/", {})
    assert refused.status_code == 403 and refused.json()["purpose"] == access_keys.PURPOSE
    other = sign_in(clock, "servers-only@example.test", {"servers.manage": "all", "servers.set_host_key": "all"})
    assert other.get(URL).status_code == 403
    assert other.send("post", URL, {"name": "X", "public_key": ed(b"x")}).status_code == 403
    assert other.send("post", f"{URL}{row['id']}/remove/", {}).status_code == 403
