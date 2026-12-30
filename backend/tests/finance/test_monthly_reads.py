"""Reading the monthly reports, their alerts and their audit (design/finance.md §2.5, §2.6, §7; PR F2): the sales and
the mismatch days only with ``finance.view`` AND ``clients.business_metrics``; the missing and conflict alerts only for
``finance.view`` holders and Owners, never Telegram; no amount anywhere in the audit log; the stored reports checked
again by ``manage.py finance_verify_reports``."""

from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime

import pytest
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.db import DatabaseError, connection, transaction

from audit.models import AuditEvent
from finance import monthly
from finance.models import MonthlyReport, MonthlyReportRefusal
from monitoring.models import BusinessDay
from notifications import services as alerts
from notifications.models import Alert, Notification

from .conftest import sign_in
from .monthly_kit import Clock, Platform, add_contract, make_client
from .noise import without_random_values

pytestmark = pytest.mark.django_db
REPORTS = "/api/finance/monthly-reports/"
ALERTS = "/api/alerts/"
AMOUNTS = ("31337", "4242", "35579")  # the kit's made-up minor amounts and their sum


@pytest.fixture(autouse=True)
def now(monkeypatch):
    cache.clear()
    clock = Clock()
    monkeypatch.setattr(monthly, "_now", clock)
    return clock


@pytest.fixture
def platform(db):
    p = Platform()
    p.trust()
    return p


def mismatching(client, platform):
    BusinessDay.objects.create(  # guard: unscoped-ok: test
        client=platform.client,
        day=date(2026, 12, 3),
        server=platform.server,
        sampled_at=datetime(2026, 12, 3, 20, tzinfo=UTC),
        orders=[{"currency": "XXX", "count": 5, "amount": 1.0}],
    )
    assert platform.send(client).status_code == 204


# --- the mismatch days and the sales: finance.view AND clients.business_metrics ------------------------------------


def test_the_sales_and_mismatch_days_need_finance_view_and_business_metrics(client, clock, platform):
    mismatching(client, platform)
    both = sign_in(clock, "both@example.test", {"finance.view": "all", "clients.business_metrics": "all"})
    (row,) = both.get(f"{REPORTS}?client={platform.client.pk}").json()["results"]
    assert row["check"] == "mismatch" and row["mismatch_days"] == ["2026-12-03"]
    assert row["totals"][1]["paid_minor"] == 31_337 and row["period"] == "2026-12" and row["version"] == 1

    finance_only = sign_in(clock, "finance.only@example.test", {"finance.view": "all"})
    (row,) = finance_only.get(REPORTS).json()["results"]
    assert row["check"] == "mismatch"  # the mark, without the days or the sales
    assert "mismatch_days" not in row and "totals" not in row
    assert not any(amount in without_random_values(json.dumps(row)) for amount in AMOUNTS)

    business_only = sign_in(clock, "business.only@example.test", {"clients.business_metrics": "all"})
    assert business_only.get(REPORTS).status_code == 403
    operator = sign_in(clock, "operator@example.test", {"servers.view": "all", "alerts.view": "all"})
    assert operator.get(REPORTS).status_code == 403


def test_the_report_list_filters(client, clock, platform):
    assert platform.send(client).status_code == 204
    viewer = sign_in(clock, "viewer@example.test", {"finance.view": "all"})
    assert len(viewer.get(f"{REPORTS}?period=2026-12").json()["results"]) == 1
    assert viewer.get(f"{REPORTS}?period=2026-11").json()["results"] == []
    assert viewer.get(f"{REPORTS}?period=december").status_code == 400
    assert viewer.get(f"{REPORTS}?client=x").status_code == 400
    assert viewer.get(f"{REPORTS}?client={make_client().pk}").json()["results"] == []


# --- alert recipients: finance.view holders and Owners only ---------------------------------------------------------


def _conflict(client, platform):
    assert platform.send(client).status_code == 204
    assert platform.send(client, platform.report(cancelled_count=9)).status_code == 409
    return Alert.objects.get(kind="finance.report_conflict")  # guard: unscoped-ok: test


