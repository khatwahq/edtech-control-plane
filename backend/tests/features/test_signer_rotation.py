"""P-ROT in the signer (design/signer.md §6.1, §6.2, §8 S-V7; Supervisor 16:40, Q7): ``features_key rotate``, the held
``rotation`` request, its two artifacts signed in one transaction (the rotation file by the ``active`` key, the paired
features file by the ``next`` key), the one door to a private key, and the state changes 3h will call.

Test-only keys: every key is generated in the test run under a ``SIGN_KEK`` made in the test run, and nothing reaches
a server. Neutral names only."""

from __future__ import annotations

import hashlib
from datetime import timedelta
from io import StringIO
from unittest import mock

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.core.management import CommandError, call_command
from django.utils import timezone

from audit.models import AuditEvent
from features import signer, signing
from features.models import FeatureFile, FeaturesHold, RotationFile, SignEvent, SigningKey, SigningRequest
from fleet.models import Client
from notifications.models import Alert
from tests.features import platform_verifier as platform
from tests.features.conftest import events, make_client, sign_in
from tests.features.test_signer import confirmed_file, later, make_request, new_kek

A, B = "interactive_questions", "lecture_chapters"
State = SigningRequest.State


@pytest.fixture
def kek(settings):
    settings.SIGN_KEK = new_kek()
    return settings.SIGN_KEK


@pytest.fixture
def keys(db, kek):
    """The active key and the next key of a planned rotation."""
    return signer.generate_key(), signer.generate_key(next_key=True)


@pytest.fixture
def requester(db, clock):
    return sign_in(clock, "rotation.person@example.test", {"features.sign": "all", "clients.view": "all"})


def rotate(*args) -> str:
    out = StringIO()
    with mock.patch("features.tasks.sign.delay"):
        call_command("features_key", "rotate", *args, stdout=out, stderr=out)
    return out.getvalue()


def rotating_client(**fields) -> Client:
    client = make_client(**fields)
    confirmed_file(client, [A, B])  # its server installed a file the active key signed
    return client


def rotation_request(client) -> SigningRequest:
    rotate("--client", client.slug)
    return SigningRequest.objects.get(
        client=client, kind="rotation", state__in=("pending", "held")
    )  # guard: unscoped-ok: test


def signed_rotation(client, monkeypatch) -> RotationFile:
    req = rotation_request(client)
    later(monkeypatch, 0)  # the hold starts on the real clock, even after an earlier shift
    assert signer.sign(req.pk) == "held"
    later(monkeypatch, 61)
    assert signer.sign(req.pk) == "signed"
    return RotationFile.objects.get(request=req)  # guard: unscoped-ok: test


def host_rotation(client) -> SigningRequest:
    """A rotation row with the host command's mark (as `features_key rotate` writes it), for a client the command
    itself would refuse: the signer's own re-checks are tested on it."""
    req = make_request(None, client, [], kind="rotation")
    upcoming = SigningKey.objects.get(state="next")  # guard: unscoped-ok: test
    req.origin_seal = signer._rotation_origin(req.pk, client.pk, upcoming.fingerprint, req.created_at)
    req.save(update_fields=["origin_seal"])
    return req


def refusal_of(req) -> str:
    signer.sign(req.pk)
    req.refresh_from_db()
    assert req.state == "refused", req.state
    return req.refusal


def public(row: SigningKey):
    return platform.load_public_key(row.public_key)


# --- the host command -------------------------------------------------------------------------------------------------


def test_rotate_writes_one_request_per_client_and_queues_its_id_at_commit(keys, django_capture_on_commit_callbacks):
    client = rotating_client()
    out = StringIO()
    with mock.patch("features.tasks.sign.delay") as delay, django_capture_on_commit_callbacks(execute=True):
        call_command("features_key", "rotate", "--client", client.slug, stdout=out)
    req = SigningRequest.objects.get(kind="rotation")  # guard: unscoped-ok: test
    assert (req.client_id, req.state, req.requested_by_id, req.features) == (client.pk, "pending", None, [])
    delay.assert_called_once_with(str(req.pk))
    assert "1 rotation request(s)" in out.getvalue() and "held 60 min" in out.getvalue()
    signing.chain_sign_events()
    (event,) = events("features.rotation_requested")
    assert event.actor_label == "host" and event.details == {
        "request_id": str(req.pk),
        "new_fingerprint": keys[1].fingerprint,
    }


