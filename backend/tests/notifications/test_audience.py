"""An alert's audience (design/finance.md §7.4; PR F2): an alert meant for the holders of one permission and Owners is
emailed and shown to them only, never to the other alert readers, and never sent to the shared Telegram chat (FQ11).
An alert without one behaves as before."""

from __future__ import annotations

import pytest
from django.db import transaction

from notifications import services
from notifications.models import Alert, Notification

from .conftest import sign_in

pytestmark = pytest.mark.django_db


def _open(severity: str, audience: str = "") -> Alert:
    with transaction.atomic():
        return services.open_alert(
            "finance.example", severity, subject_type="panel", text="An example condition.", audience=audience
        )


def _emails(alert) -> set[str]:
    rows = Notification.objects.filter(alert=alert, channel="email")  # guard: unscoped-ok: test
    return set(rows.values_list("recipient__email", flat=True))


def _telegram(alert) -> int:
    return Notification.objects.filter(alert=alert, channel="telegram").count()  # guard: unscoped-ok: test


def test_an_alert_with_an_audience_reaches_its_holders_and_owners_only_and_never_telegram(clock):
    sign_in(clock, "reader@example.test", {"alerts.view": "all"})
    sign_in(clock, "finance@example.test", {"finance.view": "all"})
    owner = sign_in(clock, "boss@example.test", owner=True)
    alert = _open("critical", "finance.view")
    assert _emails(alert) == {"finance@example.test", "boss@example.test"}
    assert _telegram(alert) == 0
    assert services.may_receive(owner.user, alert)


def test_an_alert_without_an_audience_is_unchanged(clock):
    sign_in(clock, "reader@example.test", {"alerts.view": "all"})
    sign_in(clock, "finance@example.test", {"finance.view": "all"})
    sign_in(clock, "boss@example.test", owner=True)
    alert = _open("critical")
    assert _emails(alert) == {"reader@example.test", "boss@example.test"}
    assert _telegram(alert) == 1


def test_the_audience_is_kept_from_the_first_opening():
    first = _open("warning", "finance.view")
    again = _open("critical")  # the same dedupe seen again, escalated
    assert again.pk == first.pk and again.audience == "finance.view" and again.severity == "critical"
    assert _telegram(again) == 0


def test_an_unknown_audience_is_refused():
    with pytest.raises(ValueError, match="audience"):
        _open("warning", "alerts.view")


def test_an_audience_a_newer_release_wrote_is_for_owners_and_no_error(clock):
    """After a rollback: an error here would stop the email sweep, and the messages behind this one would wait."""
    owner = sign_in(clock, "owner@example.test", owner=True)
    viewer = sign_in(clock, "viewer@example.test", {"alerts.view": "all", "finance.view": "all"})
    alert = _open("warning", audience="finance.view")
    alert.audience = "finance.later"  # not saved: this release's own check refuses it
    assert services.may_receive(owner.user, alert)
    assert not services.may_receive(viewer.user, alert)
