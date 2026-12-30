"""Profit and loss (docs/design/profit-and-loss.md): money received net of refunds against the ledger, per month and
service; what no service owns shown apart; every total the sum of its parts; EGP from stored rates only. "Today" is 15
December 2026, Cairo. Amounts are made up, in ``EGP`` and ``XTS``."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest
from django.utils import timezone

from expenses import ledger, profit_loss
from expenses.models import Expense, ExpenseAllocation, PartnerEntry, Vendor
from expenses.models import Partner as PartnerRow
from finance.models import FxRate, Payment, PaymentServiceTag, ServerCostMonth
from tests.finance.monthly_kit import Platform

from .conftest import category, make_client, sign_in

pytestmark = pytest.mark.django_db

PATH = "/api/finance/profit-and-loss/"
TODAY = date(2026, 12, 15)
NOW = timezone.make_aware(datetime(2026, 12, 15, 12))
KEYS = ("finance.revenue", "clients.business_metrics", "finance.expenses.view")
SERVICES = ("lms", "khatwa_ai", "vstream")


@pytest.fixture(autouse=True)
def today(monkeypatch):
    monkeypatch.setattr(profit_loss, "cairo_today", lambda now=None: TODAY)


@pytest.fixture
def reader(db, clock):
    return sign_in(clock, "pnl.reader@example.test", dict.fromkeys(KEYS, "all"))


@pytest.fixture
def books(reader):
    return Books(reader.user)


class Books:
    """Rows written straight to the database: their own services are tested elsewhere."""

    def __init__(self, user):
        self.user = user
        self.client = make_client()
        self.vendor = Vendor.objects.create(name="Vendor A", category=category(), created_by=user)

    def pay(self, day: date, amount: int, service=None, *, currency="EGP", kind="payment", **fields) -> Payment:
        # guard: unscoped-ok: test
        row = Payment.objects.create(
            client=self.client,
            kind=kind,
            method="cash",
            amount_minor=amount,
            currency=currency,
            received_on=day,
            recorded_by=self.user,
            recorded_at=NOW,
            **fields,
        )
        if service is not None:
            self.tag(row, service)
        return row

    def tag(self, row: Payment, service: str) -> None:
        number = PaymentServiceTag.objects.filter(payment=row).count() + 1  # guard: unscoped-ok: test
        # guard: unscoped-ok: test
        PaymentServiceTag.objects.create(payment=row, number=number, service=service, tagged_by=self.user)

    def spend(self, day: date, amount: int, lines=(), *, currency="EGP", rate=None, to="EGP", **fields) -> Expense:
        """``lines``: ``(service or "", amount)``; a line without a service names the client."""
        # guard: unscoped-ok: test
        row = Expense.objects.create(
            number=ledger._next_number(),
            kind=fields.pop("kind", "expense"),
            spent_on=day,
            vendor=self.vendor,
            category=category(),
            amount_minor=amount,
            currency=currency,
            fx_rate=Decimal(rate) if rate else None,
            fx_currency=to if rate else "",
            allocation_count=len(lines),
            recorded_by=self.user,
            recorded_at=NOW,
            **fields,
        )
        for service, part in lines:
            # guard: unscoped-ok: test
            ExpenseAllocation.objects.create(
                expense=row, service=service, client=None if service else self.client, amount_minor=part
            )
        return row

    def rate(self, month: date, value: str, source="XTS", target="EGP") -> None:
        FxRate.objects.create(
            month=month, from_currency=source, to_currency=target, rate=Decimal(value), entered_by=self.user
        )


def read(reader, query: str = "") -> dict:
    response = reader.get(PATH + query)
    assert response.status_code == 200, response.content
    body = response.json()
    check_sums(body)
    return body


FIGURES = ("revenue_minor", "expenses_minor", "profit_minor")


def check_parts(block: dict) -> None:
    services = block["services"]
    assert list(services) == list(SERVICES)
    for row in (block, *services.values()):
        assert row["profit_minor"] == row["revenue_minor"] - row["expenses_minor"]
    parts = {name: sum(row[name] for row in services.values()) for name in FIGURES}
    untagged, shared = block["untagged_revenue_minor"], block["shared_expenses_minor"]
    assert block["revenue_minor"] == parts["revenue_minor"] + untagged
    assert block["expenses_minor"] == parts["expenses_minor"] + shared
    assert block["profit_minor"] == parts["profit_minor"] + untagged - shared


def check_total(total: dict, months: list[dict]) -> None:
    for name in (*FIGURES, "untagged_revenue_minor", "shared_expenses_minor"):
        assert total[name] == sum(month[name] for month in months), name
    for service in SERVICES:
        for name in FIGURES:
            assert total["services"][service][name] == sum(month["services"][service][name] for month in months)


def check_sums(body: dict) -> None:
    """Every total equals the sum of its parts, in every answer these tests read."""
    held = [(month["month"], block) for month in body["by_month"] for block in month["currencies"]]
    for block in (*body["totals"], *(block for _, block in held)):
        check_parts(block)
    for total in body["totals"]:
        check_total(total, [block for _, block in held if block["currency"] == total["currency"]])
    egp = body["converted"]
    for block in (egp["total"], *egp["by_month"]):
        check_parts(block)
    check_total(egp["total"], egp["by_month"])
    assert [month["month"] for month in body["by_month"]] == [month["month"] for month in egp["by_month"]]
    assert body["months"] == [month["month"] for month in egp["by_month"]]


def figures(block: dict) -> tuple:
    return tuple(block[name] for name in FIGURES)


def month_of(body: dict, month: str) -> dict:
    (found,) = [row for row in body["converted"]["by_month"] if row["month"] == month]
    return found


# --- who -------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("missing", KEYS)
def test_each_part_s_permission_is_needed(clock, missing):
    held = {key: "all" for key in (*KEYS, "finance.view", "finance.manage") if key != missing}
    actor = sign_in(clock, "partial@example.test", held)
    for query in ("", "?period=nonsense"):  # refused before the query is read
        response = actor.get(PATH + query)
        assert (response.status_code, response.json()["code"]) == (403, "permission_denied")


def test_an_expense_manager_reads_it_as_the_ledger(clock):
    keys = ("finance.revenue", "clients.business_metrics", "finance.expenses.manage")
    read(sign_in(clock, "manager@example.test", dict.fromkeys(keys, "all")))


# --- the figures -----------------------------------------------------------------------------------------------------


def test_a_month_per_service_with_untagged_revenue_and_shared_costs_apart(reader, books):
    day = date(2026, 11, 10)
    books.pay(day, 50_000, purpose="upfront")
    books.pay(day, 7_000, purpose="revenue_share")
    books.pay(day, 9_000, "khatwa_ai")
    books.pay(day, 4_000, purpose="other")  # says no service
    books.pay(day, 1_000, "khatwa_ai", kind="refund")
    books.spend(day, 20_000, [("lms", 6_000), ("khatwa_ai", 11_000), ("", 3_000)])  # the last names a client only
    books.spend(day, 5_000)  # company-wide

    body = read(reader)

    (total,) = body["totals"]
    assert (total["currency"], total["exponent"]) == ("EGP", 2)
    assert figures(total) == (69_000, 25_000, 44_000) and total["margin_bps"] == 6_377
    assert {name: figures(row) for name, row in total["services"].items()} == {
        "lms": (57_000, 6_000, 51_000),
        "khatwa_ai": (8_000, 11_000, -3_000),
        "vstream": (0, 0, 0),
    }
    assert (total["untagged_revenue_minor"], total["shared_expenses_minor"]) == (4_000, 8_000)
    assert body["services"] == list(SERVICES)
    converted = body["converted"]
    assert {k: v for k, v in converted["total"].items() if k != "rates_missing"} == {
        k: v for k, v in total.items() if k not in ("currency", "exponent")
    }
    assert converted["revenue_rows"]["rows_converted"] == 5 and converted["expense_rows"]["rows_converted"] == 2


def test_the_newest_tag_counts_and_the_money_does_not_move(reader, books):
    row = books.pay(date(2026, 12, 1), 3_000, "vstream")
    before = read(reader)["totals"][0]
    books.tag(row, "khatwa_ai")
    after = read(reader)["totals"][0]

    assert before["services"]["vstream"]["revenue_minor"] == after["services"]["khatwa_ai"]["revenue_minor"] == 3_000
    assert after["services"]["vstream"]["revenue_minor"] == 0 and figures(before) == figures(after)


def test_reversed_rows_leave_the_month_they_were_made_in(reader, books):
    paid = books.pay(date(2026, 10, 5), 8_000, "lms", purpose="other")
    refund = books.pay(date(2026, 10, 6), 500, "lms", kind="refund")
    spent = books.spend(date(2026, 10, 7), 900, [("lms", 900)])
    kept = read(reader)
    assert figures(month_of(kept, "2026-10")) == (7_500, 900, 6_600)
    for row, amount in ((paid, 8_000), (refund, 500)):
        books.pay(TODAY, amount, kind="reversal", purpose=row.purpose, reverses=row, reason="Mistake")
    books.spend(spent.spent_on, 900, [("lms", 900)], kind="reversal", reverses=spent, reason="Mistake")

    body = read(reader)

    assert body["totals"] == [] and all(month["currencies"] == [] for month in body["by_month"])
    assert figures(body["converted"]["total"]) == (0, 0, 0)


def test_a_losing_month_is_negative_and_has_a_margin_only_over_revenue(reader, books):
    books.pay(date(2026, 9, 1), 9_500, "lms")
    books.spend(date(2026, 9, 2), 12_350)
    books.spend(date(2026, 8, 2), 700)
    books.pay(date(2026, 7, 2), 100, kind="refund")

    body = read(reader)

    assert figures(month_of(body, "2026-09")) == (9_500, 12_350, -2_850)
    assert month_of(body, "2026-09")["margin_bps"] == -3_000
    assert figures(month_of(body, "2026-08")) == (0, 700, -700) and month_of(body, "2026-08")["margin_bps"] is None
    assert month_of(body, "2026-07")["revenue_minor"] == -100 and month_of(body, "2026-07")["margin_bps"] is None


def test_partner_money_and_server_cost_never_appear(reader, books):
    books.pay(date(2026, 11, 3), 2_000, "lms")
    before = read(reader, "?period=lifetime")
    partner = PartnerRow.objects.create(name="Partner A", created_by=books.user)
    for kind in ("contribution", "loan", "loan_repayment"):
        PartnerEntry.objects.create(
            partner=partner,
            kind=kind,
            happened_on=date(2026, 11, 4),
            amount_minor=1_111,
            currency="EGP",
            recorded_by=books.user,
            recorded_at=NOW,
        )
    platform = Platform(contract_start=None)
    ServerCostMonth.objects.create(
        server=platform.server,
        client=platform.client,
        month=date(2026, 11, 1),
        amount_minor=2_222,
        currency="EGP",
        days_counted=30,
    )
    assert read(reader, "?period=lifetime") == before


# --- the period ------------------------------------------------------------------------------------------------------


def test_the_default_is_six_months_and_the_running_one_is_not_complete(reader, books):
    books.pay(date(2026, 6, 30), 1, "lms")
    books.pay(date(2026, 7, 1), 10, "lms")

    body = read(reader)

    assert body["period"] == {"name": "custom", "from": "2026-07-01", "to": "2026-12-15"}
    assert body["months"] == [f"2026-{month:02}" for month in range(7, 13)] and body["series_truncated"] is False
    assert [month["complete"] for month in body["by_month"]] == [True] * 5 + [False]
    assert [month["complete"] for month in body["converted"]["by_month"]] == [True] * 5 + [False]
    assert body["totals"][0]["revenue_minor"] == 10


def test_periods_lifetime_and_a_month_cut_by_a_custom_range(reader, books):
    books.spend(date(2025, 11, 20), 40)
    books.pay(date(2026, 2, 28), 10, "lms")

    lifetime = read(reader, "?period=lifetime")
    assert lifetime["period"] == {"name": "lifetime", "from": "2025-11-20", "to": "2026-12-15"}
    assert len(lifetime["months"]) == 14 and lifetime["by_month"][0]["complete"] is True
    assert figures(lifetime["totals"][0]) == (10, 40, -30)

    cut = read(reader, "?period=custom&from=2026-02-28&to=2026-03-31")
    assert [month["complete"] for month in cut["by_month"]] == [False, True]
    assert figures(cut["totals"][0]) == (10, 0, 10)
    assert reader.get(PATH + "?period=six").status_code == 400


def test_an_empty_panel_answers_zeros(reader):
    body = read(reader, "?period=lifetime")
    assert body["months"] == ["2026-12"] and body["totals"] == []
    assert figures(body["converted"]["total"]) == (0, 0, 0) and body["converted"]["total"]["margin_bps"] is None


# --- currencies ------------------------------------------------------------------------------------------------------


def test_currencies_stay_apart_and_egp_uses_stored_rates_only(reader, books):
    november, day = date(2026, 11, 1), date(2026, 11, 9)
    books.rate(november, "40")
    books.rate(november, "50.5")  # the newest of the month
    books.rate(date(2026, 10, 1), "0.02", source="EGP", target="XTS")  # the other way: never inverted
    books.pay(day, 1_000, "khatwa_ai", currency="XTS")
    books.pay(date(2026, 10, 9), 300, "khatwa_ai", currency="XTS")  # no rate that month
    books.pay(date(2026, 10, 9), 100, "khatwa_ai", currency="XTS", kind="refund")
    books.spend(day, 200, [("khatwa_ai", 200)], currency="XTS", rate="48")
    books.spend(day, 70, currency="XTS")  # the month's rate is not an expense's own rate
    books.spend(day, 30, currency="XTS", rate="2", to="XXX")  # a rate to another currency
    books.pay(day, 5_000, "lms")

    body = read(reader)

    totals = {row["currency"]: row for row in body["totals"]}
    assert figures(totals["EGP"]) == (5_000, 0, 5_000) and figures(totals["XTS"]) == (1_200, 300, 900)
    egp = body["converted"]
    assert egp["basis"] == {"revenue": "own_rate_else_newest_of_the_month", "expenses": "stored_rate_on_payment_day"}
    assert figures(egp["total"]) == (55_500, 9_600, 45_900)
    assert figures(egp["total"]["services"]["khatwa_ai"]) == (50_500, 9_600, 40_900)
    assert egp["revenue_rows"] == {
        "rows_converted": 2,
        "rows_without_rate": 2,
        "totals_without_rate": [{"month": "2026-10", "rows": 2, "currency": "XTS", "amount_minor": 200, "exponent": 2}],
        "rows_with_own_rate": 0,
    }
    assert egp["expense_rows"] == {
        "rows_converted": 1,
        "rows_without_rate": 2,
        "totals_without_rate": [{"month": "2026-11", "rows": 2, "currency": "XTS", "amount_minor": 100, "exponent": 2}],
    }
    assert egp["total"]["rates_missing"] is True
    assert [m["month"] for m in egp["by_month"] if m["rates_missing"]] == ["2026-10", "2026-11"]


def test_a_split_expense_adds_up_to_its_own_rounded_amount(reader, books):
    # 3 x 0.5 = 1.5, rounded once to 2; line by line it would be 1 + 1 + 1 = 3
    books.spend(date(2026, 11, 9), 3, [("lms", 1), ("vstream", 1), ("", 1)], currency="XTS", rate="0.5")

    total = read(reader)["converted"]["total"]

    assert total["expenses_minor"] == 2
    parts = [total["services"][name]["expenses_minor"] for name in SERVICES]
    assert sum(parts) + total["shared_expenses_minor"] == 2 and min(parts) >= 0


def test_a_rate_converts_between_minor_units(reader, books):
    books.rate(date(2026, 11, 1), "0.33")
    books.pay(date(2026, 11, 2), 500, "lms", currency="JPY")  # no decimals: 500 JPY = 165.00 EGP
    assert read(reader)["converted"]["total"]["revenue_minor"] == 0  # the rate held is for XTS
    books.rate(date(2026, 11, 1), "0.33", source="JPY")
    assert read(reader)["converted"]["total"]["revenue_minor"] == 16_500


# --- what to know before reading it ----------------------------------------------------------------------------------


def test_the_answer_says_what_its_figures_are_and_what_is_missing(reader, books):
    books.pay(date(2026, 10, 5), 5_000, "khatwa_ai")
    books.pay(date(2026, 11, 5), 5_000, "khatwa_ai")
    books.pay(date(2026, 11, 5), 900, "lms")
    books.pay(date(2026, 11, 6), 100)
    books.spend(date(2026, 11, 7), 40, [("khatwa_ai", 40)], currency="XTS")  # recorded, though it has no rate
    books.spend(date(2026, 11, 7), 30)  # company-wide: no service's own cost

    body = read(reader)

    assert body["figures_from"] == {"revenue": "money_received", "expenses": "recorded_expenses"}
    lms, untagged = {"code": "no_expenses_recorded", "service": "lms"}, {"code": "untagged_revenue"}
    assert body["notes"] == [lms, untagged]  # khatwa_ai has an expense in the period
    assert month_of(body, "2026-11")["notes"] == [lms, untagged]
    assert month_of(body, "2026-10")["notes"] == [{"code": "no_expenses_recorded", "service": "khatwa_ai"}]
    assert month_of(body, "2026-09")["notes"] == []


def test_a_service_with_only_refunds_or_costs_needs_no_note(reader, books):
    books.pay(date(2026, 11, 5), 100, "lms", kind="refund")
    books.spend(date(2026, 11, 7), 30, [("vstream", 30)])
    assert read(reader)["notes"] == []


def test_a_payment_is_converted_by_its_own_rate_and_else_by_the_one_of_its_month(books, reader):
    december = date(2026, 12, 3)
    books.pay(december, 1_000, "lms", currency="XTS", fx_rate=Decimal("99"))
    books.pay(december, 100, "lms", currency="XTS", kind="refund", fx_rate=Decimal("90"))
    without = read(reader)["converted"]  # the month has no rate, and none is missing
    assert without["total"]["revenue_minor"] == 99_000 - 9_000 and without["total"]["rates_missing"] is False
    assert without["revenue_rows"] == {
        "rows_converted": 2,
        "rows_without_rate": 0,
        "totals_without_rate": [],
        "rows_with_own_rate": 2,
    }

    books.pay(december, 10, "lms", currency="XTS")
    mixed = read(reader)["converted"]
    assert mixed["total"]["revenue_minor"] == 90_000 and mixed["total"]["rates_missing"] is True
    assert (mixed["revenue_rows"]["rows_with_own_rate"], mixed["revenue_rows"]["rows_without_rate"]) == (2, 1)

    books.rate(date(2026, 12, 1), "2")  # for the third row only
    books.pay(december, 7, "lms")  # EGP: converted, by no rate
    converted = read(reader)["converted"]
    assert converted["total"]["revenue_minor"] == 90_000 + 20 + 7 and converted["total"]["rates_missing"] is False
    rows = converted["revenue_rows"]
    assert (rows["rows_converted"], rows["rows_with_own_rate"], rows["rows_without_rate"]) == (4, 2, 0)


def test_payments_with_their_own_rates_are_rounded_one_by_one(books, reader):
    for _ in range(3):
        books.pay(date(2026, 12, 3), 1, "lms", currency="XTS", fx_rate=Decimal("0.5"))  # 3, not round(1.5) = 2
    assert read(reader)["converted"]["total"]["revenue_minor"] == 3
