"""``GET /api/finance/overview/`` and ``/api/finance/revenue-share/`` (``finance.share_overview``). "Today" is 10
February 2027 (Cairo); neutral names and made-up amounts in ``XXX`` and ``XTS``, each expected figure worked out by
hand."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from finance import share_overview, share_overview_views
from finance.models import ContractVersion, CreditNote, Invoice, InvoiceLine, SalesTotalsReport
from tests.fleet.conftest import make_client

from .conftest import sign_in
from .monthly_kit import Platform, trusting_user
from .test_hub_money import ALL, contract, pay
from .test_per_order import FIXED, hold
from .test_sales_intake import event
from .test_sales_totals import NO_CHECKS, currency

pytestmark = pytest.mark.django_db

OVERVIEW = "/api/finance/overview/"
REVENUE = "/api/finance/revenue-share/"
TODAY = date(2027, 2, 10)
FEB, JAN = date(2027, 2, 1), date(2027, 1, 1)
EIGHT = {"model": "percent", "rate_bp": 800}


@pytest.fixture(autouse=True)
def today(monkeypatch):
    cache.clear()
    holder = {"day": TODAY}
    for module in (share_overview, share_overview_views):
        monkeypatch.setattr(module, "cairo_today", lambda now=None: holder["day"])
    return holder


@pytest.fixture
def business(db, clock):
    return sign_in(clock, "share.business@example.test", ALL)


def get(actor, path: str, **params) -> dict:
    response = actor.client.get(path, params)
    assert response.status_code == 200, response.content
    return response.json()


def seller(name: str, terms: dict | None = EIGHT, **version) -> Platform:
    """A client that sells, with a contract from 2020 unless ``version`` says otherwise."""
    platform = Platform(contract_start=None, name=name)
    platform.key = platform.trust()
    if terms is not None:
        contract(platform.client, version, terms=terms)
    return platform


def signed(platform, period: date, *rows: dict, seq: int = 0, at: datetime | None = None) -> None:
    """The month's signed totals, as said (whatever the events held are)."""
    at = at or datetime(period.year, period.month, 9, tzinfo=UTC)
    # guard: unscoped-ok: test
    SalesTotalsReport.objects.create(
        client=platform.client,
        server=platform.server,
        signer=platform.key,
        stream="stream-of-this-agent-000",
        period=period,
        generated_at=at,
        through_seq=seq,
        currencies=list(rows),
        checks=NO_CHECKS,
        payload=b"{}",
        payload_sha256="0" * 64,
        signature=b"\0" * 64,
        received_at=at,
    )


def sale(seq: int, amount: int, day: str = "2027-02-03", **changes) -> dict:
    return event(seq, amount_minor=amount, occurred_at=f"{day}T09:00:00+00:00", **changes)


CLOSED = datetime(2027, 2, 1, 6, tzinfo=UTC)  # after January ended in Cairo


def billed(platform, period: date, *amounts: tuple[int, dict], notes=(), status="issued", number="INV-2027-0001"):
    """An issued (or draft) contract invoice with these commission lines, straight in the database."""
    # guard: unscoped-ok: test
    version = ContractVersion.objects.filter(contract__client=platform.client).order_by("-version").first()
    total = 5_000 + sum(amount for amount, _ in amounts)
    # guard: unscoped-ok: test
    invoice = Invoice.objects.create(
        client=platform.client,
        contract_version=version,
        period=period,
        period_start=period,
        period_end=period,
        currency=version.currency,
        subtotal_minor=total,
        total_minor=total,
        commission_notes=list(notes),
        built_at=timezone.now(),
    )
    kinds = [("base_fee", 5_000, {}), *(("commission", amount, basis) for amount, basis in amounts)]
    for position, (kind, amount, basis) in enumerate(kinds, start=1):
        # guard: unscoped-ok: test
        InvoiceLine.objects.create(
            invoice=invoice, position=position, kind=kind, description=kind, amount_minor=amount, basis=basis
        )
    if status != "draft":
        invoice.status, invoice.number = "issued", number
        invoice.issued_on = invoice.due_on = date(2027, 2, 3)
        invoice.issued_at, invoice.issued_by = timezone.now(), trusting_user()
        invoice.payment_terms_days = 0
        invoice.snapshot, invoice.snapshot_sha256 = "{}", "0" * 64
        invoice.save()
    if status == "void":
        invoice.status, invoice.voided_at, invoice.voided_by = "void", timezone.now(), trusting_user()
        invoice.void_reason, invoice.void_reason_code = "Wrong", "other"
        invoice.save()
    return invoice


