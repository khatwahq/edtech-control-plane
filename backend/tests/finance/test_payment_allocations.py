"""Which invoices a payment pays (design/finance.md §1.9): append-only allocations and their cancellation, the
settlement derived from them, and every reader of "overdue". Neutral names, made-up amounts in ``XXX``."""

from __future__ import annotations

import json
import threading
import time
from datetime import timedelta

import pytest
from django.db import DatabaseError, IntegrityError, close_old_connections, connection, transaction
from django.utils import timezone

from finance import overdue, services, settlement, share_overview
from finance.models import CreditNote, Invoice, Payment, PaymentAllocation, PaymentChangeError
from finance.server_costs import cairo_today

from . import test_invoices as kit
from .conftest import events, make_client, sign_in
from .test_invoices import BASE_FEE, contracted, credit, issued, path, void
from .test_overdue_alerts import DAY_1, DUE, sweep, the_one
from .test_payments import MISSING, body, client_payments, payment_path

today = kit.today
_forget_keys = kit._forget_keys

pytestmark = pytest.mark.django_db

PURPOSE = "finance.payment"
EVERYTHING = {
    "finance.manage": "all",
    "finance.view": "all",
    "finance.record_payment": "all",
    "clients.business_metrics": "all",
}


@pytest.fixture
def boss(db, clock):
    return sign_in(clock, "finance.boss@example.test", EVERYTHING)


@pytest.fixture
def invoice(boss, clock) -> Invoice:
    return issued(boss, clock, contracted(boss, clock, commission=None))


def pay(client_id, amount: int, *, kind="payment", currency="XXX", reverses=None) -> Payment:
    """A row straight in the database (recording has its own tests)."""
    from .monthly_kit import trusting_user

    extra = {"reverses": reverses, "reason": "Entered by mistake"} if reverses else {}
    # guard: unscoped-ok: test
    return Payment.objects.create(
        client_id=client_id, kind=kind, method="cash", amount_minor=amount, currency=currency,
        received_on=cairo_today(), recorded_by=trusting_user(), recorded_at=timezone.now(), **extra,
    )  # fmt: skip


def link(actor, clock, payment, invoice, amount: int):
    actor.step_up(clock, PURPOSE)
    data = {"invoice": str(getattr(invoice, "pk", invoice)), "amount_minor": amount}
    return actor.send("post", payment_path(getattr(payment, "pk", payment), "allocations"), data)


def linked(actor, clock, payment, invoice, amount: int) -> dict:
    response = link(actor, clock, payment, invoice, amount)
    assert response.status_code == 201, response.content
    return response.json()


def cancel(actor, clock, allocation_id, reason="Linked to the wrong invoice"):
    actor.step_up(clock, PURPOSE)
    return actor.send("post", f"/api/finance/allocations/{allocation_id}/cancel/", {"reason": reason})


def reverse(actor, clock, payment):
    actor.step_up(clock, PURPOSE)
    response = actor.send("post", payment_path(payment.pk, "reverse"), {"reason": "Bounced"})
    assert response.status_code == 201, response.content


def refused(response) -> tuple:
    return response.status_code, response.json()["code"]


def money(actor, invoice) -> tuple:
    row = actor.get(path(invoice.pk)).json()
    return row["settlement"], row["paid_minor"], row["open_minor"], row["overpaid_minor"]


def rows() -> int:
    return PaymentAllocation.objects.count()  # guard: unscoped-ok: test


def raw(payment, invoice, amount: int, **extra) -> PaymentAllocation:
    """Past the service: only the database's own rules."""
    # guard: unscoped-ok: test
    return PaymentAllocation.objects.create(
        payment=payment, invoice=invoice, amount_minor=amount, recorded_by=payment.recorded_by,
        recorded_at=timezone.now(), **extra,
    )  # fmt: skip


# --- allocating and what it means -------------------------------------------------------------------------------------


