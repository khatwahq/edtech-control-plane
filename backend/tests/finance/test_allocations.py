"""What a payment pays (design/finance.md §1.3; PR F4b, decision 48): recorded, a payment received is applied to the
client's oldest open invoices in its currency (by due date, then number), in whole minor units; the rest is credit;
the person is asked only when it is not obvious; Undo ends exactly that payment's allocations and is refused while a
later payment rests on them; everything is append-only, in the database too; two payments at once never over-apply;
the overdue warning, Today and the void follow; audit events name the invoices and never an amount. Neutral names,
made-up numbers in ``XXX``; "today" is fixed (3 February 2027, Cairo)."""

from __future__ import annotations

import threading
from datetime import date
from types import SimpleNamespace

import pytest
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.utils import timezone

from accounts.services import STEP_UP_PURPOSES
from audit.models import AuditEvent
from finance import allocations, invoices, overdue, settlement
from finance.models import Invoice, Payment, PaymentAllocation, PaymentAllocationChangeError
from notifications.models import Alert
from rbac import catalog
from tests.accounts.test_review_blockers import _run_named
from tests.rbac.test_staff_races import RACE, _join

from . import test_invoices as kit
from .conftest import events, sign_in
from .test_invoices import BASE_FEE, PERIOD, contracted, credit, issued, path, void
from .test_payments import body, client_payments, paid, pay, payment_path, reverse

boss = kit.boss
today = kit.today
_forget_keys = kit._forget_keys

pytestmark = pytest.mark.django_db

PURPOSE = "finance.payment"
MISSING = "00000000-0000-4000-8000-000000000042"
DUE = date(2027, 2, 17)  # issued on 3 February with 14 days of terms
DECEMBER = date(2026, 12, 1)
BOSS = {"finance.manage": "all", "finance.view": "all", "clients.business_metrics": "all"}
ACCOUNTANT = {"finance.view": "all", "finance.record_payment": "all", "clients.business_metrics": "all"}


@pytest.fixture(autouse=True)
def _same_day(monkeypatch, today):
    monkeypatch.setattr(overdue, "cairo_today", lambda now=None: today["day"])


@pytest.fixture
def accountant(db, clock):
    """What the default "Finance" role holds (FQ8): payments, invoices and the business numbers."""
    return sign_in(clock, "accountant@example.test", ACCOUNTANT)


@pytest.fixture
def no_sales(db, clock):
    """Records payments and reads invoices, but not the client's business numbers."""
    return sign_in(clock, "no.sales@example.test", {"finance.view": "all", "finance.record_payment": "all"})


@pytest.fixture
def recorder_only(db, clock):
    return sign_in(clock, "recorder.only@example.test", {"finance.record_payment": "all"})


@pytest.fixture
def viewer(db, clock):
    return sign_in(clock, "viewer@example.test", {"finance.view": "all"})


def _pk(payment) -> str:
    if isinstance(payment, str):
        return payment
    return payment["id"] if isinstance(payment, dict) else str(payment.pk)


def undo(actor, clock, payment, *, step_up: bool = True):
    if step_up:
        actor.step_up(clock, PURPOSE)
    return actor.send("post", payment_path(_pk(payment), "undo"), {})


def apply(actor, clock, payment):
    actor.step_up(clock, PURPOSE)
    return actor.send("post", payment_path(_pk(payment), "apply"), {})


def refusal(response) -> str:
    return response.json()["code"]


def read(actor, invoice: Invoice) -> dict:
    response = actor.get(path(invoice.pk))
    assert response.status_code == 200, response.content
    return response.json()


def fresh(invoice: Invoice) -> Invoice:
    return Invoice.objects.get(pk=invoice.pk)


def issue_period(actor, clock, platform, period: date) -> Invoice:
    invoices.generate_drafts(period)
    draft = Invoice.objects.exclude(status="void").get(client=platform.client, period=period)
    response = kit.issue(actor, clock, draft)
    assert response.status_code == 200, response.content
    return fresh(draft)


def two_open(boss, clock) -> tuple:
    """A client with two issued invoices of BASE_FEE: December's (the lower number) and January's, both due DUE."""
    platform = contracted(boss, clock, commission=None)
    return platform, issue_period(boss, clock, platform, DECEMBER), issue_period(boss, clock, platform, PERIOD)


def in_other_currency(boss, clock, platform, period: date, currency: str = "YYY") -> Invoice:
    """An issued invoice of the client in another currency: the draft's currency is changed before it is issued (a
    draft may change; a contract version in another currency would give the same)."""
    invoices.generate_drafts(period)
    draft = Invoice.objects.exclude(status="void").get(client=platform.client, period=period)
    with connection.cursor() as cursor:
        cursor.execute("UPDATE finance_invoice SET currency = %s WHERE id = %s", [currency, str(draft.pk)])
    response = kit.issue(boss, clock, draft)
    assert response.status_code == 200, response.content
    assert fresh(draft).currency == currency
    return fresh(draft)


def rows_of(payment) -> list[PaymentAllocation]:
    return list(PaymentAllocation.objects.filter(payment_id=_pk(payment)).order_by("applied_at", "id"))


def active(payment) -> list[PaymentAllocation]:
    return [row for row in rows_of(payment) if row.undone_at is None]


def shares(payment) -> list[tuple[str, int, int]]:
    rows = sorted(active(payment), key=lambda row: (row.invoice.due_on, row.invoice.number))
    return [(str(row.invoice_id), row.amount_minor, row.left_minor) for row in rows]


