"""A suspension end to end (PR 3i; design/phase-3.md §4.1, §4.4): the action, the signer's hold, the delivery and its
hourly retry, "suspension pending" and its critical alert until the installer confirms (and the server's own
``suspended`` agrees, when it reports one), ``client.suspension_confirmed``, the un-suspension, and the races with a
delivery and a deployment. SSH is faked (tests/remote's autouse ``fake``); the signing key and ``SIGN_KEK`` are made
in the test run. No server, no network. Neutral names only."""

from __future__ import annotations

import base64
import secrets
from datetime import timedelta
from unittest import mock

import pytest
from django.utils import timezone

from deployments import delivery, suspension
from deployments.models import Deployment, FeatureDelivery
from features import signer
from features.models import ChosenPackage, FeatureFile, SigningRequest
from fleet.models import Client
from notifications.models import Alert

from .conftest import add_key, dry, events, make_client, make_release, ready_server, sign_in
from .test_delivery import result_line, run

A, B = "interactive_questions", "lecture_chapters"
PERMS = {"clients.suspend": "all", "clients.view": "all", "servers.view": "all"}
D = FeatureDelivery.State


def running_server(**fields):
    """A ready server that runs a release: a delivery needs one (``server_has_no_release``, GAP 11b)."""
    return ready_server(**{"installed_release": make_release(), "installed_recorded_at": timezone.now(), **fields})


@pytest.fixture(autouse=True)
def queued(monkeypatch):
    calls = []
    monkeypatch.setattr(delivery, "_send", lambda pk: calls.append(str(pk)))
    return calls


@pytest.fixture
def key(db, settings):
    settings.SIGN_KEK = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
    return signer.generate_key()


@pytest.fixture
def place(db, request, key):
    request.getfixturevalue("ssh_kek")
    client = make_client(slug="client-a", domain="client-a.example.com")
    server = running_server(client=client)
    add_key(server)
    return client, server


@pytest.fixture
def suspender(db, clock):
    return sign_in(clock, "suspender@example.test", PERMS)


def choose(client, user, features=(A, B)) -> ChosenPackage:
    return ChosenPackage.objects.create(  # guard: unscoped-ok: test setup
        client=client, features=list(features), reason="set up", chosen_by=user, chosen_at=timezone.now()
    )


def act(actor, clock, client, action="suspend", version=None):
    actor.step_up(clock, "clients.suspend")
    version = version or Client.objects.get(pk=client.pk).version  # guard: unscoped-ok: test
    with mock.patch("features.tasks.sign.delay"):
        response = actor.send("post", f"/api/clients/{client.pk}/{action}/", {"reason": "Overdue", "version": version})
    assert response.status_code == 202, response.content
    return SigningRequest.objects.get(pk=response.json()["request"]["id"])  # guard: unscoped-ok: test


def after_hold(monkeypatch, req) -> FeatureFile:
    """The signer holds a suspend for its 15 minutes (design/signer.md §5; owner, 17 Dec): its own clock moves past
    them. An un-suspend is not held: it is signed at once."""
    if req.kind != "unsuspend":
        assert signer.sign(req.pk) == "held"
        real = timezone.now

        class Later:
            @staticmethod
            def now():
                return real() + timedelta(minutes=16)

        monkeypatch.setattr(signer, "timezone", Later)
    assert signer.sign(req.pk) == "signed"
    monkeypatch.setattr(signer, "timezone", timezone)
    return FeatureFile.objects.get(request=req)  # guard: unscoped-ok: test


def state(client) -> str:
    return suspension.state_of(Client.objects.get(pk=client.pk)).state  # guard: unscoped-ok: test


def reading(suspender, client) -> dict:
    response = suspender.get(f"/api/clients/{client.pk}/suspension/")
    assert response.status_code == 200, response.content
    return response.json()


def pending_alerts(client) -> list[Alert]:
    return list(Alert.objects.filter(kind="clients.suspension_pending", subject_id=client.pk, resolved_at__isnull=True))


def report(server, **block):
    from monitoring.models import ServerHealth

    ServerHealth.objects.update_or_create(
        server=server, defaults={"current": {"detail": {"release": {"features": block}}}}
    )


def latest_delivery(file) -> FeatureDelivery:
    return FeatureDelivery.objects.filter(file=file).order_by("-created_at").first()  # guard: unscoped-ok: test


