"""Suspending and un-suspending a client (PR 3i; design/phase-3.md §4.1, §4.4): the permission, the step-up, the
reason, the status and the signing request in one transaction, restoring agreement, one undecided action at a time,
the audit events, the Owners' notice and the critical (Telegram) alert, and the race of two suspends. The signer and
the delivery are tested end to end in tests/deployments/test_suspension.py. Neutral names only; no server."""

from __future__ import annotations

import threading
from unittest import mock

import pytest
from django.core import mail
from django.db import connection
from django.utils import timezone

from accounts.models import UserSession
from audit.models import AuditEvent
from features import suspension
from features.exceptions import StaleVersion
from features.models import ChosenPackage, FeatureFile, SigningRequest
from fleet.models import Client
from notifications.models import Alert, Notification
from tests.features.conftest import events, make_client, sign_in
from tests.rbac import conftest as rbac_conftest
from tests.rbac.conftest import as_request

commit_per_request = rbac_conftest.commit_per_request  # a fixture: on_commit callbacks run at each request's end
A, B = "interactive_questions", "lecture_chapters"
PURPOSE = "clients.suspend"
PERMS = {"clients.suspend": "all", "clients.view": "all"}


@pytest.fixture
def suspender(db, clock):
    return sign_in(clock, "suspender@example.test", PERMS)


@pytest.fixture
def queued():
    with mock.patch("features.tasks.sign.delay") as delay:
        yield delay


def choose(client, features=(A, B)) -> ChosenPackage:
    from accounts.models import StaffUser
    from tests.accounts.conftest import make_user

    user = StaffUser.objects.order_by("created_at").first() or make_user("chooser@example.test")[0]
    return ChosenPackage.objects.create(  # guard: unscoped-ok: test setup
        client=client, features=list(features), reason="set up", chosen_by=user, chosen_at=timezone.now()
    )


def confirmed(client, enabled, version=100) -> FeatureFile:
    request = SigningRequest.objects.create(client=client, kind="sign", state="signed")  # guard: unscoped-ok: test
    return FeatureFile.objects.create(  # guard: unscoped-ok: test setup
        client=client, version=version, issued_at=timezone.now(), expires_at=timezone.now(), enabled=list(enabled),
        request=request, content=b"test-only", sha256="0" * 64, state="confirmed", signer_fingerprint="x",
    )  # fmt: skip


def act(actor, clock, client, action="suspend", *, reason="Overdue invoices", version=1, step_up=True):
    if step_up:
        actor.step_up(clock, PURPOSE)
    data = {"reason": reason} | ({} if version is None else {"version": version})
    return actor.send("post", f"/api/clients/{client.pk}/{action}/", data)


def requests_of(client) -> list[SigningRequest]:
    return list(SigningRequest.objects.filter(client=client, kind__in=("suspend", "unsuspend")))  # guard: unscoped-ok


def status_of(client) -> str:
    return Client.objects.get(pk=client.pk).status  # guard: unscoped-ok: test


def open_alerts(client) -> list[Alert]:
    return list(Alert.objects.filter(kind="clients.suspension_pending", subject_id=client.pk, resolved_at__isnull=True))


# --- the action -------------------------------------------------------------------------------------------------------


def test_a_suspension_sets_the_status_and_asks_the_signer_in_one_step(suspender, clock, queued, commit_per_request,
                                                                       owner):  # fmt: skip
    client = make_client()
    choose(client)
    response = act(suspender, clock, client)
    assert response.status_code == 202, response.content
    body = response.json()
    assert body["client"] == {"id": str(client.pk), "status": "suspended", "version": 2}
    (row,) = requests_of(client)
    assert body["request"] == {"id": str(row.pk), "kind": "suspend", "state": "pending"}
    assert (row.features, row.reason, row.requested_by_id) == ([A, B], "Overdue invoices", suspender.user.pk)
    session = UserSession.objects.filter(user=suspender.user).order_by("-created_at").first()  # guard: unscoped-ok
    assert row.step_up_session_ref == session.pk and row.step_up_at is not None
    assert status_of(client) == "suspended"
    queued.assert_called_once_with(str(row.pk))  # the signer gets the id only, at commit
    (event,) = events("client.suspended")
    assert event.actor_id == suspender.user.pk and event.outcome == "success"
    assert event.details == {"request_id": str(row.pk), "previous_status": "active", "restores_agreement": False,
                             "features": [A, B], "reason_given": True}  # fmt: skip
    assert "Overdue" not in str(event.details)  # the reason's text is never audited
    (alert,) = open_alerts(client)
    assert alert.severity == "critical" and "Suspension" in alert.text and "Overdue invoices" in alert.text
    assert Notification.objects.filter(alert=alert, channel="telegram", event="opened").exists()  # Telegram
    assert any("Suspension of" in message.subject for message in mail.outbox)  # every Owner is told