def test_two_payments_pay_one_invoice_and_nothing_else_changes(boss, clock, invoice):
    first, second = pay(invoice.client_id, 100_000), pay(invoice.client_id, 50_000)
    kept = list(Payment.objects.order_by("pk").values())  # guard: unscoped-ok: test
    held = Invoice.objects.filter(pk=invoice.pk).values().get()  # guard: unscoped-ok: test
    assert money(boss, invoice) == ("unpaid", 0, BASE_FEE, 0)

    answer = linked(boss, clock, first, invoice, 100_000)
    assert answer["unallocated_minor"] == 0 and answer["allocations_hidden"] is False
    (shown,) = answer["allocations"]
    assert shown["invoice"] == {"id": str(invoice.pk), "number": invoice.number}
    assert (shown["amount_minor"], shown["currency"], shown["state"], shown["cancelled"]) == (
        100_000, "XXX", "counted", None,
    )  # fmt: skip
    assert money(boss, invoice) == ("partly_paid", 100_000, BASE_FEE - 100_000, 0)

    rest = BASE_FEE - 100_000
    assert linked(boss, clock, second, invoice, rest)["unallocated_minor"] == 50_000 - rest
    assert money(boss, invoice) == ("paid", BASE_FEE, 0, 0)
    detail = boss.get(path(invoice.pk)).json()
    assert [row["payment"] for row in detail["allocations"]] == [str(first.pk), str(second.pk)]
    assert list(Payment.objects.order_by("pk").values()) == kept  # guard: unscoped-ok: test
    assert Invoice.objects.filter(pk=invoice.pk).values().get() == held  # guard: unscoped-ok: test

    audited = [event.details for event in events("finance.payment_allocated")]
    assert [row["settled"] for row in audited] == [False, True]
    assert audited[0] == {
        "allocation_id": shown["id"], "payment_id": str(first.pk), "invoice_id": str(invoice.pk),
        "client_id": str(invoice.client_id), "number": invoice.number, "settled": False,
    }  # fmt: skip


def test_one_payment_pays_several_invoices_and_never_more_than_it_has(boss, clock, invoice):
    other_month = _another_invoice(invoice)
    payment = pay(invoice.client_id, BASE_FEE + 10)
    linked(boss, clock, payment, invoice, BASE_FEE)
    over = link(boss, clock, payment, other_month, 11)
    assert refused(over) == (409, "exceeds_payment") and over.json()["unallocated_minor"] == 10
    assert linked(boss, clock, payment, other_month, 10)["unallocated_minor"] == 0
    assert money(boss, other_month) == ("partly_paid", 10, BASE_FEE - 10, 0)


def _another_invoice(invoice: Invoice, **changes) -> Invoice:
    """A copy of the issued invoice for another month, written directly."""
    row = Invoice.objects.get(pk=invoice.pk)  # guard: unscoped-ok: test
    count = Invoice.objects.count()  # guard: unscoped-ok: test
    values = {field.attname: getattr(row, field.attname) for field in Invoice._meta.concrete_fields}
    values |= {"id": None, "number": f"INV-2026-9{count:03d}", "period": row.period.replace(year=2020 + count)}
    values |= changes
    values.pop("id")
    made = Invoice(**values)
    made.save()
    return made


def test_each_rule_refuses_with_its_own_code_and_writes_nothing(boss, clock, invoice):
    client = invoice.client_id
    payment, refund = pay(client, BASE_FEE * 2), pay(client, 5, kind="refund")
    reversed_one = pay(client, 5)
    reversal = pay(client, 5, kind="reversal", reverses=reversed_one)
    foreign = pay(client, 5, currency="XTS")
    stranger = pay(make_client().pk, 5)
    drafted = _another_invoice(
        invoice, status="draft", number=None, issued_on=None, issued_at=None, snapshot="", snapshot_sha256=""
    )
    voided = _another_invoice(invoice)
    assert void(boss, clock, voided).status_code == 200

    assert refused(link(boss, clock, MISSING, invoice, 5)) == (404, "not_found")
    assert refused(link(boss, clock, payment, MISSING, 5)) == (404, "invoice_not_found")
    assert refused(link(boss, clock, stranger, invoice, 5)) == (409, "other_client")
    assert refused(link(boss, clock, foreign, invoice, 5)) == (409, "currency_mismatch")
    assert refused(link(boss, clock, refund, invoice, 5)) == (409, "not_a_payment")
    assert refused(link(boss, clock, reversal, invoice, 5)) == (409, "not_a_payment")
    assert refused(link(boss, clock, reversed_one, invoice, 5)) == (409, "payment_reversed")
    assert refused(link(boss, clock, payment, drafted, 5)) == (409, "not_issued")
    assert refused(link(boss, clock, payment, voided, 5)) == (409, "invoice_void")
    over = link(boss, clock, payment, invoice, BASE_FEE + 1)
    assert refused(over) == (409, "exceeds_open") and over.json()["open_minor"] == BASE_FEE
    assert credit(boss, clock, invoice, 1_000).status_code == 201
    assert refused(link(boss, clock, payment, invoice, BASE_FEE)) == (409, "exceeds_open")  # less its credit note
    for amount in (0, -5, 1.5, "5", True, None):
        assert link(boss, clock, payment, invoice, amount).status_code == 400
    assert rows() == 0
    assert money(boss, drafted) == money(boss, voided) == (None, None, None, None)


