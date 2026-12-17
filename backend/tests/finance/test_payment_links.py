"""Which invoice a payment pays (design/finance.md §1.3; PR F4b): one payment pays at most one invoice, one invoice
may be paid by several; the link is its own append-only record (ended once by an unlink, never edited or deleted, in the
database too); the invoice's paid state is computed from the active links of payments that are not reversed; the
suggestion is the client's oldest open invoice; the overdue sweep and its alerts respect what is paid; audit events
carry no amount. Neutral names, made-up numbers in ``XXX``; "today" is fixed (3 February 2027, Cairo)."""

from __future__ import annotations

import threading
from datetime import date

import pytest
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.utils import timezone

from accounts.services import STEP_UP_PURPOSES
from audit.models import AuditEvent
from finance import invoices, overdue, payment_links, settlement
from finance.models import Invoice, Payment, PaymentLink, PaymentLinkChangeError
from notifications.models import Alert
from rbac import catalog
from tests.accounts.test_review_blockers import _run_named
from tests.rbac.test_staff_races import RACE, _join

from . import test_invoices as kit
from .conftest import events, sign_in
from .test_invoices import BASE_FEE, PERIOD, contracted, credit, issued, path, void
from .test_payments import client_payments, day, paid, payment_path, reverse

boss = kit.boss
today = kit.today
_forget_keys = kit._forget_keys

pytestmark = pytest.mark.django_db

PURPOSE = "finance.payment"
MISSING = "00000000-0000-4000-8000-000000000042"
DUE = date(2027, 2, 17)  # issued on 3 February with 14 days of terms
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
    """Records and links payments and reads invoices, but not the client's business numbers."""
    return sign_in(clock, "no.sales@example.test", {"finance.view": "all", "finance.record_payment": "all"})


@pytest.fixture
def recorder_only(db, clock):
    return sign_in(clock, "recorder.only@example.test", {"finance.record_payment": "all"})


@pytest.fixture
def viewer(db, clock):
    return sign_in(clock, "viewer@example.test", {"finance.view": "all"})


def link_path(payment_id, action: str = "link") -> str:
    return payment_path(payment_id, action)


def _pk(payment) -> str:
    return payment["id"] if isinstance(payment, dict) else str(payment.pk)


def link(actor, clock, payment, invoice):
    actor.step_up(clock, PURPOSE)
    return actor.send("post", link_path(_pk(payment)), {"invoice": str(invoice.pk)})


def linked(actor, clock, payment, invoice) -> dict:
    response = link(actor, clock, payment, invoice)
    assert response.status_code == 201, response.content
    return response.json()


def unlink(actor, clock, payment, reason="Linked to the wrong invoice"):
    actor.step_up(clock, PURPOSE)
    return actor.send("post", link_path(_pk(payment), "unlink"), {"reason": reason})


def refusal(response) -> str:
    return response.json()["code"]


def read(actor, invoice: Invoice) -> dict:
    response = actor.get(path(invoice.pk))
    assert response.status_code == 200, response.content
    return response.json()


def fresh(invoice: Invoice) -> Invoice:
    return Invoice.objects.get(pk=invoice.pk)  # guard: unscoped-ok: test


def make_payment(actor, clock, client, amount: int, **extra) -> dict:
    return paid(actor, clock, client, amount_minor=amount, **extra)


def issue_period(actor, clock, platform, period: date) -> Invoice:
    invoices.generate_drafts(period)
    draft = Invoice.objects.exclude(status="void").get(
        client=platform.client, period=period
    )  # guard: unscoped-ok: test
    response = kit.issue(actor, clock, draft)
    assert response.status_code == 200, response.content
    return fresh(draft)


def links_of(payment) -> list[PaymentLink]:
    return list(
        PaymentLink.objects.filter(payment_id=_pk(payment)).order_by("linked_at", "id")
    )  # guard: unscoped-ok: test


def active(payment) -> list[PaymentLink]:
    return [row for row in links_of(payment) if row.unlinked_at is None]


def test_the_purpose_is_the_payments_and_no_permission_was_added():
    assert PURPOSE in STEP_UP_PURPOSES
    keys = {p.key for p in catalog.permissions() if p.key.startswith("finance.")}
    assert keys == {"finance.view", "finance.manage", "finance.record_payment", "finance.revenue"}


# --- a payment pays an invoice ----------------------------------------------------------------------------------------


def test_linking_the_whole_amount_marks_the_invoice_paid_and_shows_on_both(boss, accountant, clock):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    assert read(accountant, invoice)["payment_status"] == "unpaid"
    assert read(accountant, invoice)["outstanding_minor"] == BASE_FEE
    payment = make_payment(accountant, clock, platform.client, BASE_FEE)
    assert payment["link"] is None
    assert payment["suggested_invoice"]["id"] == str(invoice.pk)
    assert payment["suggested_invoice"]["outstanding_minor"] == BASE_FEE

    answer = linked(accountant, clock, payment, invoice)
    assert answer["link"]["invoice"] == str(invoice.pk) and answer["link"]["invoice_number"] == invoice.number
    assert answer["suggested_invoice"] is None
    data = read(accountant, invoice)
    assert (data["payment_status"], data["paid_minor"], data["outstanding_minor"]) == ("paid", BASE_FEE, 0)
    assert [(p["payment"], p["amount_minor"], p["reversed"]) for p in data["payments"]] == [
        (payment["id"], BASE_FEE, False)
    ]
    assert data["version"] == invoice.version + 1  # a reader holding the old version is told it changed
    assert accountant.get(payment_path(payment["id"])).json()["link"]["id"] == answer["link"]["id"]
    (row,) = links_of(payment)
    assert row.invoice_id == invoice.pk and row.unlinked_at is None
    assert fresh(invoice).status == "issued"  # the paid state is computed, never stored


