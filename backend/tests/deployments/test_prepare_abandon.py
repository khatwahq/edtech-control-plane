"""FINDING-11, "Abandon this prepare": a failed prepare's close (docs/design/prepare-server.md §9). Only from
``failed``; Owner, label typed, step-up ``deploy.provision``; the same close as after an ok setup (remove the line,
check root refuses the key, only then destroy it), else ``key_left`` with its critical alert; the beat abandons a failed
prepare left alone before the key's 24 h end; neither ever races "Run again". SSH is faked (tests/remote's autouse
``fake``): no test opens a connection. Neutral names and documentation addresses only."""

from __future__ import annotations

import threading
import time
from datetime import timedelta

import pytest
from django.core import mail
from django.db import connection
from django.utils import timezone

from accounts.models import UserSession
from deployments import provisioning
from deployments.exceptions import Conflict
from deployments.models import Deployment, ServerPrepare
from fleet import services as fleet
from fleet.models import Server, ServerCredential
from notifications.models import Alert
from remote import actions, prepare_jobs, transport
from tests.rbac.conftest import as_request
from tests.remote.conftest import PIN, add_key

from .conftest import events
from .test_prepare import (
    LABEL,
    ask,
    boss,
    current,
    fetched,
    result_line,
    run_setup,
    scan,
    sent,
    start,
    to_confirmed,
    to_running,
    url,
    world,
)

# test_prepare's fixtures, used here by name (``sent`` is autouse there, so here too)
FIXTURES = (boss, fetched, scan, sent, world)
P = ServerPrepare.State
FAILED_SETUP = ["setup: missing docker", result_line("failed", 1, reason="missing docker")]


def failed(actor, clock, world, scan, fetched, fake) -> ServerPrepare:
    """A prepare whose setup ran as root and failed: the provisioning key line is still on the server."""
    to_running(actor, clock, world, scan, fetched)
    row = run_setup(fake, world, lines=FAILED_SETUP, exit_status=1)
    assert row.state == P.FAILED and row.failure_code in ("setup_failed",)
    fleet.chain_ssh_events()
    fake.calls.clear()
    fake.logins.clear()
    fake.outcome = transport.Outcome(0, [], False, 5)  # the close's own session: the removal exits 0
    return row


def abandon(actor, clock, world, row=None, *, label=LABEL, step_up=True):
    if step_up:
        actor.step_up(clock, "deploy.provision")
    return actor.send("post", url(world, str((row or current(world)).pk), "abandon"), {"confirm": label})


def key_row(world) -> ServerCredential:
    return ServerCredential.objects.get(pk=world.bootstrap.pk)


def due(world) -> timezone.datetime:
    """A moment the beat abandons the current failed prepare (past its auto_abandon_at), well within every step's own
    deadline: the provisioning key is made to end ABANDON_LEAD and a minute from now, so nothing else is late then."""
    expires = timezone.now() + provisioning.ABANDON_LEAD + timedelta(minutes=1)
    ServerCredential.objects.filter(pk=key_row(world).pk).update(expires_at=expires)
    return provisioning.auto_abandon_at(current(world), key_row(world)) + timedelta(seconds=1)


# --- an Owner abandons --------------------------------------------------------------------------------------------