def basis(base: int, rate: int, **more) -> dict:
    return {"model": "percent", "base_minor": base, "rate_bp": rate, **more}


def named(answer: dict, name: str) -> dict:
    return next(row for row in answer["results"] if row["client"]["name"] == name)


def point(answer: dict, month: str, code: str = "XXX") -> dict:
    # guard: not-a-secret: an ISO 4217 currency code
    series = next(row for row in answer["series"] if row["currency"] == code)
    return next(row for row in series["points"] if row["month"] == month)


# --- collected -------------------------------------------------------------------------------------------------------


def test_collected_is_net_and_compared_with_the_same_days(business):
    one, two = make_client(), make_client()
    pay(one, 10_000, on=date(2027, 2, 1))
    pay(two, 5_000, on=date(2027, 2, 10), purpose=None)
    pay(one, 2_000, "refund", on=date(2027, 2, 5), purpose="other")
    mistake = pay(one, 9_000, on=date(2027, 2, 4))
    pay(one, 9_000, "reversal", reverses=mistake, on=date(2027, 2, 6))
    pay(one, 7_000, on=date(2027, 1, 1))
    pay(one, 2_000, on=date(2027, 1, 10))
    pay(one, 50_000, on=date(2027, 1, 11))  # after the same days
    late = pay(one, 800, on=date(2027, 1, 5))
    pay(one, 800, "reversal", reverses=late, on=date(2027, 2, 6))  # January's mistake: it leaves January
    pay(two, 300, code="XTS", on=date(2027, 2, 2))
    pay(two, 400, code="XUA", on=date(2027, 1, 2))

    assert get(business, OVERVIEW)["collected"] == {
        "month": "2027-02",
        "from": "2027-02-01",
        "to": "2027-02-10",
        "compared_with": {
            "basis": "same_days",
            "month": "2027-01",
            "from": "2027-01-01",
            "to": "2027-01-10",
            "whole_month": False,
        },
        "currencies": [
            {"currency": "XTS", "exponent": 2, "amount_minor": 300, "previous_minor": 0, "change_bp": None},
            {"currency": "XUA", "exponent": 2, "amount_minor": 0, "previous_minor": 400, "change_bp": -10_000},
            # 10 000 + 5 000 - 2 000 against 7 000 + 2 000: + 4 000 / 9 000 = 44.44 %
            {"currency": "XXX", "exponent": 2, "amount_minor": 13_000, "previous_minor": 9_000, "change_bp": 4_444},
        ],
    }


def test_a_shorter_previous_month_is_taken_whole(business, today):
    today["day"] = date(2027, 3, 30)
    pay(make_client(), 100, on=date(2027, 2, 28))

    found = get(business, OVERVIEW)["collected"]

    assert (found["compared_with"]["to"], found["compared_with"]["whole_month"]) == ("2027-02-28", True)
    assert found["currencies"][0]["previous_minor"] == 100


@pytest.mark.parametrize(
    ("now", "then", "expected"),
    [(100, 0, None), (100, -5, None), (3, 8, -6_250), (0, 7, -10_000), (-7, 7, -20_000), (20_001, 20_000, 1)],
)
def test_the_change_in_basis_points(now, then, expected):
    assert share_overview.change_bp(now, then) == expected


# --- the share this month --------------------------------------------------------------------------------------------


def test_the_card_sums_the_shares_and_says_the_rate_when_one_fits_all(business):
    one, two = seller("One"), seller("Two")
    hold(one, sale(1, 10_000), sale(2, 20_000))
    signed(one, FEB, currency(paid=(2, 30_000)), seq=2)  # 8 % = 2 400
    signed(two, FEB, currency(paid=(1, 12_555)), seq=0)  # 8 % = 1 004.4

    card = get(business, OVERVIEW)["revenue_share"]

    assert card == {
        "amounts": "shown",
        "month": "2027-02",
        "clients": {"total": 2, "reconciled": 1, "needs_review": 1, "pending": 0, "not_reported": 0},
        "currencies": [
            {
                "currency": "XXX",
                "exponent": 2,
                "sales_paid_minor": 42_555,
                "sales_reversed_minor": 0,
                "sales_left_out": 0,
                "share_minor": 3_404,
                "source": "estimated",
                "billed_minor": None,
                "estimated_minor": 3_404,
                "base_minor": 42_555,
                "rate_bp": 800,
                "incomplete_clients": 0,
            }
        ],
    }


