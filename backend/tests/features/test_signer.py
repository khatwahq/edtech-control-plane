"""The features signer (decision 36; design/signer.md §4, §5, §8 S-V4 to S-V7; design/phase-3.md §3.5).

Test-only keys: every signing key here is generated in the test run under a ``SIGN_KEK`` made in the test run, and no
file reaches any server. Neutral names only ("Client A")."""

from __future__ import annotations

import base64
import secrets
import threading
from datetime import timedelta
from unittest import mock

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from django.core import mail
from django.db import connection, transaction
from django.utils import timezone

from accounts.models import StaffUser, UserSession
from features import catalog, signer, signing
from features.models import ChosenPackage, FeatureFile, FeaturesHold, SignEvent, SigningKey, SigningRequest
from fleet.models import Client
from notifications.models import Alert, Notification
from rbac.models import RolePermission
from tests.features import platform_verifier as platform
from tests.features.conftest import events, make_client, sign_in

SIGN = "features.sign"
A, B = "interactive_questions", "lecture_chapters"
State = SigningRequest.State


def new_kek() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()


@pytest.fixture
def kek(settings):
    settings.SIGN_KEK = new_kek()
    return settings.SIGN_KEK


@pytest.fixture
def key(db, kek):
    return signer.generate_key()


@pytest.fixture
def requester(db, clock):
    # clients.suspend too: the signer re-checks it for a suspend or un-suspend (PR 3i), features.sign for the rest
    return sign_in(clock, "signer.person@example.test", {SIGN: "all", "clients.suspend": "all", "clients.view": "all"})


def choose_for(client, features=(A, B), user=None) -> ChosenPackage:
    user = user or StaffUser.objects.order_by("created_at").first()
    return ChosenPackage.objects.create(  # guard: unscoped-ok: test setup
        client=client, features=list(features), reason="set up", chosen_by=user, chosen_at=timezone.now()
    )


def ask(actor, clock, client, *, reason="Customer asked", version=1, step_up=True):
    if step_up:
        actor.step_up(clock, SIGN)
    with mock.patch("features.tasks.sign.delay") as delay:
        data = {"reason": reason} | ({} if version is None else {"version": version})
        response = actor.send("post", f"/api/clients/{client.pk}/features/sign/", data)
    return response, delay


def session_of(user) -> UserSession:
    return UserSession.objects.filter(user=user).order_by("-created_at").first()  # guard: unscoped-ok: test


def drop_sign(actor) -> None:
    RolePermission.objects.filter(role=actor.role).delete()  # guard: unscoped-ok: test


def make_request(requester, client, features=(A, B), *, kind="sign", **fields) -> SigningRequest:
    """A request as web writes it, made straight in the database (the API is tested on its own below)."""
    now = timezone.now()
    session = session_of(requester.user) if requester else None
    values = {
        "client": client,
        "kind": kind,
        "features": list(features),
        "reason": "Customer asked",
        "requested_by": requester.user if requester else None,
        "step_up_session_ref": session.pk if session else None,
        "step_up_at": now - timedelta(seconds=30),
        **fields,
    }
    return SigningRequest.objects.create(**values)  # guard: unscoped-ok: test setup


def confirmed_file(client, enabled, *, private=None, version=10, expires_in=timedelta(days=25)) -> FeatureFile:
    """A file the server confirmed (3h does that; here it is written straight), signed by ``private`` or the active
    key."""
    now = int(timezone.now().timestamp())
    expires = now + int(expires_in.total_seconds())
    if private is None:
        private = signer._private_key(SigningKey.objects.get(state="active"))
    content = signer.build_file(
        private, client=client.slug, version=version, issued_at=now - 100, expires_at=expires, enabled=list(enabled)
    )
    request = make_request(None, client, enabled, state=State.SIGNED)
    return FeatureFile.objects.create(  # guard: unscoped-ok: test setup
        client=client,
        version=version,
        issued_at=timezone.now(),
        expires_at=timezone.now() + expires_in,
        enabled=list(enabled),
        request=request,
        content=content,
        sha256="0" * 64,
        state=FeatureFile.State.CONFIRMED,
        signer_fingerprint="x",
    )


def later(monkeypatch, minutes: int):
    real = timezone.now

    class Shifted:
        @staticmethod
        def now():
            return real() + timedelta(minutes=minutes)

    monkeypatch.setattr(signer, "timezone", Shifted)


def file_of(req) -> FeatureFile:
    return FeatureFile.objects.get(request=req)  # guard: unscoped-ok: test


def verify(row: FeatureFile, slug: str):
    public = platform.load_public_key(SigningKey.objects.get(state="active").public_key)
    # an hour or two ahead: the hold tests sign with the signer's clock moved on
    return platform.verify(bytes(row.content), public, client=slug, now=timezone.now().timestamp() + 7200)


# --- the request path in web ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "perms",
    [{SIGN: "all"}, {"clients.view": "all"}, {"features.manage": "all", "clients.view": "all"}],
    ids=["no-client-reader", "no-sign", "manage-is-not-sign"],
)
def test_asking_needs_features_sign_and_a_client_reader(db, clock, perms):
    actor = sign_in(clock, "someone@example.test", perms)
    client = make_client()
    choose_for(client, user=actor.user)
    response, delay = ask(actor, clock, client, step_up=False)
    assert response.status_code == 403
    assert not SigningRequest.objects.exists() and not delay.called  # guard: unscoped-ok: test


