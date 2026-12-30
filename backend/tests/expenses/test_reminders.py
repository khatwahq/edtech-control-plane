"""Reminders before a vendor's due date: when they open, once for each date, what clears them, the overdue one, who
gets it, and that they carry no amount and never reach Telegram. Amounts are made up, in ``XXX``."""

from __future__ import annotations

from datetime import date

import pytest
from celery.schedules import crontab

from expenses import reminders
from notifications.models import Alert, Notification

from .conftest import VENDORS, add_vendor, category, events, sign_in, write

pytestmark = pytest.mark.django_db

EXPENSES = "/api/finance/expenses/"


@pytest.fixture
def on(monkeypatch):
    """``on("2030-01-25")`` makes it that day in Cairo; ``on(day, run=True)`` also runs the daily task."""

    def move(day: str, run: bool = True) -> None:
        for module in ("billing", "views", "ledger", "reminders"):
            monkeypatch.setattr(f"expenses.{module}.cairo_today", lambda: date.fromisoformat(day))
        if run:
            reminders.remind()

    move("2030-01-10", run=False)
    return move


@pytest.fixture
def vendor(manager, clock, on):
    return add_vendor(manager, clock, category=str(category().pk), billing="subscription", due_day=28)


def spend(actor, clock, vendor, day: str) -> dict:
    body = {"spent_on": day, "vendor": vendor["id"], "amount_minor": 7_654_321, "currency": "XXX"}
    response = write(actor, clock, "post", EXPENSES, body)
    assert response.status_code == 201, response.content
    return response.json()


def shown(state: str = "open") -> list[tuple[str, str]]:
    """(severity, due date) of the open (or all) reminders, oldest first."""
    rows = Alert.objects.filter(kind="finance.vendor_due").order_by("opened_at")  # guard: unscoped-ok: test
    if state == "open":
        rows = rows.filter(resolved_at__isnull=True)
    return [(row.severity, row.dedupe.split(":")[2]) for row in rows]


def messages() -> list[tuple[str, str]]:
    """(event, severity) of every message queued about them, oldest first."""
    rows = Notification.objects.filter(alert__kind="finance.vendor_due")  # guard: unscoped-ok: test
    return list(rows.order_by("created_at").values_list("event", "severity"))


def test_it_opens_three_days_before_once_and_clears_when_the_expense_is_recorded(clock, manager, vendor, on):
    on("2030-01-24")
    assert shown() == []
    for day in ("2030-01-25", "2030-01-26", "2030-01-28"):
        on(day)
        assert shown() == [("info", "2030-01-28")]
    opened = Notification.objects.filter(event="opened").count()  # guard: unscoped-ok: test
    on("2030-01-28")
    assert Notification.objects.filter(event="opened").count() == opened  # guard: unscoped-ok: test
    spend(manager, clock, vendor, "2030-01-28")
    assert shown() == []  # at once, not at the next run
    on("2030-01-29")
    on("2030-02-02")
    assert shown() == [] and shown("all") == [("info", "2030-01-28")]
    on("2030-02-25")
    assert shown() == [("info", "2030-02-28")]


def test_an_expense_paid_early_opens_nothing_and_an_old_one_clears_nothing(clock, manager, vendor, on):
    on("2030-01-26")
    spend(manager, clock, vendor, "2030-01-05")  # a late payment of December's
    assert shown() == [("info", "2030-01-28")]
    other = add_vendor(manager, clock, "Vendor B", category=str(category().pk), billing="postpaid", due_day=28)
    spend(manager, clock, other, "2030-01-20")
    on("2030-01-27")
    assert len(shown()) == 1


@pytest.mark.parametrize("missed", [False, True])
def test_going_overdue_escalates_the_same_alert_once(manager, vendor, on, missed):
    on("2030-01-25")
    if not missed:
        on("2030-01-31")
        assert shown() == [("info", "2030-01-28")]  # the charge may not be typed in yet
        on("2030-02-01")
    on("2030-02-05")  # the first run since 25 January when days were missed
    assert shown("all") == shown() == [("warning", "2030-01-28")]
    sent = [("opened", "info"), ("escalated", "warning")]
    assert messages() == sent  # one reader; none says it was resolved
    on("2030-02-06")
    on("2030-02-13")
    assert messages() == sent
    on("2030-02-14")  # 14 days before 28 February: an expense now pays that one
    assert shown() == [] and len(shown("all")) == 1


