"""An order billed on an issued invoice and reversed later is credited on a later one (design/finance.md §3.6); only an
up-to-date draft is issued (§4.3); and a per-order commission that could not be counted is left out only when a person
confirms the reason (§3.5). Made-up numbers in ``XXX``; January 2027 is billed first."""

from __future__ import annotations

import json
import threading
from datetime import UTC, date, datetime

import pytest
from django.db import DatabaseError, close_old_connections, connection, transaction

from finance import invoices, order_credits
from finance.models import BilledOrder, CreditNote, Invoice, InvoiceChangeError, InvoiceLine, MonthlyReport

from . import test_invoices as kit
from .conftest import add_version, create, events, first_version, sign_in, terms
from .noise import without_random_values
from .test_charges import FEBRUARY, charge, of
from .test_invoices import BASE_FEE, PERIOD, PURPOSE, adjust, credit, issue, lines, path, read, report, void
from .test_per_order import FEE, FIXED, hold, snapshot
from .test_per_order import platform as platform  # the fixture
from .test_sales_intake import event

boss = kit.boss
today = kit.today  # 3 February 2027

pytestmark = pytest.mark.django_db

MARCH = date(2027, 3, 1)
JAN, FEB, MAR = "2027-01-10T09:00:00+00:00", "2027-02-10T09:00:00+00:00", "2027-03-10T09:00:00+00:00"
AFTER = {FEBRUARY: datetime(2027, 3, 1, 6, tzinfo=UTC), MARCH: datetime(2027, 4, 1, 6, tzinfo=UTC)}


def back(seq: int, order: int, at: str = FEB) -> dict:
    return event(seq, occurred_at=at, kind="reversed", order_ref=f"ORD-{order}")


def month_draft(platform, period: date) -> Invoice:
    """The month's signed totals, then the beat."""
    snapshot(platform, period, **({"generated_at": AFTER[period]} if period in AFTER else {}))
    invoices.generate_drafts(period)
    return of(platform.client, "XXX", period)


def rebuild(actor, clock, invoice):
    actor.step_up(clock, PURPOSE)
    version = Invoice.objects.get(pk=invoice.pk).version  # guard: unscoped-ok: test
    return actor.send("post", path(invoice.pk, "rebuild"), {"version": version})


def line_of(invoice, kind="order_credit") -> InvoiceLine:
    return InvoiceLine.objects.get(invoice=invoice, kind=kind)  # guard: unscoped-ok: test


@pytest.fixture
def billed(boss, clock, platform):
    """``billed(3)``: January with three paid orders, issued. Keyword arguments change the contract's terms."""

    def make(orders: int, *, base_fee=BASE_FEE, **changes) -> Invoice:
        version = first_version(base_fee_minor=base_fee)
        create(boss, clock, platform.client, version=version, commission={**FIXED, **changes})
        hold(platform, *(event(n, occurred_at=JAN) for n in range(1, orders + 1)))
        draft = month_draft(platform, PERIOD)
        assert issue(boss, clock, draft).status_code == 200
        return of(platform.client, "XXX")

    return make


# --- the credit ------------------------------------------------------------------------------------------------------


def test_an_order_reversed_after_its_invoice_is_credited_once_on_the_next(boss, clock, platform, billed):
    january = billed(3)
    # guard: unscoped-ok: test
    assert sorted(BilledOrder.objects.values_list("event__order_ref", flat=True)) == ["ORD-1", "ORD-2", "ORD-3"]
    before = january.snapshot
    hold(platform, back(4, 2))

    february = month_draft(platform, FEBRUARY)

    assert lines(february) == [("base_fee", BASE_FEE), ("commission", 0), ("order_credit", -FEE)]
    line = line_of(february)
    assert line.corrects.invoice_id == january.pk
    assert line.service in ("lms",)
    assert line.description == "Credit for orders reversed after invoice INV-2027-0001"
    assert line.basis == {
        "invoice_id": str(january.pk),
        "invoice_number": "INV-2027-0001",
        "period": "2027-01",
        "version_id": str(january.contract_version_id),
        "per_order_minor": FEE,
        "billed_count": 3,
        "order_count": 1,
        "reversed_count": 1,
        "owed_minor": FEE,
        "carried_minor": 0,
    }
    assert read(boss, january)["order_credits"]["open_minor"] == FEE
    data = issue(boss, clock, february).json()
    assert data["total_minor"] == BASE_FEE - FEE and json.loads(data["snapshot"])["lines"][2]["kind"] == "order_credit"
    assert read(boss, january)["order_credits"] == {
        "billed_count": 3,
        "reversed_count": 1,
        "credited_minor": FEE,
        "credit_notes_minor": 0,
        "open_minor": 0,
    }

    assert lines(month_draft(platform, MARCH)) == [("base_fee", BASE_FEE), ("commission", 0)]  # once, ever
    january.refresh_from_db()
    assert january.snapshot == before and invoices.verify_issued() == invoices.Verified(2, [])