def test_a_cancelled_link_is_a_new_row_once_and_opens_the_invoice(boss, clock, invoice):
    payment = pay(invoice.client_id, BASE_FEE)
    (made,) = linked(boss, clock, payment, invoice, BASE_FEE)["allocations"]
    assert cancel(boss, clock, made["id"], "  ").status_code == 400
    assert refused(cancel(boss, clock, MISSING)) == (404, "not_found")

    done = cancel(boss, clock, made["id"])
    assert done.status_code == 201, done.content
    (shown,) = done.json()["allocations"]
    assert (shown["id"], shown["state"]) == (made["id"], "cancelled")
    assert shown["cancelled"]["reason"] == "Linked to the wrong invoice"
    assert done.json()["unallocated_minor"] == BASE_FEE and rows() == 2
    assert money(boss, invoice) == ("unpaid", 0, BASE_FEE, 0)
    (event,) = events("finance.payment_allocation_cancelled")
    assert event.details["cancelled_allocation_id"] == made["id"] and event.details["reason_given"] is True
    assert "wrong invoice" not in json.dumps(event.details)

    assert refused(cancel(boss, clock, made["id"])) == (409, "already_cancelled")
    undone = PaymentAllocation.objects.get(cancels__isnull=False)  # guard: unscoped-ok: test
    assert refused(cancel(boss, clock, undone.pk)) == (409, "cannot_cancel_cancellation")
    linked(boss, clock, payment, invoice, BASE_FEE)  # and linked again
    assert money(boss, invoice)[0] == "paid"


def test_a_reversal_frees_the_allocations_and_a_refund_changes_nothing(boss, clock, invoice):
    payment = pay(invoice.client_id, BASE_FEE)
    (made,) = linked(boss, clock, payment, invoice, BASE_FEE)["allocations"]
    pay(invoice.client_id, BASE_FEE, kind="refund")
    assert money(boss, invoice)[0] == "paid"  # a refund names no payment: nothing is guessed

    reverse(boss, clock, payment)
    assert money(boss, invoice) == ("unpaid", 0, BASE_FEE, 0) and rows() == 1
    shown = boss.get(payment_path(payment.pk)).json()
    assert shown["allocations"][0]["state"] == "payment_reversed" and shown["unallocated_minor"] == 0
    assert refused(cancel(boss, clock, made["id"])) == (409, "payment_reversed")
    linked(boss, clock, pay(invoice.client_id, BASE_FEE), invoice, BASE_FEE)
    assert money(boss, invoice)[0] == "paid"
    listed = boss.get(client_payments(invoice.client_id)).json()["results"]
    assert {row["unallocated_minor"] for row in listed if row["kind"] != "payment"} == {None}


def test_a_credit_note_after_the_payment_shows_what_is_overpaid(boss, clock, invoice):
    linked(boss, clock, pay(invoice.client_id, BASE_FEE), invoice, BASE_FEE)
    assert credit(boss, clock, invoice, 1_000).status_code == 201
    assert money(boss, invoice) == ("paid", BASE_FEE, 0, 1_000)
    assert credit(boss, clock, invoice, BASE_FEE - 1_000).status_code == 201
    assert money(boss, invoice) == ("credited", BASE_FEE, 0, BASE_FEE)


def test_an_invoice_a_payment_pays_is_not_voided(boss, clock, invoice):
    (made,) = linked(boss, clock, pay(invoice.client_id, 5), invoice, 5)["allocations"]
    assert refused(void(boss, clock, invoice)) == (409, "has_payments")
    assert cancel(boss, clock, made["id"]).status_code == 201
    assert void(boss, clock, invoice).status_code == 200


# --- mark paid: record and allocate in one transaction ----------------------------------------------------------------


