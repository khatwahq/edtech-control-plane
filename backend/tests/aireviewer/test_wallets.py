"""The prepaid providers' wallets: what is left, the days it lasts, top-ups, reconciles and the alert. Names and numbers
are made up."""

from __future__ import annotations

import io
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from django.core.cache import cache
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from aireviewer import client as service
from aireviewer import providers, wallets
from aireviewer.models import AiProviderBudget, AiWalletEntry, AppendOnlyError
from audit.models import AuditEvent
from expenses.models import Expense, ExpenseCategory, Vendor
from notifications.models import Alert
from tests.rbac.conftest import sign_in

from .conftest import ALL_KEYS, API

pytestmark = pytest.mark.django_db
LIST = f"{API}wallets/"
CAIRO = ZoneInfo("Africa/Cairo")
USD = 1_000_000
SPEND = "/admin/reports/provider-spend"


@pytest.fixture(autouse=True)
def fresh():
    cache.clear()


@pytest.fixture
def keeper(db, clock):
    return sign_in(clock, "keeper@example.test", {**ALL_KEYS, "finance.expenses.manage": "all"})


@pytest.fixture
def vendor(keeper):
    group = ExpenseCategory.objects.create(name="Sample AI", slug="sample-ai")
    return Vendor.objects.create(name="Sample provider", category=group, created_by=keeper.user)


def today():
    return timezone.localdate()


def back(days: int) -> str:
    return (today() - timedelta(days=days)).isoformat()


def spent(fake, total: int, days: dict[int, int] | None = None, *, name="deepseek", first=None, unsplit=0, **row):
    """The service's report as of today's noon. ``days``: how many days ago -> micro."""
    noon = datetime.combine(today(), time(12), tzinfo=CAIRO)
    rows = [
        {"id": pid, "total_micro_usd": 0, "first_day": None, "days": [], "balance": None}
        for pid in service.PROVIDER_IDS
    ]
    mine = next(r for r in rows if r["id"] == name)
    mine["total_micro_usd"] = total
    mine["first_day"] = back(first if first is not None else 60) if total else None
    mine["days"] = [{"day": back(ago), "micro_usd": micro} for ago, micro in (days or {}).items()]
    mine.update(row)
    fake.spend = {"as_of": noon.isoformat(), "unsplit_total_micro_usd": unsplit, "providers": rows}


def wallet(actor, name="deepseek") -> dict:
    response = actor.get(LIST)
    assert response.status_code == 200, response.content
    return next(row for row in response.json()["providers"] if row["id"] == name)


def newest(name="deepseek") -> int:
    return AiWalletEntry.objects.filter(provider=name).count()  # guard: unscoped-ok: test


def top_up(actor, clock, vendor, usd=20, name="deepseek", **fields):
    actor.step_up(clock, "finance.expenses")
    body = {
        "version": newest(name),
        "paid_on": back(0),
        "vendor": str(vendor.pk),
        "amount_minor": usd * 100,
        "currency": "USD",
        **fields,
    }
    return actor.send("post", f"{LIST}{name}/topups/", body)


def reconcile(actor, clock, micro, name="deepseek", **fields):
    actor.step_up(clock, "aireviewer.tenant")
    return actor.send("post", f"{LIST}{name}/reconcile/", {"balance_micro": micro, "version": newest(name), **fields})


def alerts(kind=wallets.LOW_KIND) -> list[Alert]:
    return list(Alert.objects.filter(kind=kind).order_by("opened_at"))  # guard: unscoped-ok: test


# --- what is left ---------------------------------------------------------------------------------------------------


def test_nothing_is_said_before_the_first_entry(fake, keeper):
    spent(fake, 50 * USD, {0: USD})
    row = wallet(keeper)
    assert (row["remaining_micro"], row["reason"], row["days_left"], row["level"]) == (None, "not_set_up", None, None)
    assert (row["spend_today_micro"], row["version"], alerts()) == (USD, 0, [])


def test_top_ups_less_all_spend_until_the_first_reconcile(fake, keeper, clock, vendor):
    spent(fake, 6_500_000, {0: 500_000, 3: 6_000_000})
    made = top_up(keeper, clock, vendor, 20)
    assert made.status_code == 201, made.content
    row = wallet(keeper)
    assert (row["remaining_micro"], row["reason"]) == (13_500_000, None)
    # 6.5 in the 6.5 days gone: a dollar a day
    assert (row["average_day_micro"], row["days_left"], row["level"]) == (USD, 13, "ok")
    assert row["last_topup"]["credit_micro"] == 20 * USD and row["vendor"] == str(vendor.pk)