def test_partial_payments_sum_to_paid(boss, accountant, clock):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    first = make_payment(accountant, clock, platform.client, 100_000, method="cash")
    second = make_payment(accountant, clock, platform.client, 20_000, method="wallet")
    third = make_payment(accountant, clock, platform.client, 3_456, method="instapay")
    linked(accountant, clock, first, invoice)
    data = read(accountant, invoice)
    assert (data["payment_status"], data["paid_minor"], data["outstanding_minor"]) == ("partly_paid", 100_000, 23_456)
    linked(accountant, clock, second, invoice)
    assert read(accountant, invoice)["outstanding_minor"] == 3_456
    linked(accountant, clock, third, invoice)
    data = read(accountant, invoice)
    assert (data["payment_status"], data["paid_minor"], data["outstanding_minor"]) == ("paid", BASE_FEE, 0)
    assert [p["payment"] for p in data["payments"]] == [first["id"], second["id"], third["id"]]


def test_the_list_carries_the_paid_state_too(boss, accountant, clock):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    linked(accountant, clock, make_payment(accountant, clock, platform.client, 50_000), invoice)
    rows = accountant.get(f"/api/finance/invoices/?client={platform.client.pk}").json()["results"]
    assert [(r["payment_status"], r["outstanding_minor"]) for r in rows] == [("partly_paid", BASE_FEE - 50_000)]


# --- refusals ---------------------------------------------------------------------------------------------------------


def test_the_invoice_must_be_of_the_same_client(boss, accountant, clock):
    platform, other = contracted(boss, clock, commission=None), contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    other_invoice = issue_period(boss, clock, other, PERIOD)  # issued too, so the refusal is the client, not the state
    payment = make_payment(accountant, clock, other.client, 10_000)
    response = link(accountant, clock, payment, invoice)
    assert response.status_code == 409 and refusal(response) == "different_client"
    assert PaymentLink.objects.count() == 0  # guard: unscoped-ok: test
    assert linked(accountant, clock, payment, other_invoice)["link"]["invoice"] == str(other_invoice.pk)


def test_the_currency_must_be_the_same(boss, accountant, clock):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    payment = make_payment(accountant, clock, platform.client, 10_000, currency="YYY")
    response = link(accountant, clock, payment, invoice)
    assert response.status_code == 409 and refusal(response) == "different_currency"
    assert links_of(payment) == []
    options = accountant.get(f"/api/finance/invoices/{invoice.pk}/payment-options/").json()
    assert options["results"] == []  # a payment of another currency is never offered


def test_a_draft_and_a_void_invoice_are_not_paid(boss, accountant, clock):
    platform = contracted(boss, clock, commission=None)
    invoices.generate_drafts(PERIOD)
    draft = Invoice.objects.get(client=platform.client, period=PERIOD)  # guard: unscoped-ok: test
    payment = make_payment(accountant, clock, platform.client, 10_000)
    response = link(accountant, clock, payment, draft)
    assert response.status_code == 409 and refusal(response) == "invoice_not_issued"
    issued_invoice = issue_period(boss, clock, platform, PERIOD)
    assert void(boss, clock, issued_invoice).status_code == 200
    response = link(accountant, clock, payment, issued_invoice)
    assert response.status_code == 409 and refusal(response) == "invoice_void"
    assert links_of(payment) == []


def test_only_a_payment_that_is_not_reversed_pays(boss, accountant, clock):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    refund = paid(accountant, clock, platform.client, kind="refund", amount_minor=1_000, method="cash")
    response = link(accountant, clock, refund, invoice)
    assert response.status_code == 409 and refusal(response) == "not_a_payment"
    wrong = make_payment(accountant, clock, platform.client, 2_000, method="wallet")
    reversal = reverse(accountant, clock, wrong["id"])
    assert reversal.status_code == 201
    assert refusal(link(accountant, clock, wrong, invoice)) == "payment_reversed"
    assert refusal(link(accountant, clock, reversal.json(), invoice)) == "not_a_payment"
    assert PaymentLink.objects.count() == 0  # guard: unscoped-ok: test


def test_a_payment_pays_one_invoice_at_a_time(boss, accountant, clock):
    platform = contracted(boss, clock, commission=None)
    first = issue_period(boss, clock, platform, date(2026, 12, 1))
    second = issue_period(boss, clock, platform, PERIOD)
    payment = make_payment(accountant, clock, platform.client, 10_000)
    linked(accountant, clock, payment, first)
    response = link(accountant, clock, payment, second)
    assert response.status_code == 409 and refusal(response) == "already_linked"
    assert [row.invoice_id for row in links_of(payment)] == [first.pk]


def test_would_overpay_is_refused_and_nothing_is_split(boss, accountant, clock):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    too_much = make_payment(accountant, clock, platform.client, BASE_FEE + 1, method="cash")
    response = link(accountant, clock, too_much, invoice)
    assert response.status_code == 409 and refusal(response) == "would_overpay"
    assert str(BASE_FEE) not in response.content.decode()  # no amount in the refusal
    assert links_of(too_much) == []
    near = make_payment(accountant, clock, platform.client, BASE_FEE - 100, method="wallet")
    linked(accountant, clock, near, invoice)
    one_more = make_payment(accountant, clock, platform.client, 101, method="instapay")
    assert refusal(link(accountant, clock, one_more, invoice)) == "would_overpay"
    last = make_payment(accountant, clock, platform.client, 100, method="bank_transfer", reference="LAST")
    linked(accountant, clock, last, invoice)
    assert read(accountant, invoice)["payment_status"] == "paid"
    assert PaymentLink.objects.count() == 2  # guard: unscoped-ok: test
    after = make_payment(accountant, clock, platform.client, 1, method="other")
    assert refusal(link(accountant, clock, after, invoice)) == "would_overpay"  # nothing left to pay