def test_asking_records_the_step_up_time_and_queues_the_id_only(requester, clock):
    client = make_client()
    choose_for(client)
    response, _delay = ask(requester, clock, client)
    assert response.status_code == 202, response.content
    row = SigningRequest.objects.get()  # guard: unscoped-ok: test
    assert (row.kind, row.state, row.features, row.requested_by_id) == ("sign", "pending", [A, B], requester.user.pk)
    assert row.step_up_at is not None and row.step_up_at <= row.created_at
    assert row.step_up_session_ref == session_of(requester.user).pk
    assert row.hold_started_at is None and row.risky is None
    (event,) = events("features.sign_requested")
    assert event.details["reason_given"] is True and "Customer" not in str(event.details)


def test_asking_queues_the_signer_task_with_the_id_at_commit(requester, clock, django_capture_on_commit_callbacks):
    client = make_client()
    choose_for(client)
    requester.step_up(clock, SIGN)
    with mock.patch("features.tasks.sign.delay") as delay, django_capture_on_commit_callbacks(execute=True):
        response = requester.send(
            "post", f"/api/clients/{client.pk}/features/sign/", {"reason": "Customer asked", "version": 1}
        )
    assert response.status_code == 202
    delay.assert_called_once_with(response.json()["id"])


def test_asking_needs_a_fresh_step_up_a_reason_and_the_version(requester, clock):
    client = make_client()
    choose_for(client)
    response, _ = ask(requester, clock, client, step_up=False)
    assert response.status_code == 403 and response.json()["code"] == "step_up_required"
    requester.step_up(clock, "features.manage")  # a proof for another purpose does not do
    response, _ = ask(requester, clock, client, step_up=False)
    assert response.status_code == 403
    assert ask(requester, clock, client, reason="  ")[0].status_code == 400
    response, _ = ask(requester, clock, client, version=None)
    assert response.status_code == 428 and response.json()["code"] == "version_required", response.content
    response, _ = ask(requester, clock, client, version=2)
    assert response.status_code == 409 and response.json()["code"] == "stale_version"
    assert not SigningRequest.objects.exists()  # guard: unscoped-ok: test
    refused = [e.details["refusal"] for e in events("features.sign_requested") if e.outcome == "refused"]
    assert "step_up_required" in refused and "stale_version" in refused


def test_asking_without_a_chosen_package_or_for_an_archived_client_is_refused(requester, clock):
    client = make_client()
    response, _ = ask(requester, clock, client, version=0)
    assert response.status_code == 400  # version 0 is not a chosen package's version
    response, _ = ask(requester, clock, client, version=None)
    assert response.status_code == 428
    choose_for(client)
    Client.objects.filter(pk=client.pk).update(status=Client.Status.ARCHIVED)
    response, _ = ask(requester, clock, client)
    assert response.status_code in (404, 409)
    assert not SigningRequest.objects.exists()  # guard: unscoped-ok: test


def test_reads_need_a_features_permission_and_a_client_reader_and_never_give_the_bytes(requester, clock, key):
    client = make_client()
    req = make_request(requester, client)
    signer.sign(req.pk)
    for path in (f"/api/clients/{client.pk}/features/requests/", f"/api/clients/{client.pk}/features/files/"):
        response = requester.get(path)
        assert response.status_code == 200 and len(response.json()["results"]) == 1
        assert "content" not in response.json()["results"][0]
    assert requester.get(f"/api/features/requests/{req.pk}/").json()["state"] == "signed"
    manager = sign_in(clock, "manager@example.test", {"features.manage": "all", "clients.view": "all"})
    assert manager.get(f"/api/clients/{client.pk}/features/files/").status_code == 200
    outsider = sign_in(clock, "outsider@example.test", {"clients.view": "all"})
    assert outsider.get(f"/api/clients/{client.pk}/features/files/").status_code == 403
    assert outsider.get(f"/api/features/requests/{req.pk}/").status_code == 403


# --- signing: an addition, a first file -------------------------------------------------------------------------------


def test_a_first_file_signs_at_once_in_the_platforms_format(requester, key):
    client = make_client()
    req = make_request(requester, client)
    before = int(timezone.now().timestamp())
    assert signer.sign(req.pk) == "signed"
    row = file_of(req)
    payload = verify(row, client.slug)  # the platform's verifier accepts it
    assert payload.enabled == (A, B) and payload.version >= before
    assert payload.expires_at - payload.issued_at == 30 * 24 * 3600 and payload.issued_at >= before
    assert row.signer_fingerprint == key.fingerprint and len(bytes(row.content)) <= 65536
    req.refresh_from_db()
    assert (req.state, req.risky, req.hold_started_at) == ("signed", False, None)
    assert signer.sign(req.pk) == "signed"  # again: nothing more
    assert FeatureFile.objects.count() == 1  # guard: unscoped-ok: test


def test_an_addition_against_the_base_is_not_held(requester, key):
    client = make_client()
    confirmed_file(client, [A])
    req = make_request(requester, client, [A, B])
    before = int(timezone.now().timestamp())
    assert signer.sign(req.pk) == "signed"
    after = int(timezone.now().timestamp())  # the clock may tick a second while signing (CI flake of 16 Dec)
    assert max(11, before) <= verify(file_of(req), client.slug).version <= max(11, after)