# --- the whole path ---------------------------------------------------------------------------------------------------


def test_a_suspension_stays_pending_until_the_installer_confirms_it(place, suspender, clock, fake, monkeypatch):
    client, _ = place
    choose(client, suspender.user)
    req = act(suspender, clock, client)
    assert state(client) == "suspension_pending"
    body = reading(suspender, client)
    assert (body["status"], body["state"], body["waiting"], body["request"]["kind"]) == (
        "suspended", "suspension_pending", True, "suspend")  # fmt: skip
    assert (body["servers"], body["servers_installed"], body["file"]) == (1, 0, None)

    file = after_hold(monkeypatch, req)
    assert file.enabled == [A, B, "suspended_mode"]
    assert reading(suspender, client)["request"]["hold_ends_at"] is not None
    now = timezone.now()
    delivery.tick(now)
    row = latest_delivery(file)
    assert row.trigger == "hold_release"
    # today every server answers 126: no installer. The client stays pending, with its alert, and is retried hourly.
    row = run(fake, row, exit_status=126)
    assert (row.state, row.result) == (D.REFUSED, "server_cannot_receive_features")
    delivery.tick(now)
    assert state(client) == "suspension_pending"
    (alert,) = pending_alerts(client)
    assert alert.severity == "critical"
    delivery.tick(now + timedelta(minutes=30))
    assert FeatureDelivery.objects.filter(file=file).count() == 1  # not before the hour
    delivery.tick(now + timedelta(hours=1, minutes=1))
    retry = latest_delivery(file)
    assert retry.trigger == "suspension_retry"
    run(fake, retry, [result_line(file)])
    assert FeatureFile.objects.get(pk=file.pk).state == "confirmed"  # guard: unscoped-ok: test
    delivery.tick(now + timedelta(hours=1, minutes=2))
    assert state(client) == "suspended" and not pending_alerts(client)
    (done,) = events("client.suspension_confirmed")
    assert done.details == {"request_id": str(req.pk), "kind": "suspend", "file_version": file.version}
    assert reading(suspender, client)["servers_installed"] == 1
    delivery.tick(now + timedelta(hours=5))
    assert FeatureDelivery.objects.filter(file=file).count() == 2  # confirmed: no more retries
    assert len(events("client.suspension_confirmed")) == 1  # recorded once


def test_the_servers_own_report_must_agree_when_it_has_one(place, suspender, clock, fake, monkeypatch):
    client, server = place
    choose(client, suspender.user)
    file = after_hold(monkeypatch, act(suspender, clock, client))
    delivery.tick()
    run(fake, latest_delivery(file), [result_line(file)])
    report(server, version=file.version, valid=True, suspended=False)  # installed, yet the server says otherwise
    delivery.tick()
    assert state(client) == "suspension_pending"
    assert len(pending_alerts(client)) == 1  # the action's alert stays open; the reading says why
    assert reading(suspender, client)["servers_disagreeing"] == [server.label]
    report(server, version=file.version, valid=True, suspended=True)
    delivery.tick()
    assert state(client) == "suspended" and not pending_alerts(client)
    report(server, version=file.version, valid=True)  # no "suspended" at all: tolerated
    assert state(client) == "suspended"


def leave(server, how) -> None:
    server.archived_at, server.client = (timezone.now(), server.client) if how == "archived" else (None, None)
    server.save()


def back(server, client) -> None:
    server.archived_at, server.client = None, client
    server.save()


