"""The figures the expenses page shows without any sum of its own: ``converted`` on each row and group, the recurring
cost of a month, and a report over the same rows as the list. Amounts and rates are made up."""

from __future__ import annotations

from datetime import date

import pytest

from tests.currencies import offer
from tests.fleet.conftest import make_client

from .conftest import add_vendor, category
from .test_ledger import EXPENSES, REPORT, reverse, spend

pytestmark = pytest.mark.django_db

TODAY = date(2030, 3, 20)
CARD = "Company card A"


@pytest.fixture(autouse=True)
def today(monkeypatch):
    monkeypatch.setattr("expenses.ledger.cairo_today", lambda: TODAY)
    monkeypatch.setattr("core.periods.timezone.localdate", lambda *args: TODAY)


@pytest.fixture
def vendor(manager, clock):
    return add_vendor(manager, clock, category=str(category("tools").pk))


@pytest.fixture
def other(manager, clock):
    return add_vendor(manager, clock, "Vendor B", category=str(category("servers").pk))


def rated(rate: str, to: str = "EGP") -> dict:
    return {"fx_rate": rate, "fx_currency": to}


def pounds(amount: int, **extra) -> dict:
    return {"currency": "EGP", "amount_minor": amount, "exponent": 2, **extra}


def report(actor, **query) -> dict:
    response = actor.client.get(REPORT, {"period": "lifetime", **query})
    assert response.status_code == 200, response.content
    return response.json()


def recurring(actor, **query) -> tuple[int, int]:
    found = report(actor, **query)["recurring"]
    assert found == pounds(found["amount_minor"], rows_without_rate=found["rows_without_rate"])
    return found["amount_minor"], found["rows_without_rate"]


@pytest.fixture
def pay(manager, clock):
    def paid(of, day: str, amount: int, **extra) -> dict:
        return spend(manager, clock, of, spent_on=day, amount_minor=amount, **{"currency": "EGP", **extra})

    return paid


# --- one expense -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"currency": "EGP", "amount_minor": 1_234}, 1_234),
        ({"currency": "EGP", "amount_minor": 1_234, **rated("2", "XXX")}, 1_234),
        ({"amount_minor": 1, **rated("0.5")}, 1),  # half up
        ({"amount_minor": 1, **rated("0.4999999999")}, 0),
        ({"currency": "JPY", "amount_minor": 1_000, **rated("0.3215")}, 32_150),
        ({"amount_minor": 1_000}, None),
        ({"amount_minor": 1_000, **rated("3", "XTS")}, None),
    ],
)
def test_every_answer_gives_the_amount_in_egp(clock, manager, viewer, vendor, fields, expected):
    offer("JPY")  # the panel's own list never takes it: an amount an older row may hold
    wanted = None if expected is None else pounds(expected)
    made = spend(manager, clock, vendor, spent_on="2030-03-01", **fields)
    undone = reverse(manager, clock, made["id"]).json()
    assert made["converted"] == undone["converted"] == wanted  # a reversal's is above zero too: kind says the rest
    assert viewer.get(f"{EXPENSES}{made['id']}/").json()["converted"] == wanted
    assert [row["converted"] for row in viewer.get(EXPENSES).json()["results"]] == [wanted, wanted]


# --- the groups ------------------------------------------------------------------------------------------------------


def test_the_groups_add_up_to_the_total(clock, manager, viewer, vendor, other, pay):
    pay(vendor, "2030-03-01", 333, currency="XXX", **rated("1.5"))  # 499.5: 500
    pay(vendor, "2030-03-02", 333, currency="XXX", **rated("1.5"))  # 500, never 999 for the two
    pay(vendor, "2030-03-02", 40, currency="XXX")  # no rate
    pay(vendor, "2030-03-03", 700)
    pay(other, "2030-03-03", 1_500)
    cancelled = pay(other, "2030-03-03", 100, currency="XXX", **rated("9"))
    reverse(manager, clock, cancelled["id"])
    unrated = pay(other, "2030-03-04", 5, currency="XTS")
    reverse(manager, clock, unrated["id"])
    found = report(viewer)
    assert found["converted"]["amount_minor"] == 3_200
    for name, key in (("by_category", "category"), ("by_vendor", "vendor")):
        parts = [(row["currency"], row["amount_minor"], row["converted"]) for row in found[name]]
        assert parts == [
            ("EGP", 1_500, pounds(1_500, rows_without_rate=0)),
            ("EGP", 700, pounds(700, rows_without_rate=0)),
            ("XXX", 706, pounds(1_000, rows_without_rate=1)),
        ]
        whole = found[f"{name}_converted"]  # one row per group, over its currencies
        assert [(row["amount_minor"], row["rows_without_rate"]) for row in whole] == [(1_700, 1), (1_500, 0)]
        assert whole[0][key] == found[name][1][key] and set(whole[0]) == {key, *pounds(0, rows_without_rate=0)}


# --- the recurring cost of a month -----------------------------------------------------------------------------------


