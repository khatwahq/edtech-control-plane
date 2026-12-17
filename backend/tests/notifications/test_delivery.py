"""Delivering the outbox (phase 3 PR 3a): each message sent once, retried with backoff when its channel is down, never
silently lost (a failing channel opens a critical alert that goes out on the other channel; a message that runs out
of attempts is ``failed``, logged at ERROR and audited), swept up when its task was lost, claimed by one worker only,
cancelled for a recipient who may no longer read alerts, and the Telegram token never stored, logged or audited."""

from __future__ import annotations

import json
import logging
import smtplib
import threading
import uuid
from datetime import timedelta

import pytest
from django.core import mail
from django.db import connection
from django.utils import timezone

from audit.models import AuditEvent
from notifications import services, tasks
from notifications.models import Alert, Notification
from tests.accounts.conftest import make_user
from tests.accounts.test_review_blockers import _run_named
from tests.rbac.conftest import give, make_role
from tests.rbac.test_staff_races import RACE, _join

from .conftest import FAKE_TOKEN

pytestmark = pytest.mark.django_db
SERVER = uuid.UUID("00000000-0000-4000-8000-000000000002")
CHANNEL_ALERT = "notifications.channel_failing"


@pytest.fixture
def owner_user(db):
    user, _ = make_user("owner@example.test", owner=True)
    return user


def _open(severity="critical", text="Server example-2 is down"):
    return services.open_alert("health.down", severity, subject_type="server", subject_id=SERVER, text=text)


def _row(channel: str, alert=None) -> Notification:
    rows = Notification.objects.filter(channel=channel)
    if alert is not None:
        rows = rows.filter(alert=alert)
    return rows.get()


def _make_due(row: Notification) -> None:
    Notification.objects.filter(pk=row.pk).update(next_attempt_at=timezone.now() - timedelta(seconds=1))


def test_each_channel_sends_once_and_a_second_delivery_does_nothing(owner_user, fake_telegram):
    alert = _open()
    email, telegram_row = _row("email", alert), _row("telegram", alert)
    assert services.deliver(email.pk) == "sent"
    assert services.deliver(telegram_row.pk) == "sent"
    assert services.deliver(email.pk) is None and services.deliver(telegram_row.pk) is None
    assert len(mail.outbox) == 1 and mail.outbox[0].to == ["owner@example.test"]
    assert len(fake_telegram.requests) == 1
    assert fake_telegram.texts[0].startswith("[CRITICAL] Server example-2 is down\n\nAn alert was opened.")
    for row in (email, telegram_row):
        row.refresh_from_db()
        assert (row.state, row.attempts, row.last_error) == ("sent", 1, "")
        assert row.sent_at is not None


def test_the_sweep_delivers_messages_whose_task_was_lost(
    owner_user, fake_telegram, monkeypatch, django_capture_on_commit_callbacks
):
    def broker_down(*args, **kwargs):
        raise ConnectionError("redis is down")

    monkeypatch.setattr(tasks.deliver, "delay", broker_down)
    with django_capture_on_commit_callbacks(execute=True):
        _open()  # committed; queueing the tasks fails, the rows stay
    assert set(Notification.objects.values_list("state", flat=True)) == {"pending"}
    assert services.deliver_due() == 2
    assert set(Notification.objects.values_list("state", flat=True)) == {"sent"}
    assert len(mail.outbox) == 1 and len(fake_telegram.requests) == 1
    assert services.deliver_due() == 0  # nothing left: nothing sent twice


def test_the_beat_runs_the_sweep_every_minute_and_the_anchor_daily(settings):
    schedule = {entry["task"]: entry["schedule"] for entry in settings.CELERY_BEAT_SCHEDULE.values()}
    assert schedule["notifications.tasks.deliver_due"] == 60
    assert "notifications.tasks.send_audit_anchor" in schedule


def test_the_backoff_doubles_from_one_minute_to_at_most_thirty():
    assert [services.backoff(n).total_seconds() / 60 for n in range(1, 9)] == [1, 2, 4, 8, 16, 30, 30, 30]