def test_an_order_billed_reversed_and_paid_again_is_billed_once_in_total(boss, clock, platform, billed):
    january = billed(1)
    hold(platform, back(2, 1), event(3, occurred_at=FEB, order_ref="ORD-1"))

    february = month_draft(platform, FEBRUARY)

    assert lines(february) == [("base_fee", BASE_FEE), ("commission", FEE), ("order_credit", -FEE)]
    assert issue(boss, clock, february).status_code == 200
    commission = [line_of(row, "commission").amount_minor for row in (january, february)]
    assert sum(commission) + line_of(february).amount_minor == FEE
    # reversed for good in March: February's payment is credited too, January's not again
    hold(platform, back(4, 1, MAR))
    march = month_draft(platform, MARCH)
    assert lines(march)[-1] == ("order_credit", -FEE) and line_of(march).corrects.invoice_id == february.pk
    assert issue(boss, clock, march).status_code == 200


def test_reversals_over_two_months_are_each_credited_when_they_come(boss, clock, platform, billed):
    billed(3)
    hold(platform, back(4, 1))
    assert issue(boss, clock, month_draft(platform, FEBRUARY)).status_code == 200
    hold(platform, back(5, 2, MAR))
    march = month_draft(platform, MARCH)
    assert line_of(march).amount_minor == -FEE
    assert (line_of(march).basis["order_count"], line_of(march).basis["reversed_count"]) == (1, 2)


@pytest.mark.parametrize(
    ("changes", "undone", "given"),
    [
        ({"minimum_minor": 2 * FEE + 5}, 2, FEE - 5),  # 3 orders cost 3 fees; without 2 of them, the minimum
        ({"minimum_minor": 4 * FEE}, 3, 0),  # the minimum was billed, and would have been anyway
        ({"cap_minor": 2 * FEE}, 1, 0),  # over the cap: 2 orders cost the same
        ({"cap_minor": 2 * FEE}, 2, FEE),
        ({"minimum_minor": FEE, "cap_minor": 2 * FEE}, 3, FEE),
        ({}, 3, 3 * FEE),
    ],
)
def test_the_credit_is_what_the_month_would_have_cost_less(clock, platform, billed, changes, undone, given):
    january = billed(3, **changes)
    hold(platform, *(back(3 + n, n) for n in range(1, undone + 1)))
    assert sum(row.amount_minor for row in order_credits.owed(platform.client.pk)) == given
    assert given <= line_of(january, "commission").amount_minor


def test_under_a_cap_the_later_reversals_count_the_earlier_ones(boss, clock, platform, billed):
    billed(3, cap_minor=2 * FEE)
    hold(platform, back(4, 1))
    february = month_draft(platform, FEBRUARY)
    assert lines(february) == [("base_fee", BASE_FEE), ("commission", 0)]  # nothing to give back yet
    assert issue(boss, clock, february).status_code == 200
    hold(platform, back(5, 2, MAR))
    assert line_of(month_draft(platform, MARCH)).amount_minor == -FEE


def test_a_credit_larger_than_the_invoice_is_carried_and_never_makes_it_negative(boss, clock, platform, billed):
    billed(3, base_fee=FEE + 7)
    hold(platform, *(back(3 + n, n) for n in (1, 2, 3)))

    february = month_draft(platform, FEBRUARY)

    assert lines(february) == [("base_fee", FEE + 7), ("commission", 0), ("order_credit", -(FEE + 7))]
    assert february.total_minor == 0 and february.commission_notes == ["order_credit_carried"]
    assert "stays for a later one" in read(boss, february)["commission_notes"][0]["text"]
    assert line_of(february).basis["carried_minor"] == 2 * FEE - 7
    # an adjustment makes room for more of it, and is kept by a rebuild
    assert adjust(boss, clock, february, 5).status_code == 201
    assert lines(february)[2:] == [("order_credit", -(FEE + 12)), ("adjustment", 5)]
    assert rebuild(boss, clock, february).status_code == 200
    assert lines(february)[2:] == [("order_credit", -(FEE + 12)), ("adjustment", 5)]
    assert issue(boss, clock, february).status_code == 200

    march = month_draft(platform, MARCH)
    assert lines(march) == [("base_fee", FEE + 7), ("commission", 0), ("order_credit", -(FEE + 7))]
    assert line_of(march).basis["carried_minor"] == 3 * FEE - (FEE + 12) - (FEE + 7)
    assert line_of(march).basis["order_count"] == 0  # no new reversal: the rest of February's