def test_rotate_all_takes_every_client_whose_server_has_a_panel_file(keys):
    first, second = rotating_client(), rotating_client()
    archived = rotating_client()
    Client.objects.filter(pk=archived.pk).update(status=Client.Status.ARCHIVED)  # guard: unscoped-ok: test
    make_client()  # no file: nothing to rotate, and not counted
    assert "2 rotation request(s)" in rotate("--all")
    rows = SigningRequest.objects.filter(kind="rotation")  # guard: unscoped-ok: test
    assert set(rows.values_list("client_id", flat=True)) == {first.pk, second.pk}


def test_rotate_refuses_and_creates_nothing(keys, requester):
    client = rotating_client()
    for args, message in [
        (("--client", "no-such-client"), "no client has this slug"),
        (("--client", make_client().slug), "installed no panel file"),
        ((), "give --client <slug> or --all"),
        (("--client", client.slug, "--all"), "give --client <slug> or --all"),
    ]:
        with pytest.raises(CommandError, match=message):
            rotate(*args)
    archived = rotating_client()
    Client.objects.filter(pk=archived.pk).update(status=Client.Status.ARCHIVED)  # guard: unscoped-ok: test
    with pytest.raises(CommandError, match="archived"):
        rotate("--client", archived.slug)
    # a request of the client that waits (any kind): refused, and --all is all or nothing
    make_request(requester, client, state=State.HELD)
    rotating_client()
    with pytest.raises(CommandError, match=f"client {client.slug}: a signing request .* waiting"):
        rotate("--all")
    assert not SigningRequest.objects.filter(kind="rotation").exists()  # guard: unscoped-ok: test
    with pytest.raises(CommandError, match="--client and --all go with rotate only"):
        call_command("features_key", "generate", "--all")


def test_rotate_needs_a_next_key_and_the_signer_container(db, kek, settings):
    signer.generate_key()
    client = rotating_client()
    with pytest.raises(CommandError, match="there is no next key"):
        rotate("--client", client.slug)
    signer.generate_key(next_key=True)
    settings.SIGN_KEK = ""
    with pytest.raises(CommandError, match="SIGN_KEK is not set"):
        rotate("--client", client.slug)
    assert not SigningRequest.objects.filter(kind="rotation").exists()  # guard: unscoped-ok: test


# --- the signer: one hold, then the pair in one transaction ----------------------------------------------------------


def test_a_rotation_is_held_then_signs_the_rotation_file_and_its_paired_file(
    keys, monkeypatch, django_capture_on_commit_callbacks
):
    active, upcoming = keys
    client = rotating_client()
    req = rotation_request(client)
    assert signer.sign(req.pk) == "held"
    req.refresh_from_db()
    assert req.risky is True and req.hold_started_at is not None
    assert (
        not RotationFile.objects.exists() and not FeatureFile.objects.filter(request=req).exists()
    )  # guard: unscoped-ok: test
    later(monkeypatch, 59)
    assert signer.sign(req.pk) == "held"  # no early release
    later(monkeypatch, 61)
    assert signer.sign(req.pk) == "signed"
    rotation = RotationFile.objects.get(request=req)  # guard: unscoped-ok: test
    paired = rotation.paired_file
    assert paired.request_id == req.pk and rotation.client_id == paired.client_id == client.pk
    assert (rotation.old_fingerprint, rotation.new_fingerprint) == (active.fingerprint, upcoming.fingerprint)
    assert rotation.sha256 in (hashlib.sha256(bytes(rotation.content)).hexdigest(),)
    assert rotation.not_before == rotation.issued_at and rotation.expires_at - rotation.issued_at == timedelta(days=7)
    now = rotation.issued_at.timestamp() + 60
    payload = platform.verify_rotation(bytes(rotation.content), public(active), client=client.slug, now=now)
    assert (payload.old_fingerprint, payload.new_fingerprint) == (active.fingerprint, upcoming.fingerprint)
    assert payload.new_public_key == signer.b64url_decode(upcoming.public_key)
    # the paired file: the base set, signed by the next key; refused by the old key
    assert paired.signer_fingerprint == upcoming.fingerprint and paired.enabled == [A, B]
    data = platform.verify(bytes(paired.content), public(upcoming), client=client.slug, now=now)
    assert data.enabled == (A, B) and data.version > 10
    with pytest.raises(platform.FeatureFileError):
        platform.verify(bytes(paired.content), public(active), client=client.slug, now=now)
    with pytest.raises(platform.FeatureFileError):  # a rotation signed for one client is refused by another
        platform.verify_rotation(bytes(rotation.content), public(active), client="another-client", now=now)
    # both audited, with fingerprints and ids only
    with django_capture_on_commit_callbacks(execute=True):
        signing.chain_sign_events()
    (signed,) = events("features.file_signed")
    assert signed.details["kind"] == "rotation" and signed.details["fingerprint"] == upcoming.fingerprint
    (rotated,) = events("features.rotation_signed")
    assert rotated.details["new_fingerprint"] == upcoming.fingerprint
    assert rotated.details["rotation_id"] == str(rotation.pk) and rotated.details["file_id"] == str(paired.pk)
    (held,) = events("features.hold_started")
    assert held.details["kind"] == "rotation"
    content = bytes(rotation.content).decode()
    for event in AuditEvent.objects.all():  # guard: unscoped-ok: test
        assert '"signature"' not in str(event.details) and content not in str(event.details)
    assert not Alert.objects.filter(kind="features.hold", resolved_at__isnull=True).exists()  # guard: unscoped-ok: test