# --- the rule ---------------------------------------------------------------------------------------------------------


def test_no_permission_and_no_step_up_purpose_was_added():
    assert PURPOSE in STEP_UP_PURPOSES
    keys = {p.key for p in catalog.permissions() if p.key.startswith("finance.")}
    assert keys == {"finance.view", "finance.manage", "finance.record_payment", "finance.revenue"}


@pytest.mark.parametrize(
    ("amount", "owed", "expected"),
    [
        (0, [10, 20], [0, 0]),
        (10, [10, 20], [10, 0]),
        (25, [10, 20], [10, 15]),
        (30, [10, 20], [10, 20]),
        (99, [10, 20], [10, 20]),  # the rest is credit
        (7, [], []),
        (1, [0, 5], [0, 1]),
        (10**13, [10**12, 10**12 + 1], [10**12, 10**12 + 1]),
    ],
)
def test_split_takes_each_invoice_in_full_while_the_money_lasts(amount, owed, expected):
    got = allocations.split(amount, owed)
    assert got == expected
    assert sum(got) <= amount and all(0 <= take <= value for take, value in zip(got, owed, strict=True))
    assert all(type(take) is int for take in got)


@pytest.mark.parametrize(("amount", "owed"), [(1.5, [2]), (2, [1.0]), (-1, [2]), (2, [-1]), ("2", [2]), (True, [1])])
def test_split_takes_whole_numbers_only(amount, owed):
    with pytest.raises(ValueError):
        allocations.split(amount, owed)


def test_oldest_first_is_by_due_date_then_number():
    def item(due, number):
        return allocations.Open(SimpleNamespace(due_on=due, number=number, pk=number), 1, False)

    found = [item(date(2027, 3, 1), "A-1"), item(date(2027, 2, 1), "A-3"), item(date(2027, 2, 1), "A-2")]
    assert [x.invoice.number for x in sorted(found, key=allocations._oldest_first)] == ["A-2", "A-3", "A-1"]


# --- recording applies it ---------------------------------------------------------------------------------------------


def test_a_payment_pays_the_oldest_invoice_in_full_and_the_next_one_partly(boss, accountant, clock):
    platform, older, newer = two_open(boss, clock)
    assert older.number < newer.number
    answer = paid(accountant, clock, platform.client, amount_minor=BASE_FEE + 1_200)
    result = answer["result"]
    assert result["outcome"] == "applied" and result["credit_minor"] == 0 and result["currency"] == "XXX"
    assert [(i["number"], i["amount_minor"], i["left_minor"]) for i in result["invoices"]] == [
        (older.number, BASE_FEE, 0),
        (newer.number, 1_200, BASE_FEE - 1_200),
    ]
    assert shares(answer) == [(str(older.pk), BASE_FEE, 0), (str(newer.pk), 1_200, BASE_FEE - 1_200)]
    assert [(i["invoice_number"], i["amount_minor"]) for i in answer["applied_to"]] == [
        (older.number, BASE_FEE),
        (newer.number, 1_200),
    ]
    assert answer["credit_minor"] == 0 and answer["can_undo"] is True and answer["can_apply"] is False
    first, second = read(accountant, older), read(accountant, newer)
    assert (first["payment_status"], first["outstanding_minor"]) == ("paid", 0)
    assert (second["payment_status"], second["outstanding_minor"]) == ("partly_paid", BASE_FEE - 1_200)
    assert [(p["payment"], p["amount_minor"], p["payment_amount_minor"]) for p in second["payments"]] == [
        (answer["id"], 1_200, BASE_FEE + 1_200)
    ]
    assert fresh(older).version == older.version + 1 and fresh(newer).version == newer.version + 1
    assert fresh(older).status == "issued"  # paid is computed, never stored


def test_due_date_comes_before_the_number(boss, accountant, clock, today):
    platform = contracted(boss, clock, commission=None)
    today["day"] = date(2027, 2, 10)
    later_due = issue_period(boss, clock, platform, DECEMBER)  # the lower number, due on 24 February
    today["day"] = date(2027, 2, 3)
    sooner_due = issue_period(boss, clock, platform, PERIOD)  # the higher number, due on 17 February
    assert later_due.number < sooner_due.number and sooner_due.due_on < later_due.due_on
    answer = paid(accountant, clock, platform.client, amount_minor=500)
    assert shares(answer) == [(str(sooner_due.pk), 500, BASE_FEE - 500)]


def test_what_is_left_after_every_open_invoice_is_credit(boss, accountant, clock):
    platform, *_ = two_open(boss, clock)
    answer = paid(accountant, clock, platform.client, amount_minor=2 * BASE_FEE + 777)
    assert answer["result"]["credit_minor"] == 777 and answer["credit_minor"] == 777
    assert [i["left_minor"] for i in answer["result"]["invoices"]] == [0, 0]
    later = paid(accountant, clock, platform.client, amount_minor=5_000, method="cash")
    assert later["result"]["outcome"] == "no_open_invoice" and later["result"]["invoices"] == []
    assert later["credit_minor"] == 5_000 and later["can_apply"] is False and rows_of(later) == []


def test_credit_notes_and_earlier_payments_lower_what_is_applied(boss, accountant, clock):
    platform, older, newer = two_open(boss, clock)
    assert credit(boss, clock, older, 23_456).status_code == 201
    first = paid(accountant, clock, platform.client, amount_minor=50_000)
    assert shares(first) == [(str(older.pk), 50_000, 50_000)]
    second = paid(accountant, clock, platform.client, amount_minor=60_000, method="cash")
    assert shares(second) == [(str(older.pk), 50_000, 0), (str(newer.pk), 10_000, BASE_FEE - 10_000)]
    assert settlement.paid_minor(boss.user, older, "finance.manage") == 100_000