@pytest.mark.parametrize("how", ["archived", "unassigned"])
def test_a_server_that_comes_back_gets_the_suspension_it_missed(place, suspender, clock, fake, monkeypatch, how):
    """Two servers; one is out of service while the other confirms. It must not go on as before."""
    client, one = place
    two = running_server(client=client)
    add_key(two)
    choose(client, suspender.user)
    for action, before, pending, after in (
        ("suspend", None, "suspension_pending", "suspended"),
        ("unsuspend", "suspended", "unsuspension_pending", "active"),
    ):
        if before is None:  # both servers run an ordinary file first
            first = ordinary_file(client)
            for server in (one, two):
                FeatureDelivery.objects.create(  # guard: unscoped-ok: test
                    file=first, client=client, server=server, trigger="manual", state=D.CONFIRMED
                )
        leave(two, how)
        now = timezone.now()
        file = after_hold(monkeypatch, act(suspender, clock, client, action))
        delivery.tick(now)
        run(fake, latest_delivery(file), [result_line(file)])
        delivery.tick(now)
        assert state(client) == after and not pending_alerts(client)
        assert not FeatureDelivery.objects.filter(file=file, server=two).exists()

        back(two, client)
        assert state(client) == pending
        assert reading(suspender, client)["servers_behind"] == [two.label]
        delivery.tick(now)
        (alert,) = pending_alerts(client)
        assert alert.severity == "critical" and two.label in alert.text and "came back" in alert.text
        row = latest_delivery(file)
        assert (row.server_id, row.trigger, row.state) == (two.pk, "suspension_retry", D.QUEUED)
        run(fake, row, exit_status=126)
        delivery.tick(now + timedelta(minutes=30))
        assert FeatureDelivery.objects.filter(file=file, server=two).count() == 1  # not before the hour
        now += timedelta(hours=1, minutes=1)
        delivery.tick(now)
        run(fake, latest_delivery(file), [result_line(file)])
        delivery.tick(now)
        assert state(client) == after and not pending_alerts(client)
        now += timedelta(hours=2)
        delivery.tick(now)
        assert FeatureDelivery.objects.filter(file=file, server=two).count() == 2


def ordinary_file(client) -> FeatureFile:
    """An ordinary confirmed file, older than any the signer signs now."""
    now = timezone.now()
    request = SigningRequest.objects.create(client=client, kind="sign", state="signed")  # guard: unscoped-ok: test
    return FeatureFile.objects.create(  # guard: unscoped-ok: test
        client=client, version=1, issued_at=now, expires_at=now + timedelta(days=30), enabled=[A, B], request=request,
        content=b"{}", sha256="0" * 64, state="superseded", signer_fingerprint="x",
    )  # fmt: skip


@pytest.fixture
def returned(place, suspender, clock, fake, monkeypatch):
    """The client is active again; its second server missed the un-suspend and is back, still suspended."""
    client, _ = place
    two = running_server(client=client)
    add_key(two)
    choose(client, suspender.user)
    for action in ("suspend", "unsuspend"):
        file = after_hold(monkeypatch, act(suspender, clock, client, action))
        delivery.tick()
        for row in FeatureDelivery.objects.filter(file=file):  # guard: unscoped-ok: test
            run(fake, row, [result_line(file)])
        delivery.tick()
        if action == "suspend":
            leave(two, "archived")
    assert state(client) == "active"
    back(two, client)
    return client, two, file


def newer_file(client, file, kind="sign", state="signed") -> FeatureFile:
    request = SigningRequest.objects.create(client=client, kind=kind, state="signed")  # guard: unscoped-ok: test
    return FeatureFile.objects.create(  # guard: unscoped-ok: test
        client=client, version=file.version + 5, issued_at=file.issued_at, expires_at=file.expires_at, enabled=[A],
        request=request, content=b"{}", sha256="1" * 64, state=state, signer_fingerprint="x",
    )  # fmt: skip


@pytest.mark.parametrize("newer", ["signed", "failed"])
def test_a_change_that_goes_nowhere_does_not_hold_the_returned_server_back(returned, fake, newer):
    client, two, file = returned
    newer_file(client, file, state=newer)
    delivery.tick()
    row = latest_delivery(file)
    assert row.server_id == two.pk and run(fake, row, [result_line(file)]).state == D.CONFIRMED
    delivery.tick()
    assert state(client) == "active" and not pending_alerts(client)


def test_a_renewal_on_its_way_is_the_file_the_returned_server_gets(returned):
    client, two, file = returned
    renewal = newer_file(client, file, kind="renewal")
    delivery.tick()
    assert FeatureDelivery.objects.filter(file=renewal, server=two).count() == 1
    assert not FeatureDelivery.objects.filter(file=file, server=two).exists()


def test_an_expired_file_is_not_sent_and_the_alert_says_what_to_do(returned):
    client, two, file = returned
    FeatureFile.objects.filter(pk=file.pk).update(expires_at=timezone.now())  # guard: unscoped-ok: test
    delivery.tick()
    assert not FeatureDelivery.objects.filter(file=file, server=two).exists()
    (alert,) = pending_alerts(client)
    assert "it has expired): un-suspend the client again" in alert.text and "sends" not in alert.text