def test_the_hold_notice_names_the_old_and_new_key(keys):
    req = rotation_request(rotating_client())
    signer.sign(req.pk)
    row = SignEvent.objects.get(action="features.hold_started")  # guard: unscoped-ok: test
    assert keys[0].fingerprint in row.alert_text and keys[1].fingerprint in row.alert_text
    assert "key rotation" in row.owners_body


def test_a_rotation_is_bound_to_the_next_key_the_host_command_named(keys, monkeypatch):
    """A different next key after the request (retired, another generated) is not the rotation the Owner asked for:
    the host command's mark names the next key, so the request is refused (critical alert) and must be asked again."""
    req = rotation_request(rotating_client())
    assert signer.sign(req.pk) == "held"
    signer.retire_key(keys[1].fingerprint)
    signer.generate_key(next_key=True)
    later(monkeypatch, 61)
    assert refusal_of(req) == "rotation_not_from_host"
    assert not RotationFile.objects.exists()  # guard: unscoped-ok: test


def test_the_seal_covers_the_new_key(keys, monkeypatch):
    """The hold seal names both keys: the same request with the old/new pair changed starts the hold again."""
    req = rotation_request(rotating_client())
    assert signer.sign(req.pk) == "held"
    req.refresh_from_db()
    first_seal = req.hold_seal
    plan = signer.plan(req, req.client)
    assert first_seal == signer._hold_seal(req, plan, req.hold_started_at)
    other = signer.Plan(plan.enabled, True, plan.base, [], plan.old_fingerprint, "sha256:" + "0" * 64)
    assert first_seal != signer._hold_seal(req, other, req.hold_started_at)


def test_a_rotation_request_written_by_web_is_never_signed(keys, monkeypatch):
    """T5: web can insert a rotation row (or copy the mark of another one), but not a mark the signer accepts."""
    client = rotating_client()
    # guard: unscoped-ok: test (a forged row, as web could write it)
    forged = SigningRequest.objects.create(client=client, kind="rotation", features=[], origin_seal="0" * 64)
    assert refusal_of(forged) == "rotation_not_from_host"
    real = rotation_request(rotating_client())
    # guard: unscoped-ok: test (another request's valid mark)
    copied = SigningRequest.objects.create(client=client, kind="rotation", features=[], origin_seal=real.origin_seal)
    assert refusal_of(copied) == "rotation_not_from_host"
    assert not RotationFile.objects.exists()  # guard: unscoped-ok: test
    signing.chain_sign_events()
    # guard: unscoped-ok: test
    open_alerts = Alert.objects.filter(kind="features.sign_refused", resolved_at__isnull=True)
    assert open_alerts.exists()


