"""The EGP rate a payment carries (design/finance.md §1.3): required for a new foreign one, never for EGP, held and
rounded as an expense's, copied by a reversal, append-only, and read by no balance. Amounts and rates are made up."""

from __future__ import annotations

from decimal import Decimal

import pytest
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from audit.models import AuditEvent
from expenses import reports
from expenses.models import Expense
from finance import payment_fx
from finance.models import Payment
from finance.server_costs import cairo_today

from .conftest import events, make_client, sign_in
from .test_hub_money import contract
from .test_payments import PURPOSE, body, client_payments, paid, pay, payment_path, reverse, stored

pytestmark = pytest.mark.django_db

RATE = "48.7312"


@pytest.fixture
def recorder(db, clock):
    return sign_in(clock, "fx.recorder@example.test", {"finance.record_payment": "all", "finance.view": "all"})


def egp(amount: int) -> dict:
    return {"currency": "EGP", "amount_minor": amount, "exponent": 2}


def write(actor, client, *, leave_out=(), **fields) -> None:
    """A row in plain SQL. ``leave_out``: columns the statement does not name, as code before a migration writes."""
    row = Payment(
        **{
            "client": client,
            "kind": "payment",
            "method": "bank_transfer",
            "amount_minor": 250_000,
            "currency": "XXX",
            "received_on": cairo_today(),
            "recorded_by": actor.user,
            "recorded_at": timezone.now(),
            "created_at": timezone.now(),
            "updated_at": timezone.now(),
            **fields,
        }
    )
    named = [field for field in Payment._meta.concrete_fields if field.name not in leave_out]
    columns = ", ".join(field.column for field in named)
    values = [field.get_db_prep_save(getattr(row, field.attname), connection) for field in named]
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(
            f"INSERT INTO finance_payment ({columns}) VALUES ({', '.join(['%s'] * len(named))})",  # noqa: S608
            values,
        )


def the_reversal() -> Payment:
    return Payment.objects.get(kind="reversal")  # guard: unscoped-ok: test


# --- recorded and read -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["payment", "refund"])
def test_the_rate_and_the_worth_are_in_every_payment_answer(clock, recorder, kind):
    client = make_client()
    row = paid(recorder, clock, client, kind=kind, fx_rate="48.7300")
    assert (row["fx_rate"], row["converted"]) == ("48.73", egp(12_182_500))
    assert (row["amount_minor"], row["currency"]) == (250_000, "XXX")  # as received
    for path in (client_payments(client), "/api/finance/payments/"):
        assert recorder.client.get(path).json()["results"] == [row]
    assert recorder.client.get(payment_path(row["id"])).json() == row


def without_rate(**extra) -> dict:
    """A foreign payment as a form that does not know the field sends it."""
    data = body(**extra)
    del data["fx_rate"]
    return data


@pytest.mark.parametrize("kind", ["payment", "refund"])
@pytest.mark.parametrize("given", [{}, {"fx_rate": None}, {"fx_rate": ""}])
def test_a_new_foreign_payment_or_refund_needs_a_rate(clock, recorder, kind, given):
    client = make_client()
    recorder.step_up(clock, PURPOSE)
    refused = recorder.send("post", client_payments(client), {**without_rate(kind=kind), **given})
    assert (refused.status_code, refused.json()["code"], stored()) == (400, "fx_rate_required", 0)
    # the refusal kept the step-up proof
    assert recorder.send("post", client_payments(client), body(kind=kind)).status_code == 201


