"""A fixed amount per paid order (design/finance.md §3.5): what is stored, which orders count (``finance.orders``), the
invoice line and the hub's card. Made-up numbers in ``XXX``; the invoiced month is January 2027."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

import pytest
from django.core.cache import cache
from django.db import IntegrityError, transaction

from finance import invoices, monthly, orders, sales_reconciliation
from finance.models import CommissionTerms, Invoice, InvoiceLine, SalesEvent, SalesTotalsReport
from finance.server_costs import cairo_today
from tests.fleet.conftest import make_client

from .conftest import add_version, contract_path, create, events, sign_in, terms
from .monthly_kit import Platform
from .test_charges import PRICE, charge, of
from .test_hub_money import ALL, contract, get
from .test_invoices import BASE_FEE, draft_of, lines, name_seller, read
from .test_sales_intake import event
from .test_sales_totals import NO_CHECKS

pytestmark = pytest.mark.django_db

PERIOD = date(2027, 1, 1)
AFTER = datetime(2027, 2, 1, 6, tzinfo=UTC)
FEE = 1_111
FIXED = {"model": "per_order", "per_order_minor": FEE, "base": "paid_orders", "currency": "XXX"}


@pytest.fixture
def boss(db, clock):
    perms = {"finance.manage": "all", "finance.view": "all", "clients.business_metrics": "all"}
    return sign_in(clock, "per.order@example.test", perms)


@pytest.fixture
def platform(db):
    cache.clear()
    name_seller()
    platform = Platform(contract_start=None)
    platform.key = platform.trust()
    return platform


def hold(platform, *rows: dict) -> None:
    """Events straight in the database (the ingest has its own tests)."""
    for row in rows:
        fields = {**row, "occurred_at": datetime.fromisoformat(row["occurred_at"])}
        # guard: unscoped-ok: test
        SalesEvent.objects.create(
            client=platform.client,
            server=platform.server,
            signer=platform.key,
            stream="stream-of-this-agent-000",
            content_sha256="0" * 64,
            received_at=AFTER,
            **fields,
        )


def snapshot(platform, period: date = PERIOD, *, generated_at=AFTER, wrong: int = 0, **checks) -> SalesTotalsReport:
    """Signed totals that agree with the events held (``wrong``: off by that many paid orders)."""
    start, end = sales_reconciliation.month_bounds(period)
    held = SalesEvent.objects.filter(client=platform.client)  # guard: unscoped-ok: test
    currencies: dict = {}
    for row in held.filter(occurred_at__gte=start, occurred_at__lt=end):
        said = currencies.setdefault(row.currency, sales_reconciliation._empty())
        said[f"{row.kind}_count"] += 1
        said[f"{row.kind}_minor"] += row.amount_minor
    for said in currencies.values():
        said["paid_count"] += wrong
    nothing = {"paid_count": 0, "paid_minor": 0}
    # guard: unscoped-ok: test
    return SalesTotalsReport.objects.create(
        client=platform.client,
        server=platform.server,
        signer=platform.key,
        stream="stream-of-this-agent-000",
        period=period,
        generated_at=generated_at,
        through_seq=max((row.seq for row in held), default=0),
        currencies=[
            {"currency": code, "exponent": 2, "events": said, "orders": nothing} for code, said in currencies.items()
        ],
        checks={**NO_CHECKS, **checks},
        payload=b"{}",
        payload_sha256="0" * 64,
        signature=b"\0" * 64,
        received_at=generated_at,
    )


def commission_line(invoice) -> InvoiceLine | None:
    return InvoiceLine.objects.filter(invoice=invoice, kind="commission").first()  # guard: unscoped-ok: test


# --- what a contract stores ------------------------------------------------------------------------------------------


def test_the_contract_write_stores_it_reads_it_back_and_audits_no_amount(boss, clock):
    made = create(boss, clock, make_client(), commission=FIXED)
    stored = made["versions"][0]["commission_terms"]
    assert (stored["model"], stored["per_order_minor"], stored["rate_bp"]) == ("per_order", FEE, None)
    assert stored["has_rate"] is True
    (event_,) = events("finance.commission_terms_set")
    said = {**event_.details, "version_id": ""}  # a random id: it may hold the same four digits
    assert said["model"] == "per_order" and str(FEE) not in str(said)

    # a later version may go back to a percentage: the earlier one keeps its amount
    assert add_version(boss, clock, made, commission_terms=terms()).status_code == 200
    versions = boss.get(contract_path(made["id"])).json()["versions"]
    assert [v["commission_terms"]["per_order_minor"] for v in sorted(versions, key=lambda v: v["version"])] == [
        FEE,
        None,
    ]


@pytest.mark.parametrize(
    "bad",
    [
        {"model": "percent", "rate_bp": 5, "per_order_minor": 5},
        {"model": "per_order", "per_order_minor": -5},
        {"model": "per_order", "per_order_minor": 5, "rate_bp": 5},
        {"model": "per_order", "per_order_minor": 5, "bands": []},
    ],
)
def test_the_database_refuses_a_mixed_or_negative_row(bad):
    with pytest.raises(IntegrityError), transaction.atomic():
        contract(make_client(), {}, terms=bad)
    assert not CommissionTerms.objects.exists()  # guard: unscoped-ok: test


def test_it_is_never_the_default_of_the_settings(boss, clock):
    boss.step_up(clock, "finance.settings")
    answer = boss.send(
        "patch", "/api/finance/settings/", {"version": 1, "commission_terms": {"model": "per_order", "currency": "XXX"}}
    )
    assert (answer.status_code, answer.json()["code"]) == (400, "per_order_not_default")


# --- which orders count ----------------------------------------------------------------------------------------------


def test_an_invoice_counts_paid_orders_above_zero_that_are_not_reversed(boss, clock, platform):
    create(boss, clock, platform.client, commission=FIXED)
    january = "2027-01-10T09:00:00+00:00"
    hold(
        platform,
        event(1, occurred_at="2026-12-31T21:59:59+00:00"),  # 23:59:59 on 31 December in Cairo
        event(2, occurred_at="2026-12-31T22:00:00+00:00"),  # midnight on 1 January in Cairo: the first of the month
        event(3, occurred_at=january),
        event(4, occurred_at=january, amount_minor=0),  # a free order
        event(5, occurred_at=january),
        event(6, occurred_at=january, kind="reversed", order_ref="ORD-5"),
        event(7, occurred_at=january),
        event(8, occurred_at=january, kind="reversed", order_ref="ORD-7"),
        event(9, occurred_at=january, order_ref="ORD-7"),  # paid again: once
        event(10, occurred_at=january, kind="reversed", order_ref="ORD-1"),  # December's order: not January's count
        event(11, occurred_at="2027-01-31T21:59:59+00:00"),  # the month's last second
        event(12, occurred_at="2027-01-31T22:00:00+00:00"),  # February
        event(13, occurred_at="2027-02-01T05:00:00+00:00", kind="reversed", order_ref="ORD-3"),  # before the draft
    )
    totals = snapshot(platform)

    invoices.generate_drafts(PERIOD)

    invoice = draft_of(platform)
    line = commission_line(invoice)
    assert line.amount_minor == 3 * FEE  # orders 2, 7 and 11
    version_id = line.basis.pop("version_id")
    assert version_id == str(invoice.contract_version_id)
    assert line.basis == {
        "model": "per_order",
        "order_count": 3,
        "per_order_minor": FEE,
        "reversed_count": 3,  # ORD-3, ORD-5 and ORD-7's first payment
        "zero_count": 1,
        "days": 31,
        "month_days": 31,
        "sales_totals_id": str(totals.pk),
        "through_seq": 13,
    }
    assert invoice.monthly_report_id is None and invoice.commission_notes == []
    assert invoices.generate_drafts(PERIOD) == {"unchanged": 1}


def test_a_reader_without_business_metrics_sees_no_count_or_amount(boss, clock, platform):
    create(boss, clock, platform.client, commission=FIXED)
    hold(platform, event(1, occurred_at="2027-01-10T09:00:00+00:00"))
    snapshot(platform)
    invoices.generate_drafts(PERIOD)
    plain = sign_in(clock, "per.order.plain@example.test", {"finance.view": "all"})
    body = read(plain, draft_of(platform))
    (line,) = [row for row in body["lines"] if row["kind"] == "commission"]
    assert body["commission"] == "hidden" and line["basis"] is None and line["amount_minor"] is None
    assert "per_order_minor" not in json.dumps(plain.get(f"/api/finance/contracts/?client={platform.client.pk}").json())


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (None, "orders_not_reported"),  # no signed totals at all
        ({"generated_at": datetime(2027, 1, 31, 21, 59, 59, tzinfo=UTC)}, "orders_not_reported"),  # month still open
        ({"wrong": 1}, "not_reconciled"),
        ({"paid_without_event": 1}, "not_reconciled"),
    ],
)
def test_without_a_sure_count_there_is_no_line_but_a_reason(boss, clock, platform, change, reason):
    create(boss, clock, platform.client, commission=FIXED)
    hold(platform, event(1, occurred_at="2027-01-10T09:00:00+00:00"))
    if change is not None:
        snapshot(platform, **change)
    invoices.generate_drafts(PERIOD)
    invoice = draft_of(platform)
    assert commission_line(invoice) is None and invoice.commission_notes == [reason]
    assert read(boss, invoice)["commission_notes"][0]["text"] != reason  # in words


def test_an_order_in_another_currency_gives_no_line(boss, clock, platform):
    create(boss, clock, platform.client, commission=FIXED)
    hold(platform, event(1, occurred_at="2027-01-10T09:00:00+00:00", currency="XTS"))
    snapshot(platform)
    invoices.generate_drafts(PERIOD)
    assert draft_of(platform).commission_notes == ["currency_differs"]


def test_two_versions_in_a_month_each_bill_their_own_days(boss, clock, platform):
    made = create(boss, clock, platform.client, commission=FIXED)
    second = {**FIXED, "per_order_minor": 7}
    assert add_version(boss, clock, made, starts_on="2027-01-16", commission_terms=second).status_code == 200
    hold(
        platform,
        event(1, occurred_at="2027-01-15T21:59:59+00:00"),
        event(2, occurred_at="2027-01-15T22:00:00+00:00"),  # the 16th in Cairo
        event(3, occurred_at="2027-01-20T09:00:00+00:00"),
    )
    snapshot(platform)
    proposal = invoices.propose(platform.client, PERIOD)
    assert [row["amount_minor"] for row in proposal.lines if row["kind"] == "commission"] == [FEE, 14]


def test_the_commission_and_a_dollar_service_charge_are_on_two_invoices(boss, clock, platform):
    create(boss, clock, platform.client, commission=FIXED)
    hold(platform, *(event(n, occurred_at="2027-01-10T09:00:00+00:00") for n in (1, 2)))
    snapshot(platform)
    row = charge(boss, platform.client, currency="USD")

    invoices.generate_drafts(PERIOD)

    assert Invoice.objects.filter(client=platform.client).count() == 2  # guard: unscoped-ok: test
    contracted, charged = of(platform.client, "XXX"), of(platform.client, "USD")
    assert not contracted.charges_only and charged.charges_only
    assert lines(contracted) == [("base_fee", BASE_FEE), ("commission", 2 * FEE)]
    assert lines(charged) == [("charge", PRICE)]
    assert (contracted.total_minor, charged.total_minor) == (BASE_FEE + 2 * FEE, PRICE)
    assert commission_line(contracted).basis["order_count"] == 2 and contracted.commission_notes == []
    assert commission_line(charged) is None and charged.commission_notes == []
    # guard: unscoped-ok: test
    assert [line.charge_id for line in InvoiceLine.objects.filter(invoice=charged)] == [row.pk]
    invoices.generate_drafts(PERIOD)  # a second run mixes nothing either
    assert lines(of(platform.client, "XXX")) == [("base_fee", BASE_FEE), ("commission", 2 * FEE)]
    assert lines(of(platform.client, "USD")) == [("charge", PRICE)]


def test_another_clients_event_with_the_same_reference_changes_nothing(platform):
    other = Platform(contract_start=None)
    other.key = other.trust()
    hold(platform, event(1, occurred_at="2027-01-10T09:00:00+00:00"))
    hold(other, event(2, occurred_at="2027-01-11T09:00:00+00:00", kind="reversed", order_ref="ORD-1"))
    found = orders.count(snapshot(platform), PERIOD, date(2027, 1, 31), "XXX")
    assert (found.count, found.reversed_count) == (1, 0)


# --- the hub's card --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("wrong", [0, 1])
def test_the_hub_shows_the_count_the_amount_and_the_share_so_far(clock, platform, wrong):
    business = sign_in(clock, "per.order.hub@example.test", ALL)
    contract(platform.client, {}, terms={"model": "per_order", "per_order_minor": FEE})
    period = monthly.month_start(cairo_today())
    stamp = (sales_reconciliation.month_bounds(period)[0] + timedelta(seconds=1)).isoformat()
    hold(
        platform,
        event(1, occurred_at=stamp),
        event(2, occurred_at=stamp),
        event(3, occurred_at=stamp, amount_minor=0),
        event(4, occurred_at=stamp),
        event(5, occurred_at=stamp, kind="reversed", order_ref="ORD-4"),
    )
    snapshot(platform, period, generated_at=datetime.fromisoformat(stamp), wrong=wrong)

    share = get(business, platform.client)["revenue_share"]

    assert (share["model"], share["rate_bp"], share["per_order_minor"]) == ("per_order", None, FEE)
    if wrong:
        assert (share["due_minor"], share["order_count"], share["reasons"]) == (None, None, ["not_reconciled"])
    else:
        assert (share["due_minor"], share["order_count"], share["reversed_order_count"]) == (2 * FEE, 2, 1)
        assert share["reasons"] == []


def test_the_hub_without_signed_totals_gives_no_amount(clock, platform):
    business = sign_in(clock, "per.order.hub@example.test", ALL)
    contract(platform.client, {}, terms={"model": "per_order", "per_order_minor": FEE})
    share = get(business, platform.client)["revenue_share"]
    assert (share["due_minor"], share["reasons"]) == (None, ["orders_not_reported"])
