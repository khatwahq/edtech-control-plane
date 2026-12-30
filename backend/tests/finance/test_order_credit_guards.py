"""The database's own guard on what is given back for reversed orders (design/finance.md §3.6, finance migration 0028):
every test here writes around the service, with raw SQL."""

from __future__ import annotations

import threading
import time

import pytest
from django.db import DatabaseError, connection, transaction

from finance import order_credits
from finance.models import CreditNote, InvoiceLine

from . import test_invoices as kit
from . import test_order_credits as credits_kit
from .test_charges import FEBRUARY, of
from .test_invoices import issue, void
from .test_order_credits import MARCH, back, line_of, month_draft
from .test_per_order import FEE, hold
from .test_per_order import platform as platform  # the fixture

boss = kit.boss
today = kit.today  # 3 February 2027
billed = credits_kit.billed
owing = credits_kit.owing  # January: 5 orders billed, 4 reversed since, 3 fees credited by February

pytestmark = pytest.mark.django_db

OVER = "never exceed what the invoice billed for them"
NOWHERE = "on an issued invoice that billed orders"


def raw_note(invoice, amount: int, *, said: bool | None = True) -> None:
    with transaction.atomic(), connection.cursor() as raw:
        raw.execute(
            "INSERT INTO finance_creditnote (id, created_at, updated_at, invoice_id, number, issued_on, amount_minor, "
            "currency, reason, for_reversed_orders, snapshot, snapshot_sha256, issued_by_id) SELECT gen_random_uuid(), "
            "now(), now(), id, 'CN-' || gen_random_uuid()::text::varchar(12), now(), %s, currency, 'x', %s, 'x', 'x', "
            "issued_by_id FROM finance_invoice WHERE id = %s",
            [amount, said, str(invoice.pk)],
        )


def raw_issue(invoice, number: str = "INV-2027-0099") -> None:
    with transaction.atomic(), connection.cursor() as raw:
        raw.execute(
            "UPDATE finance_invoice SET status='issued', number=%s, issued_on=now(), due_on=now(), issued_at=now(), "
            "snapshot='x', snapshot_sha256='x' WHERE id=%s",
            [number, str(invoice.pk)],
        )


def test_a_note_over_what_the_reversed_orders_left_is_refused(boss, clock, owing):
    for amount in (FEE + 1, 10**9):
        with pytest.raises(DatabaseError, match=OVER):
            raw_note(owing, amount)
    raw_note(owing, FEE + 1, said=False)  # another matter, or not asked: only the service limits these
    raw_note(owing, FEE + 1, said=None)
    raw_note(owing, FEE)
    with pytest.raises(DatabaseError, match=OVER):
        raw_note(owing, 1)


def test_a_credit_line_over_what_a_note_left_is_refused(boss, clock, platform, owing):
    march = month_draft(platform, MARCH)
    assert line_of(march).amount_minor == -FEE
    raw_note(owing, 1)
    with pytest.raises(DatabaseError, match=OVER):
        raw_issue(march)
    InvoiceLine.objects.filter(pk=line_of(march).pk).update(amount_minor=-(FEE - 1))  # guard: unscoped-ok: test
    raw_issue(march)


def test_a_second_credit_within_what_was_billed_but_not_reversed_is_refused(boss, clock, platform, billed):
    """QA's probe: 5 billed, 4 reversed and credited; a fifth fee would still be within the line's amount."""
    billed(5)
    hold(platform, *(back(5 + n, n) for n in (1, 2, 3, 4)))
    february = month_draft(platform, FEBRUARY)
    assert issue(boss, clock, february).status_code == 200
    march, given = month_draft(platform, MARCH), line_of(february)
    InvoiceLine.objects.create(  # guard: unscoped-ok: test
        invoice=march,
        position=9,
        kind="order_credit",
        description="x",
        amount_minor=-FEE,
        basis=given.basis,
        corrects=given.corrects,
    )
    with pytest.raises(DatabaseError, match=OVER):
        raw_issue(march)


def test_such_a_note_is_only_on_an_issued_invoice_that_billed_orders(boss, clock, platform, owing):
    plain = kit.issued(boss, clock, kit.contracted(boss, clock))
    february = of(platform.client, "XXX", FEBRUARY)  # issued, but it billed no order
    for invoice in (plain, february):
        with pytest.raises(DatabaseError, match=NOWHERE):
            raw_note(invoice, 1)
    assert void(boss, clock, february).status_code == 200
    assert void(boss, clock, owing).status_code == 200
    with pytest.raises(DatabaseError, match=NOWHERE):
        raw_note(owing, 1)


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
@pytest.mark.parametrize("other", ["draft", "note"])
def test_two_writers_that_skip_the_client_lock_never_both_give_the_credit(boss, clock, platform, billed, other):
    january = billed(2)
    hold(platform, back(3, 1))
    february, march = month_draft(platform, FEBRUARY), month_draft(platform, MARCH)
    assert line_of(february).amount_minor == line_of(march).amount_minor == -FEE
    first_wrote, results = threading.Event(), {}

    def first():
        try:
            with transaction.atomic():
                raw_issue(february, "INV-2027-0098")
                first_wrote.set()
                time.sleep(1)  # not committed yet: the second must wait for it, not add up without it
        finally:
            connection.close()

    def second():
        try:
            assert first_wrote.wait(timeout=20)
            if other in ("note",):
                raw_note(january, FEE)
            else:
                raw_issue(march, "INV-2027-0099")
            results["second"] = "written"
        except DatabaseError as error:
            results["second"] = str(error)
        finally:
            connection.close()

    threads = [threading.Thread(target=run) for run in (first, second)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert OVER in results["second"]
    assert order_credits.given_back(january) == FEE and not CreditNote.objects.exists()  # guard: unscoped-ok: test