def test_an_old_genuine_rotation_request_cannot_be_replayed(keys, monkeypatch):
    """T5: web resets an old host request (its mark still valid) to pending. The mark covers when it was made: after
    a day it is refused, and its creation time cannot be moved without breaking the mark."""
    req = rotation_request(rotating_client())
    later(monkeypatch, 25 * 60)
    assert refusal_of(req) == "rotation_request_too_old"
    fresh = rotation_request(rotating_client())
    # guard: unscoped-ok: test (web moves the creation time forward)
    SigningRequest.objects.filter(pk=fresh.pk).update(created_at=fresh.created_at + timedelta(days=2))
    later(monkeypatch, 2 * 24 * 60)
    assert refusal_of(fresh) == "rotation_not_from_host"
    assert not RotationFile.objects.exists()  # guard: unscoped-ok: test


def test_a_key_once_retired_never_becomes_the_next_key(keys, monkeypatch):
    """T5: web flips a retired key back to next. The host command refuses it, and so does the signer."""
    _active, upcoming = keys
    req = rotation_request(rotating_client())
    SigningKey.objects.filter(pk=upcoming.pk).update(retired_at=timezone.now())  # guard: unscoped-ok: test
    assert refusal_of(req) == "next_key_was_retired"
    with pytest.raises(CommandError):
        rotate("--client", rotating_client().slug)


# --- refusals --------------------------------------------------------------------------------------------------------


def test_a_retired_or_revoked_key_is_never_used_for_a_rotation(keys, monkeypatch):
    active, upcoming = keys
    first = rotation_request(rotating_client())
    signer.sign(first.pk)
    SigningKey.objects.filter(pk=upcoming.pk).update(state="retired")  # guard: unscoped-ok: test
    later(monkeypatch, 61)
    assert refusal_of(first) == "no_next_key"
    SigningKey.objects.filter(pk=upcoming.pk).update(state="next")  # guard: unscoped-ok: test
    second, third = rotation_request(rotating_client()), rotation_request(rotating_client())
    SigningKey.objects.filter(pk=active.pk).update(state="retired")  # guard: unscoped-ok: test
    assert refusal_of(second) == "no_active_key"  # a retired key never signs, a rotation file included
    SigningKey.objects.filter(pk=active.pk).update(state="revoked")  # guard: unscoped-ok: test
    # a revoked key verifies nothing either: the server's base no longer counts, and nothing is signed
    assert refusal_of(third) == "base_not_genuine"
    assert not RotationFile.objects.exists()  # guard: unscoped-ok: test


def test_a_lifetime_over_seven_days_is_refused(keys, monkeypatch):
    req = rotation_request(rotating_client())
    signer.sign(req.pk)
    monkeypatch.setattr(signer, "ROTATION_LIFETIME", timedelta(days=7, seconds=1))
    later(monkeypatch, 61)
    assert refusal_of(req) == "lifetime_too_long"
    assert (
        not RotationFile.objects.exists() and not FeatureFile.objects.filter(request=req).exists()
    )  # guard: unscoped-ok: test
    private = Ed25519PrivateKey.generate()
    other = Ed25519PrivateKey.generate().public_key().public_bytes_raw()
    with pytest.raises(signer.Refusal) as refused:
        signer.build_rotation_file(private, client="c", new_public_raw=other, issued_at=0, expires_at=7 * 86400 + 1)
    assert refused.value.code in ("lifetime_too_long",)
    signer.build_rotation_file(private, client="c", new_public_raw=other, issued_at=0, expires_at=7 * 86400)


def test_the_same_key_as_old_and_new_a_bad_key_and_bad_times_are_refused():
    private = Ed25519PrivateKey.generate()
    own = private.public_key().public_bytes_raw()
    other = Ed25519PrivateKey.generate().public_key().public_bytes_raw()
    cases = [
        ({"new_public_raw": own}, "same_key"),
        ({"new_public_raw": own[:31]}, "bad_new_key"),
        ({"new_public_raw": "not bytes"}, "bad_new_key"),
        ({"new_public_raw": other, "not_before": -1}, "bad_times"),
        ({"new_public_raw": other, "not_before": 100}, "bad_times"),  # not_before == expires_at
        ({"new_public_raw": other, "issued_at": True}, "bad_times"),
    ]
    for changes, code in cases:
        values = {"client": "c", "issued_at": 0, "expires_at": 100} | changes
        with pytest.raises(signer.Refusal) as refused:
            signer.build_rotation_file(private, **values)
        assert refused.value.code in (code,), changes