def test_the_version_is_last_plus_one_when_that_is_ahead_of_the_clock(requester, key):
    client = make_client()
    ahead = int(timezone.now().timestamp()) + 10_000
    confirmed_file(client, [A], version=ahead)
    req = make_request(requester, client, [A, B])
    signer.sign(req.pk)
    assert file_of(req).version == ahead + 1


def test_the_signed_event_is_chained_by_the_worker_without_signature_key_or_file(requester, key):
    client = make_client()
    req = make_request(requester, client)
    signer.sign(req.pk)
    assert signing.chain_sign_events() == 2  # the key generation and the file
    (event,) = events("features.file_signed")
    row = file_of(req)
    assert event.actor_label == "system" and event.details["version"] == row.version
    assert event.details["fingerprint"] == key.fingerprint and event.details["features"] == [A, B]
    text = str(event.details)
    assert "signature" not in text and bytes(row.content).decode() not in text
    assert signing.chain_sign_events() == 0  # nothing twice


# --- holds (design/signer.md §5) ------------------------------------------------------------------------------------


def test_a_removal_is_held_with_every_owner_told_and_signed_only_after_the_full_hold(
    requester, key, owner, monkeypatch, django_capture_on_commit_callbacks
):
    client = make_client()
    confirmed_file(client, [A, B])
    req = make_request(requester, client, [A])
    assert signer.sign(req.pk) == "held"
    req.refresh_from_db()
    assert req.state == "held" and req.risky and req.hold_started_at is not None and req.hold_seal
    assert not FeatureFile.objects.filter(request=req).exists()  # guard: unscoped-ok: test
    with django_capture_on_commit_callbacks(execute=True):
        signing.chain_sign_events()
    alert = Alert.objects.get(kind="features.hold")  # guard: unscoped-ok: test
    assert alert.severity == "critical" and client.name in alert.text and B in alert.text
    assert requester.user.email in alert.text and "Customer asked" in alert.text
    assert Notification.objects.filter(alert=alert, channel="telegram").exists()  # guard: unscoped-ok: test
    assert any(owner.user.email in message.to for message in mail.outbox)
    (held,) = events("features.hold_started")
    assert held.details["removed"] == [B] and held.details["hold_minutes"] == 60

    later(monkeypatch, 59)
    assert signer.sign(req.pk) == "held"  # no early release
    later(monkeypatch, 61)
    assert signer.sign(req.pk) == "signed"
    assert verify(file_of(req), client.slug).enabled == (A,)
    signing.chain_sign_events()
    alert.refresh_from_db()
    assert alert.resolved_at is not None


def test_a_hold_start_written_by_anyone_but_the_signer_is_never_trusted(requester, key):
    """T5: web can write the request row, but not a hold the signer accepts (the seal needs SIGN_KEK)."""
    client = make_client()
    confirmed_file(client, [A, B])
    req = make_request(requester, client, [A])
    long_ago = timezone.now() - timedelta(hours=3)
    SigningRequest.objects.filter(pk=req.pk).update(  # guard: unscoped-ok: test (a forged row)
        state=State.HELD, hold_started_at=long_ago, hold_seal="0" * 64, risky=False
    )
    assert signer.sign(req.pk) == "held"
    req.refresh_from_db()
    assert req.hold_started_at > long_ago + timedelta(hours=2)  # started again, from the signer's clock
    assert not FeatureFile.objects.filter(request=req).exists()  # guard: unscoped-ok: test
    # a valid seal of another request does not move either
    other = make_request(requester, client, [A])
    the_plan = signer.plan(req, client)
    SigningRequest.objects.filter(pk=other.pk).update(  # guard: unscoped-ok: test
        hold_started_at=long_ago, hold_seal=signer._hold_seal(req, the_plan, long_ago)
    )
    assert signer.sign(other.pk) == "held"
    other.refresh_from_db()
    assert other.hold_started_at > long_ago + timedelta(hours=2)


def test_a_held_request_rewritten_by_web_is_held_again_with_a_new_notice(requester, key, monkeypatch):
    """T5: web rewrites a held request (another set) during its hour. The seal covers what the Owners were told, so
    the signer does not sign the new content when the old hour ends: it starts a new hold and pages again."""
    client = make_client()
    confirmed_file(client, [A, B])
    req = make_request(requester, client, [A])  # removes B
    assert signer.sign(req.pk) == "held"
    signing.chain_sign_events()
    first = Alert.objects.get(dedupe=signer.hold_dedupe(req.pk), resolved_at__isnull=True)  # guard: unscoped-ok: test
    later(monkeypatch, 30)
    SigningRequest.objects.filter(pk=req.pk).update(features=[B])  # guard: unscoped-ok: test (now removes A)
    later(monkeypatch, 61)
    assert signer.sign(req.pk) == "held"  # the old hour does not cover the new content
    assert not FeatureFile.objects.filter(request=req).exists()  # guard: unscoped-ok: test
    signing.chain_sign_events()
    assert len(events("features.hold_started")) == 2
    first.refresh_from_db()
    assert first.resolved_at is not None  # closed, so the new hold pages
    second = Alert.objects.get(dedupe=signer.hold_dedupe(req.pk), resolved_at__isnull=True)  # guard: unscoped-ok: test
    assert second.pk != first.pk and "remove" in second.text
    later(monkeypatch, 61 + 61)
    assert signer.sign(req.pk) == "signed"
    assert verify(file_of(req), client.slug).enabled == (B,)


