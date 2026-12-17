"""A suspend's 15-minute hold, its early approval by a second Owner, and the immediate un-suspend (owner, 17 Dec;
design/signer.md §5, design/phase-3.md §4.1).

- a suspend is held ``FEATURES_SUSPEND_HOLD_MINUTES`` (15) and ends on its own; every other held kind keeps
  ``FEATURES_HOLD_MINUTES`` (60) and has no early approval;
- a second, different Owner may approve a held suspend now (step-up ``features.suspend_approve``); the signer verifies
  that approval again under its locks and signs at once; the requester can never approve their own;
- any Owner may still cancel during the hold, and a cancel and an approval never both take effect;
- an un-suspend is signed at once, with no hold, after the signer's same re-checks.

Test-only keys made in the run; no server. Neutral names only."""

from __future__ import annotations

import threading
from datetime import datetime, timedelta
from unittest import mock

import pytest
from django.core import mail
from django.db import connection
from django.utils import timezone

from accounts.services import STEP_UP_PURPOSES
from deployments import suspension as deployments_suspension
from features import signer, signing
from features.exceptions import Conflict
from features.models import FeatureFile, SignEvent, SigningRequest, hold_minutes
from fleet.models import Client
from notifications.models import Alert
from tests.features.conftest import events, make_client, sign_in
from tests.features.test_signer import (
    A,
    B,
    confirmed_file,
    file_of,
    later,
    make_request,
    new_kek,
    session_of,
    verify,
)
from tests.features.test_suspension import requests_of
from tests.rbac import conftest as rbac_conftest
from tests.rbac.conftest import as_request

commit_per_request = rbac_conftest.commit_per_request  # a fixture: on_commit callbacks run at each request's end

APPROVE = "features.suspend_approve"
CANCEL = "features.hold_cancel"
PERMS = {"clients.suspend": "all", "clients.view": "all"}
State = SigningRequest.State


@pytest.fixture
def kek(settings):
    settings.SIGN_KEK = new_kek()
    return settings.SIGN_KEK


@pytest.fixture
def key(db, kek):
    return signer.generate_key()


@pytest.fixture
def requester(db, clock):
    return sign_in(clock, "approval.signer@example.test", {"features.sign": "all", "clients.view": "all"})


@pytest.fixture
def suspender(db, clock):
    return sign_in(clock, "suspender@example.test", PERMS)


@pytest.fixture
def first_owner(db, clock):
    return sign_in(clock, "first.owner@example.test", owner=True)


@pytest.fixture
def second_owner(db, clock):
    return sign_in(clock, "second.owner@example.test", owner=True)


def suspend(actor, clock, client=None) -> tuple[Client, SigningRequest]:
    """A suspend asked for through the API and held by the signer (its hold starts on its first run)."""
    client = client or make_client()
    confirmed_file(client, [A, B])
    actor.step_up(clock, "clients.suspend")
    with mock.patch("features.tasks.sign.delay"):
        response = actor.send("post", f"/api/clients/{client.pk}/suspend/", {"reason": "Overdue", "version": 1})
    assert response.status_code == 202, response.content
    (req,) = requests_of(client)
    assert signer.sign(req.pk) == "held"
    req.refresh_from_db()
    return client, req


def approve(actor, clock, client, req, *, step_up=True, note=""):
    if step_up:
        actor.step_up(clock, APPROVE)
    with mock.patch("features.tasks.sign.delay") as delay:
        body = {"request": str(req.pk)} | ({"reason": note} if note else {})
        response = actor.send("post", f"/api/clients/{client.pk}/suspend/approve/", body)
    return response, delay


def cancel(actor, clock, req):
    actor.step_up(clock, CANCEL)
    return actor.send("post", f"/api/features/requests/{req.pk}/cancel/")


def no_file(req) -> bool:
    return not FeatureFile.objects.filter(request=req).exists()


def dropped(req) -> list[str]:
    rows = SignEvent.objects.filter(action="features.hold_approval_refused", details__request_id=str(req.pk))
    return [row.details["refusal"] for row in rows.order_by("created_at")]


# --- the hold's length ------------------------------------------------------------------------------------------------


