"""The revenue dashboard (design/finance.md §6; PR F8).

- **Who** (a blocker if wrong): the page needs ``finance.revenue`` AND ``clients.business_metrics``; cost, margin and
  the per-provider cost need ``servers.costs`` as well AND the cost API's rule (``server_costs.cost_scope``:
  ``servers.costs`` with a server read permission), and without them the answer carries NO such field. Every
  combination of the permissions (and each other finance permission instead) is read here.
- **What**: issued invoices minus credit notes by the month each was issued; void invoices and their credit notes
  out; payments, refunds and reversals change nothing; currencies kept apart; the unassigned row; per provider.
- **Margin**: the same currency, a converted one with the month's newest rate in the exact direction, ``no_rate``
  otherwise (an opposite rate is never inverted), two revenue currencies never added; one ``ROUND_HALF_UP`` per client
  and month.

Made-up amounts, in ``XXX``/``XTS`` (ISO 4217's "no currency" and "testing" codes) and ``JPY``/``KWD`` only where an
exponent other than 2 matters. Neutral names only.
"""

from __future__ import annotations

import itertools
import json
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from finance import revenue
from finance.models import (
    Contract,
    ContractVersion,
    CreditNote,
    FxRate,
    Invoice,
    Payment,
    ServerCostMonth,
)
from finance.server_costs import last_closed_month
from tests.fleet.conftest import make_client, make_server
from tests.rbac.conftest import make_user, sign_in

from .noise import without_random_values

pytestmark = pytest.mark.django_db
URL = "/api/finance/revenue/"
REVENUE, BUSINESS, COSTS, SEE = "finance.revenue", "clients.business_metrics", "servers.costs", "servers.view"
_numbers = itertools.count(1)

LAST = last_closed_month()
FIRST = revenue.shift(LAST, -11)
MID = revenue.shift(LAST, -3)


def day(month: date, n: int = 10) -> date:
    return month.replace(day=n)


@pytest.fixture
def staff(db):
    user, _secret = make_user(f"maker{next(_numbers)}@example.test")
    return user


def version(client, user, currency: str = "XXX") -> ContractVersion:
    contract = Contract.objects.create(client=client, number=f"R-{next(_numbers)}", created_by=user)
    return ContractVersion.objects.create(
        contract=contract,
        version=1,
        starts_on=date(2020, 1, 1),
        plan="Standard",
        base_fee_minor=1,
        currency=currency,
        billing_period="month",
        created_by=user,
    )


def invoice(client, user, *, issued_on: date | None, total: int, currency: str = "XXX", status: str = "issued"):
    """A row as the service leaves it (direct insert: the frozen-invoice trigger guards updates, not inserts)."""
    period = revenue.shift((issued_on or LAST).replace(day=1), -1)
    fields = {}
    if status != "draft":
        fields = {
            "number": f"T-{next(_numbers):05d}",
            "issued_on": issued_on,
            "due_on": issued_on + timedelta(days=14),
            "issued_at": timezone.now(),
            "snapshot": "{}",
            "snapshot_sha256": "0" * 64,
        }
    if status == "void":
        fields.update(voided_at=timezone.now(), void_reason="Made-up void.", void_reason_code="issued_in_error")
    return Invoice.objects.create(
        client=client,
        contract_version=version(client, user, currency),
        period=revenue.shift(date(2000, 1, 1), next(_numbers)),  # one invoice per client and period: a fresh one
        period_start=period,
        period_end=period,
        status=status,
        currency=currency,
        subtotal_minor=total,
        total_minor=total,
        built_at=timezone.now(),
        **fields,
    )


def credit(inv: Invoice, user, *, issued_on: date, amount: int) -> CreditNote:
    return CreditNote.objects.create(
        invoice=inv,
        number=f"CN-T-{next(_numbers):05d}",
        issued_on=issued_on,
        amount_minor=amount,
        currency=inv.currency,
        reason="Made-up credit.",
        snapshot="{}",
        snapshot_sha256="0" * 64,
        issued_by=user,
    )


def cost(server, month: date, amount: int, currency: str = "XXX", client=None, provider: str = "provider-a"):
    return ServerCostMonth.objects.create(
        server=server,
        month=month,
        client=client,
        provider=provider,
        plan="small",
        amount_minor=amount,
        currency=currency,
        days_counted=30,
    )