def test_credit_notes_lower_what_a_payment_may_cover(boss, accountant, clock):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    assert credit(boss, clock, invoice, 23_456).status_code == 201
    big = make_payment(accountant, clock, platform.client, BASE_FEE, method="cash")
    assert refusal(link(accountant, clock, big, invoice)) == "would_overpay"
    right = make_payment(accountant, clock, platform.client, BASE_FEE - 23_456, method="wallet")
    linked(accountant, clock, right, invoice)
    data = read(accountant, invoice)
    assert (data["payment_status"], data["outstanding_minor"]) == ("paid", 0)


def test_a_credit_note_after_a_payment_leaves_the_invoice_paid_never_owing(boss, accountant, clock):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    linked(accountant, clock, make_payment(accountant, clock, platform.client, 100_000), invoice)
    assert credit(boss, clock, invoice, 50_000).status_code == 201
    data = read(accountant, invoice)
    assert (data["payment_status"], data["outstanding_minor"]) == ("paid", 0)  # 100 000 paid of 73 456 owed


def test_unknown_payment_or_invoice_is_404_and_the_body_is_closed(boss, accountant, clock):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    payment = make_payment(accountant, clock, platform.client, 10_000)
    accountant.step_up(clock, PURPOSE)
    assert accountant.send("post", link_path(MISSING), {"invoice": str(invoice.pk)}).status_code == 404
    accountant.step_up(clock, PURPOSE)
    assert accountant.send("post", link_path(payment["id"]), {"invoice": MISSING}).status_code == 404
    body = {"invoice": str(invoice.pk), "amount_minor": 1}
    assert accountant.send("post", link_path(payment["id"]), body).status_code == 400
    assert accountant.send("post", link_path(payment["id"]), {}).status_code == 400
    assert PaymentLink.objects.count() == 0  # guard: unscoped-ok: test


# --- who may do it ----------------------------------------------------------------------------------------------------


def test_linking_needs_the_payment_permission_and_a_way_to_read_invoices(
    boss, accountant, viewer, recorder_only, clock
):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    payment = make_payment(accountant, clock, platform.client, 10_000)
    for actor in (viewer, recorder_only):
        response = link(actor, clock, payment, invoice)
        assert response.status_code == 403 and refusal(response) == "permission_denied"
        assert unlink(actor, clock, payment).status_code == 403
    assert links_of(payment) == []
    refused = events("finance.payment_linked")
    assert refused and all(e.outcome == "refused" for e in refused)  # a refusal is audited as refused


def test_a_link_needs_a_fresh_single_use_step_up(boss, accountant, clock):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    payment = make_payment(accountant, clock, platform.client, 10_000)
    response = accountant.send("post", link_path(payment["id"]), {"invoice": str(invoice.pk)})
    assert response.status_code == 403 and refusal(response) == "step_up_required"
    assert links_of(payment) == []
    assert linked(accountant, clock, payment, invoice)
    again = accountant.send("post", link_path(payment["id"], "unlink"), {"reason": "Wrong invoice"})
    assert again.status_code == 403 and refusal(again) == "step_up_required"  # the proof was spent by the link


def test_an_invoice_with_a_commission_line_needs_the_business_numbers_to_link(boss, accountant, no_sales, clock):
    platform = contracted(boss, clock)  # hybrid terms: a commission line
    kit.report(platform)
    invoice = issued(boss, clock, platform)
    payment = make_payment(accountant, clock, platform.client, 50_000)
    response = link(no_sales, clock, payment, invoice)
    assert response.status_code == 403 and refusal(response) == "business_numbers_hidden"
    assert links_of(payment) == []
    # what the reader without them gets: no state, no sum, locked options
    data = read(no_sales, invoice)
    assert data["total_minor"] is None
    assert (data["payment_status"], data["paid_minor"], data["outstanding_minor"]) == (None, None, None)
    options = no_sales.get(f"/api/finance/payments/{payment['id']}/invoice-options/").json()
    assert options["suggested"] is None
    assert [(o["id"], o["locked"], o["outstanding_minor"], o["fits"]) for o in options["results"]] == [
        (str(invoice.pk), True, None, None)
    ]
    assert no_sales.get(payment_path(payment["id"])).json()["suggested_invoice"] is None
    # with them it works, and the amounts show
    assert linked(accountant, clock, payment, invoice)["link"]
    data = read(accountant, invoice)
    assert data["payment_status"] == "partly_paid" and data["paid_minor"] == 50_000
    assert read(no_sales, invoice)["payments"][0]["amount_minor"] is None  # a payment would give the total away