def test_abandon_removes_the_line_checks_root_refuses_then_destroys_the_key(
    boss, clock, world, scan, fetched, fake, sent, django_capture_on_commit_callbacks
):
    row = failed(boss, clock, world, scan, fetched, fake)
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        response = abandon(boss, clock, world)
    assert response.status_code == 202, response.content
    body = response.json()["prepare"]
    assert body["state"] == "closing" and body["abandoned_at"] and body["abandoned_automatically"] is False
    row = current(world)
    assert (row.state, row.abandoned_by_id) == (P.CLOSING, boss.user.pk) and row.failure_code in ("setup_failed",)
    assert sent[-1] == (provisioning.SSH_CLOSE, str(row.pk))
    # the row is active again: "Run again" waits for the close
    assert ask(boss, clock, world).json()["code"] == "prepare_in_progress"
    # every Owner is told at once; the audit names the failure, never a key
    assert any("abandoned" in message.subject for message in mail.outbox)
    (event,) = [e for e in events("server.prepare_abandoned") if e.outcome == "success"]
    assert event.details == {"prepare_id": str(row.pk), "tag": "v1.3.0", "failure": "setup_failed", "trigger": "owner"}
    assert key_row(world).destroyed_at is None  # nothing destroyed before root refuses it
    # the ssh-worker: the same fixed close as after a setup, as root, pinned; then root must refuse the key
    prepare_jobs.close(str(row.pk))
    (close,) = fake.calls
    assert close["username"] == "root" and actions.PREPARE_CLOSE_FORM.fullmatch(close["command"])
    assert close["stdin"] == b"" and close["pinned"] == PIN
    assert len(fake.logins) == 1 and fake.logins[0]["username"] == "root"
    row = current(world)
    assert (row.state, row.root_line_removed) == (P.ABANDONED, True) and row.failure_code in ("setup_failed",)
    assert key_row(world).destroyed_at is not None
    assert Server.objects.get(pk=world.server.pk).status == Server.Status.PLANNED  # never "prepared"
    fleet.chain_ssh_events()
    finished = events("server.prepare_finished")[-1]
    assert finished.details["state"] == "abandoned" and finished.details["root_line_removed"] is True
    assert [e.details["step"] for e in events("remote.prepare_run")][-1] == "prepare_close"
    assert not Alert.objects.filter(kind="server.prepare_root_key_left", resolved_at__isnull=True).exists()
    # Run again now needs a new provisioning key (the old one is gone)
    assert ask(boss, clock, world).json()["code"] == "no_provisioning_key"


def test_the_state_answer_offers_it_only_for_a_failed_prepare(boss, clock, world, scan, fetched, fake):
    failed(boss, clock, world, scan, fetched, fake)
    prepare = boss.get(url(world)).json()["prepare"]
    assert prepare["abandon"]["refusal"] == "" and prepare["abandon"]["auto_at"]
    assert prepare["abandoned_at"] is None
    abandon(boss, clock, world)
    assert boss.get(url(world)).json()["prepare"]["abandon"] == {"refusal": "wrong_state", "auto_at": None}


@pytest.mark.parametrize("state", ["requested", "host_key_shown", "confirmed", "fetching", "baseline", "running",
                                   "closing", "key_left", "ok", "abandoned"])  # fmt: skip
def test_only_a_failed_prepare_can_be_abandoned(boss, clock, world, scan, fetched, fake, state):
    row = failed(boss, clock, world, scan, fetched, fake)
    extra = {"abandoned_at": timezone.now()} if state == "abandoned" else {}
    ServerPrepare.objects.filter(pk=row.pk).update(state=state, failure_code="", **extra)
    response = abandon(boss, clock, world)
    assert (response.status_code, response.json()["code"]) == (409, "wrong_state")
    assert current(world).state == state and fake.calls == []


def test_only_an_owner(clock, world, scan, fetched, fake, boss):
    from tests.rbac.conftest import sign_in

    failed(boss, clock, world, scan, fetched, fake)
    deployer = sign_in(clock, "deployer@example.test", {"deploy.uat": "all", "servers.view": "all"})
    response = deployer.send("post", url(world, str(current(world).pk), "abandon"), {"confirm": LABEL})
    assert (response.status_code, response.json()["code"]) == (403, "owner_required")
    assert current(world).state == P.FAILED


def test_it_needs_the_step_up_and_the_label(boss, clock, world, scan, fetched, fake, sent):
    failed(boss, clock, world, scan, fetched, fake)
    before = len(sent)
    response = abandon(boss, clock, world, step_up=False)
    assert (response.status_code, response.json()["code"]) == (403, "step_up_required")
    assert response.json()["purpose"] == "deploy.provision"
    response = abandon(boss, clock, world, label="another-box")
    assert (response.status_code, response.json()["code"]) == (400, "confirmation_mismatch")
    assert current(world).state == P.FAILED and len(sent) == before
    assert events("server.prepare_abandoned")[-1].outcome == "refused"


def test_an_older_failed_prepare_has_nothing_left_to_close(boss, clock, world, scan, fetched, fake):
    old = failed(boss, clock, world, scan, fetched, fake)
    assert ask(boss, clock, world).status_code == 202  # Run again: a newer attempt
    ServerPrepare.objects.filter(pk=current(world).pk).update(state=P.FAILED, failure_code="cancelled")
    response = abandon(boss, clock, world, old)
    assert (response.status_code, response.json()["code"]) == (409, "not_latest")
    assert ServerPrepare.objects.get(pk=old.pk).state == P.FAILED