def rate(user, month: date, source: str, target: str, value: str) -> FxRate:
    return FxRate.objects.create(
        month=month, from_currency=source, to_currency=target, rate=Decimal(value), entered_by=user
    )


def reader(clock, *keys: str):
    return sign_in(clock, f"reader{next(_numbers)}@example.test", dict.fromkeys(keys, "all"))


def row_of(body: dict, client) -> dict:
    wanted = None if client is None else {"id": str(client.pk), "name": client.name}
    (row,) = [r for r in body["clients"] if r["client"] == wanted]
    return row


def cell(row: dict, month: date) -> dict:
    (found,) = [c for c in row["months"] if c["month"] == f"{month:%Y-%m}"]
    return found


def money(entries: list[dict]) -> dict[str, int]:
    return {e["currency"]: e["amount_minor"] for e in entries}


def keys_in(value) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in keys_in(v)}
    if isinstance(value, list):
        return {k for v in value for k in keys_in(v)}
    return set()


@pytest.fixture
def world(staff):
    """Client A with revenue and cost in XXX; an unassigned server's cost; a provider's cost."""
    a = make_client(name="Client A")
    server = make_server(label="srv-a", client=a, provider="provider-a")
    spare = make_server(label="spare", provider="provider-b")
    invoice(a, staff, issued_on=day(MID), total=100_000)
    cost(server, MID, 30_000, client=a)
    cost(spare, MID, 5_000, provider="provider-b")
    return a


# --- who (the blocker) -----------------------------------------------------------------------------------------------

OTHERS = ("finance.view", "finance.manage", "finance.record_payment", "servers.view", "clients.view", "audit.view")


@pytest.mark.parametrize(
    "keys",
    [
        (),
        (REVENUE,),
        (BUSINESS,),
        (COSTS,),
        (REVENUE, COSTS),
        (BUSINESS, COSTS),
        OTHERS,
        (*OTHERS, BUSINESS, COSTS),
        (*OTHERS, REVENUE, COSTS),
    ],
)
def test_without_revenue_or_business_metrics_the_page_is_refused_with_no_number(clock, world, keys):
    response = reader(clock, *keys).get(URL)
    assert response.status_code == 403
    body = response.content.decode()
    assert "100000" not in body and "30000" not in body and "Client A" not in body
    assert response.json()["code"] in ("permission_denied", "not_authenticated")


def test_signed_out_is_refused(client, world):
    assert client.get(URL).status_code in (401, 403)


COST_KEYS = {"cost", "cost_total", "cost_minor", "margin", "providers", "missing", "converted"}


@pytest.mark.parametrize("extra", [(), ("finance.view",), ("finance.manage",), ("servers.view",), OTHERS])
def test_without_servers_costs_the_answer_has_no_cost_margin_or_provider_field(clock, world, extra):
    response = reader(clock, REVENUE, BUSINESS, *extra).get(URL)
    assert response.status_code == 200, response.content
    body = response.json()
    assert keys_in(body) & COST_KEYS == set()
    assert body["columns"] == ["revenue"] and "cost" not in body["fleet"]
    text = without_random_values(json.dumps(body))
    assert "30000" not in text and "5000" not in text and "provider" not in text  # no cost anywhere, not even hidden
    assert [r["client"]["name"] for r in body["clients"]] == ["Client A"]  # no unassigned row: it is cost only
    assert money(cell(row_of(body, world), MID)["revenue"]) == {"XXX": 100_000}


@pytest.mark.parametrize("extra", [(), ("finance.view",)])
def test_with_all_three_the_answer_has_cost_margin_providers_and_the_unassigned_row(clock, world, extra):
    body = reader(clock, REVENUE, BUSINESS, COSTS, SEE, *extra).get(URL).json()
    assert body["columns"] == ["revenue", "cost", "margin"]
    a = cell(row_of(body, world), MID)
    assert money(a["revenue"]) == {"XXX": 100_000} and money(a["cost"]) == {"XXX": 30_000}
    assert a["margin"] == {"state": "ok", "currency": "XXX", "amount_minor": 70_000, "cost_minor": 30_000,
                           "converted": False}  # fmt: skip
    unassigned = row_of(body, None)
    assert body["clients"][-1] is unassigned or body["clients"][-1] == unassigned  # last
    assert money(cell(unassigned, MID)["cost"]) == {"XXX": 5_000} and cell(unassigned, MID)["revenue"] == []
    assert cell(unassigned, MID)["margin"]["amount_minor"] == -5_000
    assert {p["provider"]: money(p["total"]) for p in body["providers"]} == {
        "provider-a": {"XXX": 30_000},
        "provider-b": {"XXX": 5_000},
    }
    (fleet_cost,) = [m for m in body["fleet"]["cost"] if m["month"] == f"{MID:%Y-%m}"]
    assert money(fleet_cost["amounts"]) == {"XXX": 35_000}