def test_the_purpose_is_known_and_the_lengths_are_settings(settings):
    assert APPROVE in STEP_UP_PURPOSES
    assert (settings.FEATURES_SUSPEND_HOLD_MINUTES, settings.FEATURES_HOLD_MINUTES) == (15, 60)
    assert hold_minutes("suspend") == 15
    assert {hold_minutes(kind) for kind in ("sign", "rotation", "mac_rotation", "renewal")} == {60}
    settings.FEATURES_SUSPEND_HOLD_MINUTES = 20
    assert hold_minutes("suspend") == 20 and hold_minutes("sign") == 60


def test_a_suspend_hold_of_15_minutes_ends_on_its_own(suspender, key, clock, monkeypatch):
    client, req = suspend(suspender, clock)
    later(monkeypatch, 14)
    assert signer.sign(req.pk) == "held"
    later(monkeypatch, 16)
    assert signer.sign(req.pk) == "signed"
    assert "suspended_mode" in verify(file_of(req), client.slug).enabled
    signing.chain_sign_events()
    (held,) = events("features.hold_started")
    assert held.details["hold_minutes"] == 15
    assert "approver_id" not in events("features.file_signed")[0].details  # nobody approved it


def test_every_other_held_kind_keeps_60_minutes_and_shows_its_end(requester, key, monkeypatch):
    client = make_client()
    confirmed_file(client, [A, B])
    removal = make_request(requester, client, [A])  # removes B: held
    assert signer.sign(removal.pk) == "held"
    later(monkeypatch, 16)
    assert signer.sign(removal.pk) == "held"
    later(monkeypatch, 61)
    assert signer.sign(removal.pk) == "signed"
    signing.chain_sign_events()
    assert events("features.hold_started")[0].details["hold_minutes"] == 60


def test_the_screens_show_each_holds_own_end(suspender, first_owner, key, clock):
    client, req = suspend(suspender, clock)
    body = suspender.get(f"/api/clients/{client.pk}/suspension/").json()
    assert body["request"]["hold_ends_at"] is not None
    ends = req.hold_started_at + timedelta(minutes=15)
    assert deployments_suspension.hold_ends_at(req) == ends
    row = first_owner.get(f"/api/features/requests/{req.pk}/").json()
    assert datetime.fromisoformat(row["hold_ends_at"].replace("Z", "+00:00")) == ends
    assert (row["approved_by"], row["approved_at"]) == (None, None)
    (alert,) = Alert.objects.filter(kind="clients.suspension_pending", subject_id=client.pk)
    assert "15-minute hold" in alert.text and "another Owner approves it" in alert.text


# --- resume is immediate ----------------------------------------------------------------------------------------------


def test_an_un_suspend_through_the_api_is_signed_at_once_and_delivered(suspender, key, clock):
    client = make_client(status=Client.Status.SUSPENDED)
    confirmed_file(client, [A, B, "suspended_mode"])
    suspender.step_up(clock, "clients.suspend")
    with mock.patch("features.tasks.sign.delay"):
        response = suspender.send("post", f"/api/clients/{client.pk}/unsuspend/", {"reason": "Paid", "version": 1})
    assert response.status_code == 202, response.content
    (req,) = requests_of(client)
    assert signer.sign(req.pk) == "signed"  # no hold, and no clock moved
    req.refresh_from_db()
    assert req.hold_started_at is None and "suspended_mode" not in verify(file_of(req), client.slug).enabled
    body = suspender.get(f"/api/clients/{client.pk}/suspension/").json()
    assert body["request"]["hold_ends_at"] is None and body["waiting"] is False  # the one-at-a-time rule is free
    (alert,) = Alert.objects.filter(kind="clients.suspension_pending", subject_id=client.pk, resolved_at=None)
    assert "signed now" in alert.text and "hold" in alert.text  # "an un-suspension has no hold"
    from deployments import delivery

    assert file_of(req) in list(delivery._auto_files())  # the tick delivers it (it was never held)


# --- the early approval -----------------------------------------------------------------------------------------------