def test_a_client_without_an_open_invoice_keeps_the_payment_as_credit(accountant, boss, clock):
    platform = contracted(boss, clock, commission=None)
    answer = paid(accountant, clock, platform.client, amount_minor=4_000)
    assert answer["result"] == {
        "outcome": "no_open_invoice",
        "currency": "XXX",
        "exponent": 2,
        "invoices": [],
        "credit_minor": 4_000,
    }
    assert answer["applied_to"] == [] and answer["credit_minor"] == 4_000 and answer["can_undo"] is False


def test_a_draft_or_void_invoice_is_never_paid(boss, accountant, clock):
    platform = contracted(boss, clock, commission=None)
    voided = issue_period(boss, clock, platform, DECEMBER)
    assert void(boss, clock, voided).status_code == 200
    invoices.generate_drafts(PERIOD)  # January stays a draft
    answer = paid(accountant, clock, platform.client, amount_minor=4_000)
    assert answer["result"]["outcome"] == "no_open_invoice" and rows_of(answer) == []


def test_a_refund_is_never_applied_and_takes_no_apply(boss, accountant, clock):
    platform, older, _ = two_open(boss, clock)
    refund = paid(accountant, clock, platform.client, kind="refund", amount_minor=1_000, method="cash")
    assert refund["result"] is None and refund["applied_to"] == [] and refund["credit_minor"] is None
    for value in (True, False):
        response = pay(accountant, clock, platform.client, kind="refund", amount_minor=1_000, apply=value)
        assert response.status_code == 400 and refusal(response) == "invalid_apply"
    response = pay(accountant, clock, platform.client, apply="yes")
    assert response.status_code == 400
    assert read(accountant, older)["payment_status"] == "unpaid"


# --- asked only when it is not obvious --------------------------------------------------------------------------------


def test_several_currencies_ask_first_and_spend_no_code(boss, accountant, clock):
    platform = contracted(boss, clock, commission=None)
    ours = issue_period(boss, clock, platform, DECEMBER)
    theirs = in_other_currency(boss, clock, platform, PERIOD)
    before = Payment.objects.count()
    response = pay(accountant, clock, platform.client, amount_minor=5_000)
    assert response.status_code == 409 and refusal(response) == "apply_choice"
    assert response.json()["currencies"] == ["XXX", "YYY"] and Payment.objects.count() == before
    # the code was not spent: the answer goes with the same one
    answer = accountant.send("post", client_payments(platform.client), body(amount_minor=5_000, apply=True))
    assert answer.status_code == 201, answer.content
    assert shares(answer.json()) == [(str(ours.pk), 5_000, BASE_FEE - 5_000)]
    kept = paid(accountant, clock, platform.client, amount_minor=6_000, currency="YYY", method="cash", apply=False)
    assert kept["result"]["outcome"] == "kept" and kept["credit_minor"] == 6_000 and rows_of(kept) == []
    assert read(accountant, theirs)["payment_status"] == "unpaid"
    assert kept["can_apply"] is True  # a YYY invoice is open: Apply is offered


def test_a_currency_no_open_invoice_uses_asks_to_check_it_or_keep_credit(boss, accountant, clock):
    platform = contracted(boss, clock, commission=None)
    issue_period(boss, clock, platform, DECEMBER)
    response = pay(accountant, clock, platform.client, amount_minor=5_000, currency="ZZZ")
    assert response.status_code == 409 and refusal(response) == "currency_not_open"
    assert response.json()["currencies"] == ["XXX"]
    response = pay(accountant, clock, platform.client, amount_minor=5_000, currency="ZZZ", apply=True)
    assert response.status_code == 409 and refusal(response) == "currency_not_open"
    kept = paid(accountant, clock, platform.client, amount_minor=5_000, currency="ZZZ", apply=False)
    assert kept["result"]["outcome"] == "kept" and kept["credit_minor"] == 5_000 and kept["can_apply"] is False


def test_one_currency_is_applied_without_asking_and_false_keeps_it(boss, accountant, clock):
    platform, older, _ = two_open(boss, clock)
    kept = paid(accountant, clock, platform.client, amount_minor=5_000, apply=False)
    assert kept["result"]["outcome"] == "kept" and rows_of(kept) == [] and kept["can_apply"] is True
    assert read(accountant, older)["payment_status"] == "unpaid"


def test_a_recorder_who_cannot_see_invoices_records_credit(boss, recorder_only, clock):
    platform, *_ = two_open(boss, clock)
    answer = paid(recorder_only, clock, platform.client, amount_minor=5_000)
    assert answer["result"]["outcome"] == "no_invoice_access" and rows_of(answer) == []
    assert answer["can_undo"] is False and answer["can_apply"] is False
    response = apply(recorder_only, clock, answer)
    assert response.status_code == 403 and refusal(response) == "permission_denied"