def test_the_conflict_alert_reaches_finance_readers_and_owners_never_operators_or_telegram(client, clock, platform):
    operator = sign_in(clock, "operator@example.test", {"alerts.view": "all", "alerts.ack": "all"})
    finance_reader = sign_in(clock, "finance.reader@example.test", {"finance.view": "all"})
    both = sign_in(clock, "both@example.test", {"finance.view": "all", "alerts.view": "all"})
    owner = sign_in(clock, "owner2@example.test", owner=True)
    alert = _conflict(client, platform)
    assert alert.severity == "critical" and alert.audience == "finance.view"

    rows = Notification.objects.filter(alert=alert)  # guard: unscoped-ok: test
    assert not rows.filter(channel="telegram").exists()  # FQ11: no Telegram until the owner answers
    assert set(rows.values_list("recipient__email", flat=True)) == {
        "finance.reader@example.test",
        "both@example.test",
        "owner2@example.test",
    }
    told = [without_random_values(row.subject + row.body) for row in rows]
    assert not any(amount in text for text in told for amount in AMOUNTS)

    def listed(actor):
        return [a["id"] for a in actor.get(ALERTS).json()["results"]]

    assert str(alert.pk) not in listed(operator)
    assert operator.get(f"{ALERTS}{alert.pk}/").status_code == 404
    acked = operator.send("post", f"{ALERTS}{alert.pk}/acknowledge/", {"version": alert.version})
    assert acked.status_code == 404
    assert str(alert.pk) in listed(finance_reader)  # in-app without an alert permission
    assert finance_reader.get(f"{ALERTS}{alert.pk}/").status_code == 200
    assert str(alert.pk) in listed(both) and str(alert.pk) in listed(owner)


def test_an_operators_alert_list_still_shows_everything_else(client, clock, platform):
    operator = sign_in(clock, "operator@example.test", {"alerts.view": "all"})
    finance_reader = sign_in(clock, "finance.reader@example.test", {"finance.view": "all"})
    with transaction.atomic():
        other = alerts.open_alert("health.down", "warning", subject_type="panel", text="Something else is down.")
    assert [a["id"] for a in operator.get(ALERTS).json()["results"]] == [str(other.pk)]
    assert finance_reader.get(ALERTS).json()["results"] == []  # only the finance alerts for them


def test_an_email_to_someone_who_lost_finance_view_is_cancelled(client, clock, platform):
    finance_reader = sign_in(clock, "finance.reader@example.test", {"finance.view": "all"})
    alert = _conflict(client, platform)
    # guard: unscoped-ok: test
    row = Notification.objects.get(alert=alert, recipient=finance_reader.user, event="opened")
    # guard: unscoped-ok: test (the reader's role now holds alerts.view instead of finance.view)
    finance_reader.role.grants.filter(permission="finance.view").update(permission="alerts.view")
    assert alerts.deliver(row.pk) == "cancelled"


def test_an_unknown_audience_is_refused():
    with pytest.raises(ValueError, match="audience"):
        alerts.open_alert("finance.x", "warning", subject_type="panel", text="t", audience="servers.view")


# --- the missing report (§2.5) ---------------------------------------------------------------------------------------


def test_a_missing_report_is_a_warning_from_the_3rd_for_finance_only_and_clears_when_it_arrives(client, clock, now):
    platform = Platform()
    platform.trust()
    second = make_client()
    add_contract(second, date(2025, 1, 1))
    archived = make_client(status="archived")
    add_contract(archived, date(2026, 1, 1))
    later = make_client()
    add_contract(later, date(2027, 1, 1))  # its first month is January: nothing owed for December
    operator = sign_in(clock, "operator@example.test", {"alerts.view": "all"})
    finance_reader = sign_in(clock, "finance.reader@example.test", {"finance.view": "all"})

    assert monthly.check_missing(datetime(2027, 1, 2, 21, 59, tzinfo=UTC)) == 0  # 23:59 on the 2nd in Cairo
    assert monthly.check_missing(datetime(2027, 1, 2, 22, 0, tzinfo=UTC)) == 2  # 00:00 on the 3rd
    missing = Alert.objects.filter(kind="finance.report_missing", resolved_at__isnull=True)  # guard: unscoped-ok
    assert {a.subject_id for a in missing} == {platform.client.pk, second.pk}
    assert all(a.severity == "warning" and a.audience == "finance.view" for a in missing)
    assert monthly.check_missing(datetime(2027, 1, 2, 23, 0, tzinfo=UTC)) == 2  # hourly: still one alert each
    assert missing.count() == 2
    assert Notification.objects.filter(alert__in=missing, recipient=operator.user).count() == 0  # guard: unscoped-ok
    # guard: unscoped-ok: test
    assert Notification.objects.filter(alert__in=missing, recipient=finance_reader.user).count() == 2
    assert Notification.objects.filter(alert__in=missing, channel="telegram").count() == 0  # guard: unscoped-ok

    now.now = datetime(2027, 1, 5, 10, 0, tzinfo=UTC)
    assert platform.send(client).status_code == 204
    assert {a.subject_id for a in missing.all()} == {second.pk}


