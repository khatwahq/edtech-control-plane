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
        (14, "warning", "ends on 2030-06-03."),
        (4, "warning", "ends on 2030-05-24."),
        (3, "critical", "ends on 2030-05-23."),
        (1, "critical", "ends on 2030-05-21."),
        (0, "critical", "ends on 2030-05-20."),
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
    token_expiry.check(TODAY + timedelta(days=9))
    assert Alert.objects.filter(kind=token_expiry.ALERT).count() == 2 and open_alert().severity == "critical"
    set_end(monkeypatch, 90)
    token_expiry.check(TODAY + timedelta(days=8))
    assert open_alert() is None


@pytest.mark.parametrize("value", ["", "  "])
def test_no_date_no_alert(db, monkeypatch, value):
    monkeypatch.setenv(token_expiry.EXPIRES_ENV, value)
    check_token_expiry()
    assert not Alert.objects.exists()


def test_the_task_reads_todays_date(db, monkeypatch):
    monkeypatch.setenv(token_expiry.EXPIRES_ENV, "2020-01-01")
    check_token_expiry()
    assert open_alert().severity == "critical"


def test_a_new_date_that_is_near_too_is_shown(db, monkeypatch):
    set_end(monkeypatch, 2)
    token_expiry.check(TODAY)
    set_end(monkeypatch, 12)
    token_expiry.check(TODAY)
    alert = open_alert()
    assert alert.severity == "warning" and "2030-06-01" in alert.text and "2030-05-22" not in alert.text


@pytest.mark.parametrize("value", ["2027-02-31", "17/03/2030", "soon"])
def test_a_value_that_is_no_date_is_said_and_never_closes_the_warning(db, monkeypatch, value):
    set_end(monkeypatch, 2)
    token_expiry.check(TODAY)
    monkeypatch.setenv(token_expiry.EXPIRES_ENV, value)
    token_expiry.check(TODAY)
    assert "is not a date" in open_alert().text and value not in open_alert().text