def test_scope_is_all_or_nothing_and_a_payment_reader_never_sees_an_invoice(boss, accountant, clock):
    scopes = {p.key: p.scopes for p in catalog.permissions()}
    assert scopes["finance.record_payment"] == ("all",) and scopes["finance.view"] == ("all",)
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    payment = make_payment(accountant, clock, platform.client, 10_000)
    linked(accountant, clock, payment, invoice)
    nobody = sign_in(clock, "nobody@example.test", {"servers.view": "all"})
    assert nobody.get(payment_path(payment["id"])).status_code == 403
    assert nobody.get(path(invoice.pk)).status_code == 403
    assert nobody.get(f"/api/finance/invoices/{invoice.pk}/payment-options/").status_code == 403
    assert nobody.get(f"/api/finance/payments/{payment['id']}/invoice-options/").status_code == 403
    assert PaymentLink.objects.for_user(boss.user, "finance.manage").count() == 1
    assert PaymentLink.objects.for_user(nobody.user, "finance.view").count() == 0
    reader = sign_in(clock, "reader@example.test", {"finance.record_payment": "all"})
    seen = reader.get(payment_path(payment["id"])).json()
    assert seen["link"]["invoice"] == str(invoice.pk) and seen["link"]["invoice_number"] is None
    assert seen["suggested_invoice"] is None
    assert reader.get(f"/api/finance/payments/{payment['id']}/invoice-options/").json()["results"] == []


# --- unlinking --------------------------------------------------------------------------------------------------------


def test_unlinking_ends_the_link_keeps_the_row_and_lets_the_payment_be_linked_again(boss, accountant, clock):
    platform = contracted(boss, clock, commission=None)
    first = issue_period(boss, clock, platform, date(2026, 12, 1))
    second = issue_period(boss, clock, platform, PERIOD)
    payment = make_payment(accountant, clock, platform.client, 10_000)
    linked(accountant, clock, payment, second)
    assert unlink(accountant, clock, payment, reason="").status_code == 400  # a reason is required
    assert unlink(accountant, clock, payment, reason="  ").status_code == 400
    response = unlink(accountant, clock, payment, reason="It was for December")
    assert response.status_code == 200, response.content
    assert response.json()["link"] is None
    (row,) = links_of(payment)
    assert row.unlinked_at is not None and row.unlinked_by_id == accountant.user.pk
    assert row.unlink_reason == "It was for December"
    data = read(accountant, second)
    assert (data["payment_status"], data["payments"]) == ("unpaid", [])
    assert refusal(unlink(accountant, clock, payment)) == "not_linked"
    assert unlink(accountant, clock, {"id": MISSING}).status_code == 404
    linked(accountant, clock, payment, first)  # linked again, to the right invoice, by a new row
    rows = links_of(payment)
    assert [r.invoice_id for r in rows] == [second.pk, first.pk]
    assert [r.unlinked_at is None for r in rows] == [False, True]


def test_unlinking_reopens_the_invoice(boss, accountant, clock):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    payment = make_payment(accountant, clock, platform.client, BASE_FEE)
    linked(accountant, clock, payment, invoice)
    assert read(accountant, invoice)["payment_status"] == "paid"
    assert unlink(accountant, clock, payment).status_code == 200
    data = read(accountant, invoice)
    assert (data["payment_status"], data["outstanding_minor"]) == ("unpaid", BASE_FEE)


def test_a_link_is_append_only_in_the_model_and_in_the_database(boss, accountant, clock):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    other = make_payment(accountant, clock, platform.client, 5_000, method="wallet")
    payment = make_payment(accountant, clock, platform.client, 10_000)
    linked(accountant, clock, payment, invoice)
    row = links_of(payment)[0]
    rows = PaymentLink.objects.filter(pk=row.pk)  # guard: unscoped-ok: test
    row.unlink_reason = "x"
    for attempt in (
        row.save,
        row.delete,
        lambda: rows.update(unlink_reason="x"),
        lambda: rows.delete(),
        lambda: PaymentLink.objects.bulk_update([row], ["unlink_reason"]),  # guard: unscoped-ok: test
    ):
        with pytest.raises(PaymentLinkChangeError):
            attempt()
    # the database, whatever the client: nothing but the one move to unlinked
    for sql, params in (
        ("UPDATE finance_paymentlink SET invoice_id = invoice_id", []),
        ("UPDATE finance_paymentlink SET linked_at = now()", []),
        ("UPDATE finance_paymentlink SET payment_id = %s", [other["id"]]),
        ("UPDATE finance_paymentlink SET unlink_reason = 'x'", []),
        ("UPDATE finance_paymentlink SET unlinked_at = now()", []),  # without who and why
        ("UPDATE finance_paymentlink SET unlinked_at = now(), unlinked_by_id = linked_by_id", []),  # without a reason
        ("DELETE FROM finance_paymentlink", []),
        ("TRUNCATE finance_paymentlink", []),
    ):
        with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql, params)
    assert active(payment)
    # the one allowed move, once
    assert unlink(accountant, clock, payment).status_code == 200
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("UPDATE finance_paymentlink SET unlink_reason = 'again' WHERE id = %s", [str(row.pk)])
    stored = PaymentLink.objects.get(pk=row.pk)  # guard: unscoped-ok: test
    stored.unlink_reason = "again"
    with pytest.raises(PaymentLinkChangeError):
        stored.save()