@pytest.mark.parametrize(
    ("change", "code"),
    [
        (lambda w: fleet.destroy_ssh_key(w.bootstrap.pk, reason="expired"), "no_provisioning_key"),
        (lambda w: Server.objects.filter(pk=w.server.pk).update(ssh_host_key_fingerprint="SHA256:" + "Z" * 43),
         "host_key_changed"),
        (lambda w: Server.objects.filter(pk=w.server.pk).update(host_hold_until=timezone.now() + timedelta(hours=1)),
         "host_hold"),
        (lambda w: Server.objects.filter(pk=w.server.pk).update(archived_at=timezone.now()), "server_state"),
        (lambda w: ServerPrepare.objects.filter(server=w.server).update(confirmed_fingerprint=""), "host_key_changed"),
    ],
)  # fmt: skip
def test_what_would_make_the_close_unsafe_or_useless_is_refused(boss, clock, world, scan, fetched, fake, change, code):
    failed(boss, clock, world, scan, fetched, fake)
    change(world)
    response = abandon(boss, clock, world)
    assert response.status_code == 409 and response.json()["code"] in (code,)
    assert current(world).state == P.FAILED and fake.calls == []


def test_a_deployment_under_way_blocks_it(boss, clock, world, scan, fetched, fake, monkeypatch):
    failed(boss, clock, world, scan, fetched, fake)
    monkeypatch.setattr(provisioning.prechecks, "endpoints_busy", lambda server: True)
    assert abandon(boss, clock, world).json()["code"] == "server_busy"


def test_an_expired_key_not_yet_destroyed_still_closes(boss, clock, world, scan, fetched, fake):
    failed(boss, clock, world, scan, fetched, fake)
    ServerCredential.objects.filter(pk=world.bootstrap.pk).update(expires_at=timezone.now() - timedelta(minutes=1))
    assert abandon(boss, clock, world).status_code == 202
    prepare_jobs.close(str(current(world).pk))
    assert current(world).state == P.ABANDONED and key_row(world).destroyed_at is not None


# --- the close fails: key_left, as after a setup --------------------------------------------------------------------


def test_root_still_accepting_the_key_ends_key_left_and_keeps_the_key(boss, clock, world, scan, fetched, fake):
    failed(boss, clock, world, scan, fetched, fake)
    abandon(boss, clock, world)
    fake.login_result = False  # root still accepts the key after the removal
    prepare_jobs.close(str(current(world).pk))
    row = current(world)
    assert (row.state, row.root_line_removed) == (P.KEY_LEFT, False) and row.failure_code in ("setup_failed",)
    assert key_row(world).destroyed_at is None  # close first, destroy second
    fleet.chain_ssh_events()
    alert = Alert.objects.get(kind="server.prepare_root_key_left", resolved_at__isnull=True)
    assert alert.severity == "critical" and "abandoned" in alert.text and "authorized_keys" in alert.text
    assert events("server.prepare_key_left")[-1].details["cause"] == "still_accepted"
    # a deploy still waits: the key on the server keeps the prepare active
    assert ServerPrepare.objects.filter(server=world.server, state__in=ServerPrepare.ACTIVE).exists()
    # Remove the key again ends abandoned (never "ok": the server was not prepared)
    fake.login_result = True
    boss.step_up(clock, "deploy.provision")
    assert boss.send("post", url(world, str(row.pk), "remove-key"), {"confirm": LABEL}).status_code == 202
    prepare_jobs.close(str(row.pk))
    assert current(world).state == P.ABANDONED and key_row(world).destroyed_at is not None
    fleet.chain_ssh_events()
    assert not Alert.objects.filter(kind="server.prepare_root_key_left", resolved_at__isnull=True).exists()


@pytest.mark.parametrize("refusal", ["unreachable", "bad_key"])
def test_a_close_refused_at_the_connection_ends_key_left(boss, clock, world, scan, fetched, fake, refusal):
    failed(boss, clock, world, scan, fetched, fake)
    abandon(boss, clock, world)
    fake.raises = transport.ConnectFailed(refusal)
    prepare_jobs.close(str(current(world).pk))
    assert current(world).state == P.KEY_LEFT and key_row(world).destroyed_at is None
    assert fake.logins == []  # never checked, never destroyed