def test_an_open_invoice_with_a_hidden_commission_keeps_the_payment_as_credit(boss, no_sales, accountant, clock):
    platform = contracted(boss, clock)  # hybrid terms: a commission line, its totals hidden from no_sales
    kit.report(platform)
    invoice = issued(boss, clock, platform)
    answer = paid(no_sales, clock, platform.client, amount_minor=5_000)
    assert answer["result"]["outcome"] == "commission_hidden" and rows_of(answer) == []
    assert answer["can_apply"] is False
    response = apply(no_sales, clock, answer)
    assert response.status_code == 403 and refusal(response) == "business_numbers_hidden"
    assert [e.outcome for e in events("finance.payment_applied")] == ["refused"]
    # someone with the business numbers applies it; the reader without them sees no amount of it
    assert apply(accountant, clock, answer).status_code == 201
    seen = no_sales.get(payment_path(answer["id"])).json()
    assert [(i["invoice"], i["amount_minor"], i["left_minor"]) for i in seen["applied_to"]] == [
        (str(invoice.pk), None, None)
    ]
    assert seen["credit_minor"] is None
    response = undo(no_sales, clock, answer)
    assert response.status_code == 403 and refusal(response) == "business_numbers_hidden"
    assert active(answer)


# --- undo -------------------------------------------------------------------------------------------------------------


def test_undo_ends_exactly_that_payments_allocations_and_keeps_them(boss, accountant, clock):
    platform, older, newer = two_open(boss, clock)
    first = paid(accountant, clock, platform.client, amount_minor=50_000)  # half of December
    second = paid(accountant, clock, platform.client, amount_minor=BASE_FEE, method="cash")  # December's rest, January
    third = paid(accountant, clock, platform.client, amount_minor=1_000, method="wallet")  # January's

    response = undo(accountant, clock, third)
    assert response.status_code == 200, response.content
    data = response.json()
    assert data["result"]["outcome"] == "undone" and data["result"]["credit_minor"] == 1_000
    assert data["result"]["invoices"] == []  # January was already open
    assert data["applied_to"] == [] and data["credit_minor"] == 1_000 and data["can_apply"] is True
    assert active(third) == [] and len(rows_of(third)) == 1  # kept, marked undone
    (row,) = rows_of(third)
    assert row.undone_by_id == accountant.user.pk and row.undone_at is not None
    assert active(first) and active(second)  # nothing else moved
    assert read(accountant, newer)["outstanding_minor"] == BASE_FEE - 50_000

    response = undo(accountant, clock, second)
    assert response.status_code == 200
    assert response.json()["result"]["invoices"] == [{"id": str(older.pk), "number": older.number}]
    assert read(accountant, newer)["payment_status"] == "unpaid"
    december = read(accountant, older)
    assert (december["payment_status"], december["outstanding_minor"]) == ("partly_paid", BASE_FEE - 50_000)
    response = undo(accountant, clock, second)
    assert response.status_code == 409 and refusal(response) == "nothing_to_undo"


def test_undo_is_refused_while_a_later_payment_rests_on_the_same_invoice(boss, accountant, clock):
    platform, older, _ = two_open(boss, clock)
    first = paid(accountant, clock, platform.client, amount_minor=50_000)
    later = paid(accountant, clock, platform.client, amount_minor=10_000, method="cash")
    assert accountant.get(payment_path(first["id"])).json()["can_undo"] is False
    assert accountant.get(payment_path(later["id"])).json()["can_undo"] is True
    response = undo(accountant, clock, first)
    assert response.status_code == 409 and refusal(response) == "newer_payment"
    assert older.number in response.json()["message"] and response.json()["invoices"] == [older.number]
    assert active(first)
    assert undo(accountant, clock, later).status_code == 200
    assert undo(accountant, clock, first).status_code == 200
    assert read(accountant, older)["payment_status"] == "unpaid"


def test_equal_application_timestamps_still_require_undo_in_reverse_order(boss, accountant, clock, monkeypatch):
    platform, older, _ = two_open(boss, clock)
    frozen = timezone.now()
    monkeypatch.setattr(allocations.timezone, "now", lambda: frozen)
    first = paid(accountant, clock, platform.client, amount_minor=60_000)
    later = paid(accountant, clock, platform.client, amount_minor=BASE_FEE - 60_000, method="cash")
    (first_share,), (later_share,) = active(first), active(later)
    assert first_share.applied_at == later_share.applied_at == frozen
    assert first_share.sequence < later_share.sequence
    assert accountant.get(payment_path(first["id"])).json()["can_undo"] is False
    assert accountant.get(payment_path(later["id"])).json()["can_undo"] is True
    response = undo(accountant, clock, first)
    assert response.status_code == 409 and refusal(response) == "newer_payment"
    assert undo(accountant, clock, later).status_code == 200
    assert undo(accountant, clock, first).status_code == 200
    assert read(accountant, older)["payment_status"] == "unpaid"


def test_a_later_payment_on_other_invoices_does_not_block_and_a_reversed_one_neither(boss, accountant, clock):
    platform, older, newer = two_open(boss, clock)
    first = paid(accountant, clock, platform.client, amount_minor=BASE_FEE)  # December in full
    later = paid(accountant, clock, platform.client, amount_minor=10_000, method="cash")  # January only
    assert shares(later) == [(str(newer.pk), 10_000, BASE_FEE - 10_000)]
    again = paid(accountant, clock, platform.client, amount_minor=1_000, method="wallet")  # January too
    assert reverse(accountant, clock, again["id"]).status_code == 201  # pays nothing now
    assert undo(accountant, clock, first).status_code == 200
    response = undo(accountant, clock, again)
    assert response.status_code == 409 and refusal(response) == "payment_reversed"
    assert read(accountant, older)["payment_status"] == "unpaid"