def test_a_second_owner_approves_inside_the_window_and_it_is_signed_at_once(
    suspender, second_owner, key, clock, commit_per_request
):
    client, req = suspend(suspender, clock)
    mail.outbox.clear()
    response, queued = approve(second_owner, clock, client, req, note="Agreed with the accountant")
    assert response.status_code == 202, response.content
    assert response.json()["request"] == {"id": str(req.pk), "kind": "suspend", "state": "held", "approved": True}
    queued.assert_called_once_with(str(req.pk))  # the signer is asked at once
    req.refresh_from_db()
    assert (req.approved_by_id, req.approved_hold_seal, req.approval_reason) == (
        second_owner.user.pk,
        req.hold_seal,
        "Agreed with the accountant",
    )
    (event,) = events("features.suspend_approved")
    assert event.outcome == "success" and event.actor_id == second_owner.user.pk
    assert event.details == {
        "request_id": str(req.pk),
        "kind": "suspend",
        "requester_id": str(suspender.user.pk),
        "approver_id": str(second_owner.user.pk),
        "hold_started_at": event.details["hold_started_at"],
        "reason_given": True,
    }
    assert "accountant" not in str(event.details)  # the note is never audited
    assert any("approved" in message.subject for message in mail.outbox)  # every Owner is told
    body = suspender.get(f"/api/clients/{client.pk}/suspension/").json()["request"]
    assert (body["approved"], body["requested_by_me"]) == (True, True)
    # the signer, with no clock moved: it verifies the approval again and signs now
    assert signer.sign(req.pk) == "signed"
    assert "suspended_mode" in verify(file_of(req), client.slug).enabled
    signing.chain_sign_events()
    (signed,) = events("features.file_signed")
    assert signed.details["approver_id"] == str(second_owner.user.pk)
    notice = SignEvent.objects.get(action="features.file_signed", details__request_id=str(req.pk))
    assert "approved by second.owner@example.test" in notice.owners_body  # told from the signer's own outbox
    assert not Alert.objects.filter(kind="features.hold", resolved_at=None).exists()  # the hold notice is closed


def test_an_owner_who_asked_can_never_approve_their_own_suspend(first_owner, second_owner, key, clock):
    client, req = suspend(first_owner, clock)
    response, queued = approve(first_owner, clock, client, req, step_up=False)
    assert response.status_code == 403 and response.json()["code"] == "self_approval"
    first_owner.step_up(clock, APPROVE)  # even with a fresh step-up
    response, queued = approve(first_owner, clock, client, req, step_up=False)
    assert response.status_code == 403 and response.json()["code"] == "self_approval"
    queued.assert_not_called()
    assert [event.outcome for event in events("features.suspend_approved")] == ["refused", "refused"]
    assert signer.sign(req.pk) == "held" and no_file(req)
    # the requester's screen says why (never who asked)
    body = first_owner.get(f"/api/clients/{client.pk}/suspension/").json()["request"]
    assert (body["requested_by_me"], body["approved"]) == (True, False)
    whole = second_owner.get(f"/api/clients/{client.pk}/suspension/").json()
    assert whole["request"]["requested_by_me"] is False
    assert whole["suspend_hold_minutes"] == 15  # the suspend dialog's words come from the setting


def test_a_non_owner_is_refused_even_with_clients_suspend(suspender, key, clock):
    client, req = suspend(suspender, clock)
    other = sign_in(clock, "other.suspender@example.test", PERMS)
    response, _ = approve(other, clock, client, req)
    assert response.status_code == 403 and response.json()["code"] == "owner_required"
    assert signer.sign(req.pk) == "held"


def test_an_approval_needs_its_own_fresh_step_up(suspender, second_owner, key, clock):
    client, req = suspend(suspender, clock)
    response, _ = approve(second_owner, clock, client, req, step_up=False)
    assert response.status_code == 403 and response.json()["code"] == "step_up_required"
    assert response.json()["purpose"] == APPROVE
    second_owner.step_up(clock, CANCEL)  # a proof for another purpose never approves
    response, _ = approve(second_owner, clock, client, req, step_up=False)
    assert response.status_code == 403 and response.json()["code"] == "step_up_required"
    req.refresh_from_db()
    assert req.approved_by_id is None and signer.sign(req.pk) == "held"