def test_an_old_held_request_revived_by_web_with_new_content_is_held_again(requester, key, monkeypatch):
    """T5: web sets a long-cancelled request back to held, with its old valid seal but another client and set."""
    client, victim = make_client(), make_client()
    confirmed_file(client, [A, B])
    confirmed_file(victim, [A, B])
    req = make_request(requester, client, [A])
    assert signer.sign(req.pk) == "held"
    SigningRequest.objects.filter(pk=req.pk).update(state=State.CANCELLED)  # guard: unscoped-ok: test
    later(monkeypatch, 24 * 60)
    SigningRequest.objects.filter(pk=req.pk).update(  # guard: unscoped-ok: test (the revived, rewritten row)
        state=State.HELD, client=victim, features=[B]
    )
    assert signer.sign(req.pk) == "held"  # a new hold, from the signer's clock, with a new notice
    assert not FeatureFile.objects.filter(request=req).exists()  # guard: unscoped-ok: test
    signing.chain_sign_events()
    assert len(events("features.hold_started")) == 2


def test_a_suspension_is_held(requester, key):
    client = make_client(status=Client.Status.SUSPENDED)
    req = make_request(requester, client, [A], kind="suspend")
    assert signer.sign(req.pk) == "held"


@pytest.mark.parametrize("kind", ["suspend", "unsuspend"])
def test_a_suspend_or_un_suspend_needs_clients_suspend_not_features_sign(clock, key, kind):
    """PR 3i: the signer re-checks clients.suspend for a suspend or un-suspend (design/phase-3.md §3.5), and
    features.sign for everything else; holding the other one is not enough."""
    status = Client.Status.SUSPENDED if kind in ("suspend",) else Client.Status.ACTIVE
    signs_only = sign_in(clock, "signs.only@example.test", {SIGN: "all", "clients.view": "all"})
    refused = _refusal(make_request(signs_only, make_client(status=status), [A], kind=kind))
    assert refused == "requester_lacks_permission"
    suspends_only = sign_in(clock, "suspends.only@example.test", {"clients.suspend": "all", "clients.view": "all"})
    decided = "held" if kind in ("suspend",) else "signed"  # an un-suspend is not held (owner, 17 Dec)
    assert signer.sign(make_request(suspends_only, make_client(status=status), [A], kind=kind).pk) == decided
    assert _refusal(make_request(suspends_only, make_client(), [A])) == "requester_lacks_permission"


def test_an_un_suspension_is_signed_at_once_with_no_hold_and_drops_suspended_mode(requester, key):
    """Owner, 17 Dec: resume is immediate. The un-suspend still goes through the signer and every one of its re-checks
    (the requester, the step-up, the set), but no hold starts, no hold notice is sent and nothing waits."""
    client = make_client()
    confirmed_file(client, [A, "suspended_mode"])
    req = make_request(requester, client, [A], kind="unsuspend")
    assert signer.sign(req.pk) == "signed"
    req.refresh_from_db()
    assert req.hold_started_at is None and req.hold_seal == "" and req.risky is True  # it changes suspended mode
    assert "suspended_mode" not in verify(file_of(req), client.slug).enabled
    signing.chain_sign_events()
    assert not events("features.hold_started")
    assert not Alert.objects.filter(kind="features.hold").exists()
    # and its re-checks still bite: a requester without clients.suspend is refused, never signed
    drop_sign(requester)
    other = make_request(requester, make_client(), [A], kind="unsuspend")
    assert _refusal(other) == "requester_lacks_permission"


X, Y = "lecture_studio", "parent_portal"


def _newer_file(client, enabled, state, version=11, private=None) -> FeatureFile:
    """A file signed after the base and not confirmed (signed, delivered or failed): the person's latest choice."""
    row = confirmed_file(client, enabled, version=version, private=private)
    FeatureFile.objects.filter(pk=row.pk).update(state=state)  # guard: unscoped-ok: test
    return row


def _sign_after_hold(monkeypatch, req, minutes) -> list[str]:
    assert signer.sign(req.pk) == "held"
    later(monkeypatch, minutes)
    assert signer.sign(req.pk) == "signed"
    row = file_of(req)
    assert list(verify(row, req.client.slug).enabled) == row.enabled  # the signed payload says the same
    return row.enabled


@pytest.mark.parametrize(
    ("base", "newer", "state"),
    [
        ([A, B, X], [A, B], "signed"),  # (a) v6 removes X, signed, not confirmed
        ([A, B, X], [A, B], "delivered"),
        ([A, B, X], [A, B], "failed"),  # (b) v6 failed: still the latest intent
        ([A, B], [A, B, Y], "signed"),  # (c) v6 adds Y
        ([A, B], [A, B, Y], "failed"),
    ],
)
def test_a_suspension_is_built_on_the_newest_signed_file_and_the_un_suspension_restores_it(
    requester, key, monkeypatch, base, newer, state
):
    """PR 3i review: a file newer than the base (not confirmed) is the latest intent. The suspension is not refused
    for it: its file is that set plus suspended_mode (never the base's set, which would silently bring X back or drop
    Y for good once un-suspended), and the un-suspension gives back that set. The hold notices remove nothing. The
    request's own list (the base's set here) is never trusted: the signer re-reads the source under its locks."""
    newer = catalog.ordered(newer)  # files list keys in the catalog's order
    client = make_client(status=Client.Status.SUSPENDED)
    confirmed_file(client, base, version=10)
    _newer_file(client, newer, state)
    suspend = make_request(requester, client, base, kind="suspend")
    assert _sign_after_hold(monkeypatch, suspend, 16) == catalog.ordered([*newer, "suspended_mode"])
    Client.objects.filter(pk=client.pk).update(status=Client.Status.ACTIVE)  # guard: unscoped-ok: test
    unsuspend = make_request(requester, client, base, kind="unsuspend")
    assert signer.sign(unsuspend.pk) == "signed"  # no hold (owner, 17 Dec)
    assert file_of(unsuspend).enabled == newer
    assert file_of(unsuspend).version > file_of(suspend).version > 11
    signing.chain_sign_events()
    held = events("features.hold_started")  # the suspend's only
    assert [event.details["removed"] for event in held] == [[]]
    assert [event.details["features"] for event in held] == [catalog.ordered([*newer, "suspended_mode"])]


