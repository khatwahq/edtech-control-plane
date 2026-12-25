"""GAP 7 (design/signer.md §6.4, §6.6): an Owner moves a client from the owner's Mac key to the panel's key by
uploading the rotation the Mac signed. The upload is verified before it is stored (the platform's rotation rules
against the stored ``external`` key, the new key the panel's ACTIVE key, this client, not expired, never stored before),
the permission is checked before the upload is read, the request takes a step-up, the signer holds it, verifies the
bytes again and signs the paired file (every released module) with the active key. ``mac-retired`` is refused while a
client may still trust only the Mac key.

Test-only keys: the Mac key and the panel's key are generated in the test run (never committed), or derived from the
platform's public test vector's documented seeds (tests/features/test_rotation_vector.py). No file reaches a server.
Neutral names only."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from audit.models import AuditEvent
from deployments.models import FeatureDelivery
from features import signer, signing
from features.models import FeatureFile, MacRotation, SignEvent, SigningKey, SigningRequest
from fleet.models import Client, Server
from remote import actions
from tests.features import platform_verifier as platform
from tests.features.conftest import events, make_client, sign_in
from tests.fleet.conftest import make_server
from tests.rbac import conftest as rbac_conftest

commit_per_request = rbac_conftest.commit_per_request  # a fixture: on_commit callbacks run at each request's end
PURPOSE = "features.mac_rotation"
VECTOR = Path(__file__).resolve().parent / "rotation_vector"
# The platform's features_rotation vector (backend/core/test_vectors/features_rotation/ at platform commit
# 069140e77ae22d9526aeb5e6f9bdadd017110b86, P-ROT-a), byte-identical to the panel's rotation_vector/ (its README):
# pinned here by the sha256 each file has in both repositories.
# The pins are the README's table (one place): file name, then its sha256.
VECTOR_SHA256 = dict(re.findall(r"^\| `([^`]+)` \| `([0-9a-f]{64})` \|$", (VECTOR / "README.md").read_text(), re.M))
VECTOR_CLIENT = "vector-client"
VECTOR_ISSUED_AT = 1764800000
VECTOR_OLD = "sha256:fcf6b0fd417569d6d975bc5aa980a20b6cc685deeb7e37eef9ec3ca7c222f5ed"
VECTOR_NEW = "sha256:8cbd66f5d5d2cb48b1539d81ee759c662381a78b7d8cf446efbadf3a1c0fe25e"
WEEK = 7 * 24 * 3600


def new_kek() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()


@pytest.fixture
def kek(settings):
    settings.SIGN_KEK = new_kek()
    settings.FEATURES_HOLD_MINUTES = 60
    return settings.SIGN_KEK


@pytest.fixture
def mac(db, kek) -> Ed25519PrivateKey:
    """The owner's Mac key, made in the test run: its public half is stored as the panel's ``external`` key."""
    private = Ed25519PrivateKey.generate()
    signer.add_external_key(signer.b64url_encode(private.public_key().public_bytes_raw()))
    return private


@pytest.fixture
def active(mac) -> SigningKey:
    return signer.generate_key()


@pytest.fixture
def place(db) -> Client:
    client = make_client(slug="client-a", domain="client-a.example.com")
    make_server(client=client, status="ready")
    return client


@pytest.fixture
def boss(db, clock):
    return sign_in(clock, "owner@example.test", owner=True)


def raw_of(key: SigningKey) -> bytes:
    return signer.b64url_decode(key.public_key)


def now_s() -> int:
    return int(timezone.now().timestamp())


def rotation(private, slug="client-a", new=None, *, issued_at=None, lifetime=WEEK) -> bytes:
    """What the Mac's ``features_sign.py sign --rotation=<the panel's key>`` writes (the same envelope and payload)."""
    new = raw_of(SigningKey.objects.get(state="active")) if new is None else new
    issued = now_s() if issued_at is None else issued_at
    return signer.build_rotation_file(
        private, client=slug, new_public_raw=new, issued_at=issued, expires_at=issued + lifetime
    )


def crafted(private, **fields) -> bytes:
    """A rotation with any payload, signed by ``private`` (the checks after the signature)."""
    payload = json.dumps(fields, separators=(",", ":"), sort_keys=True).encode()
    signature = private.sign(signer.ROTATION_PREFIX + payload)
    body = {"format": signer.ROTATION_FORMAT, "payload": signer.b64url_encode(payload),
            "signature": signer.b64url_encode(signature)}  # fmt: skip
    return (json.dumps(body, indent=2) + "\n").encode()


def fields_of(private, *, slug="client-a", **changes) -> dict:
    active = SigningKey.objects.get(state="active")
    issued = now_s()
    return {
        "client": slug,
        "old_fingerprint": signer.fingerprint_of(private.public_key().public_bytes_raw()),
        "new_public_key": active.public_key,
        "new_fingerprint": active.fingerprint,
        "issued_at": issued,
        "not_before": issued,
        "expires_at": issued + WEEK,
    } | changes


def check(actor, client, raw: bytes):
    return actor.send("post", f"/api/clients/{client.pk}/features/mac-rotation/check/", {"rotation": raw.decode()})


def ask(actor, clock, client, raw: bytes, *, step_up=True, reason="Deploy day: move to the panel's key"):
    if step_up:
        actor.step_up(clock, PURPOSE)
    with mock.patch("features.tasks.sign.delay") as delay:
        response = actor.send(
            "post", f"/api/clients/{client.pk}/features/mac-rotation/", {"rotation": raw.decode(), "reason": reason}
        )
    return response, delay


def later(monkeypatch, minutes: int):
    real = timezone.now

    class Shifted:
        @staticmethod
        def now():
            return real() + timedelta(minutes=minutes)

    monkeypatch.setattr(signer, "timezone", Shifted)


# --- the platform's vector -------------------------------------------------------------------------------------------


def test_the_platforms_vector_is_pinned_byte_for_byte():
    assert len(VECTOR_SHA256) == 5 and "rotation.json" in VECTOR_SHA256
    for name, digest in VECTOR_SHA256.items():
        # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
        assert hashlib.sha256((VECTOR / name).read_bytes()).hexdigest() == digest, name


def _vector_keys():
    """The vector's old key as the stored Mac key, its new key as the panel's active key (public parts: the verifier
    never opens a private key, so the active row carries placeholder ciphertext)."""
    old = (VECTOR / "old_public_key.txt").read_text().strip()
    new = (VECTOR / "new_public_key.txt").read_text().strip()
    signer.add_external_key(old)
    SigningKey.objects.create(  # guard: unscoped-ok: test setup
        state="active", public_key=new, fingerprint=signer.fingerprint_of(signer.b64url_decode(new)),
        private_nonce=b"\0" * 12, private_ciphertext=b"\0" * 48,
    )  # fmt: skip


def test_the_vectors_rotation_verifies_as_a_mac_rotation_to_the_panels_key(db, kek):
    _vector_keys()
    raw = (VECTOR / "rotation.json").read_bytes()
    checked = signer.verify_mac_rotation(raw, VECTOR_CLIENT, now=datetime.fromtimestamp(VECTOR_ISSUED_AT + 60, UTC))
    assert (checked.old_fingerprint, checked.new_fingerprint) == (VECTOR_OLD, VECTOR_NEW)
    assert (checked.issued_at, checked.expires_at, checked.sha256) == (
        VECTOR_ISSUED_AT, VECTOR_ISSUED_AT + WEEK, VECTOR_SHA256["rotation.json"],
    )  # fmt: skip
    # the panel's port of the platform's rules agrees
    old = platform.load_public_key((VECTOR / "old_public_key.txt").read_text())
    assert (
        platform.verify_rotation(raw, old, client=VECTOR_CLIENT, now=VECTOR_ISSUED_AT + 60).new_fingerprint
        == VECTOR_NEW
    )


def test_the_vectors_one_byte_changed_copy_is_refused(db, kek):
    _vector_keys()
    raw = (VECTOR / "rotation-one-byte-changed.json").read_bytes()
    with pytest.raises(signer.Refusal) as refused:
        signer.verify_mac_rotation(raw, VECTOR_CLIENT, now=datetime.fromtimestamp(VECTOR_ISSUED_AT + 60, UTC))
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert refused.value.code == "bad_signature"


def test_the_vectors_pair_is_framed_as_the_installer_splits_it():
    """FEATURES_INSTALL.md "The framing contract": rotation.json then features-new-key.json, no separator; split after
    the first line that is exactly ``}``, both come back byte for byte."""
    rotation_bytes = (VECTOR / "rotation.json").read_bytes()
    paired = (VECTOR / "features-new-key.json").read_bytes()
    stdin = actions.rotation_stdin(rotation_bytes, paired)
    lines = stdin.split(b"\n")
    cut = sum(len(line) + 1 for line in lines[: lines.index(b"}") + 1])
    assert (stdin[:cut], stdin[cut:]) == (rotation_bytes, paired)
    assert signer.rotation_framing_ok(rotation_bytes)


# --- the upload: check, then ask ----------------------------------------------------------------------------------


def test_an_owner_checks_the_upload_then_asks_and_the_rotation_is_stored_byte_for_byte(
    boss, clock, active, mac, place, commit_per_request
):
    raw = rotation(mac)
    response = check(boss, place, raw)
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["features"] == signer.every_module() and "suspended_mode" not in body["features"]
    assert body["new_fingerprint"] == active.fingerprint
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert body["old_fingerprint"] == signer.fingerprint_of(mac.public_key().public_bytes_raw())
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert body["sha256"] == hashlib.sha256(raw).hexdigest() and body["hold_minutes"] == 60
    assert not MacRotation.objects.exists() and not SigningRequest.objects.exists()  # a check stores nothing

    response, delay = ask(boss, clock, place, raw)
    assert response.status_code == 202, response.content
    row = MacRotation.objects.get()
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert bytes(row.content) == raw and row.sha256 == hashlib.sha256(raw).hexdigest()
    assert (row.state, row.new_fingerprint, row.uploaded_by_id) == ("held", active.fingerprint, boss.user.pk)
    req = row.request
    assert (req.kind, req.features, req.requested_by_id) == ("mac_rotation", signer.every_module(), boss.user.pk)
    assert req.step_up_at is not None and req.step_up_session_ref is not None
    delay.assert_called_once_with(str(req.pk))
    (event,) = events("features.mac_rotation_requested")
    assert event.details["rotation_id"] == str(row.pk) and event.details["new_fingerprint"] == active.fingerprint
    assert "content" not in response.json() and raw.decode() not in json.dumps(response.json())


def test_the_upload_keeps_the_text_exactly_as_sent(boss, clock, active, mac, place):
    """Never trimmed: the bytes stored are the bytes the Mac wrote (their sha256 is what it printed)."""
    raw = rotation(mac)
    response, _ = ask(boss, clock, place, raw)
    assert response.status_code == 202
    assert bytes(MacRotation.objects.get().content).endswith(b"\n}\n")


def _refused(response, code):
    assert response.status_code == 400, response.content
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert response.json()["code"] == code
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert response.json()["message"] == signing.MAC_ROTATION_MESSAGES[code]


def _bad_upload(mac, active, place, case) -> bytes:
    other = Ed25519PrivateKey.generate()
    match case:
        case "bad_signature":
            return rotation(other)  # signed by a key that is not the stored Mac key
        case "not_panel_key":
            return rotation(mac, new=other.public_key().public_bytes_raw())  # to another key than the active one
        case "wrong_client":
            return rotation(mac, slug="client-b")
        case "expired":
            return rotation(mac, issued_at=now_s() - WEEK - 10)
        case "lifetime_too_long":
            return crafted(mac, **fields_of(mac, expires_at=now_s() + WEEK + 3600))
        case "stale_rotation":
            return crafted(mac, **fields_of(mac, old_fingerprint="sha256:" + "0" * 64))
        case "bad_new_key":
            return crafted(mac, **fields_of(mac, new_fingerprint="sha256:" + "1" * 64))
        case "not_yet_valid":
            return crafted(mac, **fields_of(mac, issued_at=now_s() + 3600, not_before=now_s() + 3600))
        case "too_large":
            return rotation(mac)[:-2] + b" " * 65_536 + b"}\n"
        case "bad_json":
            return b"not json at all\n"
        case "bad_format":
            return b'{\n  "format": "edtech-features/1",\n  "payload": "",\n  "signature": ""\n}\n'
        case "no_envelope_end":
            return json.dumps(json.loads(rotation(mac)), separators=(",", ":")).encode()  # compact: no "}" line
        case "expires_too_soon":
            return rotation(mac, issued_at=now_s() - WEEK + 3600)  # an hour left: less than the hold and a delivery
    raise AssertionError(case)


@pytest.mark.parametrize(
    "case",
    ["bad_signature", "not_panel_key", "wrong_client", "expired", "lifetime_too_long", "stale_rotation", "bad_new_key",
     "not_yet_valid", "too_large", "bad_json", "bad_format", "no_envelope_end", "expires_too_soon"],
)  # fmt: skip
def test_each_check_refuses_with_its_code_and_sentence_and_stores_nothing(boss, clock, active, mac, place, case):
    raw = _bad_upload(mac, active, place, case)
    _refused(check(boss, place, raw), case)
    response, delay = ask(boss, clock, place, raw)
    _refused(response, case)
    assert not MacRotation.objects.exists() and not SigningRequest.objects.exists() and not delay.called
    (event,) = events("features.mac_rotation_requested")
    assert event.outcome == "refused" and event.details == {"refusal": case}


def test_the_same_rotation_is_never_used_twice(boss, clock, active, mac, place):
    raw = rotation(mac)
    assert ask(boss, clock, place, raw)[0].status_code == 202
    other = make_client(slug="client-b", domain="client-b.example.com")
    make_server(client=other, status="ready")
    _refused(check(boss, place, raw), "already_uploaded")
    row = MacRotation.objects.get()
    for state in ("signed", "delivered", "confirmed", "failed"):
        MacRotation.objects.filter(pk=row.pk).update(state=state)
        _refused(check(boss, place, raw), "already_uploaded")


def test_a_second_move_waits_for_the_first(boss, clock, active, mac, place):
    assert ask(boss, clock, place, rotation(mac))[0].status_code == 202
    SigningRequest.objects.update(state="signed")  # the first one's request decided, its rotation still open
    MacRotation.objects.update(state="signed")
    _refused(check(boss, place, rotation(mac, issued_at=now_s() - 5)), "rotation_pending")


@pytest.mark.parametrize(
    ("setup", "code"),
    [("retired", "mac_key_retired"), ("no_mac", "no_mac_key"), ("on_panel", "already_on_panel_key"),
     ("suspended", "client_suspended"), ("no_server", "no_server"), ("pending", "file_pending")],
)  # fmt: skip
def test_the_panels_own_rules(boss, clock, active, mac, place, setup, code):
    raw = rotation(mac)
    if setup == "retired":
        SigningKey.objects.filter(state="external").update(retired_at=timezone.now())
    elif setup == "no_mac":
        SigningKey.objects.filter(state="external").delete()
    elif setup == "on_panel":
        _file(place, state="confirmed")
    elif setup == "suspended":
        Client.objects.filter(pk=place.pk).update(status="suspended")
    elif setup == "no_server":
        Server.objects.filter(client=place).update(status="decommissioned")
    elif setup == "pending":
        _file(place, state="signed")
    _refused(check(boss, place, raw), code)


def test_a_move_of_a_client_suspended_since_is_refused_by_the_signer_too(boss, clock, active, mac, place):
    """No kind but a suspend cuts a client off: the move asked before the suspension signs nothing after it."""
    assert ask(boss, clock, place, rotation(mac))[0].status_code in (201, 202)
    req = SigningRequest.objects.get(client=place)
    Client.objects.filter(pk=place.pk).update(status="suspended")
    assert signer.sign(req.pk) == "refused"
    req.refresh_from_db()
    assert req.refusal == "client_suspended" and not FeatureFile.objects.filter(client=place).exists()


def _file(client, *, state, version=1_800_000_000) -> FeatureFile:
    request = SigningRequest.objects.create(client=client, kind="sign", state="signed")  # guard: unscoped-ok: test
    now = timezone.now()
    return FeatureFile.objects.create(  # guard: unscoped-ok: test setup
        client=client, version=version, issued_at=now, expires_at=now + timedelta(days=30), enabled=["a"],
        request=request, content=b"{}\n", sha256="0" * 64, state=state, signer_fingerprint="x",
    )  # fmt: skip


# --- who may: the permission before the upload is read, and the step-up ----------------------------------------------


@pytest.mark.parametrize("perms", [{"features.sign": "all", "clients.view": "all"}, {"clients.view": "all"},
                                   {"features.manage": "all", "clients.view": "all"}])  # fmt: skip
def test_anyone_but_an_owner_with_features_sign_gets_403_before_the_upload_is_read(clock, active, mac, place, perms):
    person = sign_in(clock, "signer.person@example.test", perms)
    for path in ("mac-rotation/check/", "mac-rotation/"):
        response = person.send("post", f"/api/clients/{place.pk}/features/{path}", {"rotation": 5, "junk": True})
        assert response.status_code == 403, response.content  # never 400: nothing of the body was read
    assert not MacRotation.objects.exists()


def test_without_a_fresh_step_up_nothing_is_stored(boss, clock, active, mac, place):
    response, delay = ask(boss, clock, place, rotation(mac), step_up=False)
    assert response.status_code == 403 and response.json()["code"] == "step_up_required"
    assert response.json()["purpose"] == PURPOSE
    assert not MacRotation.objects.exists() and not SigningRequest.objects.exists() and not delay.called


def test_a_step_up_for_another_purpose_does_not_count(boss, clock, active, mac, place):
    boss.step_up(clock, "features.sign")
    response, _ = ask(boss, clock, place, rotation(mac), step_up=False)
    assert response.status_code == 403 and response.json()["code"] == "step_up_required"


def test_a_reader_sees_the_rotations_but_never_their_bytes(boss, clock, active, mac, place):
    raw = rotation(mac)
    assert ask(boss, clock, place, raw)[0].status_code == 202
    reader = sign_in(clock, "reader@example.test", {"features.manage": "all", "clients.view": "all"})
    response = reader.get(f"/api/clients/{place.pk}/features/mac-rotation/")
    assert response.status_code == 200
    (item,) = response.json()["results"]
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert item["state"] == "held" and item["sha256"] == hashlib.sha256(raw).hexdigest() and item["file"] is None
    assert "content" not in item and json.loads(raw)["signature"] not in response.content.decode()


# --- the signer: the hold, then the paired file -----------------------------------------------------------------------


def _requested(boss, clock, place, mac) -> MacRotation:
    response, _ = ask(boss, clock, place, rotation(mac))
    assert response.status_code == 202, response.content
    return MacRotation.objects.get()


def test_the_signer_holds_it_tells_every_owner_then_signs_every_module_with_the_active_key(
    boss, clock, active, mac, place, monkeypatch
):
    row = _requested(boss, clock, place, mac)
    assert signer.sign(row.request_id) == "held"
    hold = SignEvent.objects.get(action="features.hold_started")
    assert hold.owners_subject and "Mac key" in hold.owners_body and active.fingerprint in hold.owners_body
    assert hold.alert_kind == "features.hold"
    later(monkeypatch, 30)
    assert signer.sign(row.request_id) == "held"  # the hold runs its full time
    later(monkeypatch, 61)
    assert signer.sign(row.request_id) == "signed"
    file = FeatureFile.objects.get(request_id=row.request_id)
    assert file.enabled == signer.every_module() and file.signer_fingerprint == active.fingerprint
    public = platform.load_public_key(active.public_key)
    payload = platform.verify(bytes(file.content), public, client=place.slug, now=timezone.now().timestamp() + 7200)
    assert list(payload.enabled) == signer.every_module()
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert MacRotation.objects.get().state == "signed"


def test_an_owner_cancels_it_during_the_hold_and_the_same_file_may_be_uploaded_again(boss, clock, active, mac, place):
    row = _requested(boss, clock, place, mac)
    assert signer.sign(row.request_id) == "held"
    boss.step_up(clock, "features.hold_cancel")
    assert boss.send("post", f"/api/features/requests/{row.request_id}/cancel/").status_code == 200
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert MacRotation.objects.get().state == "cancelled"
    assert signer.sign(row.request_id) == "cancelled"
    assert not FeatureFile.objects.exists()
    response, _ = ask(boss, clock, place, bytes(row.content))
    assert response.status_code == 202  # nothing was ever sent: the same bytes may go again


def test_the_signer_verifies_the_bytes_again_and_refuses_a_rewritten_row(boss, clock, active, mac, place, monkeypatch):
    row = _requested(boss, clock, place, mac)
    signer.sign(row.request_id)
    tampered = bytearray(row.content)
    tampered[40] = ord("A") if tampered[40] != ord("A") else ord("B")
    MacRotation.objects.filter(pk=row.pk).update(content=bytes(tampered))  # web may write any row (T5)
    later(monkeypatch, 61)
    assert signer.sign(row.request_id) == "refused"
    assert SigningRequest.objects.get(pk=row.request_id).refusal in signer.MAC_ROTATION_REFUSALS
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert MacRotation.objects.get().state == "refused" and not FeatureFile.objects.exists()


def test_the_signer_refuses_when_the_active_key_changed_meanwhile(boss, clock, active, mac, place, monkeypatch):
    row = _requested(boss, clock, place, mac)
    signer.sign(row.request_id)
    SigningKey.objects.filter(pk=active.pk).update(state="retired", retired_at=timezone.now())
    signer.generate_key()
    later(monkeypatch, 61)
    assert signer.sign(row.request_id) == "refused"
    assert SigningRequest.objects.get(pk=row.request_id).refusal == "not_panel_key"


def test_the_signer_refuses_a_request_not_made_by_an_owner(clock, active, mac, place, monkeypatch):
    person = sign_in(clock, "signer.person@example.test", {"features.sign": "all", "clients.view": "all"})
    from accounts.models import UserSession

    session = UserSession.objects.filter(user=person.user).order_by("-created_at").first()
    raw = rotation(mac)
    req = SigningRequest.objects.create(  # guard: unscoped-ok: a row web could write, straight in the database
        client=place, kind="mac_rotation", features=signer.every_module(), reason="x", requested_by=person.user,
        step_up_session_ref=session.pk, step_up_at=timezone.now() - timedelta(seconds=5),
    )  # fmt: skip
    MacRotation.objects.create(  # guard: unscoped-ok: test setup
        client=place, request=req, uploaded_by=person.user, old_fingerprint="sha256:" + "a" * 64,
        new_fingerprint=active.fingerprint, issued_at=timezone.now(), not_before=timezone.now(),
        expires_at=timezone.now() + timedelta(days=7), content=raw, sha256=hashlib.sha256(raw).hexdigest(),
    )  # fmt: skip
    assert signer.sign(req.pk) == "refused"
    assert SigningRequest.objects.get(pk=req.pk).refusal == "requester_not_owner"


# --- mac-retired: the LAST step of deploy day ------------------------------------------------------------------------


def _mac_fingerprint(mac) -> str:
    return signer.fingerprint_of(mac.public_key().public_bytes_raw())


def test_mac_retired_is_refused_while_a_client_may_still_trust_only_the_mac_key(active, mac, place):
    with pytest.raises(CommandError) as refused:
        call_command("features_key", "mac-retired", _mac_fingerprint(mac))
    assert "client-a" in str(refused.value)
    assert SigningKey.objects.get(state="external").retired_at is None
    assert not SignEvent.objects.filter(action="features.mac_key_retired").exists()


def test_mac_retired_passes_once_every_server_confirmed_a_panel_file_and_then_nothing_mac_signed_counts(
    active, mac, place
):
    raw = rotation(mac)
    file = _file(place, state="confirmed")
    for server in Server.objects.filter(client=place):
        FeatureDelivery.objects.create(  # guard: unscoped-ok: test setup
            file=file, client=place, server=server, trigger="manual", state="confirmed"
        )
    call_command("features_key", "mac-retired", _mac_fingerprint(mac))
    assert SigningKey.objects.get(state="external").retired_at is not None
    assert SignEvent.objects.filter(action="features.mac_key_retired").count() == 1
    with pytest.raises(signer.Refusal) as refused:
        signer.verify_mac_rotation(raw, "client-a", now=timezone.now())
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert refused.value.code == "mac_key_retired"
    mac_file = signer.build_file(mac, client="client-a", version=5, issued_at=now_s(), expires_at=now_s() + 60,
                                 enabled=["a"])  # fmt: skip
    assert signer.verify_genuine(mac_file, "client-a") is None  # the panel verifies nothing with the Mac key now


def test_mac_retired_is_refused_while_a_move_is_under_way(boss, clock, active, mac, place):
    _requested(boss, clock, place, mac)
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert signer.clients_on_mac_key() == ["client-a"]


# --- no private material anywhere -------------------------------------------------------------------------------------


def test_no_private_key_or_rotation_bytes_reach_the_audit_log_or_the_api(boss, clock, active, mac, place):
    raw = rotation(mac)
    check_body = check(boss, place, raw).content.decode()
    response, _ = ask(boss, clock, place, raw)
    stored = json.dumps([event.details for event in AuditEvent.objects.all()])
    signature = json.loads(raw)["signature"]
    payload = json.loads(raw)["payload"]
    private_text = signer.b64url_encode(mac.private_bytes_raw())
    for text in (check_body, response.content.decode(), stored):
        assert signature not in text and payload not in text and private_text not in text
        assert "PRIVATE" not in text
    assert SigningKey.objects.get(state="external").private_ciphertext is None


# --- the review's findings --------------------------------------------------------------------------------------------


@pytest.mark.parametrize("case", ["bad_signature", "wrong_client", "not_panel_key", "expired"])
def test_a_refused_check_leaves_its_audit_row(boss, clock, active, mac, place, case):
    """The screen stops at /check/ for a forged or wrong upload: the refusal is still in the audit log."""
    _refused(check(boss, place, _bad_upload(mac, active, place, case)), case)
    (event,) = events("features.mac_rotation_checked")
    assert event.outcome == "refused" and event.details == {"refusal": case}
    assert not events("features.mac_rotation_requested")


def test_a_passed_check_is_audited_with_its_sha256_and_fingerprints_never_its_bytes(boss, clock, active, mac, place):
    raw = rotation(mac)
    assert check(boss, place, raw).status_code == 200
    (event,) = events("features.mac_rotation_checked")
    assert event.outcome == "success"
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert event.details == {"sha256": hashlib.sha256(raw).hexdigest(), "new_fingerprint": active.fingerprint,
                             "old_fingerprint": signer.fingerprint_of(mac.public_key().public_bytes_raw())}  # fmt: skip


def test_a_revived_request_ends_its_rotation_too(boss, clock, active, mac, place, monkeypatch):
    row = _requested(boss, clock, place, mac)
    signer.sign(row.request_id)
    MacRotation.objects.filter(pk=row.pk).update(content=bytes(row.content).replace(b'"format"', b'"Format"'))
    later(monkeypatch, 61)
    assert signer.sign(row.request_id) == "refused"
    # web may write any row: the request back to waiting, its rotation back to held
    SigningRequest.objects.filter(pk=row.request_id).update(state="pending")
    MacRotation.objects.filter(pk=row.pk).update(state="held")
    signer.sign(row.request_id)
    assert SigningRequest.objects.get(pk=row.request_id).state == "refused"
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert MacRotation.objects.get(pk=row.pk).state == "refused"


def test_the_module_list_the_owner_confirmed_is_the_one_signed_or_nothing(boss, clock, active, mac, place, monkeypatch):
    row = _requested(boss, clock, place, mac)
    assert signer.sign(row.request_id) == "held"
    shown = list(SigningRequest.objects.get(pk=row.request_id).features)
    monkeypatch.setattr(signer, "every_module", lambda: [*shown, "a_new_module"])  # the catalog changed meanwhile
    later(monkeypatch, 61)
    assert signer.sign(row.request_id) == "refused"
    assert SigningRequest.objects.get(pk=row.request_id).refusal == "modules_changed"
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert not FeatureFile.objects.exists() and MacRotation.objects.get().state == "refused"


def test_mac_retired_counts_a_server_not_yet_in_service(active, mac, place):
    file = _file(place, state="confirmed")
    for server in Server.objects.filter(client=place):
        FeatureDelivery.objects.create(  # guard: unscoped-ok: test setup
            file=file, client=place, server=server, trigger="manual", state="confirmed"
        )
    other = make_client(slug="client-b", domain="client-b.example.com")
    make_server(client=other, status="planned")  # may have been installed with a Mac-signed file
    with pytest.raises(CommandError) as refused:
        call_command("features_key", "mac-retired", _mac_fingerprint(mac))
    assert "client-b" in str(refused.value) and "client-a" not in str(refused.value)


# --- a partly moved client: what each server runs (GAP 7, review round 3) -------------------------------------------


def _partly_moved(place, mac, *, expires_in=timedelta(days=25)):
    """Server A confirmed a panel file (the first move settled ``partial``); server B is still on the Mac key."""
    from tests.accounts.conftest import make_user
    from tests.features.test_signer import A, confirmed_file

    a = Server.objects.get(client=place)
    b = make_server(client=place, status="ready")
    base = confirmed_file(place, [A], version=10, expires_in=expires_in)
    FeatureDelivery.objects.create(  # guard: unscoped-ok: test setup
        file=base, client=place, server=a, trigger="hold_release", state="confirmed"
    )
    raw = rotation(mac, issued_at=now_s() - 8 * 86400)  # the first move's upload: other bytes than a new one
    issued = timezone.now() - timedelta(days=8)
    MacRotation.objects.create(  # guard: unscoped-ok: test setup
        client=place, request=base.request, uploaded_by=make_user("first.move@example.test")[0],
        old_fingerprint=_mac_fingerprint(mac), new_fingerprint=SigningKey.objects.get(state="active").fingerprint,
        issued_at=issued, not_before=issued, expires_at=issued + timedelta(days=7), content=raw,
        sha256=hashlib.sha256(raw).hexdigest(), state="partial",
    )  # fmt: skip
    return a, b, base


def test_a_provisioned_server_on_the_mac_key_counts_for_the_delivery_and_the_signer_alike(active, mac, place):
    from deployments import delivery

    _, b, _ = _partly_moved(place, mac)
    Server.objects.filter(pk=b.pk).update(status="provisioned")
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert delivery.on_mac_key(place.pk) == {b.pk}  # it gets no ordinary file...
    assert signer.servers_on_mac_key(place)  # ...so a new Mac rotation for it is accepted, never already_on_panel_key


def test_a_second_move_pairs_the_set_the_other_servers_run_not_every_module(active, mac, place):
    _, _, base = _partly_moved(place, mac)
    # guard: not-a-secret: Mac rotation states, ids and public fingerprints (GAP 7)
    assert signer.rotation_modules(place) == list(base.enabled) != signer.every_module()


def test_the_renewal_is_timed_by_the_earliest_file_a_server_runs(active, mac, place):
    """B moved with a second rotation (its file is the client's newest confirmed one, 25 days left) while A still
    runs the first move's file, 5 days left: the renewal is due now, with A's set, so A never goes OFF."""
    from tests.features.test_signer import A, confirmed_file

    _a, b, first = _partly_moved(place, mac, expires_in=timedelta(days=5))
    second = confirmed_file(place, [A], version=20, expires_in=timedelta(days=25))
    FeatureDelivery.objects.create(  # guard: unscoped-ok: test setup
        file=second, client=place, server=b, trigger="hold_release", state="confirmed"
    )
    assert signer.running_expiry(place, signer.base_of(place)) == int(first.expires_at.timestamp())
    assert signer.renew_due() == 1
    renewal = FeatureFile.objects.get(request__kind="renewal")  # guard: unscoped-ok: test
    assert renewal.enabled == first.enabled == second.enabled  # A's modules unchanged


def test_a_waiting_move_of_the_mac_servers_never_holds_back_the_others_renewal(active, mac, place):
    _, _, base = _partly_moved(place, mac, expires_in=timedelta(days=5))
    raw = rotation(mac, issued_at=now_s() - 60)  # another upload: other bytes
    waiting = SigningRequest.objects.create(  # guard: unscoped-ok: test setup
        client=place, kind="mac_rotation", state="signed", features=list(base.enabled)
    )
    FeatureFile.objects.create(  # guard: unscoped-ok: test setup
        client=place, version=20, issued_at=timezone.now(), expires_at=timezone.now() + timedelta(days=30),
        enabled=list(base.enabled), request=waiting, content=b"{}\n", sha256="1" * 64, state="signed",
        signer_fingerprint="x",
    )  # fmt: skip
    from tests.accounts.conftest import make_user

    MacRotation.objects.create(  # guard: unscoped-ok: test setup
        client=place, request=waiting, uploaded_by=make_user("second.move@example.test")[0],
        old_fingerprint=_mac_fingerprint(mac), new_fingerprint=SigningKey.objects.get(state="active").fingerprint,
        issued_at=timezone.now(), not_before=timezone.now(), expires_at=timezone.now() + timedelta(days=6),
        content=raw, sha256=hashlib.sha256(raw).hexdigest(), state="signed",
    )  # fmt: skip
    assert signer.renew_due() == 1  # A is in its renewal window: renewed while B's move waits
    assert FeatureFile.objects.get(request__kind="renewal").enabled == base.enabled  # guard: unscoped-ok: test


def test_a_renewal_signed_during_the_moves_hold_does_not_refuse_the_move(boss, clock, active, mac, place, monkeypatch):
    """A's renewal is signed while B's move is held: at the hold's end the move is signed all the same (the renewal
    goes to A only, the move to B only), so the Owner never uploads it again."""
    _, _, base = _partly_moved(place, mac, expires_in=timedelta(days=5))
    response, _ = ask(boss, clock, place, rotation(mac))
    assert response.status_code == 202, response.content
    move = MacRotation.objects.exclude(state="partial").get()
    assert signer.sign(move.request_id) == "held"
    assert signer.renew_due() == 1  # A's renewal, during the hold
    assert FeatureFile.objects.get(request__kind="renewal").state == "signed"  # guard: unscoped-ok: test
    later(monkeypatch, 61)
    assert signer.sign(move.request_id) == "signed"
    paired = FeatureFile.objects.get(request_id=move.request_id)  # guard: unscoped-ok: test
    assert paired.enabled == base.enabled