@pytest.mark.parametrize(
    ("terms", "share", "base"),
    [
        ({"model": "percent", "rate_bp": 1_000}, 900, 9_000),  # another rate
        ({"model": "hybrid", "rate_bp": 800, "minimum_minor": 5_000}, 5_000, 9_000),  # the minimum, not the rate
        ({"model": "percent", "rate_bp": 800, "cap_minor": 100}, 100, 9_000),  # the cap, not the rate
        ({"model": "flat", "minimum_minor": 650}, 650, 0),  # no base at all
    ],
)
def test_no_rate_is_given_when_one_does_not_explain_the_whole(business, terms, share, base):
    one, two = seller("One"), seller("Two", terms)
    signed(one, FEB, currency(paid=(1, 10_000)))
    signed(two, FEB, currency(paid=(1, 9_000)))

    (total,) = get(business, OVERVIEW)["revenue_share"]["currencies"]

    assert (total["share_minor"], total["base_minor"], total["rate_bp"]) == (800 + share, 10_000 + base, None)


def test_a_share_nobody_can_work_out_is_counted_not_zero(business):
    seller("Silent")
    (total,) = get(business, OVERVIEW)["revenue_share"]["currencies"]
    assert (total["share_minor"], total["source"], total["incomplete_clients"]) == (None, None, 1)


def test_currencies_are_never_added(business):
    one, two = seller("One"), seller("Two", {**EIGHT, "currency": "XTS"}, currency="XTS")
    signed(one, FEB, currency(paid=(1, 10_000)))
    signed(two, FEB, currency(paid=(1, 5_000), code="XTS"))

    rows = get(business, OVERVIEW)["revenue_share"]["currencies"]

    assert [(row["currency"], row["share_minor"]) for row in rows] == [("XTS", 400), ("XXX", 800)]


def test_a_platform_counting_in_another_unit_is_left_out_of_the_sales(business):
    one, two = seller("One"), seller("Two", None)
    signed(one, FEB, currency(paid=(1, 10_000)))
    signed(two, FEB, currency(paid=(1, 70_000), exponent=3))

    (total,) = get(business, OVERVIEW)["revenue_share"]["currencies"]

    assert (total["sales_paid_minor"], total["sales_left_out"]) == (10_000, 1)


# --- the Revenue tab -------------------------------------------------------------------------------------------------


def test_each_client_says_its_sales_share_and_reconciliation(business):
    good, bad, behind = seller("Good"), seller("Bad"), seller("Behind")
    seller("Silent")
    seller("No share", None)  # neither terms nor sales: not in the list
    left = seller("Left")
    left.client.status = "archived"
    left.client.save()
    hold(good, sale(1, 10_000), sale(2, 4_000, kind="reversed"))
    signed(good, FEB, currency(paid=(1, 10_000), reversed_=(1, 4_000)), seq=2)
    hold(bad, sale(1, 5_000), sale(2, 700, kind="reversed"))
    signed(bad, FEB, currency(paid=(2, 6_000), reversed_=(1, 900)), seq=2)
    signed(behind, FEB, currency(paid=(1, 1_000)), seq=1)

    answer = get(business, REVENUE)

    assert (answer["month"], answer["closed"], answer["amounts"]) == ("2027-02", False, "shown")
    assert [row["client"]["name"] for row in answer["results"]] == ["Bad", "Behind", "Good", "Silent"]
    assert answer["clients"] == {"total": 4, "reconciled": 1, "needs_review": 1, "pending": 1, "not_reported": 1}
    row = named(answer, "Good")
    assert (row["reconciliation"], row["gap"], row["totals_final"]) == ("matched", None, False)
    assert row["sales"] == [{"currency": "XXX", "exponent": 2, "paid_minor": 10_000, "reversed_minor": 4_000}]
    share = row["share"]
    assert (share["source"], share["currency"], share["reasons"]) == ("estimated", "XXX", [])
    assert share["amount_minor"] * 10_000 == share["base_minor"] * 800 and share["rate_bp"] == 800
    row = named(answer, "Bad")
    assert row["reconciliation"] == "mismatch"
    assert row["gap"] == [
        {
            "currency": "XXX",
            "exponent": 2,
            "amount_minor": 1_200,  # 1 000 paid and 200 reversed that the events held do not have
            "paid_count": 1,
            "paid_minor": 1_000,
            "reversed_count": 0,
            "reversed_minor": 200,
        }
    ]
    row = named(answer, "Behind")
    assert (row["reconciliation"], row["gap"], row["share"]["amount_minor"]) == ("pending", None, 80)
    row = named(answer, "Silent")
    assert (row["reconciliation"], row["sales"], row["totals_final"]) == ("no_report", [], None)
    assert (row["share"]["amount_minor"], row["share"]["reasons"]) == (None, ["report_missing"])
    assert row["share"]["incomplete"] is True