@pytest.mark.parametrize(("total", "unsplit"), [(30 * USD, 0), (USD, 1)])
def test_a_wallet_older_than_the_panels_count_asks_for_a_reconcile(fake, keeper, clock, vendor, total, unsplit):
    spent(fake, total, {0: USD}, unsplit=unsplit)
    top_up(keeper, clock, vendor, 20)
    row = wallet(keeper)
    assert (row["remaining_micro"], row["reason"], alerts()) == (None, "reconcile_first", [])


def test_a_reconcile_starts_again_from_the_typed_balance(fake, keeper, clock, vendor):
    spent(fake, 5 * USD, {1: 5 * USD})
    top_up(keeper, clock, vendor, 20)
    made = reconcile(keeper, clock, 14 * USD)
    assert made.status_code == 201, made.content
    made = made.json()
    assert (made["expected_micro"], made["difference_micro"]) == (15 * USD, -USD)
    assert wallet(keeper)["remaining_micro"] == 14 * USD  # the earlier top-up is not counted again
    spent(fake, 7 * USD, {0: 2 * USD, 1: 5 * USD})
    assert wallet(keeper)["remaining_micro"] == 12 * USD
    assert top_up(keeper, clock, vendor, 10, in_balance=False).status_code == 201
    row = wallet(keeper)
    assert (row["remaining_micro"], row["version"]) == (22 * USD, 3)
    history = keeper.get(f"{LIST}deepseek/entries/").json()["results"]
    assert [entry["kind"] for entry in history] == ["topup", "reconcile", "topup"]


def test_the_first_reconcile_has_nothing_to_differ_from(fake, keeper, clock):
    spent(fake, 5 * USD, unsplit=3)
    made = reconcile(keeper, clock, 9 * USD).json()
    assert (made["expected_micro"], made["difference_micro"]) == (None, None)
    assert wallet(keeper)["remaining_micro"] == 9 * USD


def test_a_top_up_around_the_reconciled_day(fake, keeper, clock, vendor):
    spent(fake, 0)
    reconcile(keeper, clock, 10 * USD)
    assert top_up(keeper, clock, vendor).json()["code"] == "in_balance_required"
    held = top_up(keeper, clock, vendor, paid_on=back(2)).json()  # before that day: in the balance already
    assert held["in_balance"] is True and wallet(keeper)["remaining_micro"] == 10 * USD
    assert top_up(keeper, clock, vendor, in_balance=True).json()["in_balance"] is True
    assert wallet(keeper)["remaining_micro"] == 10 * USD
    top_up(keeper, clock, vendor, 5, in_balance=False)
    assert wallet(keeper)["remaining_micro"] == 15 * USD


def test_a_top_up_held_by_no_balance_cannot_say_so(fake, keeper, clock, vendor):
    assert top_up(keeper, clock, vendor, in_balance=True).json()["code"] == "not_in_balance"
    assert Expense.objects.count() == 0  # guard: unscoped-ok: test


def test_a_lower_lifetime_total_never_makes_money(fake, keeper, clock):
    spent(fake, 5 * USD)
    reconcile(keeper, clock, 9 * USD)
    spent(fake, 4 * USD)
    row = wallet(keeper)
    assert (row["remaining_micro"], row["reason"], alerts()) == (None, "reconcile_again", [])


# --- days left ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("days", "first", "left"),
    [
        ({0: USD, 6: 5_500_000}, 60, 10),  # 6.5 over 6.5 days
        ({7: 90 * USD, 0: 6_500_000}, 60, 10),  # the eighth day back does not count
        ({0: USD, 1: 2 * USD}, 1, 5),  # it began yesterday: 3 over 1.5 days
        ({0: USD}, 0, 10),  # it began today: over a whole day, never less
    ],
)
def test_days_left(fake, keeper, clock, days, first, left):
    spent(fake, 100 * USD, days, first=first)
    reconcile(keeper, clock, 10 * USD)
    assert wallet(keeper)["days_left"] == left


def test_without_spend_there_is_no_number_and_no_alert(fake, keeper, clock):
    spent(fake, 100 * USD, {9: USD})
    reconcile(keeper, clock, USD)
    row = wallet(keeper)
    assert (row["days_left"], row["days_left_reason"], row["level"], alerts()) == (None, "no_spend", "ok", [])


def test_the_provider_page_figure_only_in_dollars(fake, keeper):
    read_at = "2026-03-02T09:00:00Z"
    spent(fake, 0, balance={"amount": "12.34", "currency": "USD", "read_at": read_at})
    assert wallet(keeper)["provider_balance_micro"] == 12_340_000
    spent(fake, 0, balance={"amount": "12.34", "currency": "CNY", "read_at": read_at})
    assert wallet(keeper)["provider_balance_micro"] is None