def test_only_a_held_suspend_can_be_approved(requester, suspender, second_owner, key, clock):
    """A held removal (or any other kind) has no early approval: the route takes only the client's held suspend."""
    client = make_client()
    confirmed_file(client, [A, B])
    removal = make_request(requester, client, [A])
    assert signer.sign(removal.pk) == "held"
    response, _ = approve(second_owner, clock, client, removal)
    assert response.status_code == 409 and response.json()["code"] == "not_approvable"
    # and a suspend not held yet (the signer has not run) cannot be approved either
    other = make_client()
    confirmed_file(other, [A, B])
    suspender.step_up(clock, "clients.suspend")
    with mock.patch("features.tasks.sign.delay"):
        suspender.send("post", f"/api/clients/{other.pk}/suspend/", {"reason": "Overdue", "version": 1})
    (pending,) = requests_of(other)
    response, _ = approve(second_owner, clock, other, pending)
    assert response.status_code == 409 and response.json()["code"] == "not_approvable"


def test_a_second_approval_of_the_same_hold_is_refused(suspender, first_owner, second_owner, key, clock):
    client, req = suspend(suspender, clock)
    assert approve(second_owner, clock, client, req)[0].status_code == 202
    response, _ = approve(first_owner, clock, client, req)
    assert response.status_code == 409 and response.json()["code"] == "already_approved"


# --- approve and cancel: exactly one takes effect -------------------------------------------------------------------


def test_cancel_inside_the_window_means_nothing_is_signed(suspender, first_owner, key, clock, monkeypatch):
    _client, req = suspend(suspender, clock)
    assert cancel(first_owner, clock, req).status_code == 200
    later(monkeypatch, 16)
    assert signer.sign(req.pk) == "cancelled" and no_file(req)


def test_a_cancel_tells_every_owner_who_cancelled_and_when_and_never_a_reason(
    suspender, first_owner, second_owner, key, clock, commit_per_request, monkeypatch
):
    """Owner, 17 Dec 12:29: a cancelled suspend or un-suspend reaches every Owner on the request notice's channels
    (in-app and email, and Telegram). The other kinds are not told (unchanged)."""
    paged: list[tuple[str, str]] = []
    monkeypatch.setattr("accounts.services.alert_telegram", lambda severity, text: paged.append((severity, text)))
    client, req = suspend(suspender, clock)
    mail.outbox.clear()
    assert cancel(first_owner, clock, req).status_code == 200
    req.refresh_from_db()
    when = timezone.localtime(req.decided_at).strftime("%-d %b %Y, %H:%M")
    notices = [
        message
        for message in mail.outbox
        if message.subject == f"[Control Plane] Suspension of {client.name} cancelled"
    ]
    assert sorted(address for message in notices for address in message.to) == sorted(
        [first_owner.user.email, second_owner.user.email]
    )  # every Owner, the one who cancelled too; not the suspender, who is no Owner
    for text in [notices[0].body, paged[0][1]]:
        assert f"of {client.name} ({client.slug}) cancelled by {first_owner.user.email} on {when} (Cairo time)" in text
        assert (
            "Overdue" not in text and "Reason" not in text
        )  # a cancel has no reason, and the request's is not repeated
    assert [severity for severity, _ in paged] == ["critical"]
    # an un-suspend waiting for the signer: told the same way
    resume = make_request(suspender, client, [A, B], kind="unsuspend", state=State.PENDING)
    mail.outbox.clear()
    assert cancel(second_owner, clock, resume).status_code == 200
    assert {message.subject for message in mail.outbox} == {f"[Control Plane] Un-suspension of {client.name} cancelled"}
    assert f"cancelled by {second_owner.user.email}" in paged[-1][1]
    # another kind (a signing that removes a module): audited as before, no notice
    other = make_request(suspender, make_client(), [A], kind="sign", state=State.HELD)
    mail.outbox.clear()
    paged.clear()
    assert cancel(first_owner, clock, other).status_code == 200
    assert (mail.outbox, paged) == ([], [])


def test_approve_after_a_cancel_is_refused(suspender, first_owner, second_owner, key, clock):
    client, req = suspend(suspender, clock)
    assert cancel(first_owner, clock, req).status_code == 200
    response, queued = approve(second_owner, clock, client, req)
    assert response.status_code == 409 and response.json()["code"] == "not_approvable"
    queued.assert_not_called()
    assert signer.sign(req.pk) == "cancelled" and no_file(req)