def test_an_un_suspension_asks_for_the_set_without_suspended_mode(suspender, clock, queued, commit_per_request):
    client = make_client(status=Client.Status.SUSPENDED)
    confirmed(client, [A, "suspended_mode"])
    choose(client, [A, B])  # the server's file wins over the choice: that is what it runs
    response = act(suspender, clock, client, "unsuspend")
    assert response.status_code == 202, response.content
    assert status_of(client) == "active"
    (row,) = requests_of(client)
    assert (row.kind, row.features) == ("unsuspend", [A])
    (event,) = events("client.unsuspended")
    assert (event.details["previous_status"], event.details["restores_agreement"]) == ("suspended", False)
    (alert,) = open_alerts(client)
    assert alert.text.startswith("Un-suspension of")


@pytest.mark.parametrize("state", ["signed", "delivered", "failed"])
@pytest.mark.parametrize(("base", "newer"), [([A, B], [A]), ([A], [A, B])])
def test_the_request_and_its_notices_use_the_newest_signed_file_not_the_confirmed_one(
    suspender, clock, queued, commit_per_request, state, base, newer
):
    """PR 3i review: a newer file (not confirmed, even failed) is the latest intent; the suspension is not refused for
    it and asks for its set, so the audit event shows what will be signed (the signer re-reads it: test_signer.py)."""
    client = make_client()
    confirmed(client, base, version=100)
    FeatureFile.objects.filter(pk=confirmed(client, newer, version=101).pk).update(state=state)  # guard: unscoped-ok
    response = act(suspender, clock, client)
    assert response.status_code == 202, response.content
    (row,) = requests_of(client)
    assert row.features == newer
    (event,) = events("client.suspended")
    assert event.details["features"] == newer


def test_a_superseded_file_is_not_the_intent(suspender, clock, queued, commit_per_request):
    client = make_client()
    confirmed(client, [A, B], version=100)
    stray = confirmed(client, [A], version=101)  # never the case once 3h settles files; the filter still holds
    FeatureFile.objects.filter(pk=stray.pk).update(state="superseded")  # guard: unscoped-ok: test
    assert act(suspender, clock, client).status_code == 202
    (row,) = requests_of(client)
    assert row.features == [A, B]


@pytest.mark.parametrize(("status", "action"), [("suspended", "suspend"), ("active", "unsuspend")])
def test_an_action_that_restores_agreement_is_allowed_with_the_same_ceremony(suspender, clock, queued, status,
                                                                               action):  # fmt: skip
    """§4.1: the panel already shows the target (the server does not): the same action, the status stays."""
    client = make_client(status=status)
    choose(client)
    assert act(suspender, clock, client, action, step_up=False).status_code == 403  # the ceremony is the same
    response = act(suspender, clock, client, action)
    assert response.status_code == 202, response.content
    assert status_of(client) == status and response.json()["client"]["version"] == 2
    refused, event = events("client.suspended" if action == "suspend" else "client.unsuspended")
    assert refused.outcome == "refused" and refused.details == {"refusal": "step_up_required"}
    assert event.details["restores_agreement"] is True and event.details["previous_status"] == status
    assert len(open_alerts(client)) == 1


def test_it_needs_clients_suspend_and_a_client_reader(db, clock, queued):
    client = make_client()
    choose(client)
    for perms in ({"features.sign": "all", "clients.view": "all"}, {"clients.manage": "all"},
                  {"clients.suspend": "all"}):  # fmt: skip
        actor = sign_in(clock, f"{'-'.join(sorted(perms)).replace('.', '-')}@example.test", perms)
        assert act(actor, clock, client, step_up=False).status_code == 403, perms
    assert status_of(client) == "active" and not requests_of(client)