def test_with_no_newer_file_a_suspension_is_built_on_the_base(requester, key, monkeypatch):
    client = make_client(status=Client.Status.SUSPENDED)
    confirmed_file(client, [A, B, X], version=10)
    suspend = make_request(requester, client, [A], kind="suspend")  # the request's list is not what is signed
    assert _sign_after_hold(monkeypatch, suspend, 16) == catalog.ordered([A, B, X, "suspended_mode"])
    Client.objects.filter(pk=client.pk).update(status=Client.Status.ACTIVE)  # guard: unscoped-ok: test
    unsuspend = make_request(requester, client, [A], kind="unsuspend")
    assert signer.sign(unsuspend.pk) == "signed" and file_of(unsuspend).enabled == catalog.ordered([A, B, X])


def test_a_newer_file_that_does_not_verify_refuses_the_suspension_with_an_alert(requester, key):
    client = make_client(status=Client.Status.SUSPENDED)
    confirmed_file(client, [A, B, X], version=10)
    _newer_file(client, [A, B], "signed", private=Ed25519PrivateKey.generate())  # no key of the panel signed it
    assert _refusal(make_request(requester, client, [A, B, X], kind="suspend")) == "base_not_genuine"


def test_a_migrated_servers_removal_is_held_not_a_first_file(requester, key, monkeypatch):
    """The server still runs a file signed by the owner's old key: the base is that verified payload, through the
    stored verify-only (external) key. Without the external key it would look like a first file."""
    old = Ed25519PrivateKey.generate()
    client = make_client()
    now = int(timezone.now().timestamp())
    installed = signer.build_file(
        old, client=client.slug, version=5, issued_at=now - 60, expires_at=now + 86400, enabled=[A, B]
    )
    monkeypatch.setattr(signer, "installed_file", lambda c: installed if c.pk == client.pk else None)
    assert signer.base_of(client).source == "none"  # the old key is not known yet
    signer.add_external_key(signer.b64url_encode(old.public_key().public_bytes_raw()))
    base = signer.base_of(client)
    assert (base.source, base.enabled) == ("installed", (A, B))
    req = make_request(requester, client, [A])
    assert signer.sign(req.pk) == "held"
    req.refresh_from_db()
    assert req.risky is True


def test_an_installed_file_for_another_client_is_not_a_base(key, monkeypatch):
    client, other = make_client(), make_client()
    now = int(timezone.now().timestamp())
    private = signer._private_key(key)
    installed = signer.build_file(
        private, client=other.slug, version=5, issued_at=now, expires_at=now + 99, enabled=[A]
    )
    monkeypatch.setattr(signer, "installed_file", lambda c: installed)
    assert signer.base_of(client).source == "none"


def test_an_owner_cancels_a_held_request_with_a_step_up(requester, key, owner, clock):
    client = make_client()
    confirmed_file(client, [A, B])
    req = make_request(requester, client, [A])
    signer.sign(req.pk)
    path = f"/api/features/requests/{req.pk}/cancel/"
    requester.step_up(clock, "features.hold_cancel")
    response = requester.send("post", path)
    assert response.status_code == 403 and response.json()["code"] == "owner_required"
    assert owner.send("post", path).status_code == 403  # no step-up
    owner.step_up(clock, "features.hold_cancel")
    response = owner.send("post", path)
    assert response.status_code == 200 and response.json()["state"] == "cancelled"
    assert signer.sign(req.pk) == "cancelled"
    assert not FeatureFile.objects.filter(request=req).exists()  # guard: unscoped-ok: test
    owner.step_up(clock, "features.hold_cancel")
    assert owner.send("post", path).status_code == 409
    assert [e.outcome for e in events("features.sign_cancelled")] == ["refused", "refused", "success"]


def _revive(req, **fields) -> None:
    """T5: web writes the decided row back to an undecided state, with its old seal and content unchanged."""
    values = {"state": State.HELD, "decided_at": None, "cancelled_by": None, "refusal": "", **fields}
    SigningRequest.objects.filter(pk=req.pk).update(**values)  # guard: unscoped-ok: test (a forged row)