def test_telegram_down_is_retried_with_backoff_and_reported_on_email_then_cleared(owner_user, fake_telegram):
    alert = _open()
    row = _row("telegram", alert)
    fake_telegram.down()
    assert services.deliver(row.pk) == "pending"
    row.refresh_from_db()
    assert (row.attempts, row.last_error) == (1, "network")
    assert timedelta(seconds=55) < row.next_attempt_at - timezone.now() <= timedelta(minutes=1)
    assert services.deliver(row.pk) is None  # not due yet: nothing is sent early
    assert not Alert.objects.filter(kind=CHANNEL_ALERT).exists()

    for _ in range(services.CHANNEL_ALERT_AFTER - 1):
        _make_due(row)
        services.deliver(row.pk)
    row.refresh_from_db()
    assert (row.state, row.attempts) == ("pending", services.CHANNEL_ALERT_AFTER)
    channel_alert = Alert.objects.get(kind=CHANNEL_ALERT, resolved_at__isnull=True)
    assert (channel_alert.severity, channel_alert.subject_type) == ("critical", "panel")
    assert "Telegram messages are failing (network)" in channel_alert.text
    # it reaches the owner by email, the channel that works
    email = _row("email", channel_alert)
    assert services.deliver(email.pk) == "sent"
    assert "Telegram messages are failing" in mail.outbox[-1].subject

    _make_due(row)
    services.deliver(row.pk)  # a fourth failure: the same channel alert, seen again, nothing new sent
    assert Alert.objects.filter(kind=CHANNEL_ALERT).count() == 1
    assert Notification.objects.filter(alert__kind=CHANNEL_ALERT, channel="email").count() == 1

    fake_telegram.up()
    _make_due(row)
    assert services.deliver(row.pk) == "sent"
    channel_alert.refresh_from_db()
    assert channel_alert.resolved_at is not None  # the channel works again
    assert fake_telegram.texts[-1].startswith("[CRITICAL] Server example-2 is down")


def test_a_message_that_runs_out_of_attempts_fails_loudly(owner_user, fake_telegram, caplog):
    row = _row("telegram", _open())
    fake_telegram.answer((500, b"{}"))
    caplog.set_level(logging.WARNING, logger="notifications.services")
    for _ in range(services.MAX_ATTEMPTS):
        _make_due(row)
        services.deliver(row.pk)
    row.refresh_from_db()
    assert (row.state, row.attempts, row.last_error) == ("failed", services.MAX_ATTEMPTS, "bad_response")
    _make_due(row)
    assert services.deliver(row.pk) is None  # failed for good: never retried again
    assert len(fake_telegram.requests) == services.MAX_ATTEMPTS
    (event,) = AuditEvent.objects.filter(action="notification.failed")
    assert (event.actor_label, event.target_type, event.target_id) == ("system", "notification", str(row.pk))
    assert event.details == {
        "channel": "telegram",
        "event": "opened",
        "attempts": services.MAX_ATTEMPTS,
        "error": "bad_response",
    }
    assert any(r.levelno == logging.ERROR and "failed for good" in r.getMessage() for r in caplog.records)
    assert Alert.objects.filter(kind=CHANNEL_ALERT, resolved_at__isnull=True).exists()