def test_a_voided_invoice_frees_its_credits(boss, clock, platform, billed):
    january = billed(2)
    hold(platform, back(3, 1))
    february = month_draft(platform, FEBRUARY)
    assert issue(boss, clock, february).status_code == 200
    # what February credits is on January: that one cannot be voided under it
    refused = void(boss, clock, january)
    assert refused.status_code == 409 and refused.json()["code"] == "orders_credited"
    with pytest.raises(DatabaseError, match="credits is not voided"), transaction.atomic(), connection.cursor() as raw:
        raw.execute(
            "UPDATE finance_invoice SET status='void', voided_at=now(), void_reason='x' WHERE id=%s", [str(january.pk)]
        )

    assert void(boss, clock, february).status_code == 200
    assert read(boss, january)["order_credits"]["open_minor"] == FEE
    invoices.generate_drafts(FEBRUARY)
    again = of(platform.client, "XXX", FEBRUARY)
    assert again.pk != february.pk and line_of(again).amount_minor == -FEE

    # now January can be voided: nothing is owed for it any more, and its new draft leaves the order out
    assert void(boss, clock, january).status_code == 200
    stale = issue(boss, clock, again)
    assert stale.status_code == 409 and stale.json()["code"] == "stale_draft"
    invoices.generate_drafts(PERIOD)
    anew = of(platform.client, "XXX")
    assert line_of(anew, "commission").basis["order_count"] == 1
    assert issue(boss, clock, anew).status_code == 200  # the order still paid is billed again, on the new invoice
    assert rebuild(boss, clock, again).status_code == 200
    assert lines(again) == [("base_fee", BASE_FEE), ("commission", 0)]


def test_credit_notes_and_order_credits_together_never_exceed_the_invoice(boss, clock, platform, billed):
    january = billed(2, base_fee=None)
    hold(platform, back(3, 1), back(4, 2), event(5, occurred_at=FEB), event(6, occurred_at=FEB))
    assert credit(boss, clock, january, FEE + 11, for_reversed_orders=False).status_code == 201
    february = month_draft(platform, FEBRUARY)
    assert line_of(february).amount_minor == -(FEE - 11)
    assert issue(boss, clock, february).status_code == 200
    over = credit(boss, clock, january, 1)
    assert over.status_code == 409 and over.json()["code"] == "credit_exceeds_total"


# --- a credit note while a credit is open ----------------------------------------------------------------------------


@pytest.fixture
def owing(boss, clock, platform, billed):
    """January: 5 orders billed, 4 reversed; February's invoice had room for 3 of them. One fee is still open."""
    january = billed(5, base_fee=3 * FEE)
    hold(platform, *(back(5 + n, n) for n in (1, 2, 3, 4)))
    february = month_draft(platform, FEBRUARY)
    assert issue(boss, clock, february).status_code == 200
    assert credits_of(boss, january) == (3 * FEE, 0, FEE)
    return january


def credits_of(actor, invoice) -> tuple[int, int, int]:
    """Credited by later invoices, by notes for the orders, and still open."""
    seen = read(actor, invoice)["order_credits"]
    return seen["credited_minor"], seen["credit_notes_minor"], seen["open_minor"]


def test_a_note_must_say_whether_it_is_for_the_reversed_orders(boss, clock, owing):
    for said in ({}, {"for_reversed_orders": None}):
        asked = credit(boss, clock, owing, FEE, **said)
        assert asked.status_code == 409 and asked.json()["code"] == "order_credit_open"
        assert asked.json()["open_minor"] == FEE
    assert credit(boss, clock, owing, FEE, for_reversed_orders="yes").status_code == 400
    assert not events("finance.credit_note_issued")