def test_monthly_in_full_and_yearly_over_twelve(clock, manager, vendor, other, pay):
    monthly, yearly = ({"recurring": True, "cycle": cycle} for cycle in ("monthly", "yearly"))
    pay(vendor, "2030-03-01", 1_000, **monthly)
    pay(vendor, "2030-03-02", 200, **monthly)  # another charge of the same vendor and month
    pay(vendor, "2030-03-02", 9_999)  # not recurring
    pay(other, "2030-03-03", 6, **yearly)  # 0.5: 1
    pay(other, "2030-03-03", 6, **yearly)  # each row is rounded, not their sum
    pay(other, "2030-03-03", 11, currency="XXX", **rated("0.5"), **yearly)  # 5.5 / 12 = 0.458: 0, not round(6 / 12)
    pay(other, "2030-03-03", 50, currency="XXX", **monthly)  # no rate
    assert recurring(manager, period="this_month") == (1_202, 1)
    gone = pay(other, "2030-03-04", 5_000, **monthly)
    assert recurring(manager)[0] == 6_202
    reverse(manager, clock, gone["id"])
    assert recurring(manager) == (1_202, 1)


def test_a_charge_paid_again_is_counted_once(clock, manager, vendor, other, pay):
    monthly, yearly = ({"recurring": True, "cycle": cycle} for cycle in ("monthly", "yearly"))
    pay(vendor, "2030-01-05", 900, **monthly)
    pay(vendor, "2030-02-05", 1_000, **monthly)
    again = pay(vendor, "2030-03-05", 1_100, **monthly)
    assert recurring(manager) == (1_100, 0)  # the newest month, not 3,000
    assert recurring(manager, period="last_month") == (1_000, 0)
    reverse(manager, clock, again["id"])
    assert recurring(manager) == (1_000, 0)  # the newest that stands
    pay(other, "2029-03-08", 12_000, **yearly)  # renewed below
    pay(other, "2029-04-01", 2_400, **yearly)  # another one, not due again yet
    pay(other, "2030-03-01", 24_000, **yearly)
    assert recurring(manager) == (1_000 + 2_000 + 200, 0)


def test_nothing_recurring_is_zero(clock, manager):
    assert recurring(manager) == (0, 0)


# --- the same rows as the list ---------------------------------------------------------------------------------------


def test_the_report_takes_the_filters_of_the_list(clock, manager, viewer, vendor, other, pay):
    one, two = make_client(name="Client A"), make_client(name="Client B")
    split = [
        {"client": str(one.pk), "service": "lms", "amount_minor": 600},
        {"client": str(one.pk), "service": "vstream", "amount_minor": 300},  # two lines of one client: counted once
        {"client": str(two.pk), "amount_minor": 100},
    ]
    pay(vendor, "2030-03-01", 1_000, allocations=split, paid_from=CARD)
    pay(vendor, "2030-02-01", 20, currency="XXX", **rated("50"), recurring=True, cycle="monthly")
    undone = pay(other, "2030-03-02", 70, allocations=[{"service": "lms", "amount_minor": 70}], paid_from=CARD)
    reverse(manager, clock, undone["id"])
    pay(other, "2030-03-03", 5, paid_from="Company card B")
    cases = {
        (): 2_005,
        ("vendor", vendor["id"]): 2_000,
        ("category", str(category("servers").pk)): 5,
        ("client", str(one.pk)): 1_000,  # the whole expense
        ("client", str(two.pk)): 1_000,
        ("service", "lms"): 1_000,
        ("recurring", "true"): 1_000,
        ("recurring", "false"): 1_005,
        ("paid_from", CARD): 1_000,
        ("paid_from", "company card a"): 0,  # the exact label
        ("paid_from", ""): 2_005,
        ("period", "this_month"): 1_005,
    }
    for case, expected in cases.items():
        query = dict([case]) if case else {}
        found = report(viewer, **query)
        rows = viewer.client.get(EXPENSES, query).json()["results"]
        listed = sum((-1 if row["kind"] == "reversal" else 1) * row["converted"]["amount_minor"] for row in rows)
        assert found["converted"]["amount_minor"] == listed == expected, case
        assert found["converted"]["rows_converted"] == len(rows), case
        for name in ("by_category_converted", "by_vendor_converted"):
            assert sum(row["amount_minor"] for row in found[name]) == expected, case
        for name in ("by_client", "by_service", "by_month"):
            assert sum(r["amount_minor"] for r in found[name] if r["currency"] == "EGP") == sum(
                r["amount_minor"] for r in found["totals"] if r["currency"] == "EGP"
            ), case
    both = report(viewer, client=str(one.pk))["by_client"]
    assert [(row["client"]["name"], row["amount_minor"]) for row in both] == [("Client A", 900), ("Client B", 100)]
    assert recurring(viewer, vendor=other["id"]) == (0, 0) and recurring(viewer, vendor=vendor["id"]) == (1_000, 0)


@pytest.mark.parametrize("path", [EXPENSES, REPORT])
@pytest.mark.parametrize(
    "query", [{"vendor": "x"}, {"service": "x"}, {"recurring": "x"}, {"paid_from": "a\0"}, {"paid_from": "a" * 61}]
)
def test_a_bad_filter_is_refused(clock, viewer, path, query):
    assert viewer.client.get(path, query).status_code == 400


def test_the_period_of_the_report_is_this_month_when_none_is_named(clock, viewer):
    assert viewer.client.get(REPORT, {"paid_from": CARD}).json()["period"]["name"] == "this_month"