def test_an_unlink_whose_link_moved_to_another_invoice_meanwhile_touches_neither(boss, accountant, clock, monkeypatch):
    platform = contracted(boss, clock, commission=None)
    first = issue_period(boss, clock, platform, date(2026, 12, 1))
    second = issue_period(boss, clock, platform, PERIOD)
    payment = make_payment(accountant, clock, platform.client, 10_000)
    linked(accountant, clock, payment, first)
    real, moved = payment_links._lock_client, []

    def racing(client_id):  # between the read of the link and the locks: unlinked, then linked to the other invoice
        locked = real(client_id)
        if not moved:
            moved.append(True)
            (row,) = active(payment)
            row.unlinked_at, row.unlinked_by, row.unlink_reason = timezone.now(), accountant.user, "moved"
            row.save()
            _insert(payment, second, accountant.user)
        return locked

    monkeypatch.setattr(payment_links, "_lock_client", racing)
    before = (fresh(first).version, fresh(second).version)
    events_before = AuditEvent.objects.filter(action="finance.payment_unlinked").count()  # guard: unscoped-ok: test
    response = unlink(accountant, clock, payment)
    assert response.status_code == 409 and refusal(response) == "link_changed"
    assert (fresh(first).version, fresh(second).version) == before  # neither invoice was bumped
    # the refusal rolled the simulated move back with it: the original link stands, as before
    assert [r.invoice_id for r in active(payment)] == [first.pk]
    assert (
        AuditEvent.objects.filter(action="finance.payment_unlinked").count()
        == events_before  # guard: unscoped-ok: test
    )


# --- the database backs the rules -------------------------------------------------------------------------------------


def _insert(payment, invoice, user) -> None:
    with transaction.atomic():
        PaymentLink.objects.create(  # guard: unscoped-ok: test
            payment=Payment.objects.get(pk=_pk(payment)), invoice=invoice, linked_by=user, linked_at=timezone.now()
        )


def test_the_database_refuses_a_second_active_link_and_every_rule_the_service_checks(boss, accountant, clock):
    platform, other = contracted(boss, clock, commission=None), contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    other_invoice = issue_period(boss, clock, other, PERIOD)
    payment = make_payment(accountant, clock, platform.client, 10_000)
    _insert(payment, invoice, accountant.user)
    with pytest.raises(IntegrityError):  # one payment, one active link
        _insert(payment, invoice, accountant.user)
    foreign = make_payment(accountant, clock, other.client, 5_000)
    with pytest.raises(IntegrityError):  # another client's invoice
        _insert(foreign, invoice, accountant.user)
    wrong_currency = make_payment(accountant, clock, platform.client, 5_000, currency="YYY")
    with pytest.raises(IntegrityError):
        _insert(wrong_currency, invoice, accountant.user)
    refund = paid(accountant, clock, platform.client, kind="refund", amount_minor=1_000, method="cash")
    with pytest.raises(IntegrityError):
        _insert(refund, invoice, accountant.user)
    reversed_one = make_payment(accountant, clock, platform.client, 2_000, method="wallet")
    assert reverse(accountant, clock, reversed_one["id"]).status_code == 201
    with pytest.raises(IntegrityError):
        _insert(reversed_one, invoice, accountant.user)
    too_much = make_payment(accountant, clock, platform.client, BASE_FEE, method="instapay")
    with pytest.raises(IntegrityError):  # would take the linked sum above the total
        _insert(too_much, invoice, accountant.user)
    assert void(boss, clock, other_invoice).status_code == 200
    with pytest.raises(IntegrityError):  # a void invoice
        _insert(foreign, other_invoice, accountant.user)
    assert PaymentLink.objects.count() == 1  # guard: unscoped-ok: test


def test_an_unlinked_payment_may_be_linked_again_in_the_database(boss, accountant, clock):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    payment = make_payment(accountant, clock, platform.client, 10_000)
    _insert(payment, invoice, accountant.user)
    assert unlink(accountant, clock, payment).status_code == 200
    _insert(payment, invoice, accountant.user)
    assert [r.unlinked_at is None for r in links_of(payment)] == [False, True]


def _outcomes(results: dict) -> list[str]:
    return sorted(v if isinstance(v, str) else type(v).__name__ for v in results.values())


@RACE
def test_two_connections_cannot_link_one_payment_twice(clock):
    boss_ = sign_in(clock, "race.boss@example.test", BOSS)
    accountant_ = sign_in(clock, "race.accountant@example.test", ACCOUNTANT)
    platform = contracted(boss_, clock, commission=None)
    first = issue_period(boss_, clock, platform, date(2026, 12, 1))
    second = issue_period(boss_, clock, platform, PERIOD)
    payment = make_payment(accountant_, clock, platform.client, 10_000)
    barrier, results = threading.Barrier(2, timeout=10), {}

    def attempt(invoice):
        def work():
            barrier.wait()
            _insert(payment, invoice, accountant_.user)
            return "linked"

        return work

    _join(_run_named("one", attempt(first), results), _run_named("two", attempt(second), results))
    assert _outcomes(results) == ["IntegrityError", "linked"], results
    assert len(active(payment)) == 1


@RACE
def test_two_connections_cannot_overpay_one_invoice_together(clock):
    boss_ = sign_in(clock, "race.boss@example.test", BOSS)
    accountant_ = sign_in(clock, "race.accountant@example.test", ACCOUNTANT)
    platform = contracted(boss_, clock, commission=None)
    invoice = issued(boss_, clock, platform)
    # each fits alone; both together would pay 60 000 more than is owed
    big = make_payment(accountant_, clock, platform.client, BASE_FEE - 30_000, method="cash")
    other = make_payment(accountant_, clock, platform.client, BASE_FEE - 30_000, method="wallet")
    barrier, results = threading.Barrier(2, timeout=10), {}

    def attempt(payment):
        def work():
            barrier.wait()
            _insert(payment, invoice, accountant_.user)
            return "linked"

        return work

    _join(_run_named("a", attempt(big), results), _run_named("b", attempt(other), results))
    assert _outcomes(results) == ["IntegrityError", "linked"], results
    assert PaymentLink.objects.count() == 1  # guard: unscoped-ok: test