def test_a_note_for_exactly_the_open_credit_settles_it(boss, clock, platform, owing):
    """QA's case: 4 orders reversed give back 4 fees in all, never 5."""
    done = credit(boss, clock, owing, FEE, for_reversed_orders=True)
    assert done.status_code == 201, done.content
    note = CreditNote.objects.get()  # guard: unscoped-ok: test
    assert note.for_reversed_orders is True and json.loads(note.snapshot)["for_reversed_orders"] is True
    assert done.json()["credit_notes"][0]["for_reversed_orders"] is True
    assert str(FEE) not in without_random_values(str(events("finance.credit_note_issued")[-1].details))
    assert credits_of(boss, owing) == (3 * FEE, FEE, 0)
    assert lines(month_draft(platform, MARCH)) == [("base_fee", 3 * FEE), ("commission", 0)]
    assert invoices.verify_issued() == invoices.Verified(3, [])


def test_a_note_for_a_part_leaves_the_rest_to_the_next_invoice(boss, clock, platform, owing):
    assert credit(boss, clock, owing, 11, for_reversed_orders=True).status_code == 201
    assert credits_of(boss, owing) == (3 * FEE, 11, FEE - 11)
    assert line_of(month_draft(platform, MARCH)).amount_minor == -(FEE - 11)


def test_the_next_credit_counts_only_the_orders_reversed_after_the_note(boss, clock, platform, billed):
    january = billed(5)
    hold(platform, back(6, 1), back(7, 2))
    assert credit(boss, clock, january, 2 * FEE - 11, for_reversed_orders=True).status_code == 201
    february = month_draft(platform, FEBRUARY)  # the rest of a credit whose orders the note was about
    basis = line_of(february).basis
    assert (line_of(february).amount_minor, basis["order_count"], basis["reversed_count"]) == (-11, 0, 2)

    hold(platform, back(8, 3))
    assert rebuild(boss, clock, february).status_code == 200
    basis = line_of(february).basis
    assert (line_of(february).amount_minor, basis["order_count"], basis["reversed_count"]) == (-FEE - 11, 1, 3)
    issued = issue(boss, clock, february).json()["snapshot"]
    hold(platform, back(9, 4, MAR))
    assert line_of(month_draft(platform, MARCH)).basis["order_count"] == 1
    assert read(boss, february)["snapshot"] == issued


def test_a_note_for_more_than_the_open_credit_is_refused(boss, clock, owing):
    over = credit(boss, clock, owing, FEE + 1, for_reversed_orders=True)
    assert over.status_code == 409 and over.json()["code"] == "credit_exceeds_order_credit"
    assert credits_of(boss, owing) == (3 * FEE, 0, FEE)


def test_a_note_for_something_else_leaves_the_credit_in_full(boss, clock, platform, owing):
    assert credit(boss, clock, owing, FEE, for_reversed_orders=False).status_code == 201
    assert credits_of(boss, owing) == (3 * FEE, 0, FEE)
    note = CreditNote.objects.get()  # guard: unscoped-ok: test
    assert note.for_reversed_orders is False and json.loads(note.snapshot)["for_reversed_orders"] is False
    assert line_of(month_draft(platform, MARCH)).amount_minor == -FEE


def test_without_an_open_credit_a_note_is_not_asked_and_cannot_claim_one(boss, clock, platform, billed):
    january = billed(2)
    refused = credit(boss, clock, january, 5, for_reversed_orders=True)
    assert refused.status_code == 400 and refused.json()["code"] == "no_order_credit"
    assert credit(boss, clock, january, 5).status_code == 201
    assert credit(boss, clock, january, 6, for_reversed_orders=False).status_code == 201
    # as a note written before the question: null, and no trace of it in the snapshot
    for note in CreditNote.objects.all():  # guard: unscoped-ok: test
        assert note.for_reversed_orders is None and "for_reversed_orders" not in json.loads(note.snapshot)
    # such notes settle nothing: they only take room from what the invoice can still give back
    hold(platform, back(3, 1), back(4, 2))
    assert credits_of(boss, january) == (0, 0, 2 * FEE)


def test_older_notes_count_only_against_the_room_left(boss, clock, platform, billed):
    january = billed(2, base_fee=None)  # 2 fees in all
    assert credit(boss, clock, january, FEE + 11).status_code == 201
    hold(platform, back(3, 1), back(4, 2))
    assert credits_of(boss, january) == (0, 0, FEE - 11)


def test_a_draft_built_before_the_note_goes_stale(boss, clock, platform, owing):
    march = month_draft(platform, MARCH)
    assert line_of(march).amount_minor == -FEE
    assert credit(boss, clock, owing, FEE, for_reversed_orders=True).status_code == 201
    refused_as_stale(boss, clock, march)
    assert lines(march) == [("base_fee", 3 * FEE), ("commission", 0)]
    assert issue(boss, clock, march).status_code == 200
    assert credits_of(boss, owing) == (3 * FEE, FEE, 0)