def test_a_late_expense_clears_the_overdue_one_and_its_reversal_brings_it_back(clock, manager, vendor, on):
    on("2030-01-25")
    on("2030-02-01")
    made = spend(manager, clock, vendor, "2030-01-28")
    assert shown() == []
    write(manager, clock, "post", f"{EXPENSES}{made['id']}/reverse/", {"reason": "Entered twice"})
    on("2030-02-02")
    assert shown() == [("warning", "2030-01-28")]


def test_a_due_day_entered_after_the_date_makes_nothing_overdue(clock, manager, on):
    on("2030-01-10", run=False)
    add_vendor(manager, clock, billing="subscription", due_day=5)
    on("2030-01-10")
    assert shown() == []


@pytest.mark.parametrize("change", [{"active": False}, {"billing": "prepaid"}, {"due_day": 15}])
def test_a_vendor_no_longer_due_then_clears_at_the_next_run(clock, manager, vendor, on, change):
    on("2030-01-26")
    write(manager, clock, "patch", f"{VENDORS}{vendor['id']}/", {**change, "version": 1})
    on("2030-01-27")
    assert shown() == []


def test_a_yearly_vendor_is_reminded_thirty_days_before(clock, manager, on):
    add_vendor(manager, clock, billing="yearly", due_day=8, due_month=12)
    on("2030-11-07")
    assert shown() == []
    on("2030-11-08")
    assert shown() == [("info", "2030-12-08")]
    on("2030-12-12")
    assert shown() == [("warning", "2030-12-08")]


def test_vendors_without_a_due_date_are_never_reminded(clock, manager, on):
    add_vendor(manager, clock, "Wallet", billing="prepaid")
    add_vendor(manager, clock, "Unsaid", billing="subscription")
    for day in ("2030-01-28", "2030-01-31", "2030-02-28"):
        on(day)
    assert shown("all") == []


def test_only_expense_readers_and_owners_get_it_by_email_without_an_amount(clock, manager, viewer, vendor, on):
    sign_in(clock, "alerts@example.test", {"alerts.view": "all", "finance.view": "all"})
    boss = sign_in(clock, "boss@example.test", owner=True)
    spend(manager, clock, vendor, "2029-12-28")
    on("2030-01-25")
    on("2030-02-01")
    rows = Notification.objects.filter(alert__kind="finance.vendor_due")  # guard: unscoped-ok: test
    readers = {manager.user.email, viewer.user.email, boss.user.email}
    assert set(rows.values_list("recipient__email", flat=True)) == readers
    assert set(rows.values_list("channel", flat=True)) == {"email"}
    texts = str(list(rows.values_list("subject", "body")))
    assert "Vendor A is due on 2030-01-28." in texts and "Vendor A was due on 2030-01-28 and no expense" in texts
    assert "7654321" not in texts and "76543" not in texts and "XXX" not in texts
    for actor in (manager, viewer, boss):
        (row,) = actor.send("get", "/api/alerts/?state=open").json()["results"]
        assert (row["kind"], row["severity"], row["link"]) == ("finance.vendor_due", "warning", "/finance/vendors")
        assert actor.send("get", "/api/today/").json()["sections"]["alerts"]["count"] == 1
    outsider = sign_in(clock, "outsider@example.test", {"alerts.view": "all", "finance.view": "all"})
    assert outsider.send("get", "/api/alerts/").json()["results"] == []
    assert "Vendor A" not in str([event.details for event in events("alert.opened")])


def test_the_beat_runs_it_daily(settings):
    entry = settings.CELERY_BEAT_SCHEDULE["expenses-vendor-reminders"]
    assert entry["task"] == "expenses.tasks.remind_vendor_due" and entry["schedule"] == crontab(minute=0, hour=7)