@RACE
def test_two_people_linking_one_payment_at_once_make_one_link(clock):
    boss_ = sign_in(clock, "race.boss@example.test", BOSS)
    one = sign_in(clock, "race.one@example.test", ACCOUNTANT)
    two = sign_in(clock, "race.two@example.test", ACCOUNTANT)
    platform = contracted(boss_, clock, commission=None)
    first = issue_period(boss_, clock, platform, date(2026, 12, 1))
    second = issue_period(boss_, clock, platform, PERIOD)
    payment = make_payment(one, clock, platform.client, 10_000)
    one.step_up(clock, PURPOSE)
    two.step_up(clock, PURPOSE)
    barrier, results = threading.Barrier(2, timeout=10), {}

    def attempt(actor, invoice):
        def work():
            barrier.wait()
            response = actor.send("post", link_path(payment["id"]), {"invoice": str(invoice.pk)})
            return f"{response.status_code} {response.json().get('code', '')}".strip()

        return work

    _join(_run_named("one", attempt(one, first), results), _run_named("two", attempt(two, second), results))
    assert _outcomes(results) == ["201", "409 already_linked"], results
    assert len(active(payment)) == 1


# --- a reversal reopens what is owed ----------------------------------------------------------------------------------


def test_reversing_a_linked_payment_reopens_the_outstanding_amount(boss, accountant, clock):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    first = make_payment(accountant, clock, platform.client, 100_000, method="cash")
    second = make_payment(accountant, clock, platform.client, 23_456, method="wallet")
    linked(accountant, clock, first, invoice)
    linked(accountant, clock, second, invoice)
    assert read(accountant, invoice)["payment_status"] == "paid"
    assert reverse(accountant, clock, second["id"]).status_code == 201
    data = read(accountant, invoice)
    assert (data["payment_status"], data["paid_minor"], data["outstanding_minor"]) == ("partly_paid", 100_000, 23_456)
    assert [(p["payment"], p["reversed"]) for p in data["payments"]] == [(first["id"], False), (second["id"], True)]
    assert reverse(accountant, clock, first["id"]).status_code == 201
    data = read(accountant, invoice)
    assert (data["payment_status"], data["outstanding_minor"]) == ("unpaid", BASE_FEE)
    again = make_payment(accountant, clock, platform.client, BASE_FEE, method="instapay")  # recorded again
    linked(accountant, clock, again, invoice)
    assert read(accountant, invoice)["payment_status"] == "paid"


# --- the suggestion is the oldest open invoice ------------------------------------------------------------------------


def test_the_suggestion_is_the_oldest_open_invoice_by_due_date_then_number(boss, accountant, clock, today):
    platform = contracted(boss, clock, commission=None)
    today["day"] = date(2027, 1, 20)
    december = issue_period(boss, clock, platform, date(2026, 12, 1))  # INV-2027-0001, due 3 February
    today["day"] = date(2027, 1, 5)
    january = issue_period(boss, clock, platform, PERIOD)  # INV-2027-0002, due 19 January: older, numbered later
    assert (december.number, january.number) == ("INV-2027-0001", "INV-2027-0002")
    assert january.due_on < december.due_on
    payment = make_payment(accountant, clock, platform.client, 10_000)
    assert payment["suggested_invoice"]["id"] == str(january.pk)
    assert payment["suggested_invoice"]["number"] == january.number
    assert payment["suggested_invoice"]["outstanding_minor"] == BASE_FEE
    options = accountant.get(f"/api/finance/payments/{payment['id']}/invoice-options/").json()
    assert [o["id"] for o in options["results"]] == [str(january.pk), str(december.pk)]
    assert options["suggested"] == str(january.pk) and all(o["fits"] and not o["locked"] for o in options["results"])
    # once January is paid up, December is next
    linked(accountant, clock, make_payment(accountant, clock, platform.client, BASE_FEE, method="cash"), january)
    listed = accountant.get(client_payments(platform.client)).json()["results"]
    unlinked = next(p for p in listed if p["id"] == payment["id"])
    assert unlinked["suggested_invoice"]["id"] == str(december.pk)
    # the one-click link goes to the suggestion; any other invoice from the dropdown
    assert linked(accountant, clock, payment, december)["link"]["invoice"] == str(december.pk)
    assert accountant.get(payment_path(payment["id"])).json()["suggested_invoice"] is None


def test_equal_due_dates_go_by_number_and_a_payment_that_does_not_fit_says_so(boss, accountant, clock):
    platform = contracted(boss, clock, commission=None)
    first = issue_period(boss, clock, platform, date(2026, 12, 1))
    second = issue_period(boss, clock, platform, PERIOD)
    assert first.due_on == second.due_on and first.number < second.number
    payment = make_payment(accountant, clock, platform.client, BASE_FEE + 1)
    assert payment["suggested_invoice"]["id"] == str(first.pk)
    options = accountant.get(f"/api/finance/payments/{payment['id']}/invoice-options/").json()
    assert [(o["id"], o["fits"]) for o in options["results"]] == [(str(first.pk), False), (str(second.pk), False)]
    assert refusal(link(accountant, clock, payment, first)) == "would_overpay"