def test_a_removal_that_exits_non_zero_ends_key_left(boss, clock, world, scan, fetched, fake):
    failed(boss, clock, world, scan, fetched, fake)
    abandon(boss, clock, world)
    fake.outcome = transport.Outcome(1, ["grep: permission denied"], False, 5)
    prepare_jobs.close(str(current(world).pk))
    assert current(world).state == P.KEY_LEFT and key_row(world).destroyed_at is None and fake.logins == []


def test_a_close_that_never_reports_times_out_to_key_left(boss, clock, world, scan, fetched, fake):
    failed(boss, clock, world, scan, fetched, fake)
    abandon(boss, clock, world)
    provisioning.tick(now=timezone.now() + provisioning.QUEUE_LIMIT + timedelta(seconds=1))
    assert current(world).state == P.KEY_LEFT


def test_an_abandoned_key_left_whose_key_expired_ends_abandoned(boss, clock, world, scan, fetched, fake):
    failed(boss, clock, world, scan, fetched, fake)
    abandon(boss, clock, world)
    fake.login_result = False
    prepare_jobs.close(str(current(world).pk))
    fleet.destroy_ssh_key(world.bootstrap.pk, reason="expired")
    provisioning.tick()
    row = current(world)
    assert (row.state, row.root_line_removed) == (P.ABANDONED, False)


# --- the beat ------------------------------------------------------------------------------------------------------


def test_the_beat_abandons_a_failed_prepare_before_the_keys_end(
    boss, clock, world, scan, fetched, fake, sent, django_capture_on_commit_callbacks
):
    row = failed(boss, clock, world, scan, fetched, fake)
    when = provisioning.auto_abandon_at(row, key_row(world))
    # 24 h after the failure, but ABANDON_LEAD before the key's own 24 h at the latest (the close needs the key)
    assert when == min(
        row.finished_at + provisioning.ABANDON_AFTER, key_row(world).expires_at - provisioning.ABANDON_LEAD
    )
    assert when < key_row(world).expires_at
    assert provisioning.tick(now=when - timedelta(seconds=1)) == 0 and current(world).state == P.FAILED
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        assert provisioning.tick(now=when + timedelta(seconds=1)) == 1
    row = current(world)
    assert row.state == P.CLOSING and row.abandoned_at is not None and row.abandoned_by_id is None
    assert sent[-1] == (provisioning.SSH_CLOSE, str(row.pk))
    (event,) = events("server.prepare_abandoned")
    assert event.actor_label == "system" and event.details["trigger"] == "expiry"
    (notice,) = [message for message in mail.outbox if "abandoned" in message.subject]
    assert "provisioning key ends at" in notice.body and "nobody ran it" not in notice.body  # review m3: neutral
    assert provisioning.tick(now=when + timedelta(seconds=2)) == 0  # claimed once
    prepare_jobs.close(str(row.pk))
    assert current(world).state == P.ABANDONED and key_row(world).destroyed_at is not None
    assert boss.get(url(world)).json()["prepare"]["abandoned_automatically"] is True


def test_the_beat_uses_24_hours_after_the_failure_when_its_own_key_outlives_them(
    boss, clock, world, scan, fetched, fake, sent, django_capture_on_commit_callbacks
):
    """The 24 h bound, should the prepare's OWN key (the same fingerprint) end later than 24 h after the failure (it
    never does with a key issued before the attempt; a newer key is never closed: see key_replaced below)."""
    row = failed(boss, clock, world, scan, fetched, fake)
    later = row.finished_at + timedelta(days=3)
    ServerCredential.objects.filter(pk=world.bootstrap.pk).update(expires_at=later)
    assert row.bootstrap_fingerprint in (key_row(world).fingerprint,)
    when = provisioning.auto_abandon_at(row, key_row(world))
    assert when == row.finished_at + provisioning.ABANDON_AFTER
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        assert provisioning.tick(now=when + timedelta(seconds=1)) == 1
    (notice,) = [message for message in mail.outbox if "abandoned" in message.subject]
    assert "nobody ran it again within 24 hours" in notice.body  # review m3: the 24 h passed


# --- review M1: an abandon closes only the prepare's own key, never a newer one ------------------------------------


