"""The alert before the GHCR read token ends (releases.token_expiry)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from notifications.models import Alert
from releases import token_expiry
from releases.tasks import check_token_expiry

TODAY = date(2030, 5, 20)


def set_end(monkeypatch, days: int) -> None:
    monkeypatch.setenv(token_expiry.EXPIRES_ENV, (TODAY + timedelta(days=days)).isoformat())


def open_alert():
    return Alert.objects.filter(kind=token_expiry.ALERT, resolved_at=None).first()


@pytest.mark.parametrize(
    ("days", "severity", "words"),
    [
        (15, None, ""),
        (14, "warning", "ends on 2030-06-03, in 14 days"),
        (4, "warning", "in 4 days"),
        (3, "critical", "in 3 days"),
        (1, "critical", "in 1 day."),
        (0, "critical", "ends today"),
        (-5, "critical", "ended on 2030-05-15"),
    ],
)
def test_the_alert_comes_14_and_3_days_before(db, monkeypatch, days, severity, words):
    set_end(monkeypatch, days)
    token_expiry.check(TODAY)
    alert = open_alert()
    if severity is None:
        assert alert is None
    else:
        assert alert.severity == severity and words in alert.text


def test_it_gets_critical_once_and_a_new_token_closes_it(db, monkeypatch):
    set_end(monkeypatch, 10)
    token_expiry.check(TODAY)
    token_expiry.check(TODAY + timedelta(days=8))
    assert Alert.objects.filter(kind=token_expiry.ALERT).count() == 1 and open_alert().severity == "critical"
    set_end(monkeypatch, 90)
    token_expiry.check(TODAY + timedelta(days=8))
    assert open_alert() is None


@pytest.mark.parametrize("value", ["", "  ", "17/03/2030", "soon"])
def test_no_date_no_alert(db, monkeypatch, value):
    monkeypatch.setenv(token_expiry.EXPIRES_ENV, value)
    check_token_expiry()
    assert not Alert.objects.exists()


def test_the_task_reads_todays_date(db, monkeypatch):
    monkeypatch.setenv(token_expiry.EXPIRES_ENV, "2020-01-01")
    check_token_expiry()
    assert open_alert().severity == "critical"