def test_the_worker_does_not_send_it_once_a_suspend_is_asked_for(returned, suspender, clock, fake):
    client, _, file = returned
    delivery.tick()
    act(suspender, clock, client)
    row = run(fake, latest_delivery(file), [result_line(file)])
    assert (row.state, row.result) == (D.REFUSED, "file_not_current")


def test_an_expired_suspension_is_signed_again_by_another_suspend(place, suspender, clock, fake, monkeypatch):
    """The way out the alert names keeps the client suspended."""
    client, _ = place
    two = running_server(client=client)
    add_key(two)
    choose(client, suspender.user)
    FeatureDelivery.objects.create(  # guard: unscoped-ok: test
        file=ordinary_file(client), client=client, server=two, trigger="manual", state=D.CONFIRMED
    )
    leave(two, "archived")
    file = after_hold(monkeypatch, act(suspender, clock, client))
    delivery.tick()
    run(fake, latest_delivery(file), [result_line(file)])
    delivery.tick()  # done: the suspend's own alert closes
    FeatureFile.objects.filter(pk=file.pk).update(expires_at=timezone.now())  # guard: unscoped-ok: test
    back(two, client)
    delivery.tick()
    (alert,) = pending_alerts(client)
    assert "it has expired): suspend the client again" in alert.text
    again = after_hold(monkeypatch, act(suspender, clock, client))
    assert "suspended_mode" in again.enabled and again.expires_at > timezone.now()
    delivery.tick()
    for row in FeatureDelivery.objects.filter(file=again):  # guard: unscoped-ok: test
        run(fake, row, [result_line(again)])
    delivery.tick()
    assert state(client) == "suspended" and not pending_alerts(client)


def test_a_new_server_of_a_suspended_client_is_named_until_a_person_sends_the_file(
    place, suspender, clock, fake, monkeypatch
):
    client, _ = place
    choose(client, suspender.user)
    file = after_hold(monkeypatch, act(suspender, clock, client))
    delivery.tick()
    run(fake, latest_delivery(file), [result_line(file)])
    delivery.tick()
    new = running_server(client=client)
    delivery.tick()
    assert FeatureDelivery.objects.filter(file=file).count() == 1  # nothing is sent by itself
    body = reading(suspender, client)
    assert (body["state"], body["servers_unknown"], body["servers_behind"]) == ("suspension_pending", [new.label], [])
    (alert,) = pending_alerts(client)
    assert new.label in alert.text and "send the client's newest features file" in alert.text
    FeatureDelivery.objects.create(  # guard: unscoped-ok: test
        file=file, client=client, server=new, trigger="manual", state=D.CONFIRMED
    )
    delivery.tick()
    assert state(client) == "suspended" and not pending_alerts(client)


def test_an_alert_still_open_from_the_suspend_names_the_server_that_came_back(
    place, suspender, clock, fake, monkeypatch
):
    client, _ = place
    choose(client, suspender.user)
    file = after_hold(monkeypatch, act(suspender, clock, client))
    delivery.tick()
    (alert,) = pending_alerts(client)
    assert "Asked by" in alert.text  # while the suspend is under way, the text says who asked
    run(fake, latest_delivery(file), [result_line(file)])
    new = running_server(client=client)
    messages = alert.notifications.count()
    delivery.tick()
    (same,) = pending_alerts(client)
    assert same.pk == alert.pk and new.label in same.text and same.version == alert.version + 1
    assert same.notifications.count() == messages  # no new message
    delivery.tick()
    assert pending_alerts(client)[0].version == same.version  # the same text again changes nothing


def test_a_server_that_was_another_clients_meanwhile_must_take_the_file_again(
    place, suspender, clock, fake, monkeypatch
):
    """Its last file is the other client's: it goes on with that one, whatever it confirmed for this client before."""
    client, server = place
    choose(client, suspender.user)
    file = after_hold(monkeypatch, act(suspender, clock, client))
    delivery.tick()
    run(fake, latest_delivery(file), [result_line(file)])
    delivery.tick()
    assert state(client) == "suspended"
    other = make_client()
    FeatureDelivery.objects.create(  # guard: unscoped-ok: test
        file=ordinary_file(other), client=other, server=server, trigger="manual", state=D.CONFIRMED
    )
    delivery.tick()
    body = reading(suspender, client)
    assert (body["state"], body["servers_unknown"]) == ("suspension_pending", [server.label])
    assert FeatureDelivery.objects.filter(file=file).count() == 1  # not by itself
    newer_file(client, file, kind="renewal", state="failed")  # a file that failed everywhere is in nobody's way
    signer_person = sign_in(clock, "signer@example.test", {**PERMS, "features.sign": "all"})
    signer_person.step_up(clock, delivery.PURPOSE)
    sent = signer_person.send("post", f"/api/features/files/{file.pk}/deliver/")
    assert sent.status_code == 202, sent.content
    run(fake, latest_delivery(file), [result_line(file)])
    delivery.tick()
    assert state(client) == "suspended" and not pending_alerts(client)