@pytest.mark.parametrize("extra", [(), ("clients.view",), ("audit.view", "finance.record_payment")])
def test_servers_costs_without_a_server_read_permission_shows_no_cost_margin_or_provider(
    clock, world, monkeypatch, extra
):
    """The cost API shows such a reader nothing (servers.costs alone reads no server); nor does the dashboard."""

    def boom(*args, **kwargs):
        raise AssertionError("cost read without a cost scope")

    monkeypatch.setattr(revenue, "cost_totals", boom)
    monkeypatch.setattr(revenue, "rates", boom)
    actor = reader(clock, REVENUE, BUSINESS, COSTS, *extra)
    assert actor.get(f"/api/finance/cost-months/?month={MID:%Y-%m}").json()["results"] == []
    response = actor.get(URL)
    assert response.status_code == 200, response.content
    body = response.json()
    assert keys_in(body) & COST_KEYS == set()
    assert body["columns"] == ["revenue"] and "cost" not in body["fleet"] and "providers" not in body
    text = without_random_values(json.dumps(body))
    assert "30000" not in text and "5000" not in text and "provider" not in text


@pytest.mark.parametrize(
    "extra",
    [
        (),
        (COSTS,),
        (SEE,),
        (COSTS, SEE),
        (COSTS, "servers.manage"),
        (COSTS, "servers.set_host_key"),
        ("finance.view",),
        (COSTS, "finance.view"),
    ],
)
def test_the_dashboard_shows_cost_exactly_when_the_cost_api_does_and_servers_costs_is_held(clock, world, extra):
    """One rule (``cost_scope``) for both reads; the dashboard asks for servers.costs on top of it (§6.2)."""
    actor = reader(clock, REVENUE, BUSINESS, *extra)
    api = actor.get(f"/api/finance/cost-months/?month={MID:%Y-%m}")
    api_shows = api.status_code == 200 and bool(api.json()["results"])
    body = actor.get(URL).json()
    shows = body["columns"] == ["revenue", "cost", "margin"]
    assert shows == (api_shows and COSTS in extra)
    assert (keys_in(body) & COST_KEYS != set()) == shows


def test_the_dashboard_and_the_cost_api_use_the_same_check():
    from finance import cost_views, server_costs

    assert revenue.cost_scope is server_costs.cost_scope
    assert cost_views.cost_scope is server_costs.cost_scope


