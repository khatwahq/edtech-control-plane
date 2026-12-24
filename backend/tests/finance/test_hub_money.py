"""``GET /api/finance/clients/<id>/hub-money/``: the hub's balance and revenue share. Made-up amounts in ``XXX``."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from django.core.cache import cache
from django.utils import timezone

from finance import hub_money
from finance.models import CommissionTerms, Contract, ContractVersion, Payment, PaymentPurposeTag
from finance.server_costs import cairo_today
from tests.fleet.conftest import make_client

from .conftest import create, events, first_version, sign_in
from .monthly_kit import Platform, trusting_user
from .test_sales_totals import currency, event, now_stamp, post, report, send

pytestmark = pytest.mark.django_db

VIEWER = {"finance.view": "all"}
ALL = {"finance.view": "all", "sales.view": "all", "clients.business_metrics": "all"}


def url(client) -> str:
    return f"/api/finance/clients/{client.pk}/hub-money/"


def contract(client, *versions: dict, ends_on=None, terms: dict | None = None) -> Contract:
    """Rows straight in the database; ``terms`` go on every version."""
    user = trusting_user()
    number = f"H-{Contract.objects.count()}"  # guard: unscoped-ok: test
    ended = {"ends_on": ends_on, "ended_at": timezone.now()} if ends_on else {}
    row = Contract.objects.create(client=client, number=number, created_by=user, **ended)  # guard: unscoped-ok: test
    for index, fields in enumerate(versions, start=1):
        values = {"starts_on": date(2020, index, 1), "currency": "XXX", "plan": "Standard", **fields}
        version = ContractVersion(contract=row, version=index, billing_period="month", created_by=user, **values)
        version.save()
        if terms:
            values = {"base": "paid_orders", "currency": version.currency, **terms}
            CommissionTerms(contract_version=version, created_by=user, **values).save()
    return row


def pay(
    client, amount: int, kind: str = "payment", code: str = "XXX", reverses=None, purpose="upfront", on=None
) -> Payment:
    user = trusting_user()
    extra = {"reverses": reverses, "reason": "Entered by mistake"} if reverses else {}
    purpose = reverses.purpose if reverses else purpose
    # guard: unscoped-ok: test
    return Payment.objects.create(
        client=client,
        kind=kind,
        method="cash",
        amount_minor=amount,
        currency=code,
        purpose=purpose,
        received_on=on or cairo_today(),
        recorded_by=user,
        recorded_at=timezone.now(),
        **extra,
    )


@pytest.fixture
def reader(db, clock):
    return sign_in(clock, "hub.viewer@example.test", VIEWER)


@pytest.fixture
def business(db, clock):
    return sign_in(clock, "hub.business@example.test", ALL)


def get(actor, client) -> dict:
    response = actor.client.get(url(client))
    assert response.status_code == 200, response.content
    return response.json()


def row(upfront, paid, balance, code="XXX", unclassified=(0, 0)) -> dict:
    return {
        "currency": code,
        "exponent": 2,
        "upfront_minor": upfront,
        "paid_minor": paid,
        "balance_minor": balance,
        "unclassified_count": unclassified[0],
        "unclassified_net_minor": unclassified[1],
    }


# --- balance ---------------------------------------------------------------------------------------------------------


def test_balance_is_upfront_less_payments_net_of_refunds_and_reversals(reader):
    client = make_client()
    contract(client, {"upfront_minor": 100_000, "base_fee_minor": 5_000})
    pay(client, 40_000)
    pay(client, 7_000, "refund")
    mistake = pay(client, 9_000)
    pay(client, 9_000, "reversal", reverses=mistake)
    wrong_refund = pay(client, 3_000, "refund")
    pay(client, 3_000, "reversal", reverses=wrong_refund)

    assert get(reader, client)["balance"] == {"state": "ok", "currencies": [row(100_000, 33_000, 67_000)]}


def test_currencies_are_never_mixed_and_an_overpayment_is_negative(reader):
    client = make_client()
    contract(client, {"upfront_minor": 10_000}, ends_on=date(2020, 12, 31))
    contract(client, {"upfront_minor": 20_000, "currency": "XTS", "starts_on": date(2021, 1, 1)})
    pay(client, 12_500)
    pay(client, 500, code="XTS")
    pay(client, 800, code="XUA")  # no contract in this currency

    assert get(reader, client)["balance"]["currencies"] == [
        row(20_000, 500, 19_500, "XTS"),
        row(None, 800, None, "XUA"),
        row(10_000, 12_500, -2_500),
    ]


def test_contracts_are_summed_and_the_newest_stated_value_wins(reader):
    client = make_client()
    contract(client, {"upfront_minor": 10_000}, {"upfront_minor": 15_000}, {}, ends_on=date(2020, 12, 31))
    contract(client, {"upfront_minor": 1_000, "starts_on": date(2021, 1, 1)})

    assert get(reader, client)["balance"]["currencies"] == [row(16_000, 0, 16_000)]


def test_an_unstated_value_is_unknown_never_zero_or_the_base_fee(reader):
    client = make_client()
    contract(client, {"base_fee_minor": 5_000}, ends_on=date(2020, 12, 31))
    contract(client, {"upfront_minor": 1_000, "starts_on": date(2021, 1, 1)})
    pay(client, 400)

    assert get(reader, client)["balance"] == {"state": "upfront_unknown", "currencies": [row(None, 400, None)]}


def test_a_newer_version_in_another_currency_without_a_value_makes_the_newest_currency_unknown(reader):
    client = make_client()
    contract(client, {"upfront_minor": 10_000, "currency": "EGP"}, {"currency": "USD"})
    pay(client, 400, code="USD")

    body = get(reader, client)["balance"]
    assert body["state"] == "upfront_unknown"
    by_currency = {r["currency"]: r for r in body["currencies"]}
    assert by_currency["USD"] == row(None, 400, None, "USD")
    assert "EGP" not in by_currency  # the old value in the old currency is not counted


def test_a_stated_zero_is_a_value(reader):
    client = make_client()
    contract(client, {"upfront_minor": 0})
    pay(client, 400)

    assert get(reader, client)["balance"]["currencies"] == [row(0, 400, -400)]


def test_without_a_contract(business):
    client = make_client()
    body = get(business, client)
    assert body["balance"] == {"state": "no_contract", "currencies": []}
    assert body["revenue_share"]["reasons"] == ["no_contract"]
    assert body["revenue_share"]["due_minor"] is None


def test_only_upfront_rows_move_the_balance_and_unclassified_ones_are_counted(reader):
    client = make_client()
    contract(client, {"upfront_minor": 100_000})
    pay(client, 40_000)
    pay(client, 1_000, purpose="revenue_share")
    pay(client, 2_000, purpose="other")
    pay(client, 3_000, "refund", purpose="revenue_share")
    pay(client, 8_000, purpose=None)
    pay(client, 500, "refund", purpose=None)
    mistake = pay(client, 9_000, purpose=None)
    pay(client, 9_000, "reversal", reverses=mistake)
    pay(client, 600, code="XTS", purpose=None)
    pay(client, 700, code="XUA", purpose="other")  # neither upfront nor unclassified: no balance line

    assert get(reader, client)["balance"]["currencies"] == [
        row(None, 0, None, "XTS", unclassified=(1, 600)),
        row(100_000, 40_000, 60_000, unclassified=(2, 7_500)),
    ]


def test_revenue_share_payments_received_this_month_are_on_the_share_card(business):
    client = make_client()
    before = cairo_today().replace(day=1) - timedelta(days=1)
    pay(client, 5_000, purpose="revenue_share")
    pay(client, 1_200, "refund", purpose="revenue_share")
    pay(client, 900, purpose="revenue_share", code="XTS")
    pay(client, 7_000, purpose="revenue_share", on=before)  # another month's money
    pay(client, 3_000, purpose="upfront")
    pay(client, 4_000, purpose=None)
    mistake = pay(client, 800, purpose="revenue_share")
    pay(client, 800, "reversal", reverses=mistake)

    share = get(business, client)["revenue_share"]

    assert share["received"] == [
        {"currency": "XTS", "exponent": 2, "paid_minor": 900},
        {"currency": "XXX", "exponent": 2, "paid_minor": 3_800},
    ]


# --- a purpose classified later ---------------------------------------------------------------------------------------


def classify(row: Payment, purpose: str) -> None:
    number = PaymentPurposeTag.objects.filter(payment=row).count() + 1  # guard: unscoped-ok: test
    # guard: unscoped-ok: test
    PaymentPurposeTag.objects.create(payment=row, number=number, purpose=purpose, tagged_by=trusting_user())


def test_an_unclassified_payment_reduces_the_balance_once_it_is_classified(reader):
    client = make_client()
    contract(client, {"upfront_minor": 100})
    payment = pay(client, 40, purpose=None)
    before = get(reader, client)
    assert before["balance"]["currencies"] == [row(100, 0, 100, unclassified=(1, 40))]
    assert before["balance_notes"] == ["unclassified_payments"]

    classify(payment, "upfront")
    after = get(reader, client)
    assert after["balance"]["currencies"] == [row(100, 40, 60)] and after["balance_notes"] == []

    classify(payment, "")  # taken back
    assert get(reader, client) == before


def test_a_classified_payment_reaches_the_share_card_and_leaves_the_balance(business):
    client = make_client()
    contract(client, {"upfront_minor": 100})
    classify(pay(client, 40), "revenue_share")

    body = get(business, client)

    assert body["balance"]["currencies"] == [row(100, 0, 100)]
    assert body["revenue_share"]["received"] == [{"currency": "XXX", "exponent": 2, "paid_minor": 40}]


def test_more_refunded_than_paid_is_said(reader):
    client = make_client()
    contract(client, {"upfront_minor": 100})
    pay(client, 30, "refund")
    pay(client, 5, "refund", purpose=None)

    body = get(reader, client)

    assert body["balance"]["currencies"] == [row(100, -30, 130, unclassified=(1, -5))]
    assert body["balance_notes"] == ["unclassified_payments", "refund_without_payment"]


# --- who -------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "perms",
    [
        {"clients.view": "all"},
        {"clients.business_metrics": "all", "sales.view": "all"},
        {"finance.manage": "all"},
        {"finance.record_payment": "all"},
    ],
)
def test_without_finance_view_it_is_refused(clock, perms):
    client = make_client()
    actor = sign_in(clock, "hub.other@example.test", perms)
    assert actor.client.get(url(client)).status_code == 403


def test_an_own_scope_grant_reads_nothing_of_someone_elses_client(clock):
    client = make_client()
    contract(client, {"upfront_minor": 10_000})
    actor = sign_in(clock, "hub.own@example.test", {"finance.view": "own", "clients.business_metrics": "own"})
    assert actor.client.get(url(client)).status_code == 403


@pytest.mark.parametrize(
    "perms",
    [VIEWER, {**VIEWER, "sales.view": "all"}, {**VIEWER, "clients.business_metrics": "all"}],
)
def test_the_share_is_hidden_without_sales_view_and_business_metrics(clock, perms):
    client = make_client()
    contract(client, {"upfront_minor": 10_000}, terms={"model": "percent", "rate_bp": 1_000})
    actor = sign_in(clock, "hub.partial@example.test", perms)
    assert get(actor, client)["revenue_share"] == {"amounts": "hidden"}


def test_signed_out_and_unknown_client(client, reader):
    someone = make_client()
    assert client.get(url(someone)).status_code in (401, 403)
    assert reader.client.get("/api/finance/clients/00000000-0000-4000-8000-000000000009/hub-money/").status_code == 404


# --- revenue share ---------------------------------------------------------------------------------------------------


@pytest.fixture
def platform(settings):
    settings.SALES_RECEIVER_ENABLED = True
    cache.clear()
    platform = Platform(contract_start=None)
    platform.trust()
    return platform


def sell(http, platform, *kinds: str) -> None:
    stamp = now_stamp()
    rows = [event(n, occurred_at=stamp, kind=kind) for n, kind in enumerate(kinds, start=1)]
    assert send(http, platform, rows).status_code == 200


def totals(http, platform, rows: list, through_seq: int = 2) -> None:
    assert post(http, platform, report(platform, currencies=rows, through_seq=through_seq)).status_code == 204


PERCENT = {"model": "percent", "rate_bp": 1_000}


def test_share_of_the_reported_sales_matched(client, platform, business):
    contract(platform.client, {"upfront_minor": 10_000}, terms=PERCENT)
    sell(client, platform, "paid", "paid")
    totals(client, platform, [currency(paid=(2, 62_674))])

    share = get(business, platform.client)["revenue_share"]

    assert share["amounts"] == "shown" and share["period"] == f"{cairo_today():%Y-%m}"
    assert share["reconciliation"] == "matched"
    assert share["sales"] == [{"currency": "XXX", "exponent": 2, "paid_minor": 62_674, "reversed_minor": 0}]
    assert (share["model"], share["rate_bp"], share["currency"]) == ("percent", 1_000, "XXX")
    assert (share["due_minor"], share["reasons"]) == (6_267, [])
    assert get(business, platform.client)["balance"]["currencies"] == [row(10_000, 0, 10_000)]  # never in it


def test_a_reversed_sale_is_shown_and_comes_off_the_base(client, platform, business):
    contract(platform.client, {}, terms=PERCENT)
    sell(client, platform, "paid", "reversed")
    totals(client, platform, [currency(paid=(1, 31_337), reversed_=(1, 31_337), orders=(0, 0))])

    share = get(business, platform.client)["revenue_share"]

    assert share["sales"][0]["reversed_minor"] == 31_337
    assert (share["reconciliation"], share["due_minor"]) == ("matched", 0)


@pytest.mark.parametrize(
    ("reversed_minor", "terms", "due"),
    [
        (12_674, PERCENT, 5_000),  # 10 % of 62 674 - 12 674
        (90_000, PERCENT, 0),  # sales of an earlier month reversed now: never below zero
        (90_000, {"model": "hybrid", "rate_bp": 1_000, "minimum_minor": 700}, 700),  # the minimum still applies
    ],
)
def test_the_base_is_net_of_the_months_reversals(client, platform, business, reversed_minor, terms, due):
    contract(platform.client, {}, terms=terms)
    sell(client, platform, "paid", "paid")
    totals(client, platform, [currency(paid=(2, 62_674), reversed_=(1, reversed_minor))])

    share = get(business, platform.client)["revenue_share"]

    assert (share["due_minor"], share["reasons"]) == (due, [])


@pytest.mark.parametrize(
    ("sold", "undone", "expected"),
    [((900, 400), (100, 0), [800, 400]), ((900, 400), (0, 600), [700, 0]), ((100, 50), (500, 0), [0, 0])],
)
def test_a_spans_excess_reversals_come_off_the_months_other_spans(sold, undone, expected):
    spans = [SimpleNamespace(first=date(2021, 1, 1), last=date(2021, 1, 15))]
    spans.append(SimpleNamespace(first=date(2021, 1, 16), last=date(2021, 1, 31)))
    days = [
        {"day": span.first, "currency": "XXX", "paid_minor": paid, "reversed_minor": back}
        for span, paid, back in zip(spans, sold, undone, strict=True)
    ]

    assert hub_money._net_bases(spans, days, "XXX") == expected


def test_a_mismatch_is_said_and_the_share_is_of_the_reported_sales(client, platform, business):
    contract(platform.client, {}, terms=PERCENT)
    sell(client, platform, "paid", "paid")
    totals(client, platform, [currency(paid=(2, 70_000))])

    share = get(business, platform.client)["revenue_share"]

    assert (share["reconciliation"], share["due_minor"]) == ("mismatch", 7_000)


def test_no_sales_report_this_month(platform, business):
    contract(platform.client, {}, terms=PERCENT)

    share = get(business, platform.client)["revenue_share"]

    assert (share["reconciliation"], share["sales"], share["due_minor"]) == ("no_report", [], None)
    assert share["reasons"] == ["report_missing"]


def test_sales_in_another_currency_are_never_converted(client, platform, business):
    contract(platform.client, {}, terms=PERCENT)
    sell(client, platform, "paid")
    totals(client, platform, [currency(paid=(1, 500), code="XTS"), currency(paid=(1, 31_337))], through_seq=1)

    share = get(business, platform.client)["revenue_share"]

    assert (share["due_minor"], share["reasons"]) == (None, ["currency_differs"])
    assert [r["currency"] for r in share["sales"]] == ["XTS", "XXX"]


def test_no_terms_gives_no_amount(client, platform, business):
    contract(platform.client, {})
    share = get(business, platform.client)["revenue_share"]
    assert (share["due_minor"], share["rate_bp"], share["reasons"]) == (None, None, ["no_terms"])


def test_a_split_month_takes_reversals_from_the_events(client, platform, business):
    first = cairo_today().replace(day=1)
    if cairo_today() == first:
        pytest.skip("day 1 has no earlier day in the month")
    contract(platform.client, {"starts_on": first + timedelta(days=1)}, terms=PERCENT)
    sell(client, platform, "paid", "paid", "reversed")
    totals(client, platform, [currency(paid=(2, 62_674), reversed_=(1, 31_337))], through_seq=3)

    share = get(business, platform.client)["revenue_share"]

    assert (share["reconciliation"], share["due_minor"], share["reasons"]) == ("matched", 3_134, [])


@pytest.mark.parametrize("matched", [True, False])
def test_a_contract_starting_mid_month_needs_matched_events(client, platform, business, matched):
    first = cairo_today().replace(day=1)
    if cairo_today() == first:
        pytest.skip("day 1 has no earlier day in the month")
    contract(platform.client, {"starts_on": first + timedelta(days=1)}, terms=PERCENT)
    sell(client, platform, "paid", "paid")
    totals(client, platform, [currency(paid=(2, 62_674 if matched else 70_000))])

    share = get(business, platform.client)["revenue_share"]

    if matched:
        assert (share["due_minor"], share["reasons"]) == (6_267, [])
    else:
        assert (share["due_minor"], share["reasons"]) == (None, ["not_reconciled"])


# --- the value is written by the contract write ----------------------------------------------------------------------


def test_the_value_is_set_by_the_contract_write_and_never_audited(clock, db):
    writer = sign_in(clock, "hub.writer@example.test", {"finance.manage": "all", "clients.business_metrics": "all"})
    client = make_client()

    made = create(writer, clock, client, version=first_version(upfront_minor=4_242_42))

    assert made["versions"][0]["upfront_minor"] == 4_242_42
    for action in ("finance.contract_created", "finance.contract_version_created"):
        assert all("424242" not in str(row.details) for row in events(action))
    assert events("finance.contract_created")


def test_a_negative_value_is_refused(clock, db):
    writer = sign_in(clock, "hub.writer2@example.test", {"finance.manage": "all"})
    writer.step_up(clock, "finance.contract")
    body = {"client": str(make_client().pk), "number": "N-1", "first_version": first_version(upfront_minor=-1)}
    assert writer.send("post", "/api/finance/contracts/", body).status_code == 400