def test_the_rotation_rechecks_the_client_and_its_base(keys, monkeypatch, requester):
    archived = rotating_client()
    req = rotation_request(archived)
    Client.objects.filter(pk=archived.pk).update(status=Client.Status.ARCHIVED)  # guard: unscoped-ok: test
    assert refusal_of(req) == "client_archived"
    held = rotating_client()
    req = rotation_request(held)
    FeaturesHold.objects.create(client=held, reason="manual")  # guard: unscoped-ok: test
    assert refusal_of(req) == "client_on_hold"
    # a server still on a file signed by the owner's old key (external) trusts that key: a rotation from the panel's
    # active key would be refused there, so the signer refuses it
    old_owner = Ed25519PrivateKey.generate()
    signer.add_external_key(signer.b64url_encode(old_owner.public_key().public_bytes_raw()))
    migrated = make_client()
    confirmed_file(migrated, [A], private=old_owner)
    assert refusal_of(host_rotation(migrated)) == "server_trusts_another_key"
    assert refusal_of(host_rotation(make_client())) == "nothing_to_rotate"
    pending = rotating_client()
    signer.sign(make_request(requester, pending, [A, B]).pk)  # an addition-free re-sign: pending file
    assert refusal_of(host_rotation(pending)) == "file_pending"


# --- the one door to a private key -----------------------------------------------------------------------------------


def test_the_next_key_never_signs_a_rotation_file_or_a_file_outside_a_rotation(keys, requester):
    active, upcoming = keys
    client = rotating_client()
    rotation_req = make_request(None, client, [], kind="rotation")
    sign_req = make_request(requester, client)
    renewal_req = make_request(None, client, kind="renewal")
    cases = [
        (upcoming, signer.ROTATION, rotation_req, "key_not_active"),  # a rotation file signed with next
        (upcoming, signer.FEATURES, sign_req, "key_not_active"),  # a features file signed with next
        (upcoming, signer.PAIRED, sign_req, "next_key_outside_rotation"),  # a paired file outside a rotation
        (upcoming, signer.PAIRED, renewal_req, "next_key_outside_rotation"),
        (active, signer.PAIRED, rotation_req, "key_not_next"),
        (active, "anything", rotation_req, "unknown_purpose"),
    ]
    for key, purpose, req, code in cases:
        with pytest.raises(signer.Refusal) as refused:
            signer._unlock(key, purpose=purpose, req=req)
        assert refused.value.code in (code,), (key.state, purpose, req.kind)
    with pytest.raises(signer.Refusal) as refused:
        signer._key_for(signer.PAIRED, sign_req)
    assert refused.value.code in ("next_key_outside_rotation",)
    for state in ("retired", "revoked"):
        SigningKey.objects.filter(pk__in=[active.pk, upcoming.pk]).update(state=state)  # guard: unscoped-ok: test
        for key in (active, upcoming):
            key.refresh_from_db()
            for purpose in (signer.FEATURES, signer.ROTATION, signer.PAIRED):
                with pytest.raises(signer.Refusal):
                    signer._unlock(key, purpose=purpose, req=rotation_req)


def test_every_other_path_refuses_any_key_but_active_and_is_audited(
    keys, requester, django_capture_on_commit_callbacks
):
    active, upcoming = keys
    SigningKey.objects.filter(pk=active.pk).update(state="retired")  # guard: unscoped-ok: test
    client = make_client()
    assert refusal_of(make_request(requester, client)) == "no_active_key"
    assert not FeatureFile.objects.filter(signer_fingerprint=upcoming.fingerprint).exists()  # guard: unscoped-ok: test
    with django_capture_on_commit_callbacks(execute=True):
        signing.chain_sign_events()
    (refused,) = events("features.sign_refused")
    assert refused.details["refusal"] == "no_active_key"