@pytest.mark.parametrize("signer_saw_the_cancel", [False, True])
def test_a_cancelled_request_revived_by_web_is_never_signed(
    requester, key, owner, clock, monkeypatch, signer_saw_the_cancel
):
    """PR #55 re-verify, PR #59 review note: an Owner cancels a held request; web then sets the row back to held with
    its old valid seal and the same content. The signer finds the cancel in the append-only log and refuses, whether
    or not it ever saw the request cancelled."""
    client = make_client()
    confirmed_file(client, [A, B])
    req = make_request(requester, client, [A])  # removes B: held
    assert signer.sign(req.pk) == "held"
    req.refresh_from_db()
    seal, started = req.hold_seal, req.hold_started_at
    owner.step_up(clock, "features.hold_cancel")
    assert owner.send("post", f"/api/features/requests/{req.pk}/cancel/").status_code == 200
    if signer_saw_the_cancel:
        assert signer.sign(req.pk) == "cancelled"
    _revive(req)
    req.refresh_from_db()
    assert (req.state, req.hold_seal, req.hold_started_at) == (State.HELD, seal, started)  # the old seal still holds
    later(monkeypatch, 61)
    assert signer.sign(req.pk) == "cancelled"
    assert signer.sign_due() >= 0 and signer.sign(req.pk) == "cancelled"  # the sweep and a retry change nothing
    req.refresh_from_db()
    assert req.state == State.CANCELLED
    assert not FeatureFile.objects.filter(request=req).exists()  # guard: unscoped-ok: test
    _revive(req, state=State.PENDING)  # again, as pending this time
    assert signer.sign(req.pk) == "cancelled"
    assert not FeatureFile.objects.filter(request=req).exists()  # guard: unscoped-ok: test
    signing.chain_sign_events()
    refused = [e for e in events("features.sign_refused") if e.details["request_id"] == str(req.pk)]
    assert [e.details["refusal"] for e in refused] == [signer.REVIVED, signer.REVIVED]
    alert = Alert.objects.get(kind=signer.REFUSAL_ALERT, resolved_at__isnull=True)  # guard: unscoped-ok: test
    assert alert.severity == "critical" and "cancelled" in alert.text and alert.times_seen == 2


def test_a_refused_or_signed_request_revived_by_web_is_never_signed_again(requester, key, monkeypatch):
    other = make_client()
    signed = make_request(requester, other, [A])
    assert signer.sign(signed.pk) == "signed"  # a first file: at once
    assert FeatureFile.objects.filter(client=other).count() == 1  # guard: unscoped-ok: test
    client = make_client()
    confirmed_file(client, [A, B])
    refused = make_request(requester, client, [A])
    assert signer.sign(refused.pk) == "held"
    drop_sign(requester)
    later(monkeypatch, 61)
    assert signer.sign(refused.pk) == "refused"
    for row, decided in ((refused, "refused"), (signed, "signed")):
        _revive(row)
        assert signer.sign(row.pk) == decided  # the outbox row says so, before the worker chains it
        signing.chain_sign_events()
        _revive(row, state=State.PENDING)
        assert signer.sign(row.pk) == decided  # and the log says so after
        row.refresh_from_db()
        assert row.state == decided
    assert FeatureFile.objects.filter(client=other).count() == 1  # guard: unscoped-ok: test (never a second file)
    assert not FeatureFile.objects.filter(request=refused).exists()  # guard: unscoped-ok: test


def test_a_request_with_no_recorded_decision_is_not_affected(requester, key):
    """A cancel that failed (refused, no step-up) is no decision: the request is still signed after its hold."""
    client = make_client()
    req = make_request(requester, client, [A])
    assert signer.recorded_decision(req) is None
    assert signer.sign(req.pk) == "signed"  # a first file
    assert signer.recorded_decision(req) == State.SIGNED


def test_a_recheck_that_fails_after_the_hold_refuses(requester, key, monkeypatch):
    client = make_client()
    confirmed_file(client, [A, B])
    req = make_request(requester, client, [A])
    assert signer.sign(req.pk) == "held"
    drop_sign(requester)  # the requester lost features.sign meanwhile
    later(monkeypatch, 61)
    assert signer.sign(req.pk) == "refused"
    req.refresh_from_db()
    assert req.refusal == "requester_lacks_permission"


def test_the_sweep_takes_held_and_lost_requests_only(requester, key, monkeypatch):
    client, other = make_client(), make_client()
    confirmed_file(client, [A, B])
    held = make_request(requester, client, [A])
    signer.sign(held.pk)
    lost = make_request(requester, other)
    # guard: unscoped-ok: test (a request whose task was lost five minutes ago)
    five_ago = timezone.now() - timedelta(minutes=5)
    SigningRequest.objects.filter(pk=lost.pk).update(created_at=five_ago, step_up_at=five_ago)
    fresh = make_request(requester, make_client())
    assert signer.sign_due() == 2  # the held one (still held) and the lost one
    states = dict(SigningRequest.objects.values_list("pk", "state"))  # guard: unscoped-ok: test
    assert (states[held.pk], states[lost.pk], states[fresh.pk]) == ("held", "signed", "pending")
    later(monkeypatch, 61)
    signer.sign_due()
    held.refresh_from_db()
    assert held.state == "signed"


# --- every re-check (design/phase-3.md §3.5) --------------------------------------------------------------------------


def _refusal(req) -> str:
    assert signer.sign(req.pk) == "refused"
    req.refresh_from_db()
    assert not FeatureFile.objects.filter(request=req).exists()  # guard: unscoped-ok: test
    return req.refusal


def test_the_requester_must_be_active_enrolled_and_hold_features_sign(requester, key):
    client = make_client()
    req = make_request(requester, client)
    StaffUser.objects.filter(pk=requester.user.pk).update(is_active=False)
    assert _refusal(req) == "requester_inactive"
    StaffUser.objects.filter(pk=requester.user.pk).update(is_active=True, totp_confirmed_at=None)
    assert _refusal(make_request(requester, client)) == "requester_not_enrolled"
    StaffUser.objects.filter(pk=requester.user.pk).update(totp_confirmed_at=timezone.now())
    drop_sign(requester)
    assert _refusal(make_request(requester, client)) == "requester_lacks_permission"
    assert _refusal(make_request(None, client)) == "requester_inactive"