def _new_key(world) -> ServerCredential:
    """The Owner generates a new provisioning key (the host command): the old one is destroyed if still active."""
    key, _ = add_key(world.server, ServerCredential.Kind.SSH_BOOTSTRAP, replace=True)
    return key


def test_a_newer_key_survives_the_beat_and_run_again_uses_it(boss, clock, world, scan, fetched, fake, sent):
    row = failed(boss, clock, world, scan, fetched, fake)
    fleet.destroy_ssh_key(world.bootstrap.pk, reason="expired")  # K1 reached its 24 h
    later = row.finished_at + timedelta(days=3)
    newer = _new_key(world)  # days later, K2 for the next attempt
    assert provisioning.auto_abandon_at(current(world), newer) is None
    before = len(sent)
    assert provisioning.tick(now=later) == 0
    assert current(world).state == P.FAILED and current(world).abandoned_at is None
    assert ServerCredential.objects.get(pk=newer.pk).destroyed_at is None  # K2 survives
    assert len(sent) == before and fake.calls == [] and not events("server.prepare_abandoned")
    response = abandon(boss, clock, world)  # the Owner's abandon is refused in plain words
    assert (response.status_code, response.json()["code"]) == (409, "key_replaced")
    assert boss.get(url(world)).json()["prepare"]["abandon"] == {"refusal": "key_replaced", "auto_at": None}
    assert ask(boss, clock, world).status_code == 202  # Run again works with K2
    assert current(world).bootstrap_fingerprint in (newer.fingerprint,)


def test_a_newer_key_made_while_k1_is_still_active_is_not_closed_either(boss, clock, world, scan, fetched, fake):
    failed(boss, clock, world, scan, fetched, fake)
    newer = _new_key(world)  # the host command destroys K1 and makes K2 (replace)
    assert abandon(boss, clock, world).json()["code"] == "key_replaced"
    assert provisioning.tick(now=timezone.now() + timedelta(days=2)) == 0
    assert ServerCredential.objects.get(pk=newer.pk).destroyed_at is None


@pytest.mark.parametrize(("made", "code"), [("before", None), ("after", "key_replaced")])
def test_a_row_from_before_the_fingerprint_owns_only_a_key_older_than_its_end(
    boss, clock, world, scan, fetched, fake, made, code
):
    row = failed(boss, clock, world, scan, fetched, fake)
    key = key_row(world)
    created = row.finished_at + (timedelta(hours=1) if made == "after" else -timedelta(hours=1))
    ServerCredential.objects.filter(pk=key.pk).update(created_at=created)
    ServerPrepare.objects.filter(pk=row.pk).update(bootstrap_fingerprint="")
    assert provisioning.owns_key(current(world), key_row(world)) is (code is None)
    response = abandon(boss, clock, world)
    if code is None:
        assert response.status_code == 202
    else:
        assert response.status_code == 409 and response.json()["code"] in (code,)


def test_the_prepare_records_the_key_it_used(boss, clock, world, scan, fetched, fake):
    row = failed(boss, clock, world, scan, fetched, fake)
    assert row.bootstrap_fingerprint in (world.bootstrap.fingerprint,)
    assert ask(boss, clock, world).status_code == 202
    assert current(world).bootstrap_fingerprint in (world.bootstrap.fingerprint,)


# --- review m1: the beat refused in the key's last ABANDON_LEAD: a warning, and the Owners told once ----------------


def test_a_beat_refusal_before_the_keys_end_warns_and_tells_the_owners_once(
    boss, clock, world, scan, fetched, fake, sent, caplog, django_capture_on_commit_callbacks
):
    failed(boss, clock, world, scan, fetched, fake)
    at = due(world)
    Server.objects.filter(pk=world.server.pk).update(host_hold_until=at + timedelta(hours=1))
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True), caplog.at_level("INFO", logger="deployments.provisioning"):
        assert provisioning.tick(now=at) == 0
        assert provisioning.tick(now=at + timedelta(minutes=1)) == 0
    assert current(world).state == P.FAILED and current(world).auto_abandon_refused_at is not None
    notices = [message for message in mail.outbox if "not abandoned" in message.subject]
    assert len(notices) == 1 and "(host_hold)" in notices[0].body and "provisioning key ends at" in notices[0].body
    warnings = [record for record in caplog.records if record.levelname == "WARNING" and "host_hold" in record.message]
    assert len(warnings) == 2