def test_after_a_note_the_invoice_is_not_voided_and_a_void_later_one_frees_only_its_own_credit(boss, clock, owing):
    assert credit(boss, clock, owing, 11, for_reversed_orders=True).status_code == 201
    refused = void(boss, clock, owing)
    assert refused.status_code == 409 and refused.json()["code"] == "has_credit_notes"
    february = of(owing.client, "XXX", FEBRUARY)
    assert void(boss, clock, february).status_code == 200
    assert credits_of(boss, owing) == (0, 11, 4 * FEE - 11)  # the note still counts


def test_a_note_in_one_currency_leaves_the_other_currencys_credit(boss, clock, platform, owing):
    contract = boss.get(f"/api/finance/contracts/?client={platform.client.pk}").json()["results"][0]
    moved = {**FIXED, "currency": "XTS"}
    version = {"starts_on": "2027-03-01", "currency": "XTS", "commission_terms": moved}
    assert add_version(boss, clock, contract, **version).status_code == 200
    hold(platform, event(10, occurred_at=MAR, currency="XTS"))
    snapshot(platform, MARCH, generated_at=AFTER[MARCH])
    invoices.generate_drafts(MARCH)
    march = of(platform.client, "XTS", MARCH)
    assert issue(boss, clock, march).status_code == 200
    hold(platform, event(11, occurred_at=MAR, currency="XTS", kind="reversed", order_ref="ORD-10"))
    assert credits_of(boss, march) == (0, 0, FEE)

    assert credit(boss, clock, owing, FEE, for_reversed_orders=True).status_code == 201

    assert credits_of(boss, owing) == (3 * FEE, FEE, 0) and credits_of(boss, march) == (0, 0, FEE)
    assert credit(boss, clock, march, 7, for_reversed_orders=True).json()["credit_notes"][0]["currency"] == "XTS"
    assert credits_of(boss, march) == (0, 7, FEE - 7)


# --- reversed and paid again inside the billed days ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("again", "open_fees"),
    [
        ({"occurred_at": "2027-01-31T21:59:59+00:00"}, 0),  # the month's last second in Cairo: January's still
        ({"occurred_at": "2027-01-31T22:00:00+00:00"}, 1),  # February: billed there, so January's is credited
        ({"occurred_at": "2027-01-20T09:00:00+00:00", "amount_minor": 0}, 1),
        ({"occurred_at": "2027-01-20T09:00:00+00:00", "currency": "XTS"}, 1),
    ],
)
def test_an_order_paid_again_inside_the_billed_days_is_not_credited(boss, clock, platform, billed, again, open_fees):
    january = billed(1)
    hold(platform, back(2, 1, "2027-01-15T09:00:00+00:00"), event(3, order_ref="ORD-1", **again))
    assert credits_of(boss, january) == (0, 0, open_fees * FEE)


def test_paid_again_in_the_month_and_then_reversed_for_good_is_credited(boss, clock, platform, billed):
    january = billed(1)
    inside = "2027-01-20T09:00:00+00:00"
    hold(platform, back(2, 1, JAN), event(3, occurred_at=inside, order_ref="ORD-1"), back(4, 1))
    assert credits_of(boss, january) == (0, 0, FEE)


def test_paid_again_outside_the_versions_days_is_credited(boss, clock, platform):
    made = create(boss, clock, platform.client, commission=FIXED)
    assert add_version(boss, clock, made, starts_on="2027-01-16", commission_terms=FIXED).status_code == 200
    hold(platform, event(1, occurred_at=JAN))
    assert issue(boss, clock, month_draft(platform, PERIOD)).status_code == 200
    # paid again on the second version's days: neither line billed it there, but the first did not either
    hold(platform, back(2, 1, JAN), event(3, occurred_at="2027-01-20T09:00:00+00:00", order_ref="ORD-1"))
    assert credits_of(boss, of(platform.client, "XXX")) == (0, 0, FEE)