def test_recording_a_payment_can_pay_an_invoice_at_once(boss, clock, invoice):
    def record(**extra):
        boss.step_up(clock, PURPOSE)
        return boss.send("post", client_payments(invoice.client_id), body(**extra))

    held = Payment.objects.count  # guard: unscoped-ok: test
    target = {"invoice": str(invoice.pk)}
    assert refused(record(amount_minor=BASE_FEE + 1, **target)) == (409, "exceeds_open")
    assert refused(record(currency="XTS", amount_minor=5, **target)) == (409, "currency_mismatch")
    assert refused(record(kind="refund", amount_minor=5, **target)) == (400, "refund_pays_nothing")
    assert refused(record(amount_minor=5, allocate_minor=5)) == (400, "invoice_required")
    assert refused(record(amount_minor=5, allocate_minor=6, **target)) == (409, "exceeds_payment")
    assert held() == 0 and rows() == 0  # all or nothing

    done = record(amount_minor=BASE_FEE + 500, allocate_minor=BASE_FEE, **target)
    assert done.status_code == 201, done.content
    assert done.json()["unallocated_minor"] == 500 and len(done.json()["allocations"]) == 1
    assert money(boss, invoice) == ("paid", BASE_FEE, 0, 0)
    assert len(events("finance.payment_allocated")) == 1
    assert record(amount_minor=77).json()["allocations"] == []  # and a payment alone links nothing


# --- late, and paid ---------------------------------------------------------------------------------------------------


@pytest.fixture
def same_day(monkeypatch, today):
    for module in (overdue, services):
        monkeypatch.setattr(module, "cairo_today", lambda now=None: today["day"])


def test_a_paid_invoice_is_never_swept_late(boss, clock, invoice, today, same_day):
    linked(boss, clock, pay(invoice.client_id, BASE_FEE), invoice, BASE_FEE)
    assert sweep(today, DUE + timedelta(days=60)) == 0
    row = boss.get(path(invoice.pk)).json()
    assert (row["status"], row["days_overdue"], row["settlement"]) == ("issued", 0, "paid")
    assert events("finance.invoice_overdue") == [] and events("finance.suspension_proposal_opened") == []


def test_paying_a_late_invoice_clears_it_everywhere_and_a_reversal_brings_it_back(
    boss, clock, invoice, today, same_day
):
    def on_today() -> list:
        return services.today_overdue_invoices(boss.user, dict.fromkeys(EVERYTHING, "all"), 5)["results"]

    def overdue_list() -> list:
        return boss.get(f"{kit.INVOICES}?status=overdue").json()["results"]

    sweep(today, DUE + timedelta(days=30))
    part, rest = pay(invoice.client_id, 1_000), pay(invoice.client_id, BASE_FEE)
    linked(boss, clock, part, invoice, 1_000)
    assert the_one(overdue.OVERDUE_KIND).resolved_at is None  # partly paid: still late, for what is open
    (shown,) = on_today()
    assert (shown["open_minor"], shown["settlement"], shown["days_overdue"]) == (
        BASE_FEE - 1_000, "partly_paid", 30,
    )  # fmt: skip
    assert overdue_list()[0]["days_overdue"] == 30

    linked(boss, clock, rest, invoice, BASE_FEE - 1_000)
    assert the_one(overdue.OVERDUE_KIND).resolved_at and the_one(overdue.PROPOSAL_KIND).resolved_at
    sweep(today, DUE + timedelta(days=31))
    the_one(overdue.OVERDUE_KIND)  # not raised again
    assert on_today() == [] and overdue_list() == []
    row = boss.get(path(invoice.pk)).json()
    assert (row["status"], row["days_overdue"], row["settlement"]) == ("overdue", 0, "paid")  # the move is kept

    reverse(boss, clock, rest)
    sweep(today, DUE + timedelta(days=32))
    # guard: unscoped-ok: test
    assert overdue.Alert.objects.filter(kind=overdue.OVERDUE_KIND, resolved_at__isnull=True).count() == 1
    assert len(on_today()) == 1 and overdue_list()[0]["days_overdue"] == 32


def test_a_credit_note_for_the_rest_of_a_partly_paid_invoice_clears_it(boss, clock, invoice, today, same_day):
    sweep(today, DAY_1)
    linked(boss, clock, pay(invoice.client_id, 1_000), invoice, 1_000)
    assert credit(boss, clock, invoice, BASE_FEE - 1_000).status_code == 201
    assert the_one(overdue.OVERDUE_KIND).resolved_at is not None and money(boss, invoice)[0] == "paid"


# --- lists and suggestions --------------------------------------------------------------------------------------------


def test_the_list_filters_by_settlement(boss, clock, invoice):
    paid, part, credited = (_another_invoice(invoice) for _ in range(3))
    linked(boss, clock, pay(invoice.client_id, BASE_FEE), paid, BASE_FEE)
    linked(boss, clock, pay(invoice.client_id, 5), part, 5)
    assert credit(boss, clock, credited, BASE_FEE).status_code == 201
    _another_invoice(
        invoice, status="draft", number=None, issued_on=None, issued_at=None, snapshot="", snapshot_sha256=""
    )
    for word, row in (("unpaid", invoice), ("paid", paid), ("partly_paid", part), ("credited", credited)):
        found = boss.get(f"{kit.INVOICES}?settlement={word}").json()["results"]
        assert [(one["id"], one["settlement"]) for one in found] == [(str(row.pk), word)]
    assert boss.get(f"{kit.INVOICES}?settlement=open").status_code == 400