def test_the_step_up_must_have_been_fresh_when_the_request_was_made(requester, key, clock):
    client = make_client()
    stale = make_request(requester, client, step_up_at=timezone.now() - timedelta(minutes=6))
    assert _refusal(stale) == "step_up_not_fresh"
    assert _refusal(make_request(requester, client, step_up_at=None)) == "step_up_not_fresh"
    stranger = sign_in(clock, "stranger@example.test", {SIGN: "all"})
    foreign = session_of(stranger.user).pk
    assert _refusal(make_request(requester, client, step_up_session_ref=foreign)) == "step_up_not_fresh"
    assert _refusal(make_request(requester, client, reason=" ")) == "no_reason"


def test_every_key_is_in_the_catalog_and_released(requester, key):
    client = make_client()
    assert _refusal(make_request(requester, client, [A, "no_such_feature"])) == "set_unknown_feature"
    assert _refusal(make_request(requester, client, [A, "vstream_video", "lecture_studio"])) == "set_unreleased_feature"


def test_archived_and_held_are_refused(requester, key):
    archived = make_client(status=Client.Status.ARCHIVED)
    assert _refusal(make_request(requester, archived)) == "client_archived"
    held = make_client()
    FeaturesHold.objects.create(client=held, reason="restore")  # guard: unscoped-ok: test
    assert _refusal(make_request(requester, held)) == "client_on_hold"
    # a rotation is built (P-ROT): its refusals and S-V7 are in test_signer_rotation.py and test_rotation_vector.py


def test_suspended_mode_follows_the_status_only(requester, key, django_capture_on_commit_callbacks):
    client = make_client()
    confirmed_file(client, [A, "suspended_mode"])  # the base says suspended, the client is active
    assert _refusal(make_request(requester, client, [A])) == "suspended_mode_mismatch"
    with django_capture_on_commit_callbacks(execute=True):
        signing.chain_sign_events()
    alert = Alert.objects.get(kind="features.sign_refused")  # guard: unscoped-ok: test
    assert alert.severity == "critical" and "suspended_mode_mismatch" in alert.text
    suspended = make_client(status=Client.Status.SUSPENDED)
    assert _refusal(make_request(requester, suspended, [A])) == "end_suspension_first"  # no file yet
    for base in ([A], [A, "suspended_mode"]):  # nor with one: a suspend was cancelled, or signed
        with_file = make_client(status=Client.Status.SUSPENDED)
        confirmed_file(with_file, base)
        assert _refusal(make_request(requester, with_file, [A])) == "end_suspension_first"
    assert signer.renew_client(with_file.slug).kind == "renewal"  # a suspended client's renewal still works
    renewal = SigningRequest.objects.get(client=with_file, kind="renewal")  # guard: unscoped-ok: test
    assert signer.sign(renewal.pk) == "signed" and file_of(renewal).enabled == [A, "suspended_mode"]
    assert _refusal(make_request(requester, make_client(), kind="suspend")) == "client_not_suspended"
    assert _refusal(make_request(requester, suspended, kind="unsuspend")) == "client_suspended"


def test_a_pending_file_blocks_package_changes_and_renewals(requester, key):
    client = make_client()
    first = make_request(requester, client)
    signer.sign(first.pk)  # signed, not confirmed (3h)
    assert _refusal(make_request(requester, client, [A])) == "file_pending"
    assert _refusal(make_request(None, client, kind="renewal")) == "file_pending"
    FeatureFile.objects.filter(request=first).update(state="failed")  # guard: unscoped-ok: test
    assert signer.sign(make_request(requester, client, [A]).pk) == "signed"


def test_a_file_over_the_size_limit_is_refused(requester, key, monkeypatch):
    monkeypatch.setattr(signer, "MAX_FILE_BYTES", 100)
    assert _refusal(make_request(requester, make_client())) == "too_large"


def test_no_active_key_no_sign_kek_and_a_forged_base_are_refused(requester, kek, settings):
    client = make_client()
    assert _refusal(make_request(requester, client)) == "no_active_key"
    settings.SIGN_KEK = ""
    assert _refusal(make_request(requester, client)) == "sign_kek_missing"
    settings.SIGN_KEK = kek
    signer.generate_key()
    row = confirmed_file(client, [A])
    FeatureFile.objects.filter(pk=row.pk).update(content=bytes(row.content).replace(b'"payload": "e', b'"payload": "f'))
    assert _refusal(make_request(requester, client)) == "base_not_genuine"
    alerting = SignEvent.objects.exclude(alert_kind="").values_list("details", flat=True)  # guard: unscoped-ok: test
    assert {d["refusal"] for d in alerting} == {"no_active_key", "sign_kek_missing", "base_not_genuine"}


# --- renewal, holds after a restore --------------------------------------------------------------------------------


def test_renewal_resigns_the_verified_base_at_ten_days_left(key):
    soon, later_client = make_client(), make_client()
    confirmed_file(soon, [B, A], expires_in=timedelta(days=9))  # payload order kept
    confirmed_file(later_client, [A], expires_in=timedelta(days=20))
    assert signer.renew_due() == 1
    req = SigningRequest.objects.get(kind="renewal", client=soon, state="signed")  # guard: unscoped-ok: test
    payload = verify(file_of(req), soon.slug)
    assert payload.enabled == (B, A) and req.requested_by_id is None and req.risky is False
    assert signer.renew_due() == 0  # a pending file now: nothing until it is confirmed (3h)