def test_credits_go_only_to_a_later_contract_invoice_in_the_same_currency(boss, clock, platform, billed):
    billed(1)
    hold(platform, back(2, 1))
    charge(boss, platform.client, currency="USD")
    month_draft(platform, FEBRUARY)
    assert lines(of(platform.client, "USD", FEBRUARY)) == [("charge", 7_321)]
    assert line_of(of(platform.client, "XXX", FEBRUARY)).amount_minor == -FEE
    # from March the contract is in another currency: the credit waits, shown on the billed invoice
    contract = boss.get(f"/api/finance/contracts/?client={platform.client.pk}").json()["results"][0]
    moved = add_version(boss, clock, contract, starts_on="2027-03-01", currency="XTS")
    assert moved.status_code == 200
    invoices.generate_drafts(MARCH)
    assert lines(of(platform.client, "XTS", MARCH)) == [("base_fee", BASE_FEE)]


def test_a_later_percentage_version_still_carries_the_credit(boss, clock, platform, billed):
    billed(1)
    hold(platform, back(2, 1))
    contract = boss.get(f"/api/finance/contracts/?client={platform.client.pk}").json()["results"][0]
    percent = terms(model="percent", minimum_minor=None)
    assert add_version(boss, clock, contract, starts_on="2027-02-01", commission_terms=percent).status_code == 200
    invoices.generate_drafts(FEBRUARY)
    february = of(platform.client, "XXX", FEBRUARY)
    assert lines(february) == [("base_fee", BASE_FEE), ("order_credit", -FEE)]
    assert february.commission_notes == ["report_missing"]


def test_a_credit_is_hidden_without_business_metrics(boss, clock, platform, billed):
    january = billed(1)
    hold(platform, back(2, 1))
    february = month_draft(platform, FEBRUARY)
    plain = sign_in(clock, "credit.plain@example.test", {"finance.view": "all"})
    body = read(plain, february)
    (line,) = [row for row in body["lines"] if row["kind"] == "order_credit"]
    assert line["amount_minor"] is None and line["basis"] is None and body["total_minor"] is None
    assert read(plain, january)["order_credits"] is None


def test_billed_orders_and_credits_are_kept_by_the_database(boss, clock, platform, billed):
    january = billed(1)
    row = BilledOrder.objects.get()  # guard: unscoped-ok: test
    with pytest.raises(InvoiceChangeError):
        row.delete()
    for statement in (
        "UPDATE finance_billedorder SET updated_at = now()",
        "DELETE FROM finance_billedorder",
        "TRUNCATE finance_billedorder",
    ):
        with pytest.raises(DatabaseError, match="are kept"), transaction.atomic(), connection.cursor() as raw:
            raw.execute("SET CONSTRAINTS ALL IMMEDIATE")
            raw.execute(statement)
    hold(platform, back(2, 1), event(3, occurred_at=FEB))
    february = month_draft(platform, FEBRUARY)
    # guard: unscoped-ok: test
    with pytest.raises(DatabaseError, match="on an issued commission line"), transaction.atomic():
        BilledOrder.objects.create(line=line_of(february, "commission"), event=row.event)
    InvoiceLine.objects.filter(pk=line_of(february).pk).update(amount_minor=-FEE - 1)  # guard: unscoped-ok: test
    with pytest.raises(DatabaseError, match="never exceed"), transaction.atomic(), connection.cursor() as raw:
        raw.execute(
            "UPDATE finance_invoice SET status='issued', number='INV-2027-0099', issued_on=now(), due_on=now(), "
            "issued_at=now(), snapshot='x', snapshot_sha256='x' WHERE id=%s",
            [str(february.pk)],
        )
    assert january.status == "issued"


# --- only an up-to-date draft is issued ------------------------------------------------------------------------------


def refused_as_stale(actor, clock, draft) -> None:
    answer = issue(actor, clock, draft)
    assert answer.status_code == 409 and answer.json()["code"] == "stale_draft", answer.content
    assert read(actor, draft)["newer_data"] is True and read(actor, draft)["status"] == "draft"
    assert not BilledOrder.objects.filter(line__invoice=draft).exists()  # guard: unscoped-ok: test
    assert rebuild(actor, clock, draft).status_code == 200
    assert read(actor, draft)["newer_data"] is False


def test_a_reversal_after_the_draft_stops_its_issue(boss, clock, platform):
    create(boss, clock, platform.client, commission=FIXED)
    hold(platform, event(1, occurred_at=JAN), event(2, occurred_at=JAN))
    draft = month_draft(platform, PERIOD)
    assert adjust(boss, clock, draft, -21).status_code == 201
    hold(platform, back(3, 1))
    refused_as_stale(boss, clock, draft)
    assert lines(draft) == [("base_fee", BASE_FEE), ("commission", FEE), ("adjustment", -21)]
    assert issue(boss, clock, draft).status_code == 200
    assert BilledOrder.objects.get().event.order_ref in {"ORD-2"}  # guard: unscoped-ok: test


