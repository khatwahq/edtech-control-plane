"""The expense ledger: append-only with reversal (model and database), allocation that adds up, permissions and
step-up, audit without amounts, and the report per currency. Amounts are made up, in ``XXX`` and ``XTS``."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.db import DatabaseError, connection, transaction

from expenses.models import Expense, ExpenseAllocation, ExpenseChangeError
from finance.services import cairo_today

from .conftest import add_vendor, category, events, make_client, sign_in, write

pytestmark = pytest.mark.django_db

EXPENSES = "/api/finance/expenses/"
REPORT = "/api/finance/expense-report/"
MISSING = "00000000-0000-4000-8000-000000000042"


def day(offset: int = 0) -> str:
    return (cairo_today() + timedelta(days=offset)).isoformat()


def stored() -> int:
    return Expense.objects.count()  # guard: unscoped-ok: test


@pytest.fixture
def vendor(manager, clock):
    return add_vendor(manager, clock, category=str(category("tools").pk))


def body(of, **extra) -> dict:
    return {"spent_on": day(), "vendor": of["id"], "amount_minor": 90_000, "currency": "XXX", **extra}


def spend(actor, clock, vendor, **extra) -> dict:
    response = write(actor, clock, "post", EXPENSES, body(vendor, **extra))
    assert response.status_code == 201, response.content
    return response.json()


def reverse(actor, clock, pk, reason="Entered twice"):
    return write(actor, clock, "post", f"{EXPENSES}{pk}/reverse/", {"reason": reason})


def test_an_expense_keeps_what_was_entered(clock, manager, viewer, vendor):
    made = spend(
        manager,
        clock,
        vendor,
        fx_rate="12.5000",
        fx_currency="XTS",
        paid_from="Company card A",
        recurring=True,
        cycle="monthly",
        note="A note",
    )
    assert (made["kind"], made["amount_minor"], made["currency"], made["exponent"]) == ("expense", 90_000, "XXX", 2)
    assert (made["fx_rate"], made["fx_currency"], made["cycle"]) == ("12.5", "XTS", "monthly")
    assert made["category"]["slug"] == "tools" and made["company_wide"] is True
    assert viewer.send("get", f"{EXPENSES}{made['id']}/").json() == made
    assert viewer.send("get", f"{EXPENSES}?recurring=true").json()["results"] == [made]
    assert viewer.send("get", f"{EXPENSES}?recurring=false").json()["results"] == []


@pytest.mark.parametrize(
    ("extra", "expected"),
    [
        ({"spent_on": "1999-12-31"}, "invalid_date"),
        ({"currency": "xx"}, "invalid_currency"),
        ({"fx_rate": "2"}, "incomplete_fx"),
        ({"fx_currency": "XTS"}, "incomplete_fx"),
        ({"fx_rate": 2, "fx_currency": "XTS"}, "invalid_fx_rate"),
        ({"fx_rate": "0", "fx_currency": "XTS"}, "invalid_fx_rate"),
        ({"fx_rate": "2", "fx_currency": "XXX"}, "same_currency"),
        ({"recurring": True}, "invalid_cycle"),
        ({"cycle": "yearly"}, "cycle_without_recurring"),
        ({"paid_from": "4111 1111 1111 1111"}, "label_has_number"),
        ({"allocations": [{"service": "lms", "amount_minor": 1}]}, "allocation_sum"),
        ({"allocations": [{"amount_minor": 90_000}]}, "empty_line"),
        ({"allocations": [{"client": MISSING, "amount_minor": 90_000}]}, "unknown_client"),
        ({"allocations": [{"service": "lms", "amount_minor": 45_000}] * 2}, "repeated_line"),
        ({"vendor": MISSING}, "unknown_vendor"),
        ({"amount_minor": "5"}, "invalid"),
        ({"receipt": "x"}, "invalid"),
    ],
)
def test_refused_input(clock, manager, vendor, extra, expected):
    response = write(manager, clock, "post", EXPENSES, body(vendor, **extra))
    assert response.status_code == 400 and response.json()["code"] == expected, response.content
    assert stored() == 0


def test_a_future_day_is_refused(clock, manager, vendor):
    response = write(manager, clock, "post", EXPENSES, body(vendor, spent_on=day(2)))
    assert response.json()["code"] == "spent_in_future"


def test_an_inactive_vendor_or_no_category_is_refused(clock, manager):
    plain = add_vendor(manager, clock, "Vendor B")
    assert write(manager, clock, "post", EXPENSES, body(plain)).json()["code"] == "category_required"
    write(manager, clock, "patch", f"/api/finance/vendors/{plain['id']}/", {"active": False, "version": 1})
    refused = write(manager, clock, "post", EXPENSES, body(plain, category=str(category().pk)))
    assert refused.json()["code"] == "inactive_vendor"


def test_a_reader_cannot_write_and_an_outsider_cannot_read(clock, manager, viewer, vendor):
    made = spend(manager, clock, vendor)
    assert write(viewer, clock, "post", EXPENSES, {"nonsense": 1}).status_code == 403
    assert reverse(viewer, clock, MISSING).status_code == 403
    outsider = sign_in(clock, "outsider@example.test", {"finance.view": "all"})
    for path in (EXPENSES, f"{EXPENSES}{made['id']}/", REPORT):
        assert outsider.send("get", path).status_code == 403
    assert manager.send("post", EXPENSES, body(vendor)).json()["code"] == "step_up_required"
    assert stored() == 1


def test_reversal_once_and_nothing_changes(clock, manager, vendor):
    client = make_client()
    made = spend(
        manager, clock, vendor, spent_on=day(-40), allocations=[{"client": str(client.pk), "amount_minor": 90_000}]
    )
    undone = reverse(manager, clock, made["id"])
    assert undone.status_code == 201, undone.content
    undone = undone.json()
    assert (undone["kind"], undone["reverses"], undone["spent_on"]) == ("reversal", made["id"], made["spent_on"])
    assert undone["allocations"] == made["allocations"]
    assert reverse(manager, clock, made["id"]).json()["code"] == "already_reversed"
    assert reverse(manager, clock, undone["id"]).json()["code"] == "cannot_reverse_reversal"
    assert reverse(manager, clock, made["id"], reason=" ").json()["code"] == "reason_required"
    assert manager.send("patch", f"{EXPENSES}{made['id']}/", {}).status_code == 405
    assert manager.send("delete", f"{EXPENSES}{made['id']}/").status_code == 405

    row = Expense.objects.get(pk=made["id"])  # guard: unscoped-ok: test
    with pytest.raises(ExpenseChangeError):
        row.save()
    with pytest.raises(ExpenseChangeError):
        Expense.objects.filter(pk=row.pk).update(note="x")  # guard: unscoped-ok: test
    for sql in (
        "UPDATE expenses_expense SET amount_minor = 1",
        "DELETE FROM expenses_expenseallocation",
        "DELETE FROM expenses_expense",
    ):
        with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql)


@pytest.mark.parametrize("amount", [1, 90_000])
def test_the_database_refuses_a_line_added_later(clock, manager, vendor, amount):
    made = spend(manager, clock, vendor)
    with pytest.raises(DatabaseError), transaction.atomic():
        # guard: unscoped-ok: test
        ExpenseAllocation.objects.create(expense_id=made["id"], service="lms", amount_minor=amount)
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")


def test_audit_carries_no_amount_label_or_text(clock, manager, vendor):
    made = spend(manager, clock, vendor, amount_minor=7_654_321, paid_from="Company card A", note="Private words")
    reverse(manager, clock, made["id"], reason="Private reason")
    (recorded,), (reversed_,) = events("finance.expense_recorded"), events("finance.expense_reversed")
    assert recorded.details["expense_id"] == made["id"] and reversed_.details["reversed_expense_id"] == made["id"]
    stored_text = str([recorded.details, reversed_.details])
    for secret in ("7654321", "Company card", "Private", "XXX"):
        assert secret not in stored_text


def test_the_report_nets_reversals_and_never_adds_currencies(clock, manager, viewer, vendor):
    client = make_client()
    other = add_vendor(manager, clock, "Vendor B", category=str(category("servers").pk))
    spend(
        manager,
        clock,
        vendor,
        allocations=[
            {"client": str(client.pk), "service": "lms", "amount_minor": 30_000},
            {"service": "vstream", "amount_minor": 20_000},
            {"client": str(client.pk), "amount_minor": 10_000},
            {"service": "khatwa_ai", "amount_minor": 30_000},
        ],
    )
    spend(manager, clock, other, amount_minor=500, currency="XTS")
    mistake = spend(manager, clock, other, amount_minor=11_111)
    reverse(manager, clock, mistake["id"])

    report = viewer.send("get", f"{REPORT}?period=lifetime").json()

    def amounts(section, key):
        return {
            ((row[key] or {}).get("name") if isinstance(row[key], dict) else row[key], row["currency"]): row[
                "amount_minor"
            ]
            for row in report[section]
        }

    assert {(row["currency"], row["amount_minor"]) for row in report["totals"]} == {("XTS", 500), ("XXX", 90_000)}
    assert amounts("by_month", "month") == {(day()[:7], "XTS"): 500, (day()[:7], "XXX"): 90_000}
    assert amounts("by_vendor", "vendor") == {("Vendor A", "XXX"): 90_000, ("Vendor B", "XTS"): 500}
    assert [row["category"]["slug"] for row in report["by_category"]] == ["servers", "tools"]
    assert amounts("by_client", "client") == {
        (client.name, "XXX"): 40_000,
        (None, "XXX"): 50_000,
        (None, "XTS"): 500,
    }
    assert amounts("by_service", "service") == {
        ("lms", "XXX"): 30_000,
        ("vstream", "XXX"): 20_000,
        ("khatwa_ai", "XXX"): 30_000,
        (None, "XXX"): 10_000,
        (None, "XTS"): 500,
    }
    by_client = viewer.send("get", f"{EXPENSES}?client={client.pk}").json()["results"]
    assert len(by_client) == 1 and len(by_client[0]["allocations"]) == 4
    assert len(viewer.send("get", f"{EXPENSES}?service=lms").json()["results"]) == 1
    # client and service name the same line
    assert len(viewer.send("get", f"{EXPENSES}?client={client.pk}&service=lms").json()["results"]) == 1
    assert viewer.send("get", f"{EXPENSES}?client={client.pk}&service=vstream").json()["results"] == []


def test_periods_bound_the_report_and_the_list(clock, manager, vendor):
    spend(manager, clock, vendor, spent_on=day(-400))
    spend(manager, clock, vendor, amount_minor=100)
    assert manager.send("get", f"{REPORT}?period=7d").json()["totals"][0]["amount_minor"] == 100
    assert manager.send("get", f"{REPORT}?period=lifetime").json()["totals"][0]["amount_minor"] == 90_100
    assert manager.send("get", REPORT).json()["period"]["name"] == "this_month"
    assert len(manager.send("get", EXPENSES).json()["results"]) == 2
    assert len(manager.send("get", f"{EXPENSES}?period=30d").json()["results"]) == 1
    assert manager.send("get", f"{REPORT}?period=week").status_code == 400