def test_open_invoices_are_offered_the_exact_amount_first_and_nothing_is_linked(boss, clock, invoice):
    second, third, paid = (_another_invoice(invoice) for _ in range(3))
    linked(boss, clock, pay(invoice.client_id, 456), third, 456)
    linked(boss, clock, pay(invoice.client_id, BASE_FEE), paid, BASE_FEE)
    before, url = rows(), f"/api/finance/clients/{invoice.client_id}/open-invoices/"
    found = boss.get(f"{url}?amount_minor={BASE_FEE - 456}&currency=XXX").json()["results"]
    assert [row["exact"] for row in found] == [True, False, False]
    assert found[0]["id"] == str(third.pk) and found[0]["open_minor"] == BASE_FEE - 456
    assert {row["id"] for row in found[1:]} == {str(invoice.pk), str(second.pk)}
    assert {row["exact"] for row in boss.get(url).json()["results"]} == {None}
    assert boss.get(f"{url}?currency=XTS").json()["results"] == []
    for bad in ("amount_minor=x", "amount_minor=0", "currency=x"):
        assert boss.get(f"{url}?{bad}").status_code == 400
    assert boss.get(f"/api/finance/clients/{MISSING}/open-invoices/").status_code == 404
    recorder = sign_in(clock, "finance.recorder@example.test", {"finance.record_payment": "all"})
    assert recorder.get(url).status_code == 403
    assert rows() == before


# --- who may, and what stays hidden -----------------------------------------------------------------------------------


def test_who_may_link_and_cancel(boss, clock, invoice):
    payment = pay(invoice.client_id, BASE_FEE)
    (made,) = linked(boss, clock, payment, invoice, 5)["allocations"]
    viewer = sign_in(
        clock, "finance.viewer@example.test", {key: "all" for key in EVERYTHING if key != "finance.record_payment"}
    )
    viewer.step_up(clock, PURPOSE)
    for url in (payment_path(payment.pk, "allocations"), payment_path(MISSING, "allocations")):
        assert viewer.send("post", url, {"unknown": 1}).status_code == 403  # before any 400 or 404
    for pk in (made["id"], MISSING):
        assert viewer.send("post", f"/api/finance/allocations/{pk}/cancel/", {"x": 1}).status_code == 403
    for action in ("finance.payment_allocated", "finance.payment_allocation_cancelled"):
        assert [event.outcome for event in events(action)][-2:] == ["refused"] * 2

    recorder = sign_in(clock, "finance.recorder@example.test", {"finance.record_payment": "all"})
    data = {"invoice": str(invoice.pk), "amount_minor": 5}
    unproved = recorder.send("post", payment_path(payment.pk, "allocations"), data)
    assert refused(unproved) == (403, "step_up_required")
    unproved = recorder.send("post", f"/api/finance/allocations/{made['id']}/cancel/", {"reason": "x"})
    assert refused(unproved) == (403, "step_up_required")
    over = link(recorder, clock, payment, invoice, BASE_FEE - 4)  # over what is open and within the payment: no
    assert refused(over) == (409, "exceeds_payment")
    over = link(recorder, clock, pay(invoice.client_id, BASE_FEE), invoice, BASE_FEE)
    assert refused(over) == (409, "exceeds_open") and "open_minor" not in over.json()  # it reads no invoice
    assert link(recorder, clock, payment, invoice, 5).status_code == 201