def test_the_missing_rate_is_the_last_refusal(clock, recorder):
    client = make_client()
    path = client_payments(client)
    assert recorder.send("post", path, without_rate()).json()["code"] == "step_up_required"
    reader = sign_in(clock, "fx.reader@example.test", {"finance.view": "all"})
    refused = reader.send("post", path, without_rate())
    assert (refused.status_code, refused.json()["code"]) == (403, "permission_denied")

    paid(recorder, clock, client)
    paid(recorder, clock, client, reference="TRX-9", amount_minor=7)
    recorder.step_up(clock, PURPOSE)
    assert recorder.send("post", path, without_rate()).json()["code"] == "possible_duplicate"
    repeat = recorder.send("post", path, without_rate(reference="trx-9"))
    assert (repeat.status_code, repeat.json()["code"]) == (409, "duplicate_reference")
    confirmed = without_rate(confirm_duplicate=True, duplicate_reason="separate_payment")
    assert recorder.send("post", path, confirmed).json()["code"] == "fx_rate_required"
    assert stored() == 2


@pytest.mark.parametrize("kind", ["payment", "refund"])
def test_an_older_row_without_a_rate_is_read_and_reversed(clock, recorder, kind):
    client = make_client()
    write(recorder, client, kind=kind)
    (row,) = recorder.client.get(client_payments(client)).json()["results"]
    assert (row["fx_rate"], row["converted"]) == (None, None)
    response = reverse(recorder, clock, row["id"])
    assert response.status_code == 201, response.content
    assert (response.json()["fx_rate"], response.json()["converted"]) == (None, None)
    assert the_reversal().fx_rate is None


def test_an_egp_payment_is_its_own_worth_and_refuses_a_rate(clock, recorder):
    client = make_client()
    refused = pay(recorder, clock, client, currency="EGP", fx_rate="1")
    assert (refused.status_code, refused.json()["code"], stored()) == (400, "same_currency", 0)
    row = paid(recorder, clock, client, currency="EGP")
    assert (row["fx_rate"], row["converted"]) == (None, egp(250_000))
    assert events("finance.payment_recorded")[-1].details["has_fx_rate"] is False


@pytest.mark.parametrize(
    "rate",
    [48, 48.5, True, [], {}, "0", "0.0000000000", "-1", "+1", "1e3", "1,5", " 1", "1\n", ".5", "1.", "NaN", "Infinity",
     "1.12345678901", "12345678901", "\u0661"],
)  # fmt: skip
def test_a_rate_is_a_decimal_string_above_zero_within_the_digits(clock, recorder, rate):
    refused = pay(recorder, clock, make_client(), fx_rate=rate)
    assert (refused.status_code, refused.json()["code"], stored()) == (400, "invalid_fx_rate", 0)


@pytest.mark.parametrize(
    ("currency", "amount", "rate", "expected"),
    [
        ("XXX", 1, "0.5", 1),  # half up
        ("XXX", 1, "0.4999999999", 0),
        ("JPY", 1_000, "0.3215", 32_150),
        ("KWD", 1_000, "160.255", 16_026),
        ("XXX", 10**13, "9999999999.9999999999", 99_999_999_999_999_999_999_000),
        ("EGP", 7, None, 7),
        ("XXX", 7, None, None),
    ],
)
def test_the_worth_is_rounded_as_an_expense_is(currency, amount, rate, expected):
    held = {"amount_minor": amount, "currency": currency, "fx_rate": Decimal(rate) if rate else None}
    assert payment_fx.in_egp(Payment(**held)) == expected
    assert reports.in_egp(Expense(**held, fx_currency="EGP" if rate else "")) == expected


def test_the_rate_has_the_type_of_an_expenses():
    ours, theirs = (model._meta.get_field("fx_rate") for model in (Payment, Expense))
    assert (ours.max_digits, ours.decimal_places) == (theirs.max_digits, theirs.decimal_places)
    assert ours.null and not ours.has_default()


def test_the_audit_says_that_a_rate_was_given_and_never_which(clock, recorder):
    client = make_client()
    row = paid(recorder, clock, client, fx_rate=RATE)
    paid(recorder, clock, client, kind="refund", fx_rate=RATE)
    reverse(recorder, clock, row["id"])
    pay(recorder, clock, client, currency="EGP", fx_rate=RATE)  # refused
    assert events("finance.payment_recorded")[0].details["has_fx_rate"] is True
    assert events("finance.refund_recorded")[0].details["has_fx_rate"] is True
    worth = str(row["converted"]["amount_minor"])
    for event in AuditEvent.objects.filter(action__startswith="finance."):  # guard: unscoped-ok: test
        assert RATE not in str(event.details) and worth not in str(event.details)