def test_azure_has_spend_and_no_wallet(fake, keeper, clock, vendor):
    spent(fake, 9 * USD, {0: USD}, name="azure_speech")
    row = wallet(keeper, "azure_speech")
    assert row["prepaid"] is False and row["spend_today_micro"] == USD and "remaining_micro" not in row
    assert top_up(keeper, clock, vendor, name="azure_speech").json()["code"] == "no_wallet"
    assert reconcile(keeper, clock, 1, name="azure_speech").json()["code"] == "no_wallet"
    assert reconcile(keeper, clock, 1, name="another").status_code == 404


# --- the service is away --------------------------------------------------------------------------------------------


def test_the_last_reading_is_shown_with_its_time_and_moves_no_alert(fake, keeper, clock):
    spent(fake, 5 * USD, {0: 5 * USD})
    reconcile(keeper, clock, 90 * USD)
    before = keeper.get(LIST).json()
    fake.fail[("GET", SPEND)] = OSError()
    after = keeper.get(LIST).json()
    assert (after["stale"], after["stale_reason"], after["as_of"]) == (True, "unavailable", before["as_of"])
    assert after["providers"] == before["providers"]
    refused = reconcile(keeper, clock, USD)
    assert refused.status_code == 502 and newest() == 1
    cache.clear()
    row = wallet(keeper)
    assert (row["remaining_micro"], row["reason"], alerts()) == (None, "unavailable", [])


def test_an_older_service_reports_nothing(fake, keeper):
    body = keeper.get(LIST).json()
    assert (body["as_of"], body["stale_reason"]) == (None, "not_reported")
    assert wallets.check_quietly() is None


@pytest.mark.parametrize("broken", [{"total_micro_usd": 1.5}, {"id": "other"}, {"first_day": "x"}])
def test_a_broken_report_is_not_used(fake, keeper, broken):
    spent(fake, 5, **broken)
    assert keeper.get(LIST).json()["stale_reason"] == "unavailable"


# --- the top-up's expense -------------------------------------------------------------------------------------------


def test_a_top_up_is_an_expense_of_the_service(fake, keeper, clock, vendor):
    spent(fake, 0)
    more = {"amount_minor": 100_000, "currency": "EGP", "fx_rate": "0.02", "fx_currency": "USD", "note": "Private"}
    assert top_up(keeper, clock, vendor, **more).json()["code"] == "credit_required"
    made = top_up(keeper, clock, vendor, credit_micro=19 * USD, **more)
    assert made.status_code == 201, made.content
    row = Expense.objects.get()  # guard: unscoped-ok: test
    line = row.allocations.get()
    assert (row.amount_minor, row.currency, str(row.fx_rate)[:4], row.note) == (100_000, "EGP", "0.02", "Private")
    assert (line.service, line.amount_minor) == ("khatwa_ai", 100_000)
    assert made.json()["expense"] == {"id": str(row.pk), "number": row.number}
    assert wallet(keeper)["remaining_micro"] == 19 * USD
    event = AuditEvent.objects.get(action="aireviewer.wallet_topped_up")  # guard: unscoped-ok: test
    assert event.details == {"provider": "deepseek", "wallet_version": 1, "expense_id": str(row.pk)}


def test_reversing_the_expense_takes_the_top_up_back(fake, keeper, clock, vendor):
    spent(fake, 0)
    top_up(keeper, clock, vendor, 20)
    made = top_up(keeper, clock, vendor, 200).json()
    keeper.step_up(clock, "finance.expenses")
    undone = keeper.send("post", f"/api/finance/expenses/{made['expense']['id']}/reverse/", {"reason": "Typed wrong"})
    assert undone.status_code == 201, undone.content
    row = wallet(keeper)
    assert (row["remaining_micro"], row["last_topup"]["credit_micro"]) == (20 * USD, 20 * USD)
    assert [e["reversed"] for e in keeper.get(f"{LIST}deepseek/entries/").json()["results"]] == [True, False]


def test_the_same_top_up_sent_twice_is_refused(fake, keeper, clock, vendor):
    assert top_up(keeper, clock, vendor, version=0).status_code == 201
    again = top_up(keeper, clock, vendor, version=0)
    assert again.status_code == 409 and again.json()["code"] == "stale_version"
    assert Expense.objects.count() == 1  # guard: unscoped-ok: test
    keeper.step_up(clock, "aireviewer.tenant")
    spent(fake, 0)
    missing = keeper.send("post", f"{LIST}deepseek/reconcile/", {"balance_micro": 1})
    assert missing.status_code == 428


def test_a_refused_expense_leaves_no_entry(fake, keeper, clock, vendor):
    future = top_up(keeper, clock, vendor, paid_on=(today() + timedelta(days=1)).isoformat())
    assert future.status_code == 400 and newest() == 0
    body = {"version": 0, "paid_on": back(0), "vendor": str(vendor.pk), "amount_minor": 100, "currency": "USD"}
    keeper.step_up(clock, "aireviewer.tenant")  # a code for something else
    assert keeper.send("post", f"{LIST}deepseek/topups/", body).json()["code"] == "step_up_required"
    assert newest() == 0