def test_the_service_refuses_without_the_permission_and_records_it(db, clock, queued):
    client = make_client()
    choose(client)
    actor = sign_in(clock, "reader.only@example.test", {"clients.view": "all"})
    with pytest.raises(Exception) as caught:
        suspension.suspend(actor.user, client, reason="x", version=1, request=as_request(actor.user))
    assert getattr(caught.value, "code", "") == "permission_denied"
    (event,) = events("client.suspended")
    assert (event.outcome, event.details) == ("refused", {"refusal": "permission_denied"})


def test_it_needs_a_fresh_step_up_for_this_purpose(suspender, clock, queued):
    client = make_client()
    choose(client)
    response = act(suspender, clock, client, step_up=False)
    assert response.status_code == 403 and response.json()["code"] == "step_up_required"
    assert response.json()["purpose"] == PURPOSE
    suspender.step_up(clock, "features.sign")
    assert act(suspender, clock, client, step_up=False).status_code == 403  # another purpose's proof does not count
    assert status_of(client) == "active" and not requests_of(client) and not open_alerts(client)


def test_it_needs_a_reason_and_the_clients_version(suspender, clock, queued):
    client = make_client()
    choose(client)
    assert act(suspender, clock, client, reason="  ").status_code == 400
    assert act(suspender, clock, client, version=None).status_code == 428
    response = act(suspender, clock, client, version=7)
    assert response.status_code == 409 and response.json()["code"] == "stale_version"
    assert response.json()["current"] == {"version": 1, "status": "active"}
    assert status_of(client) == "active" and not requests_of(client)


def test_an_archived_client_and_a_client_with_nothing_to_sign_are_refused(suspender, clock, queued):
    archived = make_client(status=Client.Status.ARCHIVED)
    choose(archived)
    response = act(suspender, clock, archived)
    assert response.status_code in (404, 409)  # archived clients are hidden from a plain reader's list
    bare = make_client()
    response = act(suspender, clock, bare)
    assert response.status_code == 409 and response.json()["code"] == "no_features_set"
    assert status_of(bare) == "active" and not requests_of(bare)


def test_an_archived_client_is_refused_by_the_service(suspender, clock, queued):
    archived = make_client(status=Client.Status.ARCHIVED)
    choose(archived)
    request = as_request(suspender.user)
    with pytest.raises(Exception) as caught:
        suspension.suspend(suspender.user, archived, reason="x", version=1, request=request)
    assert getattr(caught.value, "code", "") == "client_archived"


def test_one_undecided_action_at_a_time_and_a_cancel_frees_the_client(suspender, owner, clock, queued):
    client = make_client()
    choose(client)
    assert act(suspender, clock, client).status_code == 202
    response = act(suspender, clock, client, "unsuspend", version=2)
    assert response.status_code == 409 and response.json()["code"] == "suspension_waiting"
    (first,) = requests_of(client)
    owner.step_up(clock, "features.hold_cancel")
    assert owner.send("post", f"/api/features/requests/{first.pk}/cancel/").status_code == 200
    assert status_of(client) == "suspended"  # a cancel leaves the status: the client stays "suspension pending"
    assert act(suspender, clock, client, "unsuspend", version=2).status_code == 202
    assert status_of(client) == "active"


def test_a_new_action_is_allowed_once_the_last_one_is_signed(suspender, clock, queued):
    """Its file may still wait for its delivery (today every server answers 126): the new file is newer, and only the
    newest file is delivered."""
    client = make_client()
    choose(client)
    assert act(suspender, clock, client).status_code == 202
    SigningRequest.objects.filter(client=client).update(state="signed")  # guard: unscoped-ok: as the signer leaves it
    assert act(suspender, clock, client, "unsuspend", version=2).status_code == 202
    assert [row.kind for row in sorted(requests_of(client), key=lambda r: r.created_at)] == ["suspend", "unsuspend"]


def test_a_second_action_replaces_the_alert_so_it_pages_again(suspender, clock, queued):
    client = make_client()
    choose(client)
    assert act(suspender, clock, client).status_code == 202
    SigningRequest.objects.filter(client=client).update(state="signed")  # guard: unscoped-ok: test
    assert act(suspender, clock, client, "unsuspend", version=2).status_code == 202
    (alert,) = open_alerts(client)
    assert alert.text.startswith("Un-suspension of")
    assert Alert.objects.filter(kind="clients.suspension_pending", resolved_at__isnull=False).count() == 1