def test_undo_needs_the_permission_a_way_to_read_invoices_and_a_fresh_code(boss, accountant, viewer, clock):
    platform, *_ = two_open(boss, clock)
    answer = paid(accountant, clock, platform.client, amount_minor=5_000)
    response = undo(viewer, clock, answer)
    assert response.status_code == 403 and refusal(response) == "permission_denied"
    response = undo(accountant, clock, answer, step_up=False)
    assert response.status_code == 403 and refusal(response) == "step_up_required"
    assert active(answer)
    assert undo(accountant, clock, MISSING).status_code == 404
    response = accountant.send("post", payment_path(answer["id"], "undo"), {"reason": "x"})
    assert response.status_code == 400  # the body is closed
    refused = events("finance.payment_apply_undone")
    assert [(e.outcome, e.details["refusal"]) for e in refused] == [
        ("refused", "permission_denied"),
        ("refused", "step_up_required"),
    ]


def test_apply_puts_credit_on_the_oldest_open_invoices(boss, accountant, clock):
    platform, older, newer = two_open(boss, clock)
    answer = paid(accountant, clock, platform.client, amount_minor=BASE_FEE + 5, apply=False)
    response = apply(accountant, clock, answer)
    assert response.status_code == 201, response.content
    data = response.json()
    assert data["result"]["outcome"] == "applied" and data["can_undo"] is True
    assert shares(answer) == [(str(older.pk), BASE_FEE, 0), (str(newer.pk), 5, BASE_FEE - 5)]
    assert events("finance.payment_applied")[-1].details["how"] == "by_hand"
    response = apply(accountant, clock, answer)
    assert response.status_code == 409 and refusal(response) == "already_applied"
    refund = paid(accountant, clock, platform.client, kind="refund", amount_minor=10, method="cash")
    response = apply(accountant, clock, refund)
    assert response.status_code == 409 and refusal(response) == "not_a_payment"
    stray = paid(accountant, clock, platform.client, amount_minor=10, currency="ZZZ", apply=False)
    response = apply(accountant, clock, stray)
    assert response.status_code == 409 and refusal(response) == "nothing_to_apply"
    assert reverse(accountant, clock, stray["id"]).status_code == 201
    response = apply(accountant, clock, stray)
    assert response.status_code == 409 and refusal(response) == "payment_reversed"


def test_reversing_an_applied_payment_reopens_what_is_owed(boss, accountant, clock):
    platform, older, _ = two_open(boss, clock)
    answer = paid(accountant, clock, platform.client, amount_minor=BASE_FEE)
    assert read(accountant, older)["payment_status"] == "paid"
    assert reverse(accountant, clock, answer["id"]).status_code == 201
    assert read(accountant, older)["payment_status"] == "unpaid"
    seen = accountant.get(payment_path(answer["id"])).json()
    assert seen["applied_to"] == [] and seen["credit_minor"] is None and seen["can_undo"] is False


def test_reversal_ends_allocations_in_reverse_order_and_bumps_invoice_version(boss, accountant, clock):
    platform = contracted(boss, clock, commission=None, base_fee_minor=10_000)
    invoice = issued(boss, clock, platform)
    first = paid(accountant, clock, platform.client, amount_minor=6_000)
    later = paid(accountant, clock, platform.client, amount_minor=4_000, method="cash")
    version = fresh(invoice).version
    assert read(accountant, invoice)["payment_status"] == "paid"

    response = reverse(accountant, clock, first["id"])
    assert response.status_code == 409 and refusal(response) == "newer_payment"
    assert active(first) and fresh(invoice).version == version

    assert reverse(accountant, clock, later["id"]).status_code == 201
    state = read(accountant, invoice)
    assert (state["payment_status"], state["paid_minor"], state["outstanding_minor"]) == (
        "partly_paid",
        6_000,
        4_000,
    )
    assert fresh(invoice).version == version + 1
    assert not active(later)

    assert reverse(accountant, clock, first["id"]).status_code == 201
    state = read(accountant, invoice)
    assert (state["payment_status"], state["paid_minor"], state["outstanding_minor"]) == ("unpaid", 0, 10_000)
    assert fresh(invoice).version == version + 2
    assert not active(first)


def test_record_only_reversal_conflict_hides_invoice_identity(boss, accountant, recorder_only, clock):
    platform, invoice, _ = two_open(boss, clock)
    first = paid(accountant, clock, platform.client, amount_minor=60_000)
    later = paid(accountant, clock, platform.client, amount_minor=40_000, method="cash")
    response = reverse(recorder_only, clock, first["id"])
    assert response.status_code == 409 and refusal(response) == "newer_payment"
    assert "invoices" not in response.json() and invoice.number not in response.json()["message"]
    assert reverse(recorder_only, clock, later["id"]).status_code == 201
    assert not active(later)


# --- append-only, in the database too ---------------------------------------------------------------------------------


def test_database_refuses_direct_undo_with_a_later_active_allocation(boss, accountant, clock):
    platform, *_ = two_open(boss, clock)
    first = paid(accountant, clock, platform.client, amount_minor=60_000)
    paid(accountant, clock, platform.client, amount_minor=40_000, method="cash")
    (earlier,) = active(first)
    # The base manager bypasses the append-only queryset so this exercises the database trigger.
    with pytest.raises(IntegrityError, match="later allocation"), transaction.atomic():
        PaymentAllocation._base_manager.filter(pk=earlier.pk).update(
            undone_at=timezone.now(), undone_by=accountant.user
        )
    assert active(first)