def test_a_cancel_after_an_approval_but_before_the_signer_runs_wins(suspender, first_owner, second_owner, key, clock):
    """Any Owner may cancel during the hold, an approved one too, until the signer has signed it: the cancel is
    recorded first, so the signer finds the request cancelled and signs nothing."""
    client, req = suspend(suspender, clock)
    assert approve(second_owner, clock, client, req)[0].status_code == 202
    assert cancel(first_owner, clock, req).status_code == 200
    assert signer.sign(req.pk) == "cancelled" and no_file(req)


def test_a_cancel_after_the_approved_file_was_signed_is_refused(suspender, first_owner, second_owner, key, clock):
    client, req = suspend(suspender, clock)
    assert approve(second_owner, clock, client, req)[0].status_code == 202
    assert signer.sign(req.pk) == "signed"
    response = cancel(first_owner, clock, req)
    assert response.status_code == 409 and response.json()["code"] == "not_cancellable"
    assert not no_file(req)


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_the_signer_and_a_cancel_racing_on_an_approved_suspend_never_both_win(clock, settings):
    """The signer and a cancel both take the client's row lock first: whichever commits first wins, and the other
    sees it (the signer finds the request cancelled; the cancel finds it decided). Never a file AND a cancel."""
    settings.SIGN_KEK = new_kek()
    signer.generate_key()
    suspender = sign_in(clock, "racing.suspender@example.test", PERMS)
    approver = sign_in(clock, "racing.approver@example.test", owner=True)
    canceller = sign_in(clock, "racing.canceller@example.test", owner=True)
    client, req = suspend(suspender, clock)
    assert approve(approver, clock, client, req)[0].status_code == 202
    request = as_request(canceller.user)
    session = request.staff_session
    session.step_up_purpose, session.step_up_at = CANCEL, timezone.now()
    session.save(update_fields=["step_up_purpose", "step_up_at"])
    barrier, outcomes = threading.Barrier(2), []

    def sign():
        try:
            barrier.wait()
            outcomes.append(("signer", signer.sign(req.pk)))
        finally:
            connection.close()

    def cancel_it():
        try:
            barrier.wait()
            signing.cancel(canceller.user, req, request=request)
            outcomes.append(("cancel", "ok"))
        except Conflict as exc:
            outcomes.append(("cancel", exc.code))
        finally:
            connection.close()

    threads = [threading.Thread(target=sign), threading.Thread(target=cancel_it)]
    [thread.start() for thread in threads]
    [thread.join() for thread in threads]
    req.refresh_from_db()
    result = dict(outcomes)
    if result["cancel"] == "ok":
        assert result["signer"] == "cancelled" and req.state == State.CANCELLED and no_file(req)
    else:
        assert result == {"signer": "signed", "cancel": "not_cancellable"}
        assert req.state == State.SIGNED and not no_file(req)


# --- the signer verifies the approval again (web can write any row: T5) -------------------------------------------


def _forge(req, approver, **fields) -> None:
    """Web writes approval fields straight into the row, as code running in web could (T5)."""
    values = {
        "approved_by": approver,
        "approved_at": timezone.now(),
        "approve_step_up_at": timezone.now() - timedelta(seconds=10),
        "approved_hold_seal": req.hold_seal,
        **fields,
    }
    for name, value in values.items():
        setattr(req, name, value)
    req.save(update_fields=[*values, "updated_at"])


def test_an_approval_web_wrote_without_its_records_is_dropped_and_the_hold_runs_on(
    suspender, second_owner, key, clock, monkeypatch
):
    _client, req = suspend(suspender, clock)
    _forge(req, second_owner.user)  # no step-up, no approval in the log
    assert signer.sign(req.pk) == "held"
    assert dropped(req) == ["approval_step_up_not_recorded"]
    req.refresh_from_db()
    assert req.approved_by_id is None and req.approved_hold_seal == ""  # cleared: it is not checked every minute
    assert signer.sign(req.pk) == "held" and dropped(req) == ["approval_step_up_not_recorded"]
    signing.chain_sign_events()
    (event,) = events("features.hold_approval_refused")
    assert event.outcome == "refused" and event.details["refusal"] == "approval_step_up_not_recorded"
    assert Alert.objects.filter(kind="features.sign_refused", resolved_at=None).exists()  # critical alert
    later(monkeypatch, 16)
    assert signer.sign(req.pk) == "signed"  # a bad approval never refuses or cancels the suspend