def test_a_confirmed_file_of_the_other_mode_is_never_sent_by_hand(returned, suspender, clock, monkeypatch, fake):
    """Whether the newer suspend or un-suspend still waits or failed on every server."""
    client, _, file = returned
    signer_person = sign_in(clock, "signer@example.test", {**PERMS, "features.sign": "all"})

    def send():
        signer_person.step_up(clock, delivery.PURPOSE)
        return signer_person.send("post", f"/api/features/files/{file.pk}/deliver/")

    assert send().status_code == 202
    row = latest_delivery(file)
    request = act(suspender, clock, client, "suspend")
    delivery.claim(row.pk)  # one queued before it is refused as well
    row.refresh_from_db()
    assert (row.state, row.result) == (D.REFUSED, "file_not_current")
    waiting = send()
    assert (waiting.status_code, waiting.json()["code"]) == (409, "file_not_current")
    newer = after_hold(monkeypatch, request)
    FeatureFile.objects.filter(pk=newer.pk).update(state="failed")  # guard: unscoped-ok: test
    failed = send()
    assert (failed.status_code, failed.json()["code"]) == (409, "file_not_current")


def test_a_waiting_ordinary_file_is_not_sent_by_hand_during_a_suspends_hold(place, suspender, clock):
    """Signed before the suspend and never delivered: the client's newest file, with its features on."""
    client, _ = place
    choose(client, suspender.user)
    old = SigningRequest.objects.create(client=client, kind="sign", state="held", risky=True,  # guard: unscoped-ok
                                        hold_started_at=timezone.now() - timedelta(hours=2))  # fmt: skip
    file = after_hold_existing(old, client)
    signer_person = sign_in(clock, "signer@example.test", {**PERMS, "features.sign": "all"})

    def send():
        signer_person.step_up(clock, delivery.PURPOSE)
        return signer_person.send("post", f"/api/features/files/{file.pk}/deliver/")

    assert send().status_code == 202
    row = latest_delivery(file)
    act(suspender, clock, client)
    assert delivery.claim(row.pk) is None
    row.refresh_from_db()
    assert (row.state, row.result) == (D.REFUSED, "file_not_current")
    refused = send()
    assert (refused.status_code, refused.json()["code"]) == (409, "file_not_current")


@pytest.mark.parametrize(
    ("reason", "advice"),
    [("older_version", "suspend the client again"), ("wrong_client", "correct CLIENT_SLUG in the server's .env"),
     ("config", "")],
)  # fmt: skip
def test_the_alert_says_what_helps_when_the_installer_refuses(place, suspender, clock, fake, monkeypatch, reason,
                                                              advice):  # fmt: skip
    client, _ = place
    choose(client, suspender.user)
    file = after_hold(monkeypatch, act(suspender, clock, client))
    delivery.tick()
    run(fake, latest_delivery(file), [result_line(file)])
    new = running_server(client=client)
    FeatureDelivery.objects.create(  # guard: unscoped-ok: test
        file=file, client=client, server=new, trigger="manual", state=D.REFUSED, result="installer_refused",
        installer_reason=reason,
    )  # fmt: skip
    delivery.tick()
    (alert,) = pending_alerts(client)
    assert (advice in alert.text) and ("Server(s)" in alert.text) == bool(advice)
    FeatureDelivery.objects.create(  # guard: unscoped-ok: test
        file=file, client=client, server=new, trigger="manual", state=D.CONFIRMED
    )
    delivery.tick()
    assert not pending_alerts(client)


def test_who_may_not_see_servers_gets_their_number_only(returned, clock):
    client, two, _ = returned
    reader = sign_in(clock, "reader@example.test", {"clients.view": "all"})
    body = reading(reader, client)
    assert (body["servers_behind"], body["servers_behind_count"]) == ([], 1)
    assert two.label not in str(body)
    assert body["servers_disagreeing_count"] == 0