def test_the_suspended_tab_counts_suspended_clients_and_all_keeps_them(suspender, clock, queued):
    """The clients list's Suspended tab asks for status=suspended; "All" is the default list (archived hidden)."""
    client = make_client()
    choose(client)
    make_client(status=Client.Status.ARCHIVED)
    make_client()
    assert suspender.get("/api/clients/?status=suspended&page_size=1").json()["count"] == 0
    assert act(suspender, clock, client).status_code == 202
    assert suspender.get("/api/clients/?status=suspended&page_size=1").json()["count"] == 1
    assert suspender.get("/api/clients/?page_size=1").json()["count"] == 2  # suspended included, archived not


def test_a_plain_edit_never_changes_the_status(db, clock):
    manager = sign_in(clock, "client.manager@example.test", {"clients.manage": "all"})
    client = make_client()
    response = manager.send("patch", f"/api/clients/{client.pk}/", {"version": 1, "status": "suspended"})
    assert response.status_code == 409 and response.json()["code"] == "use_suspend_action"
    # the current status sent back unchanged is no change
    response = manager.send("patch", f"/api/clients/{client.pk}/", {"version": 1, "status": "active", "notes": "x"})
    assert response.status_code == 200 and status_of(client) == "active"


def test_restoring_an_archived_client_keeps_its_suspension(suspender, clock, queued):
    manager = sign_in(clock, "client.manager@example.test", {"clients.manage": "all"})
    client = make_client()
    choose(client)
    assert act(suspender, clock, client).status_code == 202
    assert manager.send("post", f"/api/clients/{client.pk}/archive/", {"version": 2}).status_code == 200
    assert manager.send("post", f"/api/clients/{client.pk}/restore/", {"version": 3}).status_code == 200
    assert status_of(client) == "suspended"
    never = make_client()
    assert manager.send("post", f"/api/clients/{never.pk}/archive/", {"version": 1}).status_code == 200
    assert manager.send("post", f"/api/clients/{never.pk}/restore/", {"version": 2}).status_code == 200
    assert status_of(never) == "active"


def test_the_suspend_dialogs_reading_needs_a_client_reader_only(suspender, clock):
    client = make_client(support_whatsapp_url="https://chat.whatsapp.com/TestOnlyInvite01")
    choose(client)
    body = suspender.get(f"/api/clients/{client.pk}/suspension/").json()
    assert (body["state"], body["has_set"], body["support_link_set"], body["waiting"]) == ("none", True, True, False)
    assert "TestOnlyInvite01" not in str(body)  # only whether the link is set, never the link
    nobody = sign_in(clock, "nobody@example.test", {"features.sign": "all"})
    assert nobody.get(f"/api/clients/{client.pk}/suspension/").status_code == 403


# --- races ------------------------------------------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_two_suspends_at_once_give_one_request_and_one_stale_version(clock):
    """Two Owners press Suspend on the same version at once: the client's row lock serialises them; the second finds
    the version moved and changes nothing."""
    client = make_client()
    choose(client)
    actors = [sign_in(clock, f"racer{n}@example.test", PERMS) for n in (1, 2)]
    requests = []
    for actor in actors:
        request = as_request(actor.user)
        UserSession.objects.filter(pk=request.staff_session.pk).update(  # guard: unscoped-ok: a fresh step-up
            step_up_purpose=PURPOSE, step_up_at=timezone.now()
        )
        requests.append(request)
    barrier, outcomes = threading.Barrier(2), []

    def press(actor, request):
        try:
            barrier.wait()
            with mock.patch("features.tasks.sign.delay"):
                suspension.suspend(actor.user, client, reason="Overdue", version=1, request=request)
            outcomes.append("ok")
        except StaleVersion:
            outcomes.append("stale_version")
        finally:
            connection.close()

    threads = [threading.Thread(target=press, args=pair) for pair in zip(actors, requests, strict=True)]
    [thread.start() for thread in threads]
    [thread.join() for thread in threads]
    assert sorted(outcomes) == ["ok", "stale_version"]
    assert len(requests_of(client)) == 1 and status_of(client) == "suspended"
    assert Client.objects.get(pk=client.pk).version == 2  # guard: unscoped-ok: test
    assert AuditEvent.objects.filter(action="client.suspended", outcome="success").count() == 1