def test_a_beat_refusal_with_time_left_only_logs(
    boss, clock, world, scan, fetched, fake, sent, caplog, django_capture_on_commit_callbacks
):
    row = failed(boss, clock, world, scan, fetched, fake)
    ServerCredential.objects.filter(pk=world.bootstrap.pk).update(expires_at=row.finished_at + timedelta(days=3))
    at = row.finished_at + provisioning.ABANDON_AFTER + timedelta(minutes=1)
    Server.objects.filter(pk=world.server.pk).update(host_hold_until=at + timedelta(hours=1))
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True), caplog.at_level("INFO", logger="deployments.provisioning"):
        assert provisioning.tick(now=at) == 0
    assert not [message for message in mail.outbox if "not abandoned" in message.subject]
    assert current(world).auto_abandon_refused_at is None
    assert not [record for record in caplog.records if record.levelname == "WARNING"]


@pytest.mark.parametrize(
    "change",
    [
        lambda w: fleet.destroy_ssh_key(w.bootstrap.pk, reason="expired"),  # nothing left to close
        lambda w: Server.objects.filter(pk=w.server.pk).update(ssh_host_key_fingerprint="SHA256:" + "Z" * 43),
        lambda w: Server.objects.filter(pk=w.server.pk).update(archived_at=timezone.now()),
    ],
)
def test_the_beat_leaves_alone_what_it_must_not_close(boss, clock, world, scan, fetched, fake, sent, change):
    failed(boss, clock, world, scan, fetched, fake)
    at = due(world)
    change(world)
    before = len(sent)
    assert provisioning.tick(now=at) == 0
    assert current(world).state == P.FAILED and len(sent) == before
    assert not events("server.prepare_abandoned")


def test_the_beat_never_logs_in_where_the_panel_never_had_a_pin(boss, clock, world, scan, fake):
    """A prepare that failed at the scan never had a confirmed host key: nothing to close, no alarm."""
    scan.raises = transport.ConnectFailed("unreachable")
    ask(boss, clock, world)
    prepare_jobs.scan(str(current(world).pk))
    assert current(world).state == P.FAILED
    assert provisioning.tick(now=timezone.now() + timedelta(hours=30)) == 0
    assert current(world).state == P.FAILED and fake.calls == []


def test_the_beat_skips_a_failed_prepare_once_run_again_came(boss, clock, world, scan, fetched, fake):
    old = failed(boss, clock, world, scan, fetched, fake)
    at = due(world)
    assert ask(boss, clock, world).status_code == 202  # Run again first
    assert provisioning.tick(now=at) == 0
    assert ServerPrepare.objects.get(pk=old.pk).state == P.FAILED
    assert current(world).state == P.REQUESTED and current(world).abandoned_at is None


def test_run_again_after_the_beat_waits_for_the_close(boss, clock, world, scan, fetched, fake):
    failed(boss, clock, world, scan, fetched, fake)
    assert provisioning.tick(now=due(world)) == 1
    response = ask(boss, clock, world)
    assert (response.status_code, response.json()["code"]) == (409, "prepare_in_progress")
    assert ServerPrepare.objects.filter(server=world.server).count() == 1


def test_the_beat_and_an_owners_abandon_claim_once(boss, clock, world, scan, fetched, fake):
    failed(boss, clock, world, scan, fetched, fake)
    at = due(world)
    assert abandon(boss, clock, world).status_code == 202
    assert provisioning.tick(now=at) == 0
    assert len(events("server.prepare_abandoned")) == 1 and current(world).state == P.CLOSING


def test_a_deployment_keeps_the_beat_off(boss, clock, world, scan, fetched, fake, monkeypatch):
    failed(boss, clock, world, scan, fetched, fake)
    monkeypatch.setattr(provisioning.prechecks, "endpoints_busy", lambda server: True)
    assert provisioning.tick(now=due(world)) == 0 and current(world).state == P.FAILED


# --- races, with real transactions -----------------------------------------------------------------------------------


def _session_with_step_up(user):
    request = as_request(user)
    UserSession.objects.filter(pk=request.staff_session.pk).update(  # guard: unscoped-ok: a fresh step-up
        step_up_purpose=provisioning.PURPOSE, step_up_at=timezone.now()
    )
    return request