def test_no_server_is_behind_while_the_suspend_is_under_way(place, suspender, clock, monkeypatch):
    client, server = place
    choose(client, suspender.user)
    FeatureDelivery.objects.create(  # guard: unscoped-ok: test
        file=ordinary_file(client), client=client, server=server, trigger="manual", state=D.CONFIRMED
    )
    act(suspender, clock, client)
    assert reading(suspender, client)["servers_behind"] == []


def test_a_new_server_of_an_active_client_is_only_named(returned):
    client, two, file = returned
    FeatureDelivery.objects.create(  # guard: unscoped-ok: test
        file=file, client=client, server=two, trigger="manual", state=D.CONFIRMED
    )
    new = running_server(client=client)
    found = suspension.state_of(client.__class__.objects.get(pk=client.pk))  # guard: unscoped-ok: test
    assert (found.state, found.servers_unknown) == ("active", [new.label])


def test_an_un_suspension_returns_the_set_and_is_pending_until_confirmed(place, suspender, clock, fake, monkeypatch):
    client, _ = place
    choose(client, suspender.user)
    first = after_hold(monkeypatch, act(suspender, clock, client))
    delivery.tick()
    run(fake, latest_delivery(first), [result_line(first)])
    delivery.tick()
    assert state(client) == "suspended"
    req = act(suspender, clock, client, "unsuspend")
    assert state(client) == "unsuspension_pending"
    assert pending_alerts(client)[0].text.startswith("Un-suspension of")
    file = after_hold(monkeypatch, req)
    assert file.enabled == [A, B] and file.version > first.version
    delivery.tick()
    run(fake, latest_delivery(file), [result_line(file)])
    delivery.tick()
    assert state(client) == "active" and not pending_alerts(client)
    assert FeatureFile.objects.get(pk=first.pk).state == "superseded"  # guard: unscoped-ok: test
    assert [e.details["kind"] for e in events("client.suspension_confirmed")] == ["suspend", "unsuspend"]


def test_a_refused_or_cancelled_request_leaves_the_client_pending_until_acted_on_again(place, suspender, owner, clock):
    client, _ = place
    choose(client, suspender.user)
    req = act(suspender, clock, client)
    owner.step_up(clock, "features.hold_cancel")
    assert owner.send("post", f"/api/features/requests/{req.pk}/cancel/").status_code == 200
    delivery.tick()
    assert state(client) == "suspension_pending"
    assert len(pending_alerts(client)) == 1
    body = reading(suspender, client)
    assert (body["request"]["state"], body["waiting"]) == ("cancelled", False)


def test_a_client_with_no_server_in_service_stays_pending_and_says_why(key, suspender, clock, monkeypatch):
    client = make_client()
    choose(client, suspender.user)
    after_hold(monkeypatch, act(suspender, clock, client))
    delivery.tick()
    assert len(pending_alerts(client)) == 1 and not FeatureDelivery.objects.exists()
    body = reading(suspender, client)
    assert (body["state"], body["servers"], body["file"]["state"]) == ("suspension_pending", 0, "signed")
    # an alert the watch opens itself (no action's alert open) says why
    Alert.objects.update(resolved_at=timezone.now())
    delivery.tick()
    (alert,) = pending_alerts(client)
    assert "no server in service" in alert.text


def test_an_archived_clients_pending_alert_is_resolved(place, suspender, clock):
    client, _ = place
    choose(client, suspender.user)
    act(suspender, clock, client)
    delivery.tick()
    assert pending_alerts(client)
    Client.objects.filter(pk=client.pk).update(status=Client.Status.ARCHIVED)
    delivery.tick()
    assert not pending_alerts(client) and not events("client.suspension_confirmed")


def test_a_client_never_suspended_has_no_state(place, suspender):
    client, _ = place
    assert state(client) == "none"
    assert reading(suspender, client)["state"] == "none"
    delivery.tick()
    assert not Alert.objects.filter(kind="clients.suspension_pending").exists()


def test_a_status_set_without_a_file_shows_pending(place, suspender):
    """A client whose status says suspended with no suspended file confirmed (an older edit, a restore): pending, with
    the alert, until a suspend (restoring agreement) settles it."""
    client, _ = place
    Client.objects.filter(pk=client.pk).update(status=Client.Status.SUSPENDED)
    delivery.tick()
    assert state(client) == "suspension_pending"
    (alert,) = pending_alerts(client)
    assert "no suspend or un-suspend was asked for" in alert.text