def test_the_api_refuses_before_reading_anything(clock, world, monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("read before the permission check")

    for name in ("revenue_totals", "cost_totals", "rates"):
        monkeypatch.setattr(revenue, name, boom)
    assert reader(clock, REVENUE, COSTS).get(URL).status_code == 403
    assert reader(clock, BUSINESS, COSTS).get(URL).status_code == 403


def test_without_servers_costs_no_cost_or_rate_is_even_read(clock, world, monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("cost read without servers.costs")

    monkeypatch.setattr(revenue, "cost_totals", boom)
    monkeypatch.setattr(revenue, "rates", boom)
    assert reader(clock, REVENUE, BUSINESS).get(URL).status_code == 200


# --- the window ------------------------------------------------------------------------------------------------------


def test_the_window_is_the_last_twelve_closed_months_oldest_first(clock, staff):
    a = make_client(name="Client A")
    invoice(a, staff, issued_on=day(FIRST, 1), total=1)
    invoice(a, staff, issued_on=day(revenue.shift(FIRST, -1), 28), total=1_000)  # before the window
    invoice(a, staff, issued_on=timezone.localdate(), total=7_000)  # the open month: never shown
    body = reader(clock, REVENUE, BUSINESS).get(URL).json()
    assert body["months"] == [f"{revenue.shift(FIRST, n):%Y-%m}" for n in range(12)]
    assert body["months"][-1] == f"{LAST:%Y-%m}"
    row = row_of(body, a)
    assert [money(c["revenue"]) for c in row["months"]] == [{"XXX": 1}] + [{}] * 11
    assert money(row["revenue_total"]) == {"XXX": 1}
    assert body["payments_linked"] is False


# --- revenue ---------------------------------------------------------------------------------------------------------


def test_revenue_is_issued_invoices_minus_credit_notes_by_the_month_each_was_issued(clock, staff):
    a = make_client(name="Client A")
    early = revenue.shift(MID, -2)
    first = invoice(a, staff, issued_on=day(early), total=50_000)
    invoice(a, staff, issued_on=day(MID, 3), total=20_000, status="overdue")  # overdue still counts
    credit(first, staff, issued_on=day(MID, 20), amount=8_000)  # reduces MID (its own month), not ``early``
    credit(first, staff, issued_on=day(early, 25), amount=1_000)
    invoice(a, staff, issued_on=None, total=99_999, status="draft")  # a draft is no revenue
    body = reader(clock, REVENUE, BUSINESS).get(URL).json()
    row = row_of(body, a)
    assert money(cell(row, early)["revenue"]) == {"XXX": 49_000}
    assert money(cell(row, MID)["revenue"]) == {"XXX": 12_000}
    assert money(row["revenue_total"]) == {"XXX": 61_000}


def test_a_month_whose_credit_notes_exceed_its_invoices_is_negative(clock, staff):
    a = make_client(name="Client A")
    old = invoice(a, staff, issued_on=day(revenue.shift(FIRST, -2)), total=40_000)  # issued before the window
    credit(old, staff, issued_on=day(MID), amount=40_000)
    row = row_of(reader(clock, REVENUE, BUSINESS).get(URL).json(), a)
    assert money(cell(row, MID)["revenue"]) == {"XXX": -40_000}


def test_void_invoices_and_their_credit_notes_are_left_out(clock, staff):
    a = make_client(name="Client A")
    kept = invoice(a, staff, issued_on=day(MID), total=10_000)
    gone = invoice(a, staff, issued_on=day(MID), total=70_000, status="void")
    credit(gone, staff, issued_on=day(MID), amount=5_000)
    credit(kept, staff, issued_on=day(MID), amount=2_000)
    row = row_of(reader(clock, REVENUE, BUSINESS).get(URL).json(), a)
    assert money(cell(row, MID)["revenue"]) == {"XXX": 8_000}


def test_payments_refunds_and_reversals_never_change_revenue(clock, staff):
    a = make_client(name="Client A")
    invoice(a, staff, issued_on=day(MID), total=10_000)
    actor = reader(clock, REVENUE, BUSINESS)
    before = actor.get(URL).json()
    common = {"client": a, "currency": "XXX", "received_on": day(MID), "recorded_by": staff,
              "recorded_at": timezone.now()}  # fmt: skip
    paid = Payment.objects.create(kind="payment", method="cash", amount_minor=10_000, **common)
    Payment.objects.create(kind="refund", method="cash", amount_minor=3_000, **common)
    Payment.objects.create(kind="reversal", method="cash", amount_minor=10_000, reverses=paid, reason="Made up.",
                           **common)  # fmt: skip
    assert actor.get(URL).json() == before


def test_currencies_are_kept_apart_per_client_and_in_the_fleet_totals(clock, staff):
    a, b = make_client(name="Client A"), make_client(name="Client B")
    invoice(a, staff, issued_on=day(MID), total=10_000, currency="XXX")
    invoice(a, staff, issued_on=day(MID, 12), total=500, currency="JPY")
    invoice(b, staff, issued_on=day(MID), total=2_000, currency="XXX")
    body = reader(clock, REVENUE, BUSINESS).get(URL).json()
    assert [r["client"]["name"] for r in body["clients"]] == ["Client A", "Client B"]
    entries = cell(row_of(body, a), MID)["revenue"]
    assert entries == [
        {"currency": "JPY", "amount_minor": 500, "exponent": 0},
        {"currency": "XXX", "amount_minor": 10_000, "exponent": 2},
    ]
    (fleet,) = [m for m in body["fleet"]["revenue"] if m["month"] == f"{MID:%Y-%m}"]
    assert money(fleet["amounts"]) == {"JPY": 500, "XXX": 12_000}


def test_the_sums_run_in_the_database_with_integers(clock, staff):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    a = make_client(name="Client A")
    for _ in range(3):
        invoice(a, staff, issued_on=day(MID), total=9_007_199_254_740_993)  # above 2**53: a float would lose it
    user = reader(clock, REVENUE, BUSINESS).user
    with CaptureQueriesContext(connection) as queries:
        got = revenue.revenue_totals(user, revenue.window()).get(a.pk, MID)
    money_reads = [q["sql"] for q in queries if "finance_invoice" in q["sql"] or "finance_creditnote" in q["sql"]]
    assert len(money_reads) == 2 and all("SUM(" in sql and "GROUP BY" in sql for sql in money_reads)
    assert got == {"XXX": 27_021_597_764_222_979} and type(got["XXX"]) is int


# --- margin ----------------------------------------------------------------------------------------------------------


def test_a_cost_in_another_currency_needs_the_months_rate_in_that_exact_direction(clock, staff):
    a = make_client(name="Client A")
    server = make_server(label="srv", client=a)
    invoice(a, staff, issued_on=day(MID), total=100_000, currency="XTS")
    cost(server, MID, 1_000, currency="XXX", client=a)
    actor = reader(clock, REVENUE, BUSINESS, COSTS, SEE)
    assert cell(row_of(actor.get(URL).json(), a), MID)["margin"] == {
        "state": "no_rate", "currency": "XTS", "missing": ["XXX"]
    }  # fmt: skip
    rate(staff, MID, "XTS", "XXX", "2")  # the other way round: never inverted
    rate(staff, revenue.shift(MID, -1), "XXX", "XTS", "3")  # another month: not this one's
    assert cell(row_of(actor.get(URL).json(), a), MID)["margin"]["state"] == "no_rate"
    rate(staff, MID, "XXX", "XTS", "40")
    rate(staff, MID, "XXX", "XTS", "50")  # the newest wins
    margin = cell(row_of(actor.get(URL).json(), a), MID)["margin"]
    assert margin == {"state": "ok", "currency": "XTS", "amount_minor": 50_000, "cost_minor": 50_000,
                      "converted": True}  # fmt: skip
    assert cell(row_of(actor.get(URL).json(), a), revenue.shift(MID, -1))["margin"] is None  # no data that month


def test_the_converted_cost_is_rounded_once_per_client_and_month_half_up(staff):
    known = {(MID, "XXX", "XTS"): Decimal("0.0025"), (MID, "JPY", "XTS"): Decimal("0.005")}
    # 100 x 0.0025 = 0.25 and 100 JPY (exponent 0) x 0.005 x 10**2 = 50: one rounding of 50.25 -> 50
    assert revenue.margin(MID, {"XTS": 1_000}, {"XXX": 100, "JPY": 100}, known)["cost_minor"] == 50
    # 0.5 exactly goes up (ROUND_HALF_UP), once for the month, not per currency (0.25 + 0.25 = 0.5 -> 1)
    known = {(MID, "XXX", "XTS"): Decimal("0.0025"), (MID, "XBA", "XTS"): Decimal("0.0025")}
    margin = revenue.margin(MID, {"XTS": 1_000}, {"XXX": 100, "XBA": 100}, known)
    assert margin["cost_minor"] == 1 and margin["amount_minor"] == 999
    # rounding per currency would give 0 + 0 = 0: the rule is one rounding of the sum
    # exponents: 1.000 KWD (3 decimals, 1000 minor) at 3.25 XTS each = 3.25 XTS = 325 minor
    assert revenue.margin(MID, {"XTS": 0}, {"KWD": 1_000}, {(MID, "KWD", "XTS"): Decimal("3.25")})["cost_minor"] == 325
    # a large amount stays exact
    big = revenue.margin(MID, {"XTS": 0}, {"XXX": 9_007_199_254_740_993}, {(MID, "XXX", "XTS"): Decimal("1.5")})
    assert big["cost_minor"] == 13_510_798_882_111_490  # 13 510 798 882 111 489.5 -> half up


def test_two_revenue_currencies_give_no_margin(staff):
    assert revenue.margin(MID, {"XTS": 1, "XXX": 1}, {"XXX": 1}, {}) == {"state": "several_currencies"}
    assert revenue.margin(MID, {}, {"XTS": 1, "XXX": 1}, {}) == {"state": "several_currencies"}
    assert revenue.margin(MID, {}, {}, {}) is None
    assert revenue.margin(MID, {"XXX": 9}, {}, {}) == {
        "state": "ok", "currency": "XXX", "amount_minor": 9, "cost_minor": 0, "converted": False
    }  # fmt: skip


def test_a_reader_without_servers_costs_sees_no_rate(clock, staff):
    """Rates feed only the margin: a reader without servers.costs gets no margin, and no rate either."""
    a = make_client(name="Client A")
    invoice(a, staff, issued_on=day(MID), total=10)
    rate(staff, MID, "XXX", "XTS", "2")
    body = reader(clock, REVENUE, BUSINESS).get(URL).json()
    assert "rate" not in json.dumps(body)


# --- ?period= ---------------------------------------------------------------------------------------------------------


def test_lifetime_holds_what_is_older_than_the_default_window(clock, staff, world):
    old = revenue.shift(LAST, -30)
    invoice(world, staff, issued_on=day(old), total=7_000)
    actor = reader(clock, REVENUE, BUSINESS, COSTS, SEE)
    default = actor.get(URL).json()
    assert "period" not in default and money(row_of(default, world)["revenue_total"]) == {"XXX": 100_000}
    body = actor.get(f"{URL}?period=lifetime").json()
    assert body["period"]["name"] == "lifetime" and body["series_truncated"] is False
    assert body["months"][0] == f"{old:%Y-%m}" and body["months"][-1] == f"{timezone.localdate():%Y-%m}"
    row = row_of(body, world)
    assert money(row["revenue_total"]) == {"XXX": 107_000} and money(row["cost_total"]) == {"XXX": 30_000}
    assert cell(row, MID)["margin"]["amount_minor"] == 70_000 and cell(row, MID)["complete"] is True
    now = row["months"][-1]  # the open month: no cost or margin is made up for it
    assert now["complete"] is False and now["cost"] is None and now["margin"] is None


def test_a_custom_range_narrows_revenue_to_its_days_and_counts_cost_for_whole_months(clock, staff, world):
    invoice(world, staff, issued_on=day(MID, 20), total=1)
    actor = reader(clock, REVENUE, BUSINESS, COSTS, SEE)
    body = actor.get(f"{URL}?period=custom&from={day(MID, 1)}&to={day(MID, 15)}").json()
    row = row_of(body, world)
    assert body["months"] == [f"{MID:%Y-%m}"] and money(row["revenue_total"]) == {"XXX": 100_000}
    assert row["months"][0]["complete"] is False and row["cost_total"] == []
    last = revenue.shift(MID, 1) - timedelta(days=1)
    whole = actor.get(f"{URL}?period=custom&from={MID}&to={last}").json()
    assert money(row_of(whole, world)["cost_total"]) == {"XXX": 30_000}


def test_the_month_series_is_bounded_and_the_totals_are_not(clock, staff, world, monkeypatch):
    monkeypatch.setattr(revenue, "MAX_MONTHS", 2)
    body = reader(clock, REVENUE, BUSINESS).get(f"{URL}?period=lifetime").json()
    assert len(body["months"]) == 2 and body["series_truncated"] is True
    assert money(row_of(body, world)["revenue_total"]) == {"XXX": 100_000}
    assert keys_in(body) & COST_KEYS == set()


@pytest.mark.parametrize("name", ["7d", "30d", "this_month", "last_month", "this_year", "lifetime"])
def test_every_period_is_answered(clock, world, name):
    response = reader(clock, REVENUE, BUSINESS, COSTS, SEE).get(f"{URL}?period={name}")
    assert response.status_code == 200, response.content


def test_a_bad_period_is_400_and_permission_comes_first(clock, world):
    assert reader(clock, REVENUE, BUSINESS).get(f"{URL}?period=never").status_code == 400
    assert sign_in(clock, "other@example.test", {REVENUE: "all"}).get(f"{URL}?period=never").status_code == 403