def test_a_hidden_total_is_not_told_by_what_is_paid_on_it(boss, clock):
    platform = contracted(boss, clock)
    kit.report(platform)
    sales_bill = issued(boss, clock, platform)
    plain = _another_invoice(sales_bill)  # the same client, no lines: its total is not hidden
    total = sales_bill.total_minor
    payment = pay(sales_bill.client_id, total + 50)
    linked(boss, clock, payment, sales_bill, total)
    linked(boss, clock, payment, plain, 20)

    held = {key: "all" for key in EVERYTHING if key != "clients.business_metrics"}
    clerk = sign_in(clock, "finance.clerk@example.test", held)
    listed = clerk.get(f"{kit.INVOICES}?settlement=paid").json()["results"]
    detail = clerk.get(path(sales_bill.pk)).json()
    for row in (*listed, detail):
        assert (row["commission"], row["settlement"]) == ("hidden", "paid")
        assert row["paid_minor"] is row["open_minor"] is row["overpaid_minor"] is None
    assert detail["allocations"] == [] and detail["allocations_hidden"] is True
    shown = clerk.get(payment_path(payment.pk)).json()
    assert [one["invoice"]["id"] for one in shown["allocations"]] == [str(plain.pk)]
    assert shown["allocations_hidden"] is True and shown["unallocated_minor"] is None

    # neither may the refusals tell it: refused before anything is compared
    (made,) = PaymentAllocation.objects.filter(invoice=sales_bill)  # guard: unscoped-ok: test
    fresh = pay(sales_bill.client_id, total * 2)
    for amount in (1, total * 2):
        assert refused(link(clerk, clock, fresh, sales_bill, amount)) == (403, "business_numbers_hidden")
    assert refused(link(clerk, clock, payment, plain, 1)) == (403, "business_numbers_hidden")  # what it has left
    assert refused(cancel(clerk, clock, made.pk)) == (403, "business_numbers_hidden")

    reverse(boss, clock, payment)  # the invoice is open again
    url = f"/api/finance/clients/{sales_bill.client_id}/open-invoices/?amount_minor={total}"
    offered = {row["id"]: row for row in clerk.get(url).json()["results"]}
    assert (offered[str(sales_bill.pk)]["open_minor"], offered[str(sales_bill.pk)]["exact"]) == (None, None)
    assert {row["id"]: row for row in boss.get(url).json()["results"]}[str(sales_bill.pk)]["exact"] is True


# --- the cash figures -------------------------------------------------------------------------------------------------


def test_the_hub_balance_and_the_profit_and_loss_do_not_move(boss, clock, invoice):
    accountant = sign_in(
        clock,
        "finance.accountant@example.test",
        {**EVERYTHING, "finance.revenue": "all", "finance.expenses.view": "all", "sales.view": "all"},
    )
    payment = pay(invoice.client_id, BASE_FEE)

    def figures() -> list:
        urls = (f"/api/finance/clients/{invoice.client_id}/hub-money/", "/api/finance/profit-and-loss/")
        answers = [accountant.get(url) for url in urls]
        assert [answer.status_code for answer in answers] == [200, 200]
        return [answer.json() for answer in answers]

    before = figures()
    assert before[0]["balance"]["currencies"][0]["unclassified_net_minor"] == BASE_FEE
    (made,) = linked(boss, clock, payment, invoice, BASE_FEE)["allocations"]
    assert figures() == before
    assert cancel(boss, clock, made["id"]).status_code == 201
    assert figures() == before


# --- append-only, in the model and the database -----------------------------------------------------------------------


def test_nothing_changes_or_deletes_an_allocation(boss, clock, invoice):
    linked(boss, clock, pay(invoice.client_id, 5), invoice, 5)
    held = PaymentAllocation.objects.get()  # guard: unscoped-ok: test
    every = PaymentAllocation.objects.all()  # guard: unscoped-ok: test
    for attempt in (held.save, held.delete, every.delete, lambda: every.update(amount_minor=1)):
        with pytest.raises(PaymentChangeError):
            attempt()
    for sql in (
        "UPDATE finance_paymentallocation SET amount_minor = 1",
        "DELETE FROM finance_paymentallocation",
        "TRUNCATE finance_paymentallocation CASCADE",
    ):
        with pytest.raises(DatabaseError, match="immutable"), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
            cursor.execute(sql)
    assert rows() == 1


