"""Opening, deduplicating, escalating and resolving alerts (phase 3 PR 3a; design/phase-3.md §6.1): who is told on
which channel, one message per event (no duplicates, also under concurrency), nothing sent for a change that rolls
back, and what the audit log keeps (kind, severity and subject only)."""

from __future__ import annotations

import uuid

import pytest
from django.core import mail
from django.db import transaction
from django.utils import timezone

from audit.models import AuditEvent
from notifications import services
from notifications.models import Alert, Notification
from tests.accounts.conftest import make_user
from tests.accounts.test_review_blockers import _run_named
from tests.rbac.conftest import give, make_role
from tests.rbac.test_staff_races import RACE, _join, _lock_waiters, _pause_after, _wait_until

pytestmark = pytest.mark.django_db
SERVER = uuid.UUID("00000000-0000-4000-8000-000000000001")


def _reader(email: str, key: str = "alerts.view"):
    user, _ = make_user(email)
    give(user, make_role({key: "all"}))
    return user


@pytest.fixture
def people(db):
    owner, _ = make_user("owner@example.test", owner=True)
    viewer = _reader("viewer@example.test")
    acker = _reader("acker@example.test", "alerts.ack")
    other, _ = make_user("other@example.test")
    give(other, make_role({"servers.view": "all"}))
    gone = _reader("gone@example.test")
    gone.is_active = False
    gone.save(update_fields=["is_active"])
    invited, _ = make_user("invited@example.test", activated_at=None)
    give(invited, make_role({"alerts.view": "all"}))
    return {"owner": owner, "viewer": viewer, "acker": acker, "other": other, "gone": gone, "invited": invited}


def _open(severity="warning", dedupe=None, text="Server example-1 is down", **extra):
    return services.open_alert(
        "health.down", severity, subject_type="server", subject_id=SERVER, text=text, dedupe=dedupe, **extra
    )


def _messages(alert, event=None):
    rows = Notification.objects.filter(alert=alert)
    if event:
        rows = rows.filter(event=event)
    return sorted((row.channel, row.recipient.email if row.recipient else None) for row in rows)


def _events(action):
    return list(AuditEvent.objects.filter(action=action).order_by("seq"))


READERS = ["acker@example.test", "owner@example.test", "viewer@example.test"]


def test_a_warning_alert_is_emailed_to_every_active_reader_and_not_sent_to_telegram(people):
    alert = _open("warning")
    assert (alert.kind, alert.severity, alert.subject_type, alert.subject_id) == (
        "health.down",
        "warning",
        "server",
        SERVER,
    )
    assert alert.resolved_at is None and alert.times_seen == 1
    # not the user without the permission, not the deactivated one, not the one still invited
    assert _messages(alert) == [("email", email) for email in READERS]
    assert all(row.state == "pending" and row.severity == "warning" for row in Notification.objects.all())


def test_a_critical_alert_also_goes_to_telegram_once(people):
    alert = _open("critical")
    assert _messages(alert) == [*(("email", email) for email in READERS), ("telegram", None)]


def test_an_info_alert_is_in_app_and_email(people):
    """design/phase-3.md §6.1: in-app and email for every alert, Telegram for critical only."""
    alert = _open("info")
    assert {channel for channel, _ in _messages(alert)} == {"email"}


def test_the_condition_seen_again_moves_last_seen_and_sends_nothing(people):
    first = _open("critical")
    before = Notification.objects.count()
    again = _open("critical", text="Server example-1 is down (third failure)")
    assert again.pk == first.pk and Alert.objects.count() == 1
    assert again.times_seen == 2 and again.last_seen_at >= first.last_seen_at
    assert again.text == "Server example-1 is down"  # the first text stays unless the alert escalates
    assert Notification.objects.count() == before
    assert len(_events("alert.opened")) == 1


def test_a_higher_severity_escalates_the_open_alert_once_and_a_lower_one_changes_nothing(people):
    alert = _open("warning")
    escalated = _open("critical", text="Server example-1 is down for 10 minutes")
    assert escalated.pk == alert.pk
    assert (escalated.severity, escalated.text, escalated.version) == ("critical", escalated.text, 2)
    assert _messages(alert, "escalated") == [*(("email", email) for email in READERS), ("telegram", None)]
    (event,) = _events("alert.escalated")
    assert event.details == {
        "kind": "health.down",
        "severity": "critical",
        "subject_type": "server",
        "subject_id": str(SERVER),
    }
    count = Notification.objects.count()
    lower = _open("warning")
    assert lower.severity == "critical" and Notification.objects.count() == count
    assert len(_events("alert.escalated")) == 1


def test_info_to_warning_to_critical_sends_one_message_per_step(people):
    alert = _open("info")
    _open("warning")
    _open("critical")
    rows = Notification.objects.filter(alert=alert, event="escalated", channel="email")
    assert sorted(set(rows.values_list("severity", flat=True))) == ["critical", "warning"]
    assert rows.count() == 2 * len(READERS)
    assert Notification.objects.filter(alert=alert, channel="telegram").count() == 1


def test_resolving_sends_the_resolve_message_on_the_alerts_channels_and_a_new_occurrence_is_a_new_alert(people):
    alert = _open("critical")
    resolved = services.resolve_alert(alert.dedupe)
    assert resolved.pk == alert.pk and resolved.resolved_at is not None
    assert _messages(alert, "resolved") == [*(("email", email) for email in READERS), ("telegram", None)]
    assert services.resolve_alert(alert.dedupe) is None  # nothing open: nothing to do, nothing sent
    assert len(_events("alert.resolved")) == 1
    again = _open("critical")
    assert again.pk != alert.pk and Alert.objects.count() == 2


