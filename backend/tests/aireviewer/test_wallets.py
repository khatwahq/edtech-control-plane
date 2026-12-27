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
def fresh(monkeypatch):
    """Each read asks the service again; the minute a reading is kept has its own test."""
    cache.clear()
    monkeypatch.setattr(wallets, "FRESH_SECONDS", 0)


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


@pytest.mark.parametrize("seen_by", ["page", "hourly check"])
def test_a_total_that_fell_asks_for_a_reconcile_until_somebody_does(fake, keeper, clock, seen_by):
    spent(fake, 100 * USD)
    reconcile(keeper, clock, 50 * USD)
    spent(fake, 20 * USD)
    if seen_by == "page":
        assert wallet(keeper)["reason"] == "reconcile_again"
    else:
        assert wallets.check_quietly() is None
    for total in (100, 120):  # past the old total again: what was spent meanwhile is still unknown
        spent(fake, total * USD)
        row = wallet(keeper)
        assert (row["remaining_micro"], row["reason"], row["version"], alerts()) == (None, "reconcile_again", 2, [])
    newest_entry = keeper.get(f"{LIST}deepseek/entries/").json()["results"][0]
    assert (newest_entry["kind"], newest_entry["recorded_by"]) == ("reset", None)
    made = reconcile(keeper, clock, 30 * USD).json()
    assert made["expected_micro"] is None
    spent(fake, 121 * USD)
    assert wallet(keeper)["remaining_micro"] == 29 * USD


def test_a_fall_from_the_highest_total_seen_counts_too(fake, keeper, clock):
    spent(fake, 100 * USD)
    reconcile(keeper, clock, 50 * USD)
    spent(fake, 130 * USD)
    wallets.check_quietly()
    spent(fake, 110 * USD)
    assert wallet(keeper)["reason"] == "reconcile_again"


def test_a_slow_answer_from_before_the_reconcile_changes_nothing(fake, keeper, clock):
    spent(fake, 5 * USD)
    fake.spend["as_of"] = (timezone.now() - timedelta(minutes=5)).isoformat()
    slow = service.provider_spend(today(), today())
    spent(fake, 6 * USD)
    fake.spend["as_of"] = timezone.now().isoformat()
    reconcile(keeper, clock, 9 * USD)
    assert wallets.check_quietly(slow) is None
    assert newest() == 1 and wallet(keeper)["remaining_micro"] == 9 * USD
    fake.spend = {**fake.spend, "as_of": slow.as_of.isoformat()}
    wallets._read()  # it does not replace the newer reading
    assert cache.get(wallets._LAST_READING)[0].as_of > slow.as_of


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


@pytest.mark.parametrize("broken", [{"total_micro_usd": 1.5}, {"first_day": "x"}, {"id": "a_fourth"}])
def test_one_broken_provider_leaves_the_others(fake, keeper, clock, broken):
    spent(fake, 5 * USD, name="anthropic")
    reconcile(keeper, clock, 9 * USD, name="anthropic")
    fake.spend["providers"] = [{**row, **broken} if row["id"] == "deepseek" else row for row in fake.spend["providers"]]
    assert wallet(keeper, "anthropic")["remaining_micro"] == 9 * USD
    row = wallet(keeper)
    assert (row["remaining_micro"], row["spend_today_micro"]) == (None, None)
    assert reconcile(keeper, clock, USD).status_code == 502


@pytest.mark.parametrize(
    "balance",
    [{"amount": "1_000"}, {"amount": " 12"}, {"amount": "1." + "1" * 13}, {"amount": 5}, {"currency": None}, "x", []],
)
def test_an_odd_balance_spoils_nothing(fake, keeper, balance):
    fine = {"amount": "12.34", "currency": "USD", "read_at": "2026-03-02T09:00:00Z"}
    spent(fake, 5, {0: 5}, balance={**fine, **balance} if isinstance(balance, dict) else balance)
    row = wallet(keeper)
    assert (row["provider_balance_micro"], row["spend_today_micro"]) == (None, 5)


@pytest.mark.parametrize("as_of", ["0001-01-01T00:00:00", "9999-12-31T23:59:59Z", "x", None])
def test_a_report_of_another_time_is_not_used(fake, keeper, as_of):
    spent(fake, 5)
    fake.spend["as_of"] = as_of
    assert keeper.get(LIST).json()["stale_reason"] == "unavailable"


def test_a_reading_is_used_for_a_minute_and_a_failure_too(fake, keeper, clock, monkeypatch):
    monkeypatch.setattr(wallets, "FRESH_SECONDS", 60)
    asked = lambda: sum(call[1] == SPEND for call in fake.calls)  # noqa: E731
    fake.fail[("GET", SPEND)] = OSError()
    assert [keeper.get(LIST).json()["stale_reason"] for _ in range(2)] == ["unavailable"] * 2
    assert asked() == 1
    cache.clear()
    del fake.fail[("GET", SPEND)]
    spent(fake, 5 * USD)
    keeper.get(LIST)
    keeper.get(LIST)
    assert asked() == 2
    spent(fake, 7 * USD)
    keeper.step_up(clock, "aireviewer.tenant")  # clears the cache in tests: put the old reading back
    wallets._read()
    before = asked()
    keeper.send("post", f"{LIST}deepseek/reconcile/", {"balance_micro": USD, "version": 0})
    assert asked() == before + 1  # a reconcile always asks
    assert AiWalletEntry.objects.get().total_micro == 7 * USD  # guard: unscoped-ok: test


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