def newer_totals(platform, day: int = 2):
    return snapshot(platform, generated_at=datetime(2027, 2, day, 6, tzinfo=UTC))


def test_new_totals_with_the_same_orders_are_issued_at_once_and_named(boss, clock, platform):
    create(boss, clock, platform.client, commission=FIXED)
    hold(platform, event(1, occurred_at=JAN))
    draft = month_draft(platform, PERIOD)
    hold(platform, event(2, occurred_at=FEB))  # another month's: only through_seq moves
    totals = newer_totals(platform)

    answer = issue(boss, clock, draft)

    assert answer.status_code == 200, answer.content
    basis = json.loads(answer.json()["snapshot"])["lines"][1]["basis"]
    assert (basis["sales_totals_id"], basis["through_seq"]) == (str(totals.pk), 2)
    assert line_of(draft, "commission").basis == basis and invoices.verify_issued() == invoices.Verified(1, [])
    assert BilledOrder.objects.get().event.order_ref in {"ORD-1"}  # guard: unscoped-ok: test


def test_new_totals_with_a_reversal_are_refused(boss, clock, platform):
    create(boss, clock, platform.client, commission=FIXED)
    hold(platform, event(1, occurred_at=JAN), event(2, occurred_at=JAN))
    draft = month_draft(platform, PERIOD)
    hold(platform, back(3, 1))
    newer_totals(platform)
    refused_as_stale(boss, clock, draft)
    assert line_of(draft, "commission").basis["reversed_count"] == 1


def test_the_beat_names_the_new_totals_without_marking_an_adjusted_draft(boss, clock, platform):
    create(boss, clock, platform.client, commission=FIXED)
    hold(platform, event(1, occurred_at=JAN), event(2, occurred_at=JAN))
    draft = month_draft(platform, PERIOD)
    assert adjust(boss, clock, draft, -21).status_code == 201
    version = read(boss, draft)["version"]
    totals = newer_totals(platform)
    assert invoices.generate_drafts(PERIOD) == {"unchanged": 1}
    seen = read(boss, draft)
    assert seen["newer_data"] is False and seen["version"] == version
    assert line_of(draft, "commission").basis["sales_totals_id"] == str(totals.pk)
    hold(platform, back(3, 1))
    assert invoices.generate_drafts(PERIOD) == {"marked": 1} and read(boss, draft)["newer_data"] is True


@pytest.mark.parametrize("sales", [None, 77])
def test_a_new_report_version_refuses_only_when_its_sales_differ(boss, clock, sales):
    percent = kit.contracted(boss, clock, commission=terms(model="percent", minimum_minor=None))
    report(percent)
    invoices.generate_drafts(PERIOD)
    draft = of(percent.client, "XXX")
    # guard: unscoped-ok: test
    MonthlyReport.objects.filter(client=percent.client).update(state="superseded")
    day = {"day": "2027-01-03", "currency": "XXX", "method": "INSTAPAY", "paid_count": 1, "paid_minor": sales}
    newest = report(percent, version=2, **({"days": [day]} if sales else {"cancelled_count": 5}))
    if sales:
        refused_as_stale(boss, clock, draft)
    answer = issue(boss, clock, draft)
    assert answer.status_code == 200, answer.content
    document = json.loads(answer.json()["snapshot"])
    assert document["report"]["id"] == document["lines"][1]["basis"]["report_id"] == str(newest.pk)
    assert document["report"]["version"] == document["lines"][1]["basis"]["report_version"] == 2


def test_an_open_charge_and_a_first_report_stop_the_issue(boss, clock, platform):
    create(boss, clock, platform.client, commission=FIXED)
    hold(platform, event(1, occurred_at=JAN))
    draft = month_draft(platform, PERIOD)
    charge(boss, platform.client)
    refused_as_stale(boss, clock, draft)
    assert issue(boss, clock, draft).status_code == 200

    percent = kit.contracted(boss, clock)
    invoices.generate_drafts(PERIOD)
    draft = of(percent.client, "XXX")
    report(percent)
    refused_as_stale(boss, clock, draft)
    assert issue(boss, clock, draft).status_code == 200


# --- a commission that could not be counted ---------------------------------------------------------------------------


