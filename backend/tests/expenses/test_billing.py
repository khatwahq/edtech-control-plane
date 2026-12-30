"""How a vendor bills: the due date and its combinations (service and database), the owner, the computed next due date,
newest expense and estimate, and the two cards. Amounts are made up, in ``XXX`` and ``XTS``."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from django.db import IntegrityError, transaction

from expenses import billing
from expenses.models import Expense, Vendor
from tests.currencies import offer

from .conftest import VENDORS, add_vendor, category, events, sign_in, write

pytestmark = pytest.mark.django_db

EXPENSES = "/api/finance/expenses/"
DUE = f"{VENDORS}due/"
OWNERS = "/api/finance/vendor-owners/"
TODAY = date(2030, 1, 20)


@pytest.fixture(autouse=True)
def today(monkeypatch):
    for module in ("billing", "views", "ledger"):
        monkeypatch.setattr(f"expenses.{module}.cairo_today", lambda: TODAY)


def spend(actor, clock, vendor, day: str, amount: int = 5_000, currency: str = "XXX", **extra) -> dict:
    body = {"spent_on": day, "vendor": vendor["id"], "amount_minor": amount, "currency": currency, **extra}
    response = write(actor, clock, "post", EXPENSES, {**body, "category": str(category().pk)})
    assert response.status_code == 201, response.content
    return response.json()


def read(actor, vendor) -> dict:
    return actor.send("get", f"{VENDORS}{vendor['id']}/").json()


# --- the rule, without the API --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "day", "month", "paid", "today", "expected"),
    [
        ("subscription", 5, None, None, "2030-01-05", "2030-01-05"),  # due today counts
        ("subscription", 5, None, None, "2030-01-06", "2030-02-05"),
        ("subscription", 5, None, None, "2030-12-06", "2031-01-05"),
        ("subscription", 31, None, None, "2030-02-01", "2030-02-28"),  # no such day: the month's last
        ("subscription", 31, None, None, "2032-02-01", "2032-02-29"),
        ("subscription", 31, None, "2030-02-28", "2030-02-28", "2030-03-31"),  # back to the 31st
        ("subscription", 28, None, "2030-01-20", "2030-01-20", "2030-02-28"),  # paid early: moves on
        ("subscription", 28, None, "2030-01-14", "2030-01-20", "2030-02-28"),  # 14 days early, the first day it can
        ("subscription", 28, None, "2030-01-13", "2030-01-20", "2030-01-28"),  # a late payment of December's
        ("subscription", 2, None, "2030-01-25", "2030-01-26", "2030-03-02"),  # paid in the month before
        ("postpaid", 22, None, "2030-01-22", "2030-01-22", "2030-02-22"),
        ("yearly", 8, 12, None, "2030-01-20", "2030-12-08"),
        ("yearly", 8, 12, "2030-12-01", "2030-12-02", "2031-12-08"),
        ("yearly", 8, 12, "2030-10-08", "2030-12-02", "2030-12-08"),  # 61 days early: not this renewal
        ("yearly", 29, 2, None, "2030-01-20", "2030-02-28"),
        ("yearly", 29, 2, "2030-02-28", "2030-03-01", "2031-02-28"),
        ("yearly", 5, 1, None, "2030-01-20", "2031-01-05"),
        ("prepaid", None, None, "2030-01-20", "2030-01-20", None),
        ("subscription", None, None, None, "2030-01-20", None),
        ("", None, None, None, "2030-01-20", None),
    ],
)
def test_next_due(kind, day, month, paid, today, expected):
    vendor = Vendor(name="V", billing=kind, due_day=day, due_month=month)
    found = billing.next_due(vendor, date.fromisoformat(paid) if paid else None, date.fromisoformat(today))
    assert found == (date.fromisoformat(expected) if expected else None)


# due days with a missing one in some month, leap days, and a year's renewal close to either end of the year
MONTHLY = [(kind, day, None) for kind in ("subscription", "postpaid") for day in (1, 14, 15, 28, 29, 30, 31)]
YEARLY = [("yearly", day, month) for day, month in ((1, 1), (28, 2), (29, 2), (1, 3), (31, 8), (8, 12), (31, 12))]


def after(vendor: Vendor, last_paid: date | None, chosen: date, today: date) -> tuple[date, date]:
    """The due date once an expense of ``chosen`` is recorded: as the page says it before, as ``next_due`` after."""
    data = billing.due_data(vendor, Expense(spent_on=last_paid) if last_paid else None, today)
    said = data["following_due"] if chosen >= data["cycle_starts"] else data["next_due"]
    return said, billing.next_due(vendor, max(last_paid or chosen, chosen), today)


@pytest.fixture
def light(monkeypatch):
    monkeypatch.setattr(billing, "_money", lambda row: {})  # these rows are a day only


@pytest.mark.parametrize(("kind", "day", "month"), MONTHLY + YEARLY)
def test_the_two_days_tell_the_due_date_after_an_expense(light, kind, day, month):
    vendor = Vendor(name="V", billing=kind, due_day=day, due_month=month)
    # read today, for every day of the past year: an expense's day is never after today
    for text in ("2031-12-31", "2032-01-01", "2032-01-31", "2032-02-15", "2032-02-28", "2032-02-29", "2032-03-01"):
        today = date.fromisoformat(text)
        for paid in (None, today, today - timedelta(days=20), today - timedelta(days=400)):
            for back in range(367):
                chosen = today - timedelta(days=back)
                said, real = after(vendor, paid, chosen, today)
                assert said == real, (today, paid, chosen)
    # every day of 26 months as today, the leap day among them: a day to come is read on that day
    for ahead in range(790):
        today = date(2031, 1, 1) + timedelta(days=ahead)
        for paid in (None, today - timedelta(days=1), today - timedelta(days=30)):
            for chosen in (today, today - timedelta(days=13), today - timedelta(days=14), today - timedelta(days=60)):
                said, real = after(vendor, paid, chosen, today)
                assert said == real, (today, paid, chosen)


# --- the fields ------------------------------------------------------------------------------------------------------


def test_the_fields_are_written_read_and_audited_by_name_only(clock, manager, viewer):
    owner = sign_in(clock, "responsible@example.test")
    made = add_vendor(manager, clock, billing="yearly", due_day=8, due_month=12, owner=str(owner.user.pk))
    shown = {"id": str(owner.user.pk), "name": owner.user.name}
    assert (made["billing"], made["due_day"], made["due_month"], made["owner"]) == ("yearly", 8, 12, shown)
    assert (made["next_due"], made["last_expense"], made["expected_amount"]) == ("2030-12-08", None, None)
    assert read(viewer, made) == made
    path = f"{VENDORS}{made['id']}/"
    # what the new billing has no place for is cleared; the rest stays
    monthly = write(manager, clock, "patch", path, {"billing": "subscription", "version": 1}).json()
    assert (monthly["due_day"], monthly["due_month"], monthly["next_due"]) == (8, None, "2030-02-08")
    wallet = write(manager, clock, "patch", path, {"billing": "prepaid", "owner": None, "version": 2}).json()
    assert (wallet["due_day"], wallet["owner"], wallet["next_due"]) == (None, None, None)
    unsaid = write(manager, clock, "patch", path, {"billing": "", "version": 3}).json()
    assert unsaid["billing"] is None
    saved = [event.details for event in events("finance.vendor_saved")]
    assert saved[1]["fields"] == ["billing", "due_month"] and saved[2]["fields"] == ["billing", "due_day", "owner"]
    assert owner.user.name not in str(saved) and "prepaid" not in str(saved)


def test_a_vendor_without_the_new_fields_says_nothing_about_them(clock, manager):
    made = add_vendor(manager, clock)
    assert [made[key] for key in ("billing", "due_day", "due_month", "owner", "next_due", "last_expense")] == [None] * 6


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ({"billing": "weekly"}, "invalid"),
        ({"billing": "subscription", "due_day": 32}, "invalid"),
        ({"billing": "subscription", "due_day": 0}, "invalid"),
        ({"billing": "subscription", "due_day": "5"}, "invalid"),
        ({"billing": "subscription", "due_day": 5, "due_month": 1}, "due_month_not_used"),
        ({"billing": "prepaid", "due_day": 5}, "due_day_not_used"),
        ({"due_day": 5}, "due_day_not_used"),
        ({"billing": "yearly", "due_day": 5}, "incomplete_due_date"),
        ({"billing": "yearly", "due_month": 5}, "incomplete_due_date"),
        ({"owner": "00000000-0000-4000-8000-000000000042"}, "invalid_owner"),
        ({"next_due": "2030-01-01"}, "invalid"),
    ],
)
def test_refused_combinations(clock, manager, body, expected):
    response = write(manager, clock, "post", VENDORS, {"name": "V", **body})
    assert response.status_code == 400 and response.json()["code"] == expected, response.content


@pytest.mark.parametrize(
    "fields",
    [
        {"billing": "weekly"},
        {"billing": "", "due_day": 5},
        {"billing": "prepaid", "due_day": 5},
        {"billing": "subscription", "due_day": 32},
        {"billing": "postpaid", "due_day": 5, "due_month": 5},
        {"billing": "yearly", "due_day": 5},
        {"billing": "yearly", "due_month": 5},
        {"billing": "yearly", "due_day": 5, "due_month": 13},
    ],
)
def test_the_database_refuses_them_too(clock, manager, fields):
    with pytest.raises(IntegrityError), transaction.atomic():
        Vendor.objects.create(name="V", created_by=manager.user, **fields)  # guard: unscoped-ok: test


def test_an_owner_is_active_when_set_and_kept_when_deactivated_later(clock, manager, viewer):
    owner = sign_in(clock, "responsible@example.test")
    names = manager.send("get", OWNERS).json()["results"]
    assert {"id": str(owner.user.pk), "name": owner.user.name} in names and set(names[0]) == {"id", "name"}
    assert viewer.send("get", OWNERS).status_code == 403
    made = add_vendor(manager, clock, owner=str(owner.user.pk))
    owner.user.is_active = False
    owner.user.save(update_fields=["is_active"])
    again = {"owner": str(owner.user.pk), "note": "x", "version": 1}
    kept = write(manager, clock, "patch", f"{VENDORS}{made['id']}/", again)
    assert kept.status_code == 200 and kept.json()["owner"]["id"] == str(owner.user.pk)
    refused = write(manager, clock, "post", VENDORS, {"name": "W", "owner": str(owner.user.pk)})
    assert refused.json()["code"] == "invalid_owner"
    assert str(owner.user.pk) not in [row["id"] for row in manager.send("get", OWNERS).json()["results"]]


# --- what is computed ------------------------------------------------------------------------------------------------


def test_the_newest_expense_that_counts_moves_the_due_date_and_gives_the_estimate(clock, manager):
    made = add_vendor(manager, clock, billing="subscription", due_day=28)
    older = spend(manager, clock, made, "2029-12-28", 4_000)
    assert read(manager, made)["next_due"] == "2030-01-28"
    newer = spend(manager, clock, made, "2030-01-19", 7_000, "XTS")
    row = read(manager, made)
    assert row["next_due"] == "2030-02-28"
    assert (row["cycle_starts"], row["following_due"]) == ("2030-02-14", "2030-03-28")
    money = {"amount_minor": 7_000, "currency": "XTS", "exponent": 2}
    assert row["last_expense"] == {"id": newer["id"], "spent_on": "2030-01-19", **money}
    assert row["expected_amount"] == {**money, "estimated_from": "last_expense"}
    write(manager, clock, "post", f"{EXPENSES}{newer['id']}/reverse/", {"reason": "Entered twice"})
    row = read(manager, made)
    assert row["next_due"] == "2030-01-28" and row["last_expense"]["id"] == older["id"]


def test_no_estimate_for_what_varies_and_no_due_date_once_switched_off(clock, manager):
    card = add_vendor(manager, clock, "Card", billing="postpaid", due_day=22)
    spend(manager, clock, card, "2029-12-22")
    row = read(manager, card)
    assert row["next_due"] == "2030-01-22" and row["last_expense"] and row["expected_amount"] is None
    write(manager, clock, "patch", f"{VENDORS}{card['id']}/", {"active": False, "version": 1})
    row = read(manager, card)
    assert row["next_due"] is row["cycle_starts"] is row["following_due"] is None
    assert manager.send("get", DUE).json()["next_one"] is None


def test_the_list_and_the_cards_ask_no_query_per_vendor(clock, manager, django_assert_max_num_queries):
    def queries(path) -> int:
        with django_assert_max_num_queries(100) as seen:
            assert manager.send("get", path).status_code == 200
        return len(seen.captured_queries)

    owner = str(manager.user.pk)
    for index in range(2):
        made = add_vendor(manager, clock, f"V{index}", billing="subscription", due_day=5, owner=owner)
        spend(manager, clock, made, "2030-01-05")
    queries(VENDORS)  # the first read of a session may do more
    before = queries(VENDORS), queries(DUE)
    for index in range(2, 6):
        made = add_vendor(manager, clock, f"V{index}", billing="subscription", due_day=5, owner=owner)
        spend(manager, clock, made, "2030-01-05")
    assert (queries(VENDORS), queries(DUE)) == before


def test_the_cards_count_subscriptions_and_never_add_two_currencies(clock, manager, viewer):
    def vendor(name, kind, day, spent, amount=0, currency="XXX", **extra):
        made = add_vendor(manager, clock, name, billing=kind, due_day=day, **extra)
        if spent:
            spend(manager, clock, made, spent, amount, currency)
        return made

    assert viewer.send("get", DUE).json() == {
        "today": "2030-01-20",
        "subscriptions_due": {
            "until": "2030-02-20", "count": 0, "vendors": [], "expected": [],
            "converted": {"amount_minor": 0, "currency": "EGP", "exponent": 2, "without_rate": 0},
            "without_estimate": 0,
        },
        "next_one": None,
    }  # fmt: skip
    vendor("A", "subscription", 5, "2030-01-05", 100)
    vendor("B", "subscription", 9, "2030-01-09", 30)
    vendor("C", "subscription", 20, "2029-12-20", 7, "XTS")  # today, not paid
    vendor("D", "subscription", 20, None)  # nothing to estimate from
    vendor("E", "subscription", 21, "2030-01-19", 999)  # paid early: due 21 February, after the last day
    vendor("F", "postpaid", 22, "2029-12-22", 999)
    vendor("G", "yearly", 1, None, due_month=2)
    vendor("H", "prepaid", None, "2030-01-01", 999)
    found = viewer.send("get", DUE).json()
    due = found["subscriptions_due"]
    assert [(row["name"], row["next_due"]) for row in due["vendors"]] == [
        ("C", "2030-01-20"),
        ("D", "2030-01-20"),
        ("A", "2030-02-05"),
        ("B", "2030-02-09"),
    ]
    assert (due["until"], due["count"], due["without_estimate"]) == ("2030-02-20", 4, 1)
    assert due["expected"] == [
        {"amount_minor": 7, "currency": "XTS", "exponent": 2},
        {"amount_minor": 130, "currency": "XXX", "exponent": 2},
    ]
    first = found["next_one"]
    assert (first["vendor"]["name"], first["billing"], first["next_due"]) == ("C", "subscription", "2030-01-20")
    assert first["expected_amount"]["amount_minor"] == 7
    assert sign_in(clock, "outsider@example.test", {"finance.view": "all"}).send("get", DUE).status_code == 403


def test_the_cards_give_the_expected_amounts_in_egp_by_the_rate_of_their_own_expense(clock, manager):
    def vendor(name, day, amount, currency, rate=None, to="EGP"):
        made = add_vendor(manager, clock, name, billing="subscription", due_day=int(day[-2:]))
        rated = {"fx_rate": rate, "fx_currency": to} if rate else {}
        return made, spend(manager, clock, made, day, amount, currency, **rated)

    def egp(amount: int) -> dict:
        return {"amount_minor": amount, "currency": "EGP", "exponent": 2}

    first, _ = vendor("A", "2030-01-02", 1, "XXX", "0.5")  # 0.5 rounds up, on its own
    vendor("B", "2030-01-03", 1, "XXX", "0.5")
    vendor("C", "2030-01-04", 1_000, "EGP", "0.5", "XTS")  # EGP counts as it is
    offer("JPY")  # the panel's own list never takes it: an amount an older row may hold
    vendor("D", "2030-01-05", 1_000, "JPY", "0.3215")  # a currency without decimals
    vendor("E", "2030-01-06", 700, "XXX")  # no rate
    vendor("F", "2030-01-07", 900, "XXX", "3", "XTS")  # a rate, not to EGP
    add_vendor(manager, clock, "G", billing="subscription", due_day=8)  # no estimate: not a missing rate
    found = manager.send("get", DUE).json()
    due = found["subscriptions_due"]
    assert due["converted"] == {**egp(1 + 1 + 1_000 + 32_150), "without_rate": 2}
    assert (due["count"], due["without_estimate"]) == (7, 1)
    assert {row["currency"]: row["amount_minor"] for row in due["expected"]} == {
        "EGP": 1_000,
        "JPY": 1_000,
        "XXX": 1_602,
    }
    assert (found["next_one"]["vendor"]["name"], found["next_one"]["converted"]) == ("A", egp(1))

    # the newest expense that counts has no rate: none is borrowed from an older one
    spend(manager, clock, first, "2030-01-03", 5, "XXX")
    found = manager.send("get", DUE).json()
    assert found["next_one"]["converted"] is None and found["subscriptions_due"]["converted"]["without_rate"] == 3


def test_the_next_one_without_an_estimate_has_nothing_in_egp(clock, manager):
    card = add_vendor(manager, clock, billing="postpaid", due_day=22)
    spend(manager, clock, card, "2029-12-22", 100, "EGP")
    found = manager.send("get", DUE).json()["next_one"]
    assert found["expected_amount"] is None and found["converted"] is None


def test_nothing_computed_is_stored():
    names = {field.name for model in (Vendor, Expense) for field in model._meta.get_fields()}
    assert not names & {"next_due", "last_expense", "expected_amount"}