def test_renewal_refuses_with_an_alert_when_suspended_mode_disagrees(key):
    client = make_client(status=Client.Status.SUSPENDED)
    confirmed_file(client, [A], expires_in=timedelta(days=3))
    signer.renew_due()
    req = SigningRequest.objects.get(kind="renewal", client=client, state="refused")  # guard: unscoped-ok: test
    assert req.refusal == "suspended_mode_mismatch"
    assert SignEvent.objects.filter(alert_kind="features.sign_refused").exists()  # guard: unscoped-ok: test


def test_features_hold_all_after_a_restore_stops_renewals_but_not_a_suspension(requester, key, capsys):
    from django.core.management import call_command

    client, archived = make_client(status=Client.Status.SUSPENDED), make_client(status=Client.Status.ARCHIVED)
    confirmed_file(client, [A], expires_in=timedelta(days=3))
    call_command("features_hold", "--all")
    call_command("features_hold", "--all")  # again: nothing new
    assert set(FeaturesHold.objects.values_list("client_id", "reason")) == {
        (client.pk, "restore")
    }  # guard: unscoped-ok: test
    assert "1 client(s) newly on hold" in capsys.readouterr().out
    assert archived.pk not in set(FeaturesHold.objects.values_list("client_id", flat=True))  # guard: unscoped-ok: test
    signer.renew_due()
    assert SigningRequest.objects.get(kind="renewal").refusal == "client_on_hold"  # guard: unscoped-ok: test
    assert signer.sign(make_request(requester, client, [A], kind="suspend").pk) == "held"
    signing.chain_sign_events()
    (event,) = events("features.client_hold_set")
    assert event.actor_label == "host" and event.details == {"reason": "restore"}


# --- S-V5: a restored panel signs again with the offline SIGN_KEK alone ----------------------------------------------


def test_a_restored_panel_signs_again_with_the_offline_sign_kek_alone(requester, settings):
    offline = new_kek()  # what the owner keeps offline; the database backup never holds it
    settings.SIGN_KEK = offline
    key = signer.generate_key()
    client = make_client()
    signer.sign(make_request(requester, client).pk)
    # the restore: the database comes back (the key row is in it, encrypted); the env file is new
    settings.SIGN_KEK = new_kek()
    second = make_request(requester, make_client())
    assert _refusal(second) == "key_does_not_decrypt"
    settings.SIGN_KEK = offline  # the offline copy put back into the new env file
    third = make_request(requester, make_client())
    assert signer.sign(third.pk) == "signed" and file_of(third).signer_fingerprint == key.fingerprint


def test_the_key_is_bound_to_its_row(key):
    other = SigningKey.objects.create(  # guard: unscoped-ok: test
        state="retired",
        public_key="x" * 43,
        fingerprint="y",
        private_nonce=key.private_nonce,
        private_ciphertext=key.private_ciphertext,
    )
    with pytest.raises(signer.Refusal) as refused:
        signer._private_key(other)
    assert refused.value.code in ("key_does_not_decrypt",)


# --- S-V6: two signings for one client at once ----------------------------------------------------------------------


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_two_signings_at_once_never_share_a_version(settings):
    """Two writers race for one client with one frozen clock: the client's row lock serialises them, so the versions
    are now and now + 1. Through the whole signer, the second request then meets the pending rule (§3.5)."""
    settings.SIGN_KEK = new_kek()
    signer.generate_key()
    client = make_client()
    now_s = int(timezone.now().timestamp())
    barrier, versions = threading.Barrier(2), []

    def write():
        try:
            barrier.wait()
            with transaction.atomic():
                Client.objects.select_for_update(no_key=True).get(pk=client.pk)  # guard: unscoped-ok: test
                version = signer.next_version(client, now_s)
                req = make_request(None, client, kind="renewal")
                FeatureFile.objects.create(  # guard: unscoped-ok: test
                    client=client,
                    version=version,
                    issued_at=timezone.now(),
                    expires_at=timezone.now(),
                    request=req,
                    content=b"x",
                    sha256="0" * 64,
                    signer_fingerprint="x",
                )
                versions.append(version)
        finally:
            connection.close()

    threads = [threading.Thread(target=write) for _ in range(2)]
    [thread.start() for thread in threads]
    [thread.join() for thread in threads]
    assert sorted(versions) == [now_s, now_s + 1]


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_two_requests_signed_at_once_give_one_file_and_one_pending_refusal(settings, clock):
    settings.SIGN_KEK = new_kek()
    signer.generate_key()
    requester = sign_in(clock, "racer@example.test", {SIGN: "all", "clients.view": "all"})
    client = make_client()
    first, second = make_request(requester, client), make_request(requester, client, [A])
    barrier, results = threading.Barrier(2), []

    def run(pk):
        try:
            barrier.wait()
            results.append(signer.sign(pk))
        finally:
            connection.close()

    threads = [threading.Thread(target=run, args=(pk,)) for pk in (first.pk, second.pk)]
    [thread.start() for thread in threads]
    [thread.join() for thread in threads]
    assert sorted(results) == ["refused", "signed"]
    assert FeatureFile.objects.filter(client=client).count() == 1  # guard: unscoped-ok: test