# --- reversals, and the database -------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["payment", "refund"])
def test_a_reversal_carries_the_rate_of_its_row(clock, recorder, kind):
    row = paid(recorder, clock, make_client(), kind=kind, fx_rate=RATE)
    reversal = reverse(recorder, clock, row["id"]).json()
    assert (reversal["fx_rate"], reversal["converted"]) == (row["fx_rate"], row["converted"])
    assert reversal["fx_rate"] == RATE


def test_the_database_refuses_a_reversal_with_another_rate(clock, recorder):
    client = make_client()
    rated = paid(recorder, clock, client, fx_rate=RATE)["id"]
    write(recorder, client)
    plain = Payment.objects.get(fx_rate__isnull=True).pk  # guard: unscoped-ok: test
    for target, rate in ((rated, "2"), (plain, RATE)):
        with pytest.raises(DatabaseError, match="a reversal cancels"):
            write(recorder, client, kind="reversal", reverses_id=target, reason="raw", fx_rate=Decimal(rate))
    assert stored() == 2


@pytest.mark.parametrize(("currency", "rate"), [("EGP", "2"), ("XXX", "0"), ("XXX", "-1")])
def test_the_database_refuses_a_rate_for_egp_or_not_above_zero(recorder, currency, rate):
    with pytest.raises(DatabaseError, match="finance_payment_fx_rate"):
        write(recorder, make_client(), currency=currency, fx_rate=Decimal(rate))


def test_code_before_the_column_still_records_and_reverses(clock, recorder):
    """The migration is expand only: statements that do not name ``fx_rate`` work, and a reversal still mirrors."""
    client = make_client()
    write(recorder, client, leave_out=("fx_rate",))
    assert Payment.objects.get().fx_rate is None  # guard: unscoped-ok: test
    rated = paid(recorder, clock, client, method="cash", fx_rate=RATE)["id"]
    write(
        recorder, client, leave_out=("fx_rate",), kind="reversal", method="cash", reverses_id=rated, reason="old code"
    )
    assert the_reversal().fx_rate == Decimal(RATE)


def test_a_stored_rate_never_changes(clock, recorder):
    pk = paid(recorder, clock, make_client(), fx_rate=RATE)["id"]
    with pytest.raises(DatabaseError, match="immutable"), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("UPDATE finance_payment SET fx_rate = 1")
    assert Payment.objects.get(pk=pk).fx_rate == Decimal(RATE)  # guard: unscoped-ok: test


# --- it changes nothing else -----------------------------------------------------------------------------------------


def test_the_hub_and_the_duplicate_check_do_not_read_the_rate(clock, recorder):
    answers = []
    for extra in ({"fx_rate": "3"}, {"fx_rate": RATE}):
        client = make_client()
        contract(client, {"upfront_minor": 300_000, "base_fee_minor": 5_000})
        paid(recorder, clock, client, purpose="upfront", **extra)
        paid(recorder, clock, client, purpose="upfront", kind="refund", amount_minor=50_000, **extra)
        answers.append(recorder.client.get(f"/api/finance/clients/{client.pk}/hub-money/").json())
        again = pay(recorder, clock, client, fx_rate="2")  # another rate is still the same payment
        assert again.status_code == 409 and again.json()["code"] == "possible_duplicate"
    assert answers[0]["balance"] == answers[1]["balance"]
    assert answers[0]["balance"]["currencies"][0]["balance_minor"] == 100_000


def test_a_refused_rate_keeps_the_step_up(clock, recorder):
    client = make_client()
    recorder.step_up(clock, PURPOSE)
    assert recorder.send("post", client_payments(client), body(fx_rate="0")).status_code == 400
    assert recorder.send("post", client_payments(client), body(fx_rate=RATE)).status_code == 201