def test_the_audit_log_keeps_the_kind_severity_and_subject_never_the_text(people):
    alert = _open("critical", text="Server example-1 is down")
    (event,) = _events("alert.opened")
    assert (event.actor_label, event.target_type, event.target_id) == ("system", "alert", str(alert.pk))
    assert event.details == {
        "kind": "health.down",
        "severity": "critical",
        "subject_type": "server",
        "subject_id": str(SERVER),
    }
    assert "example-1" not in str(event.details)


def test_a_panel_alert_has_no_subject_id(people):
    alert = services.open_alert(
        "audit.chain_broken", "critical", subject_type="panel", text="The audit chain is broken"
    )
    assert alert.subject_id is None and alert.dedupe == "audit.chain_broken:panel:-"
    assert "subject_id" not in _events("alert.opened")[0].details


@pytest.mark.parametrize(
    "call",
    [
        lambda: services.open_alert("Down", "warning", subject_type="panel", text="x"),
        lambda: services.open_alert("health.down", "urgent", subject_type="panel", text="x"),
        lambda: services.open_alert("health.down", "warning", subject_type="panel", subject_id=SERVER, text="x"),
        lambda: services.open_alert("health.down", "warning", subject_type="server", text="x"),
        lambda: services.open_alert("health.down", "warning", subject_type="planet", subject_id=SERVER, text="x"),
        lambda: services.open_alert("health.down", "warning", subject_type="panel", text="   "),
    ],
)
def test_a_malformed_alert_is_refused(people, call):
    with pytest.raises(ValueError):
        call()
    assert Alert.objects.count() == 0 and Notification.objects.count() == 0


def test_a_long_or_multi_line_text_is_flattened_and_cut(people):
    alert = _open(text="line one\nline two\t" + "x" * 900)
    assert alert.text.startswith("line one line two x") and len(alert.text) == 500


def test_a_change_that_rolls_back_opens_nothing_and_sends_nothing(
    people, django_capture_on_commit_callbacks, fake_telegram
):
    with (
        django_capture_on_commit_callbacks(execute=True) as callbacks,
        pytest.raises(RuntimeError),
        transaction.atomic(),
    ):
        _open("critical")
        raise RuntimeError("the caller's change failed")
    assert callbacks == [] and Alert.objects.count() == 0 and Notification.objects.count() == 0
    assert mail.outbox == [] and fake_telegram.requests == []


def test_after_the_commit_every_message_is_delivered_at_once(people, django_capture_on_commit_callbacks, fake_telegram):
    with django_capture_on_commit_callbacks(execute=True):
        _open("critical")
    assert sorted(message.to[0] for message in mail.outbox) == READERS
    assert len(fake_telegram.requests) == 1
    assert set(Notification.objects.values_list("state", flat=True)) == {"sent"}


def test_the_message_texts_name_the_condition_and_link_to_the_panel(
    people, django_capture_on_commit_callbacks, settings
):
    settings.PUBLIC_BASE_URL = "https://panel.example.test"
    with django_capture_on_commit_callbacks(execute=True):
        alert = _open("warning")
    message = mail.outbox[0]
    assert message.subject == "[Control Plane] [WARNING] Server example-1 is down"
    assert sorted(email for item in mail.outbox for email in item.to) == READERS
    assert message.body == (
        "An alert was opened.\n\nServer example-1 is down\n\n"
        f"Kind: health.down\nOpened: {alert.opened_at:%Y-%m-%d %H:%M %Z}\n\n"
        "See it in the panel: https://panel.example.test/alerts"
    )
    ((html, mime),) = message.alternatives
    assert mime == "text/html" and ">ALERT</td>" in html
    assert 'href="https://panel.example.test/alerts"' in html and ">See it in the panel <span" in html


# --- concurrency ------------------------------------------------------------------------------------------------------


@RACE
def test_two_concurrent_opens_of_one_condition_make_one_alert_and_one_set_of_messages(monkeypatch):
    make_user("owner-race@example.test", owner=True)
    entered, release = _pause_after(monkeypatch, services, "_queue", "first")
    results: dict = {}
    one = _run_named("first", lambda: _open("critical"), results)
    assert entered.wait(timeout=10)  # the first open inserted its alert and queued, its transaction still open
    two = _run_named("second", lambda: _open("critical"), results)
    _wait_until(lambda: _lock_waiters() >= 1, "the second open to wait on the open-alert unique index")
    release.set()
    _join(one, two)
    assert isinstance(results["first"], Alert) and isinstance(results["second"], Alert), results
    assert results["first"].pk == results["second"].pk
    alert = Alert.objects.get()
    assert alert.times_seen == 2
    assert Notification.objects.filter(channel="telegram").count() == 1
    assert Notification.objects.filter(channel="email").count() == 1
    assert AuditEvent.objects.filter(action="alert.opened").count() == 1


def test_the_open_alert_index_allows_one_open_and_any_number_resolved(people):
    first = _open()
    services.resolve_alert(first.dedupe)
    second = _open()
    services.resolve_alert(second.dedupe)
    _open()
    assert Alert.objects.filter(dedupe=first.dedupe).count() == 3
    assert Alert.objects.filter(dedupe=first.dedupe, resolved_at__isnull=True).count() == 1
    assert Alert.objects.filter(resolved_at__lte=timezone.now()).count() == 2