def test_a_step_up_alone_without_the_recorded_approval_is_not_enough(suspender, second_owner, key, clock):
    _client, req = suspend(suspender, clock)
    second_owner.step_up(clock, APPROVE)  # a real step-up, but web never recorded an approval
    _forge(req, second_owner.user, approve_step_up_at=timezone.now() - timedelta(minutes=1))
    assert signer.sign(req.pk) == "held" and dropped(req) == ["approval_not_recorded"]


@pytest.mark.parametrize(
    ("who", "refusal"),
    [("requester", "approver_is_requester"), ("non_owner", "approver_not_owner"), ("inactive", "approver_inactive")],
)
def test_the_signer_checks_who_approved(first_owner, second_owner, key, clock, who, refusal):
    """A valid approval rewritten by web to name another approver (or whose approver left) is dropped: the requester
    (an Owner here, compared by id), someone who is not an Owner, or an approver no longer active."""
    client, req = suspend(first_owner, clock)
    assert approve(second_owner, clock, client, req)[0].status_code == 202
    req.refresh_from_db()
    if who in ("requester",):
        _forge(req, first_owner.user, approved_at=req.approved_at, approve_step_up_at=req.approve_step_up_at)
    elif who in ("non_owner",):
        other = sign_in(clock, "plain.suspender@example.test", PERMS)
        _forge(req, other.user, approved_at=req.approved_at, approve_step_up_at=req.approve_step_up_at)
    else:
        second_owner.user.is_active = False
        second_owner.user.save(update_fields=["is_active"])
    assert signer.sign(req.pk) == "held" and dropped(req) == [refusal] and no_file(req)


def test_a_stale_step_up_is_refused(suspender, second_owner, key, clock):
    client, req = suspend(suspender, clock)
    assert approve(second_owner, clock, client, req)[0].status_code == 202
    req.refresh_from_db()
    _forge(req, second_owner.user, approved_at=req.approved_at, approve_step_up_at=req.approved_at - timedelta(hours=1))
    assert signer.sign(req.pk) == "held" and dropped(req) == ["approval_step_up_not_fresh"]


def test_a_forged_approval_on_another_kind_is_dropped(requester, second_owner, key, clock):
    client = make_client()
    confirmed_file(client, [A, B])
    removal = make_request(requester, client, [A])
    assert signer.sign(removal.pk) == "held"
    removal.refresh_from_db()
    _forge(removal, second_owner.user)
    assert signer.sign(removal.pk) == "held" and dropped(removal) == ["approval_not_suspend"]


def test_an_approval_never_carries_over_to_a_restarted_hold(suspender, second_owner, key, clock, monkeypatch):
    """The approval names the hold it approved (its seal, and the hold's start in the log). When what the Owners were
    told changes, the signer starts the hold again and clears the approval; written back by web, it is refused, with
    the new seal copied in too."""
    client, req = suspend(suspender, clock)
    assert approve(second_owner, clock, client, req)[0].status_code == 202
    req.refresh_from_db()
    old = {name: getattr(req, name) for name in ("approved_at", "approve_step_up_at", "approved_hold_seal")}
    first_start = req.hold_started_at
    # web rewrites the request (another requester): the content changed, so the hold starts again
    other = sign_in(clock, "other.requester@example.test", PERMS)
    req.requested_by, req.step_up_session_ref = other.user, session_of(other.user).pk
    req.save(update_fields=["requested_by", "step_up_session_ref", "updated_at"])
    later(monkeypatch, 1)
    assert signer.sign(req.pk) == "held"
    req.refresh_from_db()
    assert req.hold_started_at > first_start and req.approved_by_id is None  # cleared with the new hold
    # replayed as it was: names the old seal
    _forge(req, second_owner.user, **old)
    assert signer.sign(req.pk) == "held"
    # replayed with the new seal copied in, inside the new hold: the log holds no approval of THIS hold's start
    req.refresh_from_db()
    _forge(req, second_owner.user, approved_at=req.hold_started_at, approve_step_up_at=old["approve_step_up_at"])
    assert signer.sign(req.pk) == "held"
    assert dropped(req) == ["approval_other_hold", "approval_not_recorded"]
    assert no_file(req)