def test_an_allocation_is_append_only_in_the_model_and_in_the_database(boss, accountant, clock):
    platform, *_ = two_open(boss, clock)
    answer = paid(accountant, clock, platform.client, amount_minor=10_000)
    (row,) = rows_of(answer)
    rows = PaymentAllocation.objects.filter(pk=row.pk)
    row.amount_minor = 1
    for attempt in (
        row.save,
        row.delete,
        lambda: rows.update(amount_minor=1),
        lambda: rows.delete(),
        lambda: PaymentAllocation.objects.bulk_update([row], ["amount_minor"]),
    ):
        with pytest.raises(PaymentAllocationChangeError):
            attempt()
    for sql in (
        "UPDATE finance_paymentallocation SET amount_minor = 1",
        "UPDATE finance_paymentallocation SET left_minor = 0",
        "UPDATE finance_paymentallocation SET applied_at = now()",
        "UPDATE finance_paymentallocation SET invoice_id = invoice_id",
        "UPDATE finance_paymentallocation SET undone_at = now()",  # without who
        "UPDATE finance_paymentallocation SET undone_at = now(), undone_by_id = applied_by_id, amount_minor = 1",
        "DELETE FROM finance_paymentallocation",
        "TRUNCATE finance_paymentallocation",
    ):
        with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql)
    assert active(answer)
    assert undo(accountant, clock, answer).status_code == 200  # the one allowed move, once
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("UPDATE finance_paymentallocation SET undone_at = now() WHERE id = %s", [str(row.pk)])
    stored = PaymentAllocation.objects.get(pk=row.pk)
    stored.undone_at = timezone.now()
    with pytest.raises(PaymentAllocationChangeError):
        stored.save()


def _insert(payment, invoice, user, amount: int, left: int) -> None:
    with transaction.atomic():
        PaymentAllocation.objects.create(
            payment=Payment.objects.get(pk=_pk(payment)),
            invoice=invoice,
            amount_minor=amount,
            left_minor=left,
            sequence=1,
            applied_by=user,
            applied_at=timezone.now(),
        )


def test_the_database_refuses_every_allocation_the_rules_forbid(boss, accountant, clock):
    platform, other = contracted(boss, clock, commission=None), contracted(boss, clock, commission=None)
    payment = paid(accountant, clock, platform.client, amount_minor=10_000)  # no invoice yet: credit
    invoice = issued(boss, clock, platform)
    other_invoice = issue_period(boss, clock, other, PERIOD)
    user = accountant.user
    with pytest.raises(IntegrityError):  # left_minor must be what is still owed after it
        _insert(payment, invoice, user, 1_000, 0)
    with pytest.raises(IntegrityError):  # more than the payment
        _insert(payment, invoice, user, 10_001, BASE_FEE - 10_001)
    with pytest.raises(IntegrityError):  # zero
        _insert(payment, invoice, user, 0, BASE_FEE)
    with pytest.raises(IntegrityError):  # another client's invoice
        _insert(payment, other_invoice, user, 1_000, BASE_FEE - 1_000)
    _insert(payment, invoice, user, 4_000, BASE_FEE - 4_000)
    with pytest.raises(IntegrityError):  # one active allocation per payment and invoice
        _insert(payment, invoice, user, 1_000, BASE_FEE - 5_000)
    big = paid(accountant, clock, platform.client, amount_minor=BASE_FEE, method="cash", apply=False)
    with pytest.raises(IntegrityError):  # more than the invoice still owes
        _insert(big, invoice, user, BASE_FEE, 0)
    odd = paid(accountant, clock, platform.client, amount_minor=1_000, currency="YYY", apply=False)
    with pytest.raises(IntegrityError):  # another currency
        _insert(odd, invoice, user, 1_000, BASE_FEE - 5_000)
    refund = paid(accountant, clock, platform.client, kind="refund", amount_minor=1_000, method="wallet")
    with pytest.raises(IntegrityError):
        _insert(refund, invoice, user, 1_000, BASE_FEE - 5_000)
    gone = paid(accountant, clock, platform.client, amount_minor=1_000, method="instapay", apply=False)
    assert reverse(accountant, clock, gone["id"]).status_code == 201
    with pytest.raises(IntegrityError):  # a reversed payment
        _insert(gone, invoice, user, 1_000, BASE_FEE - 5_000)
    with pytest.raises(IntegrityError), transaction.atomic():  # inserted undone
        PaymentAllocation.objects.create(
            payment=Payment.objects.get(pk=big["id"]),
            invoice=invoice,
            amount_minor=1,
            left_minor=BASE_FEE - 4_001,
            sequence=1,
            applied_by=user,
            applied_at=timezone.now(),
            undone_at=timezone.now(),
            undone_by=user,
        )
    assert void(boss, clock, other_invoice).status_code == 200
    foreign = paid(accountant, clock, other.client, amount_minor=1_000, apply=False)
    with pytest.raises(IntegrityError):  # a void invoice
        _insert(foreign, other_invoice, user, 1_000, BASE_FEE - 1_000)
    assert PaymentAllocation.objects.count() == 1


# --- two at once ------------------------------------------------------------------------------------------------------


def _outcomes(results: dict) -> list[str]:
    return sorted(v if isinstance(v, str) else type(v).__name__ for v in results.values())