def test_the_database_refuses_what_the_service_refuses(boss, clock, invoice):
    client = invoice.client_id
    payment, other = pay(client, 100), pay(client, BASE_FEE)
    undone = pay(client, 5)
    pay(client, 5, kind="reversal", reverses=undone)
    drafted = _another_invoice(
        invoice, status="draft", number=None, issued_on=None, issued_at=None, snapshot="", snapshot_sha256=""
    )
    for money_in, bill in (
        (undone, invoice),
        (pay(client, 5, kind="refund"), invoice),
        (pay(client, 5, currency="XTS"), invoice),
        (pay(make_client().pk, 5), invoice),
        (payment, drafted),
    ):
        with pytest.raises(DatabaseError, match="standing payment"), transaction.atomic():
            raw(money_in, bill, 5)
    made = raw(payment, invoice, 60)
    with pytest.raises(DatabaseError, match="never exceed its amount"), transaction.atomic():
        raw(payment, invoice, 41)
    with pytest.raises(DatabaseError, match="what is open"), transaction.atomic():
        raw(other, invoice, BASE_FEE - 59)
    for amount in (0, -1):
        with pytest.raises(IntegrityError), transaction.atomic():
            raw(payment, invoice, amount)
    with pytest.raises(DatabaseError, match="not voided"), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(
            "UPDATE finance_invoice SET status = 'void', void_reason = 'x', voided_at = now() WHERE id = %s",
            [invoice.pk],
        )
    for money_in, amount, extra in (
        (payment, 59, {"cancels": made, "reason": "x"}),
        (other, 60, {"cancels": made, "reason": "x"}),
        (payment, 60, {"cancels": made}),
        (payment, 5, {"reason": "x"}),
    ):
        with pytest.raises(IntegrityError), transaction.atomic():
            raw(money_in, invoice, amount, **extra)
    gone = raw(payment, invoice, 60, cancels=made, reason="x")
    for again in (made, gone):
        with pytest.raises(IntegrityError), transaction.atomic():
            raw(payment, invoice, 60, cancels=again, reason="x")
    raw(payment, invoice, 100)  # freed


# --- two people at once -----------------------------------------------------------------------------------------------