def test_what_was_expected_is_a_cost(fake, clock):
    spent(fake, 5)
    actor = sign_in(clock, "manager@example.test", {"aireviewer.view": "all", "aireviewer.manage": "all"})
    reconcile(actor, clock, 100)
    made = reconcile(actor, clock, 90).json()
    assert (made["balance_micro"], made["expected_micro"], made["difference_micro"]) == (90, None, None)


def test_a_top_up_of_more_than_a_million_dollars_is_a_typing_mistake(fake, keeper, clock, vendor):
    refused = top_up(keeper, clock, vendor, 1_000_001)
    assert (refused.status_code, refused.json()["code"], newest()) == (400, "invalid_amount", 0)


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
    spent(fake, 1, {0: 5_500_000})  # 8 days: the average moves with the hours, so not yet the end of it
    keeper.get(LIST)
    assert wallet(keeper)["level"] == "ok" and alerts()[0].resolved_at is None
    spent(fake, 4 * USD + 1, {0: 6_500_000})
    assert wallets.check_quietly() is None
    (alert,) = alerts()
    assert alert.severity == "critical" and "below 3 days" in alert.text and "$" not in alert.text
    top_up(keeper, clock, vendor, 50, in_balance=False)
    keeper.get(LIST)
    (alert,) = alerts()
    assert alert.resolved_at is not None


def test_an_alert_ends_when_the_spend_really_slows_down(fake, keeper, clock):
    spent(fake, 1, {0: 6_500_000})
    reconcile(keeper, clock, 6 * USD)
    keeper.get(LIST)
    spent(fake, 1, {0: 3_900_000})  # ten days
    keeper.get(LIST)
    assert alerts()[0].resolved_at is not None


def test_a_small_top_up_makes_an_urgent_alert_a_warning(fake, keeper, clock, vendor):
    spent(fake, 1, {0: 6_500_000})
    reconcile(keeper, clock, USD)
    keeper.get(LIST)
    top_up(keeper, clock, vendor, 4, in_balance=False)
    keeper.get(LIST)
    old, new = alerts()
    assert (old.severity, old.resolved_at is not None) == ("critical", True)
    assert (new.severity, new.resolved_at) == ("warning", None) and "below 7 days" in new.text


def test_taking_the_only_top_up_back_ends_the_alert(fake, keeper, clock, vendor):
    spent(fake, 0, {0: 6_500_000})
    made = top_up(keeper, clock, vendor, 2).json()
    keeper.get(LIST)
    assert alerts()[0].resolved_at is None
    keeper.step_up(clock, "finance.expenses")
    keeper.send("post", f"/api/finance/expenses/{made['expense']['id']}/reverse/", {"reason": "Typed wrong"})
    assert wallet(keeper)["reason"] == "not_set_up" and alerts()[0].resolved_at is not None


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


# --- the alert that asks for a reconcile -----------------------------------------------------------------------------


def asks() -> list[bool]:
    rows = Alert.objects.filter(kind=wallets.RECONCILE_KIND).order_by("opened_at")  # guard: unscoped-ok: test
    assert {(row.severity, row.audience) for row in rows} <= {("warning", "owners")}
    return [row.resolved_at is None for row in rows]


def test_a_wallet_nobody_can_count_asks_for_a_reconcile_once(fake, keeper, clock):
    spent(fake, 100 * USD)
    reconcile(keeper, clock, 50 * USD)
    keeper.get(LIST)
    assert asks() == []
    spent(fake, 20 * USD)
    for _ in range(2):
        assert wallets.check_quietly() is None
    assert asks() == [True]
    fake.fail[("GET", SPEND)] = OSError("unreachable")
    keeper.get(LIST)
    assert asks() == [True]
    del fake.fail[("GET", SPEND)]
    reconcile(keeper, clock, 30 * USD)
    keeper.get(LIST)
    assert asks() == [False]


def test_a_top_up_smaller_than_the_spend_asks_for_the_first_reconcile(fake, keeper, clock, vendor):
    spent(fake, 100 * USD)
    keeper.get(LIST)
    assert asks() == []  # nothing recorded yet: this wallet is not in use
    top_up(keeper, clock, vendor, 5)
    assert wallet(keeper)["reason"] == "reconcile_first" and asks() == [True]


def test_a_reset_wallet_whose_only_top_up_is_taken_back_is_not_set_up(fake, keeper, clock, vendor):
    spent(fake, USD)
    made = top_up(keeper, clock, vendor, 50).json()
    keeper.get(LIST)
    spent(fake, 0)
    assert wallet(keeper)["reason"] == "reconcile_again" and asks() == [True]
    keeper.step_up(clock, "finance.expenses")
    keeper.send("post", f"/api/finance/expenses/{made['expense']['id']}/reverse/", {"reason": "Typed wrong"})
    assert wallet(keeper)["reason"] == "not_set_up" and asks() == [False]