@RACE
def test_two_payments_recorded_at_once_never_over_apply(clock):
    boss_ = sign_in(clock, "race.boss@example.test", BOSS)
    one = sign_in(clock, "race.one@example.test", ACCOUNTANT)
    two = sign_in(clock, "race.two@example.test", ACCOUNTANT)
    platform = contracted(boss_, clock, commission=None)
    invoice = issued(boss_, clock, platform)
    amount = BASE_FEE - 30_000  # each fits alone; together they are 63 456 more than is owed
    one.step_up(clock, PURPOSE)
    two.step_up(clock, PURPOSE)
    barrier, results = threading.Barrier(2, timeout=10), {}

    def attempt(actor, method):
        def work():
            barrier.wait()
            response = actor.send("post", client_payments(platform.client), body(amount_minor=amount, method=method))
            return f"{response.status_code}"

        return work

    _join(_run_named("one", attempt(one, "cash"), results), _run_named("two", attempt(two, "wallet"), results))
    assert _outcomes(results) == ["201", "201"], results
    rows = list(PaymentAllocation.objects.filter(invoice=invoice, undone_at__isnull=True))
    assert sum(row.amount_minor for row in rows) == BASE_FEE  # never more than owed
    assert sorted(row.amount_minor for row in rows) == [30_000, amount]
    assert sorted(row.left_minor for row in rows) == [0, 30_000]
    credits = sorted(
        p.amount_minor - sum(r.amount_minor for r in rows if r.payment_id == p.pk)
        for p in Payment.objects.filter(client=platform.client)
    )
    assert credits == [0, amount - 30_000]


@RACE
def test_two_connections_cannot_overpay_one_invoice_together(clock):
    boss_ = sign_in(clock, "race.boss@example.test", BOSS)
    accountant_ = sign_in(clock, "race.accountant@example.test", ACCOUNTANT)
    platform = contracted(boss_, clock, commission=None)
    big = paid(accountant_, clock, platform.client, amount_minor=BASE_FEE - 30_000, method="cash")
    other = paid(accountant_, clock, platform.client, amount_minor=BASE_FEE - 30_000, method="wallet")
    invoice = issued(boss_, clock, platform)  # issued after both: they are credit
    barrier, results = threading.Barrier(2, timeout=10), {}

    def attempt(payment):
        def work():
            barrier.wait()
            _insert(payment, invoice, accountant_.user, BASE_FEE - 30_000, 30_000)
            return "applied"

        return work

    _join(_run_named("a", attempt(big), results), _run_named("b", attempt(other), results))
    assert _outcomes(results) == ["IntegrityError", "applied"], results
    assert PaymentAllocation.objects.count() == 1


@RACE
def test_an_undo_and_a_new_payment_at_once_leave_consistent_sums(clock):
    boss_ = sign_in(clock, "race.boss@example.test", BOSS)
    one = sign_in(clock, "race.one@example.test", ACCOUNTANT)
    two = sign_in(clock, "race.two@example.test", ACCOUNTANT)
    platform = contracted(boss_, clock, commission=None)
    invoice = issued(boss_, clock, platform)
    first = paid(one, clock, platform.client, amount_minor=50_000)
    one.step_up(clock, PURPOSE)
    two.step_up(clock, PURPOSE)
    barrier, results = threading.Barrier(2, timeout=10), {}

    def undo_first():
        barrier.wait()
        response = one.send("post", payment_path(first["id"], "undo"), {})
        return f"undo {response.status_code} {response.json().get('code', '')}".strip()

    def record_second():
        barrier.wait()
        response = two.send("post", client_payments(platform.client), body(amount_minor=10_000, method="cash"))
        return f"record {response.status_code}"

    _join(_run_named("undo", undo_first, results), _run_named("record", record_second, results))
    assert results["record"] == "record 201", results
    # either the Undo went first (then the new payment pays the first 10 000), or the new payment did (then the Undo
    # is refused: a later payment rests on the invoice)
    assert results["undo"] in ("undo 200", "undo 409 newer_payment"), results
    rows = list(PaymentAllocation.objects.filter(invoice=invoice, undone_at__isnull=True))
    expected = 60_000 if results["undo"].endswith("newer_payment") else 10_000
    assert sum(row.amount_minor for row in rows) == expected
    assert all(row.left_minor >= 0 for row in rows)


# --- overdue, Today and void follow -----------------------------------------------------------------------------------


def alerts(kind: str = overdue.OVERDUE_KIND) -> list[Alert]:
    return list(Alert.objects.filter(kind=kind).order_by("opened_at", "id"))


def sweep(today, on: date) -> int:
    today["day"] = on
    return invoices.sweep_overdue(on)


def today_invoices(actor) -> list[str]:
    response = actor.get("/api/today/")
    assert response.status_code == 200, response.content
    return [row["id"] for row in response.json()["sections"]["invoices"]["results"]]


def test_a_late_payment_clears_the_warning_and_leaves_today_and_undo_brings_it_back(boss, accountant, clock, today):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    assert sweep(today, DUE.replace(day=19)) == 1
    (alert,) = alerts()
    assert today_invoices(boss) == [str(invoice.pk)] and read(accountant, invoice)["days_overdue"] == 2
    answer = paid(accountant, clock, platform.client, amount_minor=BASE_FEE)  # paid late: resolves at once
    alert.refresh_from_db()
    assert alert.resolved_at is not None
    assert today_invoices(boss) == []  # still "overdue" as stored, but nothing is owed
    data = read(accountant, invoice)
    assert (data["payment_status"], data["days_overdue"]) == ("paid", 0)
    assert sweep(today, DUE.replace(day=25)) == 0 and len(alerts()) == 1
    assert undo(accountant, clock, answer).status_code == 200
    assert today_invoices(boss) == [str(invoice.pk)]
    assert read(accountant, invoice)["payment_status"] == "unpaid"
    sweep(today, DUE.replace(day=26))  # the next sweep warns again
    assert [a.resolved_at is None for a in alerts()] == [False, True]