def at_once(*calls) -> list:
    """Each call from a thread of its own, at the same moment: their ``(status, code)``, in the calls' order."""
    start, answers = threading.Barrier(len(calls)), [None] * len(calls)

    def run(index, call):
        try:
            start.wait(timeout=20)
            response = call()
            answers[index] = (response.status_code, response.json().get("code"))
        finally:
            close_old_connections()
            connection.close()

    threads = [threading.Thread(target=run, args=pair) for pair in enumerate(calls)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    return answers


@pytest.fixture
def second(boss, clock):
    return sign_in(clock, "finance.second@example.test", EVERYTHING)


race = pytest.mark.django_db(transaction=True, serialized_rollback=True)


def _posting(actor, clock, url: str, data: dict, purpose=PURPOSE):
    actor.step_up(clock, purpose)
    return lambda: actor.send("post", url, data)


@race
def test_two_links_of_one_payment_at_once_never_spend_it_twice(boss, second, clock, invoice):
    other, payment = _another_invoice(invoice), pay(invoice.client_id, 100)
    url = payment_path(payment.pk, "allocations")
    answers = at_once(
        _posting(boss, clock, url, {"invoice": str(invoice.pk), "amount_minor": 60}),
        _posting(second, clock, url, {"invoice": str(other.pk), "amount_minor": 60}),
    )
    assert sorted(answers) == [(201, None), (409, "exceeds_payment")]
    assert settlement.unallocated(payment) == 40


@race
def test_a_link_against_a_reversal_never_leaves_the_invoice_paid(boss, second, clock, invoice):
    payment = pay(invoice.client_id, BASE_FEE)
    linking, reversing = at_once(
        _posting(
            boss, clock, payment_path(payment.pk, "allocations"),
            {"invoice": str(invoice.pk), "amount_minor": BASE_FEE},
        ),
        _posting(second, clock, payment_path(payment.pk, "reverse"), {"reason": "Bounced"}),
    )  # fmt: skip
    assert reversing == (201, None) and linking in ((201, None), (409, "payment_reversed"))
    assert settlement.of(invoice).word == "unpaid"


@race
def test_a_link_against_a_void_leaves_one_of_them(boss, second, clock, invoice):
    payment = pay(invoice.client_id, BASE_FEE)
    voiding = {"version": invoice.version, "reason": "Sent in error", "reason_code": "issued_in_error"}
    answers = at_once(
        _posting(
            boss, clock, payment_path(payment.pk, "allocations"),
            {"invoice": str(invoice.pk), "amount_minor": BASE_FEE},
        ),
        _posting(second, clock, path(invoice.pk, "void"), voiding, kit.PURPOSE),
    )  # fmt: skip
    assert answers in ([(201, None), (409, "has_payments")], [(409, "invoice_void"), (200, None)])


@race
def test_a_link_against_a_credit_note_is_refused_or_shown_as_overpaid(boss, second, clock, invoice):
    payment = pay(invoice.client_id, BASE_FEE)
    linking, crediting = at_once(
        _posting(
            boss, clock, payment_path(payment.pk, "allocations"),
            {"invoice": str(invoice.pk), "amount_minor": BASE_FEE},
        ),
        _posting(
            second, clock, path(invoice.pk, "credit-notes"),
            {"version": invoice.version, "amount_minor": 1_000, "reason": "Two days down"}, kit.PURPOSE,
        ),
    )  # fmt: skip
    assert crediting == (201, None) and CreditNote.objects.count() == 1  # guard: unscoped-ok: test
    held = settlement.of(invoice)
    expected = {(201, None): ("paid", 1_000), (409, "exceeds_open"): ("unpaid", 0)}
    assert (held.word, held.overpaid_minor) == expected[linking]


@race
@pytest.mark.parametrize("other", ["link", "void"])
def test_two_writers_that_skip_the_client_lock_wait_for_each_other(invoice, other):
    payment, more = pay(invoice.client_id, BASE_FEE), pay(invoice.client_id, BASE_FEE)
    wrote, results = threading.Event(), {}

    def first():
        try:
            with transaction.atomic():
                raw(payment, invoice, BASE_FEE)
                wrote.set()
                time.sleep(1)  # not committed yet: the second waits for it instead of adding up without it
        finally:
            connection.close()

    def then():
        try:
            assert wrote.wait(timeout=20)
            if other in ("link",):
                raw(more, invoice, 1)
            else:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE finance_invoice SET status = 'void', void_reason = 'x', voided_at = now()"
                        " WHERE id = %s",
                        [invoice.pk],
                    )
            results["second"] = "written"
        except DatabaseError as error:
            results["second"] = str(error)
        finally:
            connection.close()

    threads = [threading.Thread(target=run) for run in (first, then)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert ("what is open" if other in ("link",) else "not voided") in results["second"]


# --- the Finance page: what is owed, and the payments list -----------------------------------------------------------

OVERVIEW = "/api/finance/overview/"


def owed(actor) -> dict:
    return actor.get(OVERVIEW).json()["owed"]


def card(due: tuple, late: tuple) -> dict:
    return {
        "due": {"amount_minor": due[0], "invoices": due[1]},
        "overdue": {"amount_minor": late[0], "invoices": late[1], "oldest_days": late[2]},
    }


@pytest.fixture(autouse=True)
def page_day(monkeypatch, today):
    monkeypatch.setattr(share_overview, "cairo_today", lambda now=None: today["day"])


def shown(answer: dict) -> dict:
    (row,) = answer["currencies"]
    return {key: row[key] for key in ("due", "overdue")}


def test_owed_is_what_is_open_and_overdue_is_the_late_part_of_it(boss, clock, invoice, today):
    other = issued(boss, clock, contracted(boss, clock, commission=None))
    assert shown(owed(boss)) == card((2 * BASE_FEE, 2), (0, 0, 0))

    linked(boss, clock, pay(invoice.client_id, 100), invoice, 100)
    today["day"] = DUE
    assert shown(owed(boss)) == card((2 * BASE_FEE - 100, 2), (0, 0, 0))  # its due date is not late yet
    today["day"] = DUE + timedelta(days=13)  # late by its date, though no sweep has run
    assert shown(owed(boss)) == card((2 * BASE_FEE - 100, 2), (2 * BASE_FEE - 100, 2, 13))

    whole = pay(other.client_id, BASE_FEE)
    linked(boss, clock, whole, other, BASE_FEE)
    assert shown(owed(boss)) == card((BASE_FEE - 100, 1), (BASE_FEE - 100, 1, 13))
    reverse(boss, clock, whole)
    assert shown(owed(boss)) == card((2 * BASE_FEE - 100, 2), (2 * BASE_FEE - 100, 2, 13))


def test_nothing_owed_is_no_row(boss, clock, invoice):
    linked(boss, clock, pay(invoice.client_id, BASE_FEE), invoice, BASE_FEE)
    assert owed(boss) == {"amounts": "shown", "currencies": []}


def test_owed_amounts_are_hidden_as_an_invoice_total_is(boss, clock, invoice, today):
    today["day"] = DUE + timedelta(days=2)
    reader = sign_in(clock, "owed.reader@example.test", {"finance.view": "all"})
    found = owed(reader)
    assert found["amounts"] == "hidden"
    assert shown(found) == card((None, 1), (None, 1, 2))
    recorder = sign_in(clock, "owed.recorder@example.test", {"finance.record_payment": "all"})
    assert owed(recorder) == {"amounts": "hidden"}


def test_the_list_over_all_clients_shows_the_links_too(boss, clock, invoice):
    linked(boss, clock, pay(invoice.client_id, 500), invoice, 200)
    (row,) = boss.get("/api/finance/payments/").json()["results"]
    assert row == boss.get(client_payments(invoice.client_id)).json()["results"][0]
    assert (row["unallocated_minor"], len(row["allocations"])) == (300, 1)