@pytest.mark.parametrize("reason", ["orders_not_reported", "not_reconciled"])
def test_a_missing_per_order_commission_needs_its_reason_confirmed(boss, clock, platform, reason):
    create(boss, clock, platform.client, commission={**FIXED, "minimum_minor": 9_999})
    hold(platform, event(1, occurred_at=JAN))
    if reason in ("not_reconciled",):
        snapshot(platform, wrong=1)
    invoices.generate_drafts(PERIOD)
    draft = of(platform.client, "XXX")
    other = {"orders_not_reported": "not_reconciled", "not_reconciled": "orders_not_reported"}[reason]

    boss.step_up(clock, PURPOSE)
    for extra in ({}, {"confirm_missing_commission": None}, {"confirm_missing_commission": other}):
        answer = boss.send("post", path(draft.pk, "issue"), {"version": draft.version, **extra})
        assert answer.status_code == 409 and answer.json()["code"] == reason
    bad = boss.send("post", path(draft.pk, "issue"), {"version": draft.version, "confirm_missing_commission": "yes"})
    assert bad.status_code == 400

    done = boss.send("post", path(draft.pk, "issue"), {"version": draft.version, "confirm_missing_commission": reason})
    assert done.status_code == 200, done.content
    assert events("finance.invoice_issued")[-1].details["confirmed_missing"] == [reason]
    assert lines(draft) == [("base_fee", BASE_FEE)]


# --- two people at once ----------------------------------------------------------------------------------------------


def at_once(*posts) -> list:
    """Each ``(actor, invoice, version)`` posts its issue from a thread of its own, at the same moment; with a fourth
    item, that body to the invoice's credit notes instead."""
    start, answers = threading.Barrier(len(posts)), [None] * len(posts)

    def run(index, actor, invoice, version, note=None):
        action = "issue" if note is None else "credit-notes"
        try:
            start.wait(timeout=20)
            answers[index] = actor.send("post", path(invoice.pk, action), {"version": version, **(note or {})})
        finally:
            close_old_connections()
            connection.close()

    threads = [threading.Thread(target=run, args=(i, *post)) for i, post in enumerate(posts)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    return sorted((answer.status_code, answer.json().get("code")) for answer in answers)


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_two_people_issuing_at_once_bill_and_credit_once(boss, clock, platform, billed):
    january = billed(2)
    second = sign_in(
        clock,
        "finance.second@example.test",
        {"finance.manage": "all", "finance.view": "all", "clients.business_metrics": "all"},
    )
    hold(platform, back(3, 1), event(4, occurred_at=FEB))
    february, march = month_draft(platform, FEBRUARY), month_draft(platform, MARCH)
    assert line_of(february).amount_minor == line_of(march).amount_minor == -FEE  # both drafts offer it

    for actor in (boss, second):
        actor.step_up(clock, PURPOSE)
    both = at_once((boss, february, february.version), (second, march, march.version))
    assert both == [(200, None), (409, "stale_draft")]
    assert order_credits.given_back(january) == FEE

    left = next(row for row in (february, march) if Invoice.objects.get(pk=row.pk).number is None)
    assert rebuild(boss, clock, left).status_code == 200
    version = Invoice.objects.get(pk=left.pk).version  # guard: unscoped-ok: test
    for actor in (boss, second):
        actor.step_up(clock, PURPOSE)
    both = at_once((boss, left, version), (second, left, version))  # the same draft
    assert both == [(200, None), (409, "stale_version")]
    assert order_credits.given_back(january) == FEE
    # guard: unscoped-ok: test
    assert BilledOrder.objects.count() == 3 and Invoice.objects.filter(status="issued").count() == 3


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_a_note_and_the_draft_carrying_the_credit_never_both_give_it_back(boss, clock, platform, owing):
    second = sign_in(
        clock,
        "finance.second@example.test",
        {"finance.manage": "all", "finance.view": "all", "clients.business_metrics": "all"},
    )
    march = month_draft(platform, MARCH)
    owing.refresh_from_db()
    for actor in (boss, second):
        actor.step_up(clock, PURPOSE)
    note = {"amount_minor": FEE, "reason": "Four orders reversed", "for_reversed_orders": True}
    both = at_once((boss, owing, owing.version, note), (second, march, march.version))
    assert both in ([(200, None), (400, "no_order_credit")], [(201, None), (409, "stale_draft")])
    credited, by_notes, still_open = credits_of(boss, owing)
    assert credited + by_notes == 4 * FEE and still_open == 0