def test_the_suggestion_skips_refunds_other_currencies_and_a_paid_up_client(boss, accountant, clock):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    refund = paid(accountant, clock, platform.client, kind="refund", amount_minor=1_000, method="cash")
    assert refund["suggested_invoice"] is None
    foreign = make_payment(accountant, clock, platform.client, 2_000, currency="YYY", method="wallet")
    assert foreign["suggested_invoice"] is None
    full = make_payment(accountant, clock, platform.client, BASE_FEE, method="instapay")
    linked(accountant, clock, full, invoice)
    later = make_payment(accountant, clock, platform.client, 3_000, method="bank_transfer", reference="L")
    assert later["suggested_invoice"] is None  # the only invoice is paid
    assert accountant.get(f"/api/finance/payments/{later['id']}/invoice-options/").json()["results"] == []


def test_the_invoice_side_lists_the_unlinked_payments_oldest_first(boss, accountant, clock):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    newest = make_payment(accountant, clock, platform.client, 3_000, method="wallet", received_on=day(-1))
    oldest = make_payment(accountant, clock, platform.client, 2_000, method="cash", received_on=day(-9))
    middle = make_payment(accountant, clock, platform.client, BASE_FEE + 5, method="instapay", received_on=day(-5))
    taken = make_payment(accountant, clock, platform.client, 4_000, method="other", received_on=day(-20))
    make_payment(accountant, clock, contracted(boss, clock, commission=None).client, 6_000, received_on=day(-30))
    linked(accountant, clock, taken, invoice)
    options = accountant.get(f"/api/finance/invoices/{invoice.pk}/payment-options/").json()
    assert [o["id"] for o in options["results"]] == [oldest["id"], middle["id"], newest["id"]]
    assert [o["fits"] for o in options["results"]] == [True, False, True]
    assert options["suggested"] == oldest["id"] and not options["locked"]
    assert options["outstanding_minor"] == BASE_FEE - 4_000


# --- overdue and its alerts respect what is paid ----------------------------------------------------------------------


def alerts(kind: str = overdue.OVERDUE_KIND) -> list[Alert]:
    return list(Alert.objects.filter(kind=kind).order_by("opened_at", "id"))  # guard: unscoped-ok: test


def sweep(today, on: date) -> int:
    today["day"] = on
    return invoices.sweep_overdue(on)


def test_a_late_payment_clears_the_warning_and_the_invoice_stops_being_overdue(boss, accountant, clock, today):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    payment = make_payment(accountant, clock, platform.client, BASE_FEE)
    assert sweep(today, DUE.replace(day=19)) == 1
    (alert,) = alerts()
    assert alert.resolved_at is None and read(accountant, invoice)["days_overdue"] == 2
    linked(accountant, clock, payment, invoice)  # paid late: the warning resolves in the same transaction
    alert.refresh_from_db()
    assert alert.resolved_at is not None
    data = read(accountant, invoice)
    assert (data["payment_status"], data["days_overdue"]) == ("paid", 0)
    assert sweep(today, DUE.replace(day=25)) == 0
    assert len(alerts()) == 1 and alerts()[0].resolved_at is not None  # not raised again


def test_a_hidden_commission_invoice_stops_counting_days_once_paid_without_showing_a_sum(
    boss, accountant, no_sales, clock, today
):
    platform = contracted(boss, clock)  # hybrid terms: a commission line, its totals hidden from no_sales
    kit.report(platform)
    invoice = issued(boss, clock, platform)
    total = fresh(invoice).total_minor
    assert sweep(today, DUE.replace(day=19)) == 1
    data = read(no_sales, invoice)
    assert (data["total_minor"], data["payment_status"], data["days_overdue"]) == (None, None, 2)
    partly = linked(accountant, clock, make_payment(accountant, clock, platform.client, total - 1), invoice)
    assert partly
    data = read(no_sales, invoice)
    assert data["days_overdue"] == 2 and data["paid_minor"] is None  # still owed: still counting
    rest = make_payment(accountant, clock, platform.client, 1, method="cash")
    linked(accountant, clock, rest, invoice)
    data = read(no_sales, invoice)
    assert data["days_overdue"] == 0  # the same computed rule as a visible invoice
    assert (data["total_minor"], data["payment_status"], data["paid_minor"], data["outstanding_minor"]) == (
        None,
        None,
        None,
        None,
    )
    assert all(line["amount_minor"] is None for line in data["lines"] if line["kind"] == "commission")


def test_the_sweep_leaves_a_paid_invoice_alone_and_warns_again_when_it_reopens(boss, accountant, clock, today):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    payment = make_payment(accountant, clock, platform.client, BASE_FEE)
    linked(accountant, clock, payment, invoice)  # paid before it is due
    assert sweep(today, DUE.replace(day=20)) == 0
    assert fresh(invoice).status == "issued" and alerts() == []
    assert read(accountant, invoice)["days_overdue"] == 0
    assert reverse(accountant, clock, payment["id"]).status_code == 201  # the money did not arrive
    assert sweep(today, DUE.replace(day=21)) == 1
    assert fresh(invoice).status == "overdue" and len(alerts()) == 1 and alerts()[0].resolved_at is None
    assert read(accountant, invoice)["days_overdue"] == 4


