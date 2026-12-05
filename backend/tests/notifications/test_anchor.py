"""The audit-anchor message (phase 3 PR 3a; SECURITY_AND_PERMISSIONS.md §7) and the host-command notices: both go to
Telegram through the outbox, so they are retried and a failure is reported like any alert message."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from accounts import notify
from audit import services as audit
from audit.models import AuditEvent
from notifications import services, tasks
from notifications.models import Notification

pytestmark = pytest.mark.django_db
DAY = datetime(2026, 12, 5, 5, 0, tzinfo=UTC)


def test_the_anchor_line_goes_to_telegram_once_a_day(db, fake_telegram):
    audit.record("auth.signed_out", actor=audit.SYSTEM)  # a chain with one event
    line = audit.anchor_line()
    row = services.queue_audit_anchor(DAY)
    assert row is not None and (row.channel, row.event, row.severity) == ("telegram", "message", "info")
    assert services.queue_audit_anchor(DAY + timedelta(hours=3)) is None  # the same day: nothing new
    assert Notification.objects.count() == 1
    assert services.deliver(row.pk) == "sent"
    (text,) = fake_telegram.texts
    assert line.split(" at=")[0] in text and line.split(" head=")[1] in text  # the seq and the head hash
    assert text.startswith("Control plane audit anchor")
    (event,) = AuditEvent.objects.filter(action="audit.anchor_queued")
    assert (event.actor_label, event.details) == ("system", {"seq": 1})
    assert services.queue_audit_anchor(DAY + timedelta(days=1)) is not None  # the next day: a new one


def test_the_beat_task_queues_the_anchor(db, fake_telegram):
    tasks.send_audit_anchor()
    assert Notification.objects.filter(dedupe__startswith="audit.anchor:").count() == 1


def test_a_host_command_notice_is_queued_for_telegram_in_the_callers_transaction(db, fake_telegram, caplog):
    notify.telegram("critical", "First Owner created on the host: owner@example.test")
    row = Notification.objects.get()
    assert (row.channel, row.event, row.severity, row.alert_id) == ("telegram", "message", "critical", None)
    assert services.deliver(row.pk) == "sent"
    assert fake_telegram.texts == ["First Owner created on the host: owner@example.test"]


def test_a_message_names_a_known_severity():
    with pytest.raises(ValueError):
        services.send_message("loud", "x", "y")