def test_an_issued_invoice_is_the_share_and_the_rest_is_estimated(business):
    one, two = seller("One"), seller("Two")
    signed(one, JAN, currency(paid=(1, 99_999)), at=CLOSED)
    signed(two, JAN, currency(paid=(1, 10_000)), at=CLOSED)
    invoice = billed(one, JAN, (2_480, basis(31_000, 800)))

    answer = get(business, REVENUE, month="2027-01")

    assert answer["closed"] is True
    assert named(answer, "One")["share"] == {
        "source": "billed",
        "currency": "XXX",
        "exponent": 2,
        "amount_minor": 2_480,  # the line, not 8 % of the signed totals
        "base_minor": 31_000,
        "rate_bp": 800,
        "reasons": [],
        "incomplete": False,
        "invoice": {"id": str(invoice.pk), "number": "INV-2027-0001"},
        "corrected": False,
    }
    assert named(answer, "Two")["share"]["source"] == "estimated"
    (total,) = answer["totals"]
    assert (total["share_minor"], total["source"]) == (3_280, "estimated")
    assert (total["billed_minor"], total["estimated_minor"], total["base_minor"]) == (2_480, 800, 41_000)
    assert point(answer, "2027-01") == {
        "month": "2027-01",
        "share_minor": 3_280,
        "source": "estimated",
        "billed_minor": 2_480,
        "estimated_minor": 800,
        "incomplete_clients": 0,
    }


@pytest.mark.parametrize("status", ["draft", "void"])
def test_a_draft_or_a_void_invoice_is_not_billed(business, status):
    one = seller("One")
    signed(one, JAN, currency(paid=(1, 10_000)), at=CLOSED)
    billed(one, JAN, (2_480, basis(31_000, 800)), status=status)

    share = named(get(business, REVENUE, month="2027-01"), "One")["share"]

    assert (share["source"], share["amount_minor"], share["invoice"]) == ("estimated", 800, None)


def test_an_invoice_issued_without_its_share_says_why(business):
    one = seller("One")
    signed(one, JAN, currency(paid=(1, 10_000)), at=CLOSED)
    billed(one, JAN, notes=["report_missing", "order_credit_carried"])

    answer = get(business, REVENUE, month="2027-01")

    share = named(answer, "One")["share"]
    assert (share["source"], share["amount_minor"], share["reasons"]) == ("billed", None, ["report_missing"])
    assert (answer["totals"][0]["share_minor"], answer["totals"][0]["incomplete_clients"]) == (None, 1)


def test_a_credit_note_marks_the_billed_share_as_corrected(business):
    one = seller("One")
    invoice = billed(one, JAN, (2_480, basis(31_000, 800)))
    # guard: unscoped-ok: test
    CreditNote.objects.create(
        invoice=invoice,
        number="CN-2027-0001",
        issued_on=TODAY,
        amount_minor=100,
        currency="XXX",
        reason="Agreed",
        snapshot="{}",
        snapshot_sha256="0" * 64,
        issued_by=trusting_user(),
    )

    share = named(get(business, REVENUE, month="2027-01"), "One")["share"]

    assert (share["amount_minor"], share["corrected"]) == (2_480, True)


def test_a_closed_month_on_totals_made_before_it_ended_is_incomplete(business):
    one = seller("One")
    signed(one, JAN, currency(paid=(1, 10_000)))  # made on 9 January

    answer = get(business, REVENUE, month="2027-01")

    row = named(answer, "One")
    assert (row["totals_final"], row["share"]["amount_minor"], row["share"]["incomplete"]) == (False, 800, True)
    assert point(answer, "2027-01")["incomplete_clients"] == 1


def test_a_month_split_by_a_contract_is_read_by_day(business):
    one = seller("One", starts_on=date(2027, 1, 16))
    hold(one, sale(1, 10_000, "2027-01-15"), sale(2, 20_000, "2027-01-16"))
    signed(one, JAN, currency(paid=(2, 30_000)), seq=2, at=CLOSED)

    share = named(get(business, REVENUE, month="2027-01"), "One")["share"]

    assert (share["amount_minor"], share["base_minor"], share["rate_bp"]) == (1_600, 20_000, 800)


def test_an_amount_per_order_has_no_base_and_no_rate(business):
    one = seller("One", {**FIXED, "per_order_minor": 1_111})
    hold(one, sale(1, 10_000, "2027-01-15"), sale(2, 20_000, "2027-01-16"))
    signed(one, JAN, currency(paid=(2, 30_000)), seq=2, at=CLOSED)

    share = named(get(business, REVENUE, month="2027-01"), "One")["share"]

    assert (share["amount_minor"], share["base_minor"], share["rate_bp"]) == (2_222, None, None)