def test_a_rotation_that_would_sign_with_next_is_refused_audited_and_writes_nothing(
    keys, monkeypatch, django_capture_on_commit_callbacks
):
    """A signer bug that handed the rotation file to the next key: the door refuses, and the savepoint drops the
    paired file too."""
    req = rotation_request(rotating_client())
    signer.sign(req.pk)
    real = signer._key_for
    monkeypatch.setattr(
        signer,
        "_key_for",
        lambda purpose, r: real(signer.PAIRED, r) if purpose == signer.ROTATION else real(purpose, r),
    )
    later(monkeypatch, 61)
    # the plan's fingerprints no longer match the keys handed out: refused before any key is opened
    assert refusal_of(req) == "rotation_keys_changed"
    monkeypatch.setattr(signer, "_key_for", real)
    req2 = rotation_request(rotating_client())
    later(monkeypatch, 0)
    signer.sign(req2.pk)
    later(monkeypatch, 61)
    real_unlock = signer._unlock

    def unlock(key, *, purpose, req):  # the rotation file handed the next key
        if purpose == signer.ROTATION:
            key = SigningKey.objects.get(state="next")  # guard: unscoped-ok: test
        return real_unlock(key, purpose=purpose, req=req)

    monkeypatch.setattr(signer, "_unlock", unlock)
    assert refusal_of(req2) == "key_not_active"
    assert not RotationFile.objects.exists()  # guard: unscoped-ok: test
    assert not FeatureFile.objects.filter(request__in=[req, req2]).exists()  # guard: unscoped-ok: test
    with django_capture_on_commit_callbacks(execute=True):
        signing.chain_sign_events()
    codes = {e.details["refusal"] for e in events("features.sign_refused")}
    assert codes == {"rotation_keys_changed", "key_not_active"}
    assert Alert.objects.filter(kind="features.sign_refused").count() == 2  # guard: unscoped-ok: test


def test_a_refusal_after_the_paired_file_is_written_leaves_nothing(keys, monkeypatch):
    req = rotation_request(rotating_client())
    signer.sign(req.pk)
    real = signer._event

    def event(action, **kwargs):
        if action == "features.rotation_signed":
            raise signer.Refusal("injected")
        return real(action, **kwargs)

    monkeypatch.setattr(signer, "_event", event)
    later(monkeypatch, 61)
    assert refusal_of(req) == "injected"
    assert (
        not FeatureFile.objects.filter(request=req).exists() and not RotationFile.objects.exists()
    )  # guard: unscoped-ok: test


def test_while_a_rotation_is_under_way_the_client_gets_no_other_file(keys, monkeypatch, requester):
    client, other = rotating_client(), rotating_client()
    rotation = signed_rotation(client, monkeypatch)
    assert refusal_of(make_request(requester, client, [A])) == "rotation_in_progress"
    assert refusal_of(make_request(None, client, kind="renewal")) == "rotation_in_progress"
    assert refusal_of(make_request(None, client, [], kind="rotation")) == "rotation_in_progress"
    FeatureFile.objects.filter(client=other).update(state="failed")  # guard: unscoped-ok: test
    assert signer.sign(make_request(requester, other).pk) == "signed"  # another client still signs with active
    assert (
        FeatureFile.objects.filter(client=other).first().signer_fingerprint == keys[0].fingerprint
    )  # guard: unscoped-ok: test
    signer.fail_rotation(rotation.pk)
    assert signer.sign(make_request(requester, client, [A, B]).pk) == "signed"  # free again after a failure


# --- after delivery: the state changes 3h calls ----------------------------------------------------------------------