def test_a_contract_ended_before_the_month_owes_nothing(db):
    client = make_client()
    contract = add_contract(client, date(2025, 1, 1))
    contract.ends_on, contract.end_reason, contract.ended_at = date(2026, 11, 30), "ended", datetime.now(UTC)
    contract.save()
    assert monthly.expected_clients(date(2026, 12, 1)) == []


def test_the_missing_check_is_scheduled_hourly():
    from django.conf import settings

    entry = settings.CELERY_BEAT_SCHEDULE["finance-check-monthly-reports"]
    assert entry["task"] == "finance.tasks.check_monthly_reports"
    from finance import tasks

    assert tasks.check_monthly_reports.name == "finance.tasks.check_monthly_reports"


# --- no amount in the audit log --------------------------------------------------------------------------------------


def test_no_amount_or_count_from_a_report_reaches_the_audit_log(client, clock, platform):
    mismatching(client, platform)
    assert platform.send(client, platform.report(cancelled_count=4_141)).status_code == 409
    assert platform.send(client, platform.report(version=2, cancelled_count=4_141)).status_code == 204
    assert platform.send(client, platform.report(period="2027-01")).status_code == 422
    finance_events = AuditEvent.objects.filter(action__startswith="finance.")  # guard: unscoped-ok: test
    assert finance_events.count() >= 4
    for event in finance_events:
        text = json.dumps(event.details)
        # A whole number only: a random id (a UUID's hex, a token) may contain these digits by chance.
        assert not any(
            re.search(rf"(?<![0-9A-Za-z-]){amount}(?![0-9A-Za-z-])", text) for amount in (*AMOUNTS, "4141")
        ), event.action
        assert not {"totals", "days", "paid_minor", "paid_count", "amount"} & set(event.details)


# --- stored reports never change; checked again by the command --------------------------------------------------------


def test_a_stored_reports_bytes_never_change_and_nothing_is_deleted(client, platform):
    assert platform.send(client).status_code == 204
    row = MonthlyReport.objects.get()  # guard: unscoped-ok: test
    for sql in (
        "UPDATE finance_monthlyreport SET payload = %s",
        "UPDATE finance_monthlyreport SET payload_sha256 = %s",
        "UPDATE finance_monthlyreport SET daily_check = %s",
    ):
        with pytest.raises(DatabaseError, match="signed bytes"), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql, [b"x" if "payload =" in sql else "ok"])
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("UPDATE finance_monthlyreport SET state = 'accepted' WHERE state = 'superseded'")
        cursor.execute("UPDATE finance_monthlyreport SET signer_revoked = true")
        cursor.execute("UPDATE finance_monthlyreport SET signer_revoked = false")
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("DELETE FROM finance_monthlyreport")
    assert platform.send(client, platform.report(period="2027-01")).status_code == 422  # one refusal row
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("DELETE FROM finance_monthlyreportrefusal")
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("UPDATE finance_monthlyreportrefusal SET code = 'other'")
    assert MonthlyReport.objects.get().payload_sha256 == row.payload_sha256  # guard: unscoped-ok: test
    assert list(MonthlyReportRefusal.objects.values_list("code", flat=True)) == ["period_open"]  # guard: unscoped-ok


def test_finance_verify_reports_passes_on_good_reports_and_fails_on_a_changed_one(client, platform, capsys):
    assert platform.send(client).status_code == 204
    assert platform.send(client, platform.report(version=2)).status_code == 204
    call_command("finance_verify_reports")
    assert "OK: 2 monthly report(s) checked, 0 failed" in capsys.readouterr().out
    row = MonthlyReport.objects.order_by("version").first()  # guard: unscoped-ok: test
    with connection.cursor() as cursor:  # what someone with database access could do: past the trigger
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("ALTER TABLE finance_monthlyreport DISABLE TRIGGER finance_report_fixed")
        cursor.execute(
            "UPDATE finance_monthlyreport SET payload = %s WHERE id = %s",
            [bytes(row.payload).replace(b'"cancelled_count":1', b'"cancelled_count":0'), row.pk],
        )
        cursor.execute("ALTER TABLE finance_monthlyreport ENABLE TRIGGER finance_report_fixed")
    with pytest.raises(CommandError, match="2 monthly report"):
        call_command("finance_verify_reports")
    err = capsys.readouterr().err
    assert f"FAILED {row.pk}" in err and "SHA-256" in err
    assert not any(amount in err for amount in AMOUNTS)