def test_partly_paid_stays_overdue_and_the_proposal_clears_on_the_last_payment(boss, accountant, clock, today):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    linked(accountant, clock, make_payment(accountant, clock, platform.client, 50_000), invoice)
    assert sweep(today, DUE.replace(day=19)) == 1
    assert fresh(invoice).status == "overdue" and read(accountant, invoice)["days_overdue"] == 2
    assert sweep(today, date(2027, 3, 25)) == 0  # 36 days overdue: the proposal to the Owners opens
    proposal = alerts(overdue.PROPOSAL_KIND)
    assert len(proposal) == 1 and proposal[0].resolved_at is None
    rest = make_payment(accountant, clock, platform.client, BASE_FEE - 50_000, method="cash")
    linked(accountant, clock, rest, invoice)
    assert all(a.resolved_at is not None for a in alerts(overdue.PROPOSAL_KIND) + alerts())
    assert read(accountant, invoice)["days_overdue"] == 0


def test_a_sweep_that_read_an_invoice_before_it_was_paid_leaves_it_for_the_next_one(
    boss, accountant, clock, today, monkeypatch
):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    payment = make_payment(accountant, clock, platform.client, BASE_FEE)
    real, done = invoices.transaction, []

    class Racing:  # the payment arrives between the sweep's read and its lock on the invoice
        @staticmethod
        def atomic(*args, **kwargs):
            if not done:
                done.append(True)
                linked(accountant, clock, payment, invoice)
            return real.atomic(*args, **kwargs)

    monkeypatch.setattr(invoices, "transaction", Racing)
    assert sweep(today, DUE.replace(day=19)) == 0
    assert done and fresh(invoice).status == "issued" and alerts() == []


# --- void and credit note --------------------------------------------------------------------------------------------


def test_an_invoice_with_a_payment_is_not_voided_until_it_is_unlinked(boss, accountant, clock):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    payment = make_payment(accountant, clock, platform.client, 10_000)
    linked(accountant, clock, payment, invoice)
    response = void(boss, clock, invoice)
    assert response.status_code == 409 and refusal(response) == "has_payments"
    assert unlink(accountant, clock, payment).status_code == 200
    assert void(boss, clock, fresh(invoice)).status_code == 200
    # a reversed payment pays nothing, so it does not stop a void
    other = contracted(boss, clock, commission=None)
    second = issue_period(boss, clock, other, PERIOD)
    reversed_payment = make_payment(accountant, clock, other.client, 5_000)
    linked(accountant, clock, reversed_payment, second)
    assert reverse(accountant, clock, reversed_payment["id"]).status_code == 201
    assert void(boss, clock, fresh(second)).status_code == 200


def test_a_credit_note_that_covers_the_rest_of_a_part_paid_invoice_clears_its_warning(boss, accountant, clock, today):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    linked(accountant, clock, make_payment(accountant, clock, platform.client, 100_000), invoice)
    sweep(today, DUE.replace(day=19))
    (alert,) = alerts()
    assert credit(boss, clock, invoice, BASE_FEE - 100_000).status_code == 201  # what is left is credited
    alert.refresh_from_db()
    assert alert.resolved_at is not None
    assert read(accountant, invoice)["payment_status"] == "paid"


# --- the audit log never carries an amount ----------------------------------------------------------------------------


def test_link_and_unlink_are_audited_with_ids_and_the_number_only(boss, accountant, viewer, clock):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    payment = make_payment(
        accountant, clock, platform.client, 106_060, reference="REF-SECRETIVE", note="NOTE-SECRETIVE"
    )
    link(viewer, clock, payment, invoice)  # refused: audited as refused
    linked(accountant, clock, payment, invoice)
    assert refusal(link(accountant, clock, payment, invoice)) == "already_linked"  # refused too
    unlink(accountant, clock, payment, reason="REASON-SECRETIVE")
    assert refusal(unlink(accountant, clock, payment)) == "not_linked"
    made, ended = events("finance.payment_linked"), events("finance.payment_unlinked")
    assert [e.outcome for e in made] == ["refused", "success"]  # a 409 on the panel's own state is not an audit event
    assert [e.outcome for e in ended] == ["success"]
    ok = next(e for e in made if e.outcome == "success")
    assert set(ok.details) == {"payment_id", "invoice_id", "invoice_number", "client_id"}
    assert ok.details["invoice_number"] == invoice.number and ok.details["payment_id"] == payment["id"]
    assert next(e for e in ended if e.outcome == "success").details["reason_given"] is True
    recorded = list(AuditEvent.objects.filter(action__startswith="finance."))  # guard: unscoped-ok: test
    amounts = {"106060", str(BASE_FEE)}
    for event in recorded:
        assert not any("amount" in name or name.endswith("_minor") or name == "reference" for name in event.details)
        for value in event.details.values():
            assert str(value) not in amounts, (event.action, value)
            assert "SECRETIVE" not in str(value), (event.action, value)
    assert links_of(payment)[0].unlink_reason == "REASON-SECRETIVE"  # the words stay on the row, not in the log


def test_the_options_and_the_answers_carry_no_amount_to_someone_who_may_not_see_it(boss, no_sales, accountant, clock):
    platform = contracted(boss, clock)
    kit.report(platform)
    invoice = issued(boss, clock, platform)
    payment = make_payment(accountant, clock, platform.client, 50_000)
    linked(accountant, clock, payment, invoice)
    options = no_sales.get(f"/api/finance/invoices/{invoice.pk}/payment-options/").json()
    assert options["locked"] is True and options["outstanding_minor"] is None and options["results"] == []
    data = no_sales.get(path(invoice.pk)).json()
    for name in ("total_minor", "subtotal_minor", "paid_minor", "outstanding_minor", "payment_status"):
        assert data[name] is None, name
    rows = no_sales.get(f"/api/finance/invoices/?client={platform.client.pk}").json()["results"]
    assert rows[0]["paid_minor"] is None and rows[0]["outstanding_minor"] is None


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