def test_deliver_confirm_and_finish_switch_the_keys_once_every_server_confirms(
    keys, monkeypatch, requester, django_capture_on_commit_callbacks
):
    active, upcoming = keys
    first, second = rotating_client(), rotating_client()
    one, two = signed_rotation(first, monkeypatch), signed_rotation(second, monkeypatch)
    signer.mark_rotation_delivered(one.pk)
    one.refresh_from_db()
    assert one.state == "delivered" and one.paired_file.state == "delivered"
    with pytest.raises(signer.Refusal) as refused:
        signer.mark_rotation_delivered(one.pk)
    assert refused.value.code in ("not_deliverable",)
    # a server that reports another trusted key: refused, audited, alerted; nothing changes
    with pytest.raises(signer.Refusal) as refused:
        signer.confirm_rotation(one.pk, trusted_fingerprint=active.fingerprint)
    assert refused.value.code in ("fingerprint_mismatch",)
    one.refresh_from_db()
    assert one.state == "delivered" and one.confirmed_at is None
    signer.confirm_rotation(one.pk, trusted_fingerprint=upcoming.fingerprint)
    with pytest.raises(signer.Refusal) as refused:
        signer.confirm_rotation(one.pk, trusted_fingerprint=upcoming.fingerprint)
    assert refused.value.code in ("not_confirmable",)
    with pytest.raises(signer.Refusal) as refused:
        signer.finish_rotation()  # the second server has not confirmed
    assert refused.value.code in ("rotation_unconfirmed",)
    assert SigningKey.objects.get(pk=active.pk).state == "active"  # guard: unscoped-ok: test
    signer.confirm_rotation(two.pk, trusted_fingerprint=upcoming.fingerprint)
    assert signer.finish_rotation().pk == upcoming.pk
    active.refresh_from_db()
    upcoming.refresh_from_db()
    assert (active.state, upcoming.state) == ("retired", "active") and active.retired_at is not None
    # the new active key signs from now on; the server trusts it
    FeatureFile.objects.filter(client=first).update(state="confirmed")  # guard: unscoped-ok: test (3h)
    req = make_request(requester, first, [A, B])
    assert signer.sign(req.pk) == "signed"
    row = FeatureFile.objects.get(request=req)  # guard: unscoped-ok: test
    assert row.signer_fingerprint == upcoming.fingerprint
    platform.verify(bytes(row.content), public(upcoming), client=first.slug, now=timezone.now().timestamp() + 7200)
    with pytest.raises(signer.Refusal) as refused:
        signer.finish_rotation()
    assert refused.value.code in ("no_next_key",)
    with django_capture_on_commit_callbacks(execute=True):
        signing.chain_sign_events()
    assert len(events("features.rotation_delivered")) == 1
    outcomes = sorted(e.outcome for e in events("features.rotation_confirmed"))
    assert outcomes == ["refused", "success", "success"]
    assert Alert.objects.filter(
        kind="features.sign_refused", text__contains="not confirmed"
    ).exists()  # guard: unscoped-ok: test
    (finished,) = events("features.rotation_finished")
    assert finished.details == {
        "old_fingerprint": active.fingerprint,
        "new_fingerprint": upcoming.fingerprint,
        "clients": 2,
    }


def test_fail_marks_the_pair_failed_and_unknown_rotations_are_refused(keys, monkeypatch):
    rotation = signed_rotation(rotating_client(), monkeypatch)
    signer.fail_rotation(rotation.pk)
    rotation.refresh_from_db()
    assert rotation.state == "failed" and rotation.paired_file.state == "failed"
    for call in (
        lambda: signer.fail_rotation(rotation.pk),
        lambda: signer.confirm_rotation(rotation.pk, trusted_fingerprint=rotation.new_fingerprint),
        lambda: signer.mark_rotation_delivered(rotation.pk),
    ):
        with pytest.raises(signer.Refusal):
            call()
    with pytest.raises(signer.Refusal) as refused:
        signer.fail_rotation("00000000-0000-0000-0000-000000000000")
    assert refused.value.code in ("unknown_rotation",)
    with pytest.raises(signer.Refusal) as refused:
        signer.finish_rotation()  # a failed rotation is not a confirmed one
    assert refused.value.code in ("rotation_unconfirmed",)


def test_no_private_key_in_the_rotation_or_its_events(keys, monkeypatch):
    rotation = signed_rotation(rotating_client(), monkeypatch)
    texts = [bytes(rotation.content).decode(), bytes(rotation.paired_file.content).decode()]
    texts += [str(row.details) for row in SignEvent.objects.all()]  # guard: unscoped-ok: test
    for key in keys:
        raw = signer._private_key(key).private_bytes_raw()
        for form in (raw.hex(), signer.b64url_encode(raw)):
            assert all(form not in text for text in texts)