def _run_again(user, world, outcomes):
    try:
        provisioning.request(
            user, world.server, release_id=world.release.pk, confirm_label=LABEL, request=_session_with_step_up(user)
        )
        outcomes.append("run_again")
    except Conflict as exc:
        outcomes.append(exc.code)
    finally:
        connection.close()


def _holding(monkeypatch, name, locked: threading.Event, hold: float = 0.5):
    """Wraps ``provisioning.<name>`` (called with the server row locked) so it signals, then holds the lock a moment."""
    original = getattr(provisioning, name)

    def wrapped(*args, **kwargs):
        if threading.current_thread() is not threading.main_thread() and not locked.is_set():
            locked.set()
            time.sleep(hold)
        return original(*args, **kwargs)

    monkeypatch.setattr(provisioning, name, wrapped)


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_run_again_while_the_beat_holds_the_server_is_refused(boss, clock, world, scan, fetched, fake, monkeypatch):
    """The beat claims first (it holds the server's lock): "Run again" waits for that lock, then finds the old prepare
    closing and is refused; one active prepare, one close queued."""
    failed(boss, clock, world, scan, fetched, fake)
    at, locked, outcomes = due(world), threading.Event(), []
    _holding(monkeypatch, "_check_abandon", locked)

    def beat():
        try:
            outcomes.append(("beat", provisioning.tick(now=at)))
        finally:
            connection.close()

    first = threading.Thread(target=beat)
    first.start()
    assert locked.wait(10)
    second = threading.Thread(target=_run_again, args=(boss.user, world, outcomes))
    second.start()
    first.join()
    second.join()
    assert sorted(outcomes, key=str) == [("beat", 1), "prepare_in_progress"]
    assert list(ServerPrepare.objects.filter(server=world.server).values_list("state", flat=True)) == [P.CLOSING]


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_the_beat_while_run_again_holds_the_server_skips(boss, clock, world, scan, fetched, fake, monkeypatch):
    """ "Run again" claims first: the beat waits for the server's lock, then finds a newer prepare and closes nothing
    (the key the new attempt needs stays)."""
    old = failed(boss, clock, world, scan, fetched, fake)
    at, locked, outcomes = due(world), threading.Event(), []
    _holding(monkeypatch, "_check_keys", locked)
    first = threading.Thread(target=_run_again, args=(boss.user, world, outcomes))
    first.start()
    assert locked.wait(10)

    def beat():
        try:
            outcomes.append(("beat", provisioning.tick(now=at)))
        finally:
            connection.close()

    second = threading.Thread(target=beat)
    second.start()
    first.join()
    second.join()
    assert sorted(outcomes, key=str) == [("beat", 0), "run_again"]
    assert ServerPrepare.objects.get(pk=old.pk).state == P.FAILED
    assert current(world).state == P.REQUESTED and key_row(world).destroyed_at is None


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_two_abandons_at_once_close_once(boss, clock, world, scan, fetched, fake, sent):
    row = failed(boss, clock, world, scan, fetched, fake)
    barrier, outcomes = threading.Barrier(2), []

    def press():
        request = _session_with_step_up(boss.user)
        try:
            barrier.wait()
            provisioning.abandon(boss.user, world.server, row, confirm_label=LABEL, request=request)
            outcomes.append("ok")
        except Conflict as exc:
            outcomes.append(exc.code)
        finally:
            connection.close()

    threads = [threading.Thread(target=press) for _ in range(2)]
    [thread.start() for thread in threads]
    [thread.join() for thread in threads]
    assert sorted(outcomes) == ["ok", "wrong_state"]
    assert current(world).state == P.CLOSING
    assert [name for name, _ in sent].count(provisioning.SSH_CLOSE) == 1


def test_no_deployment_is_touched(boss, clock, world, scan, fetched, fake):
    failed(boss, clock, world, scan, fetched, fake)
    abandon(boss, clock, world)
    prepare_jobs.close(str(current(world).pk))
    assert not Deployment.objects.exists()


def test_the_confirmed_prepare_flow_is_unchanged(boss, clock, world, scan, fetched, fake):
    """A prepare that never failed cannot be abandoned mid-way, and Run setup still works after the refusal."""
    to_confirmed(boss, clock, world, scan)
    assert abandon(boss, clock, world).json()["code"] == "wrong_state"
    assert start(boss, clock, world).status_code == 202