def test_the_sweep_leaves_a_paid_invoice_alone(boss, accountant, clock, today):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    paid(accountant, clock, platform.client, amount_minor=BASE_FEE)  # before it is due
    assert sweep(today, DUE.replace(day=20)) == 0
    assert fresh(invoice).status == "issued" and alerts() == []


def test_partly_paid_stays_overdue_and_the_proposal_clears_on_the_last_payment(boss, accountant, clock, today):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    paid(accountant, clock, platform.client, amount_minor=50_000)
    assert sweep(today, DUE.replace(day=19)) == 1
    assert sweep(today, date(2027, 3, 25)) == 0  # 36 days overdue: the proposal to the Owners opens
    assert len(alerts(overdue.PROPOSAL_KIND)) == 1 and today_invoices(boss) == [str(invoice.pk)]
    paid(accountant, clock, platform.client, amount_minor=BASE_FEE - 50_000, method="cash")
    assert all(a.resolved_at is not None for a in alerts(overdue.PROPOSAL_KIND) + alerts())
    assert read(accountant, invoice)["days_overdue"] == 0 and today_invoices(boss) == []


def test_an_invoice_with_a_payment_is_not_voided_until_it_is_undone(boss, accountant, clock):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    answer = paid(accountant, clock, platform.client, amount_minor=10_000)
    response = void(boss, clock, invoice)
    assert response.status_code == 409 and refusal(response) == "has_payments"
    assert undo(accountant, clock, answer).status_code == 200
    assert void(boss, clock, fresh(invoice)).status_code == 200


# --- the audit log names the invoices, never an amount ----------------------------------------------------------------


def test_apply_and_undo_are_audited_with_ids_numbers_and_flags_only(boss, accountant, clock):
    platform, older, newer = two_open(boss, clock)
    answer = paid(accountant, clock, platform.client, amount_minor=BASE_FEE + 1_234, reference="REF-SECRETIVE")
    assert undo(accountant, clock, answer).status_code == 200
    (made,) = events("finance.payment_applied")
    assert made.outcome == "success" and made.details["how"] == "on_record"
    assert made.details["invoice_numbers"] == [older.number, newer.number]
    assert made.details["invoice_ids"] == [str(older.pk), str(newer.pk)]
    assert made.details["paid_in_full"] == [True, False] and made.details["credit_left"] is False
    (ended,) = events("finance.payment_apply_undone")
    assert ended.details["invoice_numbers"] == [older.number, newer.number]
    assert ended.details["payment_id"] == answer["id"]
    amounts = {str(BASE_FEE + 1_234), "1234", str(BASE_FEE)}
    for event in AuditEvent.objects.filter(action__startswith="finance."):
        assert not any("amount" in name or name.endswith("_minor") for name in event.details)
        for value in event.details.values():
            assert str(value) not in amounts and "SECRETIVE" not in str(value), (event.action, value)


def test_the_invoice_list_and_page_carry_no_sum_a_reader_may_not_see(boss, no_sales, accountant, clock):
    platform = contracted(boss, clock)
    kit.report(platform)
    invoice = issued(boss, clock, platform)
    paid(accountant, clock, platform.client, amount_minor=50_000)
    data = no_sales.get(path(invoice.pk)).json()
    for name in ("total_minor", "subtotal_minor", "paid_minor", "outstanding_minor", "payment_status"):
        assert data[name] is None, name
    assert [(p["amount_minor"], p["payment_amount_minor"]) for p in data["payments"]] == [(None, None)]
    rows = no_sales.get(f"/api/finance/invoices/?client={platform.client.pk}").json()["results"]
    assert rows[0]["paid_minor"] is None and rows[0]["outstanding_minor"] is None


def test_a_payment_reader_without_invoices_sees_no_allocation_details(boss, accountant, recorder_only, clock):
    platform, *_ = two_open(boss, clock)
    applied = paid(accountant, clock, platform.client, amount_minor=5_000)
    kept = paid(accountant, clock, platform.client, amount_minor=6_000, apply=False)
    listed = recorder_only.get(client_payments(platform.client)).json()["results"]
    for answer in (applied, kept):
        detail = recorder_only.get(payment_path(answer["id"])).json()
        listing = next(row for row in listed if row["id"] == answer["id"])
        for seen in (detail, listing):
            assert "applied_to" not in seen and "credit_minor" not in seen
            assert seen["can_undo"] is False and seen["can_apply"] is False


# --- the pure sums ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("total", "credited", "paid_sum", "outstanding", "state"),
    [
        (1000, 0, 0, 1000, "unpaid"),
        (1000, 0, 400, 600, "partly_paid"),
        (1000, 0, 1000, 0, "paid"),
        (1000, 300, 700, 0, "paid"),
        (1000, 1000, 0, 0, "credited"),
        (1000, 600, 600, 0, "paid"),  # credited after it was paid: paid for more than it now costs
        (0, 0, 0, 0, "credited"),
    ],
)
def test_the_state_of_an_invoice_from_its_three_sums(total, credited, paid_sum, outstanding, state):
    assert settlement.outstanding_minor(total, credited, paid_sum) == outstanding
    assert settlement.payment_state(total, credited, paid_sum) == state