def test_telegram_not_configured_fails_at_once_and_is_reported(owner_user, fake_telegram, monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN")
    row = _row("telegram", _open())
    assert services.deliver(row.pk) == "failed"
    row.refresh_from_db()
    assert (row.attempts, row.last_error) == (1, "not_configured")
    assert fake_telegram.requests == []
    channel_alert = Alert.objects.get(kind=CHANNEL_ALERT)
    assert "(not_configured)" in channel_alert.text
    assert Notification.objects.filter(alert=channel_alert, channel="email").exists()


def test_email_down_is_retried_and_reported_on_telegram_without_the_servers_text(
    owner_user, fake_telegram, monkeypatch, caplog
):
    def smtp_down(*args, **kwargs):
        raise smtplib.SMTPAuthenticationError(535, b"user smtp-user@example.test password hunter2 rejected")

    monkeypatch.setattr("django.core.mail.EmailMultiAlternatives.send", smtp_down)
    caplog.set_level(logging.DEBUG)
    row = _row("email", _open("warning"))  # a warning: email only
    for _ in range(services.CHANNEL_ALERT_AFTER):
        _make_due(row)
        services.deliver(row.pk)
    row.refresh_from_db()
    assert (row.state, row.attempts, row.last_error) == ("pending", 3, "smtp")
    channel_alert = Alert.objects.get(kind=CHANNEL_ALERT)
    assert "Email messages are failing (smtp)" in channel_alert.text
    assert services.deliver(_row("telegram", channel_alert).pk) == "sent"  # reported where it can be seen
    assert "Email messages are failing" in fake_telegram.texts[-1]
    assert "hunter2" not in caplog.text and "hunter2" not in str(list(Notification.objects.values()))


def test_an_email_to_someone_who_may_no_longer_read_alerts_is_cancelled(owner_user, fake_telegram):
    viewer, _ = make_user("viewer@example.test")
    role = make_role({"alerts.view": "all"})
    give(viewer, role)
    leaver, _ = make_user("leaver@example.test")
    give(leaver, make_role({"alerts.view": "all"}))
    alert = _open("warning")
    role.grants.all().delete()  # the viewer's role lost the permission after the alert was queued
    leaver.is_active = False
    leaver.save(update_fields=["is_active"])
    by_user = {row.recipient.email: row for row in Notification.objects.filter(alert=alert)}
    assert services.deliver(by_user["viewer@example.test"].pk) == "cancelled"
    assert services.deliver(by_user["leaver@example.test"].pk) == "cancelled"
    assert services.deliver(by_user["owner@example.test"].pk) == "sent"
    assert [m.to for m in mail.outbox] == [["owner@example.test"]]
    states = {row.recipient.email: (row.state, row.last_error) for row in Notification.objects.filter(alert=alert)}
    assert states["viewer@example.test"] == ("cancelled", "no_permission")
    assert states["leaver@example.test"] == ("cancelled", "recipient_inactive")


def test_the_token_is_never_stored_logged_or_audited(owner_user, fake_telegram, caplog):
    caplog.set_level(logging.DEBUG)
    fake_telegram.down(ValueError(f"Invalid URL /bot{FAKE_TOKEN}/sendMessage"))
    row = _row("telegram", _open())
    for _ in range(services.MAX_ATTEMPTS):
        _make_due(row)
        services.deliver(row.pk)
    fake_telegram.up()
    services.deliver_due()
    stored = json.dumps(
        [list(Notification.objects.values()), list(Alert.objects.values()), list(AuditEvent.objects.values())],
        default=str,
    )
    assert FAKE_TOKEN not in stored and FAKE_TOKEN.split(":")[1] not in stored
    assert FAKE_TOKEN not in caplog.text and FAKE_TOKEN.split(":")[1] not in caplog.text


@RACE
def test_two_workers_delivering_one_message_send_it_once(monkeypatch, fake_telegram):
    make_user("owner-race@example.test", owner=True)
    monkeypatch.setattr(tasks.deliver, "delay", lambda *args: None)  # the commit here would deliver it at once
    row = _row("telegram", _open())
    entered, release = threading.Event(), threading.Event()
    original = services._send

    def slow_send(notification):
        if threading.current_thread().name == "first":
            entered.set()
            release.wait(timeout=15)
        return original(notification)

    monkeypatch.setattr(services, "_send", slow_send)
    results: dict = {}
    one = _run_named("first", lambda: services.deliver(row.pk), results)
    assert entered.wait(timeout=10)  # the first worker holds the row and is sending
    two = _run_named("second", lambda: services.deliver(row.pk), results)
    two.join(timeout=10)
    assert results["second"] is None  # skipped the locked row at once, without waiting or sending
    release.set()
    _join(one)
    assert results["first"] == "sent"
    assert len(fake_telegram.requests) == 1
    connection.close()