def test_the_series_is_the_last_twelve_months_whatever_the_month_asked(business):
    one = seller("One", starts_on=date(2026, 12, 1))
    signed(one, date(2026, 12, 1), currency(paid=(1, 10_000)), at=datetime(2027, 1, 1, tzinfo=UTC))
    signed(one, FEB, currency(paid=(1, 20_000)))

    answer = get(business, REVENUE, month="2025-06")

    assert (answer["results"], answer["totals"], answer["clients"]["total"]) == ([], [], 0)
    (series,) = answer["series"]
    points = series["points"]
    assert [row["month"] for row in points] == [
        "2026-03", "2026-04", "2026-05", "2026-06", "2026-07", "2026-08",
        "2026-09", "2026-10", "2026-11", "2026-12", "2027-01", "2027-02",
    ]  # fmt: skip
    assert [row["share_minor"] for row in points] == [None] * 9 + [800, None, 1_600]
    assert [row["incomplete_clients"] for row in points] == [0] * 10 + [1, 0]  # January: no totals


def test_each_currency_has_its_own_series(business):
    one = seller("One", starts_on=date(2026, 12, 1))
    two = seller("Two", {**EIGHT, "currency": "XTS"}, currency="XTS", starts_on=date(2026, 12, 1))
    signed(one, FEB, currency(paid=(1, 10_000)))
    signed(two, FEB, currency(paid=(1, 5_000), code="XTS"))
    signed(two, JAN, currency(paid=(1, 2_500), code="XTS"), at=datetime(2027, 2, 1, tzinfo=UTC))

    answer = get(business, REVENUE)

    assert [(row["currency"], len(row["points"])) for row in answer["series"]] == [("XTS", 12), ("XXX", 12)]
    assert point(answer, "2027-02")["share_minor"] == 800
    assert point(answer, "2027-02", "XTS")["share_minor"] == 400
    assert point(answer, "2027-01", "XTS")["share_minor"] == 200
    january = point(answer, "2027-01")  # One reported nothing: unknown, and Two's money is not shown as its own
    assert (january["share_minor"], january["incomplete_clients"]) == (None, 1)


@pytest.mark.parametrize("month", ["2027-03", "2027-13", "0000-01", "next", ""])
def test_a_month_that_is_wrong_or_not_started_is_refused(business, month):
    assert business.client.get(REVENUE, {"month": month}).status_code == 400


def test_the_queries_do_not_grow_with_the_clients(business):
    def asked() -> int:
        with CaptureQueriesContext(connection) as queries:
            get(business, REVENUE)
        return len(queries)

    def add(number: int) -> None:
        one = seller(f"Client {number}")
        for month in (date(2026, 12, 1), JAN, FEB):
            signed(one, month, currency(paid=(1, 10_000)))

    add(1)
    get(business, REVENUE)  # the settings row is made on the first read
    first = asked()
    for number in range(2, 6):
        add(number)

    assert asked() == first


# --- who -------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "perms",
    [
        {"finance.view": "all"},
        {"finance.view": "all", "sales.view": "all"},
        {"finance.view": "all", "clients.business_metrics": "all"},
    ],
)
def test_sales_figures_are_hidden_not_refused(clock, perms):
    actor = sign_in(clock, "share.partial@example.test", perms)
    pay(make_client(), 100, on=TODAY)

    found = get(actor, OVERVIEW)

    assert found["revenue_share"] == {"amounts": "hidden"}
    assert found["collected"]["currencies"][0]["amount_minor"] == 100
    assert get(actor, REVENUE) == {"amounts": "hidden"}


def test_who_records_payments_sees_the_collected_card_only(clock):
    perms = {**ALL, "finance.record_payment": "all"}
    del perms["finance.view"]
    actor = sign_in(clock, "share.recorder@example.test", perms)
    pay(make_client(), 100, on=TODAY)

    found = get(actor, OVERVIEW)

    assert found["collected"]["currencies"][0]["amount_minor"] == 100
    assert found["revenue_share"] == {"amounts": "hidden"}
    assert actor.client.get(REVENUE).status_code == 403


@pytest.mark.parametrize("path", [OVERVIEW, REVENUE])
def test_others_are_refused(client, clock, path):
    assert client.get(path).status_code in (401, 403)
    actor = sign_in(clock, "share.other@example.test", {"sales.view": "all", "clients.business_metrics": "all"})
    assert actor.client.get(path).status_code == 403
    assert actor.send("post", path, {}).status_code in (403, 405)