# --- who may --------------------------------------------------------------------------------------------------------


def test_permissions(fake, clock, vendor, viewer, operator):
    spent(fake, 0)
    assert viewer.get(LIST).status_code == 403  # costs are for aireviewer.costs
    assert viewer.get(f"{LIST}deepseek/entries/").status_code == 403
    assert reconcile(viewer, clock, 1).status_code == 403
    assert top_up(operator, clock, vendor).status_code == 403  # may not record expenses
    assert reconcile(operator, clock, 1).status_code == 201
    ledger_only = sign_in(clock, "ledger@example.test", {"finance.expenses.manage": "all"})
    assert ledger_only.get(LIST).status_code == 403
    assert top_up(ledger_only, clock, vendor).status_code == 403
    assert newest() == 1


def test_off_is_empty(keeper, viewer, monkeypatch):
    monkeypatch.delenv(service.URL_ENV, raising=False)
    assert keeper.get(LIST).json() == {"enabled": False, "providers": []}
    assert viewer.get(LIST).status_code == 403


def test_entries_are_never_changed_or_deleted(fake, keeper, clock):
    spent(fake, 0)
    reconcile(keeper, clock, 1)
    row = AiWalletEntry.objects.get()  # guard: unscoped-ok: test
    for change in (row.save, row.delete, AiWalletEntry.objects.all().delete):  # guard: unscoped-ok: test
        with pytest.raises(AppendOnlyError):
            change()
    for statement in ("UPDATE {} SET version = 9", "DELETE FROM {}", "TRUNCATE {}"):
        with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(statement.format("aireviewer_aiwalletentry"))


# --- the alerts -----------------------------------------------------------------------------------------------------


def test_one_alert_that_escalates_and_ends_with_a_top_up(fake, keeper, clock, vendor):
    spent(fake, 0, {0: 6_500_000})  # a dollar a day
    reconcile(keeper, clock, 7 * USD)
    keeper.get(LIST)
    assert alerts() == []
    spent(fake, 1, {0: 6_500_000})
    keeper.get(LIST)
    keeper.get(LIST)
    (alert,) = alerts()
    assert (alert.severity, alert.audience, alert.link) == ("warning", "owners", "/khatwa-ai")
    spent(fake, 4 * USD + 1, {0: 6_500_000})
    assert wallets.check_quietly() is None
    (alert,) = alerts()
    assert alert.severity == "critical" and "less than 3 days" in alert.text and "$" not in alert.text
    top_up(keeper, clock, vendor, 50, in_balance=False)
    keeper.get(LIST)
    (alert,) = alerts()
    assert alert.resolved_at is not None


def test_nothing_left_is_urgent_whatever_the_spend(fake, keeper, clock):
    spent(fake, 5)
    reconcile(keeper, clock, 0)
    row = wallet(keeper)
    assert (row["days_left"], row["level"]) == (0, "urgent")
    assert "no credit left" in alerts()[0].text


def test_the_hourly_command_checks_the_wallets(fake, keeper, clock):
    spent(fake, 0)
    reconcile(keeper, clock, 0)
    call_command("aireviewer_usage_snapshot", stdout=io.StringIO())
    assert len(alerts()) == 1
    fake.fail[("GET", SPEND)] = OSError()
    said = io.StringIO()
    call_command("aireviewer_usage_snapshot", stdout=io.StringIO(), stderr=said)
    assert "ai wallet check: failed (network)" in said.getvalue()


@pytest.mark.parametrize(("cost", "near", "over"), [(80, 0, 0), (81, 1, 0), (101, 0, 1)])
def test_azure_warns_at_eighty_percent_of_its_budget(fake, keeper, cost, near, over):
    for name in ("azure_speech", "anthropic"):
        AiProviderBudget.objects.create(provider=name, version=1, budget_micro=100, created_by=keeper.user)
    fake.add_cost(fake.add_tenant("bluebird"), speech=cost, anthropic=81)
    providers.check_budgets_quietly()
    assert (len(alerts(providers.NEAR_KIND)), len(alerts(providers.BUDGET_KIND))) == (near, over)


def test_the_azure_warning_ends_when_the_budget_is_passed(fake, keeper):
    AiProviderBudget.objects.create(provider="azure_speech", version=1, budget_micro=100, created_by=keeper.user)
    row = fake.add_cost(fake.add_tenant("bluebird"), speech=90)
    providers.check_budgets_quietly()
    row.update(speech_micro_usd=120, cost_micro_usd=120)
    providers.check_budgets_quietly()
    (near,), (over,) = alerts(providers.NEAR_KIND), alerts(providers.BUDGET_KIND)
    assert near.resolved_at is not None and over.resolved_at is None