# --- races ------------------------------------------------------------------------------------------------------------


def test_a_suspend_during_a_delivery_is_delivered_after_it(place, suspender, clock, fake, monkeypatch):
    """A package file is on its way when the client is suspended: the older file may still confirm, but the client
    stays pending until the suspend file (newer) is installed; the older one never counts for the suspension."""
    client, _ = place
    choose(client, suspender.user)
    old = SigningRequest.objects.create(client=client, kind="sign", state="held", risky=True,  # guard: unscoped-ok
                                        hold_started_at=timezone.now() - timedelta(hours=2))  # fmt: skip
    old_file = after_hold_existing(old, client)
    delivery.tick()
    running = latest_delivery(old_file)
    assert delivery.claim(running.pk) is not None  # the ssh-worker has it: running
    file = after_hold(monkeypatch, act(suspender, clock, client))
    delivery.record(running.pk, mock.Mock(exit_status=0, lost=False, lines=[result_line(old_file)]))
    assert FeatureFile.objects.get(pk=old_file.pk).state == "confirmed"  # guard: unscoped-ok: test
    delivery.tick()
    assert state(client) == "suspension_pending"
    run(fake, latest_delivery(file), [result_line(file)])
    delivery.tick()
    assert state(client) == "suspended"


def after_hold_existing(req, client) -> FeatureFile:
    """A file as the signer writes it, for a request made straight in the database (the older package file), signed
    with the test run's active key: the suspension that follows is built on it (the newest signed file, PR 3i review),
    and the signer verifies it again."""
    import hashlib

    from features.models import SigningKey

    version, now = 1_700_000_000, int(timezone.now().timestamp())
    private = signer._private_key(SigningKey.objects.get(state="active"))
    content = signer.build_file(private, client=client.slug, version=version, issued_at=now - 100,
                                expires_at=now + 30 * 86400, enabled=[A, B])  # fmt: skip
    return FeatureFile.objects.create(  # guard: unscoped-ok: test setup
        client=client, version=version, issued_at=timezone.now(), expires_at=timezone.now() + timedelta(days=30),
        enabled=[A, B], request=req, content=content, sha256=hashlib.sha256(content).hexdigest(),
        signer_fingerprint="x",
    )  # fmt: skip


def test_a_queued_delivery_of_an_older_file_is_refused_once_the_suspend_file_is_signed(place, suspender, clock,
                                                                                       monkeypatch):  # fmt: skip
    client, _ = place
    choose(client, suspender.user)
    old = SigningRequest.objects.create(client=client, kind="sign", state="held", risky=True,  # guard: unscoped-ok
                                        hold_started_at=timezone.now() - timedelta(hours=2))  # fmt: skip
    old_file = after_hold_existing(old, client)
    delivery.tick()
    queued_row = latest_delivery(old_file)
    after_hold(monkeypatch, act(suspender, clock, client))
    assert delivery.claim(queued_row.pk) is None
    queued_row.refresh_from_db()
    assert (queued_row.state, queued_row.result) == (D.REFUSED, "file_not_current")


def test_a_suspend_during_a_deployment_stops_it_before_it_runs(clock, world, fake, fake_zot):
    """A deployment confirmed and queued, then the client is suspended: the ssh-worker's re-check refuses it with
    ``client_suspended`` and nothing runs (the dry-run was the only SSH call)."""
    from .conftest import PERMS as DEPLOY_PERMS
    from .conftest import ask, confirm
    from .conftest import run as run_deploy

    both = sign_in(clock, "both@example.test", {**DEPLOY_PERMS, **PERMS})
    choose(world.client, both.user)
    response = ask(both, clock, world)
    row = dry(fake, Deployment.objects.get(pk=response.json()["deployments"][0]["id"]))
    assert confirm(both, clock, row).status_code == 200
    assert both.send("post", f"/api/deployments/{row.pk}/run/").status_code == 202
    act(both, clock, world.client)
    row = run_deploy(fake, Deployment.objects.get(pk=row.pk))
    assert (row.state, row.refusal) == ("failed_nothing_changed", "client_suspended")
    assert len(fake.calls) == 1
    response = ask(both, clock, world)  # and a new one is refused at once
    assert response.status_code == 409 and response.json()["code"] == "client_suspended"
