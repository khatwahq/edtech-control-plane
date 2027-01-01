"""Payments through the API (design/finance.md §1.3, §7, §9.3; PR F4): finance.record_payment and a fresh, single-use
step-up for every write, checked before the request is read; reads with finance.view or finance.record_payment; the
duplicate warnings (decision 45: kind plus a normalised reference; without one, the amount rule for payments and the
kind for refunds; reversed rows never count) and their confirmed override; reversal once only, never of a reversal;
and audit events that carry no amount, no reference and no free text. Amounts are made up, in ``XXX``."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts.services import STEP_UP_PURPOSES
from finance import payments
from finance.exceptions import Invalid
from finance.models import Payment
from finance.server_costs import cairo_today
from rbac import catalog as permissions
from tests.rbac.conftest import as_request

from .conftest import events, make_client, sign_in

pytestmark = pytest.mark.django_db

PURPOSE = "finance.payment"
MISSING = "00000000-0000-4000-8000-000000000042"
ACTIONS = ("finance.payment_recorded", "finance.refund_recorded", "finance.payment_reversed")


def client_payments(client) -> str:
    return f"/api/finance/clients/{getattr(client, 'pk', client)}/payments/"


def payment_path(pk, action: str = "") -> str:
    return f"/api/finance/payments/{pk}/" + (f"{action}/" if action else "")


def day(offset: int = 0) -> str:
    return (cairo_today() + timedelta(days=offset)).isoformat()


def body(**extra) -> dict:
    """A foreign payment with its rate; ``fx_rate=None`` gives none, and an EGP one has none."""
    rate = {} if extra.get("currency") == "EGP" else {"fx_rate": "48.5"}
    return {
        "kind": "payment",
        "method": "bank_transfer",
        "amount_minor": 250_000,
        "currency": "XXX",
        "received_on": day(-1),
        **rate,
        **extra,
    }


def stored() -> int:
    return Payment.objects.count()  # guard: unscoped-ok: test


@pytest.fixture
def recorder(db, clock):
    return sign_in(clock, "finance.recorder@example.test", {"finance.record_payment": "all"})


@pytest.fixture
def viewer(db, clock):
    return sign_in(clock, "finance.viewer@example.test", {"finance.view": "all"})


def pay(actor, clock, client, **extra):
    actor.step_up(clock, PURPOSE)
    return actor.send("post", client_payments(client), body(**extra))


def paid(actor, clock, client, **extra) -> dict:
    response = pay(actor, clock, client, **extra)
    assert response.status_code == 201, response.content
    return response.json()


def reverse(actor, clock, pk, reason="Recorded on the wrong client"):
    actor.step_up(clock, PURPOSE)
    return actor.send("post", payment_path(pk, "reverse"), {"reason": reason})


# --- the catalog -----------------------------------------------------------------------------------------------------


def test_record_payment_is_in_use_and_its_step_up_purpose_exists():
    permission = permissions.get("finance.record_payment")
    assert permission.scopes == ("all",) and not permission.dangerous and not permission.reserved
    assert PURPOSE in STEP_UP_PURPOSES


# --- who may read and write ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "perms",
    [
        {"clients.view": "all", "clients.business_metrics": "all"},
        {"finance.manage": "all"},
        {"finance.view": "all"},
        {"audit.view": "all", "servers.costs": "all"},
    ],
)
def test_without_record_payment_a_write_is_403_before_any_400_or_404(clock, recorder, perms):
    client = make_client()
    payment = paid(recorder, clock, client)
    actor = sign_in(clock, "no.recorder@example.test", perms)
    actor.step_up(clock, PURPOSE)
    attempts = [
        (client_payments(client), body(), "finance.payment_recorded"),  # valid: would be a 201
        (client_payments(client), {"amount_minor": "x"}, "finance.payment_recorded"),  # invalid: would be a 400
        (client_payments(MISSING), body(), "finance.payment_recorded"),  # would be a 404
        (payment_path(payment["id"], "reverse"), {"reason": "x"}, "finance.payment_reversed"),  # would be a 201
        (payment_path(payment["id"], "reverse"), {"unknown": 1}, "finance.payment_reversed"),  # would be a 400
        (payment_path(MISSING, "reverse"), {"reason": "x"}, "finance.payment_reversed"),  # would be a 404
    ]
    for path, data, action in attempts:
        before = len(events(action))
        response = actor.send("post", path, data)
        assert response.status_code == 403 and response.json()["code"] == "permission_denied", path
        refused = events(action)[before:]
        assert [(e.outcome, e.details) for e in refused] == [("refused", {"refusal": "permission_denied"})]
    assert stored() == 1


@pytest.mark.parametrize(
    "perms",
    [{"clients.view": "all", "clients.business_metrics": "all"}, {"finance.manage": "all"}, {"audit.view": "all"}],
)
def test_reading_payments_needs_finance_view_or_record_payment(clock, recorder, perms):
    client = make_client()
    payment = paid(recorder, clock, client)
    actor = sign_in(clock, "no.reader@example.test", perms)
    assert actor.get(client_payments(client)).status_code == 403
    assert actor.get(payment_path(payment["id"])).status_code == 403


def test_finance_view_reads_payments_with_their_amounts_and_writes_nothing(clock, recorder, viewer):
    client, other = make_client(), make_client()
    payment = paid(recorder, clock, client, reference="TRX-1", note="First transfer")
    paid(recorder, clock, other)
    listed = viewer.get(client_payments(client))
    assert listed.status_code == 200
    data = listed.json()
    assert data["more"] is False and [row["id"] for row in data["results"]] == [payment["id"]]
    one = viewer.get(payment_path(payment["id"])).json()
    assert one == payment
    assert one["amount_minor"] == 250_000 and one["currency"] == "XXX" and one["exponent"] == 2
    assert one["client"] == {"id": str(client.pk), "name": client.name, "slug": client.slug}
    assert one["reference"] == "TRX-1" and one["note"] == "First transfer" and one["reversed_by"] is None
    assert recorder.get(payment_path(payment["id"])).status_code == 200  # the recorder reads back

    assert viewer.get(client_payments(MISSING)).status_code == 404
    assert viewer.get(payment_path(MISSING)).status_code == 404
    assert viewer.get("/api/finance/payments/not-an-id/").status_code == 404

    viewer.step_up(clock, PURPOSE)
    refused = viewer.send("post", client_payments(client), body())
    assert refused.status_code == 403 and refused.json()["code"] == "permission_denied"
    assert stored() == 2


def test_an_owner_records_and_reads_without_any_role(owner, clock):
    client = make_client()
    payment = paid(owner, clock, client)
    assert owner.get(payment_path(payment["id"])).status_code == 200


def test_with_record_payment_the_answers_stay_400_and_404(clock, recorder):
    assert recorder.send("post", client_payments(make_client()), {"amount_minor": "x"}).status_code == 400
    recorder.step_up(clock, PURPOSE)
    response = recorder.send("post", client_payments(MISSING), body())
    assert response.status_code == 404
    response = recorder.send("post", payment_path(MISSING, "reverse"), {"reason": "x"})
    assert response.status_code == 404
    assert stored() == 0


# --- record ----------------------------------------------------------------------------------------------------------


def test_recording_needs_a_fresh_step_up_and_is_audited_without_an_amount(clock, recorder):
    client = make_client()
    refused = recorder.send("post", client_payments(client), body())
    assert refused.status_code == 403 and refused.json()["code"] == "step_up_required"
    assert refused.json()["purpose"] == PURPOSE and stored() == 0

    payment = paid(recorder, clock, client, reference="  TRX-77  ", note="by transfer")
    assert payment["kind"] == "payment" and payment["method"] == "bank_transfer" and payment["reference"] == "TRX-77"
    assert payment["received_on"] == day(-1) and payment["recorded_by"] == str(recorder.user.pk)
    assert payment["reverses"] is None and payment["duplicate_confirmed"] is False
    (event,) = [e for e in events("finance.payment_recorded") if e.outcome == "success"]
    assert event.target_type == "client" and event.target_id == str(client.pk)
    assert event.details == {
        "payment_id": payment["id"],
        "client_id": str(client.pk),
        "kind": "payment",
        "method": "bank_transfer",
        "purpose": None,
        "service": None,
        "has_reference": True,
        "has_fx_rate": True,
        "duplicate_confirmed": False,
        "duplicate_reason": None,
    }


def test_a_double_submit_cannot_record_twice(clock, recorder):
    """The step-up proof is single use (§9.3): the second request of a double click has none left. A confirmed second
    request, which would pass the duplicate check, is still refused for the step-up."""
    client = make_client()
    recorder.step_up(clock, PURPOSE)
    first = recorder.send("post", client_payments(client), body())
    assert first.status_code == 201
    second = recorder.send(
        "post", client_payments(client), body(confirm_duplicate=True, duplicate_reason="separate_payment")
    )
    assert second.status_code == 403 and second.json()["code"] == "step_up_required"
    assert stored() == 1
    (refusal,) = [e for e in events("finance.payment_recorded") if e.outcome == "refused"]
    assert refusal.details == {"refusal": "step_up_required"}


def test_a_refund_is_its_own_kind_and_needs_no_earlier_payment(clock, recorder):
    client = make_client()
    refund = paid(recorder, clock, client, kind="refund", method="cash")
    assert refund["kind"] == "refund" and stored() == 1
    (event,) = events("finance.refund_recorded")
    assert event.details["kind"] == "refund" and event.details["method"] == "cash"
    assert event.details["has_reference"] is False
    assert events("finance.payment_recorded") == []


def test_a_payment_is_recorded_against_an_archived_client_too(clock, recorder):
    client = make_client(status="archived")
    assert pay(recorder, clock, client).status_code == 201


@pytest.mark.parametrize(
    "change",
    [
        {"surprise": 1},
        {"invoice": "INV-2027-0001"},  # an id, never a number
        {"allocate_minor": 1.5},
        {"amount_minor": 10.5},
        {"amount_minor": 10.0},
        {"amount_minor": "100"},
        {"amount_minor": True},
        {"amount_minor": 0},
        {"amount_minor": -1},
        {"amount_minor": 10**13 + 1},
        {"currency": "xxx"},
        {"currency": "XXXX"},
        {"kind": "reversal"},
        {"kind": "credit"},
        {"method": "card"},
        {"received_on": "yesterday"},
        {"reference": "R" * 101},
        {"note": "N" * 501},
        {"confirm_duplicate": "true"},
        {"confirm_duplicate": 1},
        {"duplicate_reason": "because"},
    ],
)
def test_inputs_are_closed_and_amounts_are_whole_numbers(clock, recorder, change):
    response = pay(recorder, clock, make_client(), **change)
    assert response.status_code == 400, (change, response.content)
    assert stored() == 0


def test_the_day_received_is_never_in_the_future(clock, recorder):
    client = make_client()
    response = pay(recorder, clock, client, received_on=day(1))
    assert response.status_code == 400 and response.json()["code"] == "received_in_future"
    assert recorder.send("post", client_payments(client), body(received_on=day(0))).status_code == 201  # proof kept


@pytest.mark.parametrize("amount", [10.0, 10.5, "10", True, 0, -5, None])
def test_the_service_refuses_anything_but_a_positive_int(recorder, amount):
    """The service's own guard, under the serializer: a float never reaches a money column."""
    with pytest.raises(Invalid) as error:
        payments.record(
            recorder.user,
            make_client().pk,
            kind="payment",
            method="cash",
            amount_minor=amount,
            currency="XXX",
            received_on=cairo_today(),
            request=as_request(recorder.user),
        )
    assert error.value.code in ("invalid_amount",) and stored() == 0


# --- duplicates (§9.3) -----------------------------------------------------------------------------------------------


def test_a_repeated_reference_ignoring_case_and_spaces_is_a_warning_at_any_time(clock, recorder):
    client = make_client()
    first = paid(recorder, clock, client, reference="TRX-9 AB", received_on=day(-400))
    # another method, another amount, more than a year later: only the kind and the normalised reference count
    later = {"reference": "  trx-9ab ", "method": "instapay", "amount_minor": 1, "received_on": day(-1)}
    response = pay(recorder, clock, client, **later)
    assert response.status_code == 409 and response.json()["code"] == "duplicate_reference"
    assert response.json()["payments"] == [first["id"]]
    assert "Another payment with the same reference was received on " + day(-400) in response.json()["message"]
    assert "trx" not in response.content.decode().lower()  # the warning never repeats the reference
    assert stored() == 1


@pytest.mark.parametrize(
    "reference",
    [
        "trx\u00a0-\u20039ab",  # a no-break space and an em space between
        "\uff34\uff32\uff38-9ab",  # full-width letters: NFKC reads them as TRX
        "TRX-\n9\tAB",
    ],
)
def test_references_compare_after_nfkc_whitespace_removal_and_casefold(clock, recorder, reference):
    client = make_client()
    paid(recorder, clock, client, reference="TRX-9 AB")
    assert pay(recorder, clock, client, reference=reference).json()["code"] == "duplicate_reference"


def test_normalised_reference():
    assert payments.normalised_reference(" Stra\u00dfe 1 ") == payments.normalised_reference("STRASSE1") == "strasse1"
    assert payments.normalised_reference("\uff21\u3000b") == "ab"
    assert payments.normalised_reference("A-1") != payments.normalised_reference("A1")  # only spaces and case


def test_a_reference_warning_is_recorded_when_confirmed_with_a_reason_code(clock, recorder):
    client = make_client()
    first = paid(recorder, clock, client, reference="TRX-9")
    recorder.step_up(clock, PURPOSE)
    missing = recorder.send("post", client_payments(client), body(reference="trx- 9", confirm_duplicate=True))
    assert missing.status_code == 400 and missing.json()["code"] == "duplicate_reason_required"
    unconfirmed = recorder.send("post", client_payments(client), body(reference="trx- 9", duplicate_reason="other"))
    assert unconfirmed.status_code == 409 and unconfirmed.json()["code"] == "duplicate_reference"
    assert stored() == 1  # the refusals before the write kept the proof
    confirmed = body(reference="trx- 9", confirm_duplicate=True, duplicate_reason="separate_payment")
    response = recorder.send("post", client_payments(client), confirmed)
    assert response.status_code == 201, response.content
    second = response.json()
    assert second["reference"] == "trx- 9"  # stored as typed, trimmed
    assert second["duplicate_confirmed"] is True and second["duplicate_reason"] == "separate_payment"
    recorded = [e for e in events("finance.payment_recorded") if e.outcome == "success"]
    assert [e.details["payment_id"] for e in recorded] == [first["id"], second["id"]]
    assert recorded[1].details["duplicate_confirmed"] is True
    assert recorded[1].details["duplicate_reason"] == "separate_payment"
    assert recorded[1].details["has_reference"] is True and "reference" not in recorded[1].details


def test_the_same_reference_on_another_kind_or_client_is_not_a_duplicate(clock, recorder):
    client = make_client()
    paid(recorder, clock, client, reference="TRX-9")
    assert pay(recorder, clock, client, kind="refund", reference="TRX-9").status_code == 201
    assert pay(recorder, clock, client, reference="TRX-10").status_code == 201
    assert pay(recorder, clock, make_client(), reference="TRX-9").status_code == 201
    refund = pay(recorder, clock, client, kind="refund", reference="trx-9", amount_minor=7)  # refunds: kind only
    assert refund.status_code == 409 and refund.json()["code"] == "duplicate_reference"
    assert "Another refund with the same reference" in refund.json()["message"]


def test_a_reversed_payment_with_the_reference_is_not_a_duplicate(clock, recorder):
    client = make_client()
    first = paid(recorder, clock, client, reference="TRX-9", received_on=day(-3))
    assert reverse(recorder, clock, first["id"]).status_code == 201
    again = paid(recorder, clock, client, reference="trx-9", received_on=day(-3))  # recorded again, on the right day
    assert again["duplicate_confirmed"] is False
    assert pay(recorder, clock, client, reference="TRX-9").json()["payments"] == [again["id"]]  # the live one counts


def test_the_database_allows_a_repeated_reference(recorder):
    from django.utils import timezone

    client = make_client()
    row = {
        "client": client,
        "kind": "payment",
        "method": "cash",
        "amount_minor": 5,
        "currency": "XXX",
        "received_on": cairo_today(),
        "reference": "TRX-1",
        "recorded_by": recorder.user,
        "recorded_at": timezone.now(),
    }
    Payment.objects.create(**row)  # guard: unscoped-ok: test
    Payment.objects.create(**row, duplicate_confirmed=True, duplicate_reason="separate_payment")  # guard: unscoped-ok
    assert stored() == 2


@pytest.mark.parametrize("offset", [-7, 0, 7])
def test_the_same_amount_without_a_reference_within_7_days_is_a_possible_duplicate(clock, recorder, offset):
    client = make_client()
    first = paid(recorder, clock, client, received_on=day(-10))
    response = pay(recorder, clock, client, received_on=day(-10 + offset))
    assert response.status_code == 409 and response.json()["code"] == "possible_duplicate"
    assert response.json()["payments"] == [first["id"]] and stored() == 1
    assert "250000" not in response.json()["message"]  # the warning never repeats the amount


@pytest.mark.parametrize(
    "change",
    [
        {"received_on": -18},  # 8 days earlier
        {"received_on": -2},  # 8 days later
        {"amount_minor": 250_001},
        {"currency": "XTS"},
        {"method": "cash"},
        {"kind": "refund"},
    ],
)
def test_a_different_amount_currency_method_kind_or_week_is_not_a_duplicate(clock, recorder, change):
    client = make_client()
    paid(recorder, clock, client, received_on=day(-10))
    if "received_on" in change:  # worked out here, not when the file loads: a run may cross midnight in Cairo
        change = {"received_on": day(change["received_on"])}
    assert pay(recorder, clock, client, **change).status_code == 201


def test_a_payment_with_a_reference_does_not_match_one_without_by_amount(clock, recorder):
    client = make_client()
    paid(recorder, clock, client, reference="TRX-9")
    assert pay(recorder, clock, client, reference="TRX-10").status_code == 201  # same amount, another reference
    # without a reference, the amount rule still sees payments that had one
    assert pay(recorder, clock, client).json()["code"] == "possible_duplicate"


@pytest.mark.parametrize("offset", [-7, 0, 7])
def test_a_refund_without_a_reference_matches_any_refund_within_7_days_whatever_the_amount(clock, recorder, offset):
    client = make_client()
    first = paid(recorder, clock, client, kind="refund", received_on=day(-10))
    change = {"amount_minor": 1, "currency": "XTS", "method": "cash"}
    response = pay(recorder, clock, client, kind="refund", received_on=day(-10 + offset), **change)
    assert response.status_code == 409 and response.json()["code"] == "possible_duplicate"
    assert response.json()["payments"] == [first["id"]]
    assert response.json()["message"].startswith("Another refund was received on " + day(-10))


@pytest.mark.parametrize("received", [-18, -2])
def test_a_refund_outside_the_7_days_is_not_a_duplicate(clock, recorder, received):
    client = make_client()
    paid(recorder, clock, client, kind="refund", received_on=day(-10))
    assert pay(recorder, clock, client, kind="refund", received_on=day(received)).status_code == 201


def test_another_clients_payment_or_refund_is_not_a_duplicate(clock, recorder):
    one, two = make_client(), make_client()
    paid(recorder, clock, one)
    paid(recorder, clock, one, kind="refund")
    assert pay(recorder, clock, two).status_code == 201
    assert pay(recorder, clock, two, kind="refund").status_code == 201


def test_a_possible_duplicate_is_recorded_when_confirmed_with_a_reason_code(clock, recorder):
    client = make_client()
    first = paid(recorder, clock, client)
    recorder.step_up(clock, PURPOSE)
    missing = recorder.send("post", client_payments(client), body(confirm_duplicate=True))
    assert missing.status_code == 400 and missing.json()["code"] == "duplicate_reason_required"
    other = recorder.send("post", client_payments(client), body(confirm_duplicate=True, duplicate_reason="other"))
    assert other.status_code == 400 and other.json()["code"] == "note_required"
    unconfirmed = recorder.send("post", client_payments(client), body(duplicate_reason="separate_payment"))
    assert unconfirmed.status_code == 409 and unconfirmed.json()["code"] == "possible_duplicate"
    response = recorder.send(
        "post", client_payments(client), body(confirm_duplicate=True, duplicate_reason="separate_payment")
    )
    assert response.status_code == 201, response.content
    second = response.json()
    assert second["duplicate_confirmed"] is True and second["duplicate_reason"] == "separate_payment"
    assert stored() == 2
    recorded = [e for e in events("finance.payment_recorded") if e.outcome == "success"]
    assert [e.details["payment_id"] for e in recorded] == [first["id"], second["id"]]
    assert recorded[1].details["duplicate_confirmed"] is True
    assert recorded[1].details["duplicate_reason"] == "separate_payment"

    noted = pay(recorder, clock, client, confirm_duplicate=True, duplicate_reason="other", note="Two instalments")
    assert noted.status_code == 201 and noted.json()["duplicate_reason"] == "other"


def test_a_confirmed_refund_records_its_reason(clock, recorder):
    client = make_client()
    paid(recorder, clock, client, kind="refund")
    refund = paid(recorder, clock, client, kind="refund", amount_minor=3, confirm_duplicate=True,
                  duplicate_reason="other", note="Second part of the refund")  # fmt: skip
    assert refund["duplicate_confirmed"] is True and refund["duplicate_reason"] == "other"
    event = [e for e in events("finance.refund_recorded") if e.outcome == "success"][-1]
    assert event.details["duplicate_confirmed"] is True and event.details["duplicate_reason"] == "other"


def test_a_confirmation_without_a_duplicate_stores_no_flag(clock, recorder):
    payment = paid(recorder, clock, make_client(), confirm_duplicate=True, duplicate_reason="separate_payment")
    assert payment["duplicate_confirmed"] is False and payment["duplicate_reason"] is None


def test_a_confirmation_with_a_reference_and_no_match_stores_no_flag(clock, recorder):
    client = make_client()
    paid(recorder, clock, client, reference="TRX-1")
    refund = paid(
        recorder,
        clock,
        client,
        kind="refund",
        amount_minor=3,
        reference="trx-2",
        confirm_duplicate=True,
        duplicate_reason="other",
        note="Not a duplicate",
    )
    payment = paid(
        recorder, clock, client, reference="trx-3", confirm_duplicate=True, duplicate_reason="separate_payment"
    )
    for row in (refund, payment):
        assert row["duplicate_confirmed"] is False and row["duplicate_reason"] is None


def test_a_reversed_payment_and_its_reversal_are_not_counted_as_duplicates(clock, recorder):
    client = make_client()
    first = paid(recorder, clock, client, received_on=day(-20))
    assert reverse(recorder, clock, first["id"]).status_code == 201  # dated today, same amount and method
    assert pay(recorder, clock, client, received_on=day(-24)).status_code == 201  # the reversed payment does not
    assert pay(recorder, clock, client, received_on=day(0)).status_code == 201  # nor the reversal


def test_a_reversed_refund_is_not_counted(clock, recorder):
    client = make_client()
    first = paid(recorder, clock, client, kind="refund", received_on=day(-2))
    assert reverse(recorder, clock, first["id"]).status_code == 201
    assert pay(recorder, clock, client, kind="refund", amount_minor=9).status_code == 201


# --- reverse ---------------------------------------------------------------------------------------------------------


def test_a_reversal_names_the_payment_copies_it_and_is_audited_without_an_amount(clock, recorder, viewer):
    client = make_client()
    payment = paid(recorder, clock, client, method="wallet", amount_minor=31_337, received_on=day(-3))
    refused = recorder.send("post", payment_path(payment["id"], "reverse"), {"reason": "Wrong client"})
    assert refused.status_code == 403 and refused.json()["code"] == "step_up_required"

    response = reverse(recorder, clock, payment["id"], reason="Wrong client")
    assert response.status_code == 201, response.content
    reversal = response.json()
    assert reversal["kind"] == "reversal" and reversal["reverses"] == payment["id"]
    assert (reversal["amount_minor"], reversal["currency"], reversal["method"]) == (31_337, "XXX", "wallet")
    assert reversal["received_on"] == day(0) and reversal["reason"] == "Wrong client"
    assert reversal["reference"] is None  # stored empty
    assert viewer.get(payment_path(payment["id"])).json()["reversed_by"] == reversal["id"]
    assert [row["kind"] for row in viewer.get(client_payments(client)).json()["results"]] == ["reversal", "payment"]

    (event,) = [e for e in events("finance.payment_reversed") if e.outcome == "success"]
    assert event.target_type == "payment" and event.target_id == payment["id"]
    assert event.details == {
        "payment_id": reversal["id"],
        "reversed_payment_id": payment["id"],
        "client_id": str(client.pk),
        "kind": "reversal",
        "reversed_kind": "payment",
        "method": "wallet",
        "purpose": None,
        "reason_given": True,
    }


def test_a_payment_is_reversed_once_only_and_a_reversal_never(clock, recorder):
    client = make_client()
    payment = paid(recorder, clock, client)
    reversal = reverse(recorder, clock, payment["id"]).json()
    again = reverse(recorder, clock, payment["id"])
    assert again.status_code == 409 and again.json()["code"] == "already_reversed"
    # the refusal kept the proof
    twice = recorder.send("post", payment_path(reversal["id"], "reverse"), {"reason": "Undo the undo"})
    assert twice.status_code == 409 and twice.json()["code"] == "cannot_reverse_reversal"
    assert stored() == 2


def test_a_refund_can_be_reversed(clock, recorder):
    refund = paid(recorder, clock, make_client(), kind="refund")
    response = reverse(recorder, clock, refund["id"])
    assert response.status_code == 201
    (event,) = [e for e in events("finance.payment_reversed") if e.outcome == "success"]
    assert event.details["reversed_kind"] == "refund"


@pytest.mark.parametrize(
    "data", [{}, {"reason": ""}, {"reason": "   "}, {"reason": "R" * 501}, {"reason": "x", "x": 1}]
)
def test_a_reversal_needs_a_reason(clock, recorder, data):
    payment = paid(recorder, clock, make_client())
    recorder.step_up(clock, PURPOSE)
    assert recorder.send("post", payment_path(payment["id"], "reverse"), data).status_code == 400
    assert stored() == 1


def test_the_database_reverses_a_row_once_and_never_a_reversal(clock, recorder):
    from django.db import DatabaseError, IntegrityError, transaction
    from django.utils import timezone

    payment = Payment.objects.get(pk=paid(recorder, clock, make_client())["id"])  # guard: unscoped-ok: test
    reversal = Payment.objects.get(pk=reverse(recorder, clock, payment.pk).json()["id"])  # guard: unscoped-ok: test

    def row(**fields):
        values = {
            "client": payment.client,
            "kind": "reversal",
            "method": payment.method,
            "amount_minor": payment.amount_minor,
            "currency": payment.currency,
            "received_on": cairo_today(),
            "reverses": payment,
            "reason": "raw",
            "recorded_by": recorder.user,
            "recorded_at": timezone.now(),
            **fields,
        }
        return Payment(**values)

    with pytest.raises(IntegrityError), transaction.atomic():
        row().save()  # a second reversal of the same payment
    third_id = paid(recorder, clock, payment.client, amount_minor=7, received_on=day(-30))["id"]
    third = Payment.objects.get(pk=third_id)  # guard: unscoped-ok: test
    for bad in (
        {"reverses": reversal},  # a reversal of a reversal
        {"reverses": third, "amount_minor": 8},
        {"reverses": third, "amount_minor": 7, "currency": "XTS"},
        {"reverses": third, "amount_minor": 7, "method": "other"},
        {"reverses": third, "amount_minor": 7, "client": make_client()},
    ):
        with pytest.raises(DatabaseError, match="a reversal cancels"), transaction.atomic():
            row(**bad).save()
    assert Payment.objects.filter(kind="reversal").count() == 1  # guard: unscoped-ok: test


def test_reversing_needs_the_step_up_once(clock, recorder):
    client = make_client()
    one, two = paid(recorder, clock, client, reference="A"), paid(recorder, clock, client, reference="B")
    recorder.step_up(clock, PURPOSE)
    assert recorder.send("post", payment_path(one["id"], "reverse"), {"reason": "x"}).status_code == 201
    second = recorder.send("post", payment_path(two["id"], "reverse"), {"reason": "x"})
    assert second.status_code == 403 and second.json()["code"] == "step_up_required"


# --- the audit log never carries an amount ---------------------------------------------------------------------------


def test_no_finance_event_carries_an_amount_a_reference_or_free_text(clock, recorder, viewer):
    from audit.models import AuditEvent

    client = make_client()
    first = paid(recorder, clock, client, amount_minor=424_242, reference="REF-SECRETIVE", note="NOTE-SECRETIVE")
    paid(recorder, clock, client, kind="refund", amount_minor=13_579, method="cash")
    paid(recorder, clock, client, amount_minor=13_579, method="cash", confirm_duplicate=True,
         duplicate_reason="other", note="OTHER-SECRETIVE")  # fmt: skip
    reverse(recorder, clock, first["id"], reason="REASON-SECRETIVE")
    viewer.step_up(clock, PURPOSE)
    viewer.send("post", client_payments(client), body(amount_minor=97_531))  # refused: audited as refused
    kept = paid(recorder, clock, client, amount_minor=424_242, method="wallet", reference="REF-SECRETIVE-2")
    warned = pay(recorder, clock, client, amount_minor=424_242, reference="ref-secretive-2")  # 409, nothing written
    assert warned.json()["payments"] == [kept["id"]] and "SECRETIVE" not in warned.content.decode().upper()
    paid(recorder, clock, client, amount_minor=424_242, reference="ref secretive 2", confirm_duplicate=True,
         duplicate_reason="separate_payment")  # fmt: skip

    # every finance.* event in the log, refusals included
    recorded = list(AuditEvent.objects.filter(action__startswith="finance."))  # guard: unscoped-ok: test
    assert {e.action for e in recorded} >= set(ACTIONS)
    amounts = {424_242, 13_579, 97_531, 250_000}
    texts = ("SECRETIVE", "424242", "13579", "97531")
    for event in recorded:
        assert not any("amount" in name or name.endswith("_minor") or name == "reference" for name in event.details)
        for value in event.details.values():
            assert value not in amounts, (event.action, value)
            assert not any(text in str(value) for text in texts), (event.action, value)


# --- immutable from creation -----------------------------------------------------------------------------------------


def _snapshot():
    return list(Payment.objects.order_by("pk").values())  # guard: unscoped-ok: test


def test_the_model_refuses_every_change_and_delete(clock, recorder):
    from finance.models import AppendOnlyError, PaymentChangeError

    payment = Payment.objects.get(pk=paid(recorder, clock, make_client())["id"])  # guard: unscoped-ok: test
    before = _snapshot()
    payment.amount_minor = 1
    rows = Payment.objects.filter(pk=payment.pk)  # guard: unscoped-ok: test
    for attempt in (
        payment.save,
        payment.delete,
        lambda: rows.update(amount_minor=1),
        lambda: rows.delete(),
        lambda: Payment.objects.bulk_update([payment], ["amount_minor"]),
        lambda: Payment.objects.update_or_create(pk=payment.pk, defaults={"amount_minor": 1}),
    ):
        with pytest.raises(PaymentChangeError):
            attempt()
    assert issubclass(PaymentChangeError, AppendOnlyError)
    assert _snapshot() == before


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE finance_payment SET amount_minor = 1",
        "UPDATE finance_payment SET note = 'changed'",
        "UPDATE finance_payment SET reverses_id = NULL",
        "DELETE FROM finance_payment",
        "TRUNCATE finance_payment CASCADE",
    ],
)
def test_the_database_refuses_every_change_whatever_the_client(clock, recorder, sql):
    from django.db import DatabaseError, connection, transaction

    payment = paid(recorder, clock, make_client())
    reverse(recorder, clock, payment["id"])
    before = _snapshot()
    with pytest.raises(DatabaseError, match="immutable"), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute(sql)
    assert _snapshot() == before


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_a_transactional_test_can_still_flush_the_payments(recorder, clock):
    """tests/conftest.py disables the triggers around the test database's flush only; this test's own flush (at its
    end) would fail on the TRUNCATE trigger otherwise."""
    paid(recorder, clock, make_client())
    assert stored() == 1


# --- no float in the money path (the guard) --------------------------------------------------------------------------


def test_the_float_guard_reads_the_payment_modules():
    from tests.guards import scanners

    files = {path.name for path in scanners.finance_python_files()}
    assert {"payments.py", "payment_views.py", "0006_payments.py", "0007_payment_triggers.py"} <= files
    for path in scanners.finance_python_files():
        assert scanners.scan_finance_floats(path.read_text(), path) == []


# --- purpose (owner, 24 Dec) -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("purpose", ["upfront", "revenue_share", "other"])
@pytest.mark.parametrize("kind", ["payment", "refund"])
def test_the_purpose_is_stored_audited_and_copied_by_a_reversal(recorder, clock, kind, purpose):
    client = make_client()

    row = paid(recorder, clock, client, kind=kind, purpose=purpose)
    reversal = reverse(recorder, clock, row["id"]).json()

    assert (row["purpose"], reversal["purpose"]) == (purpose, purpose)
    action = "finance.refund_recorded" if kind == "refund" else "finance.payment_recorded"
    assert events(action)[-1].details["purpose"] == purpose
    assert events("finance.payment_reversed")[-1].details["purpose"] == purpose


@pytest.mark.parametrize("extra", [{}, {"purpose": None}])
def test_without_a_purpose_a_row_is_not_classified(recorder, clock, extra):
    row = paid(recorder, clock, make_client(), **extra)

    assert row["purpose"] is None
    assert reverse(recorder, clock, row["id"]).json()["purpose"] is None


def test_an_unknown_purpose_is_refused(recorder, clock):
    client = make_client()

    for purpose in ("base_fee", ""):
        assert pay(recorder, clock, client, purpose=purpose).status_code == 400
    with pytest.raises(Invalid, match="Choose a known purpose"):
        payments.record(
            recorder.user,
            client.pk,
            kind="payment",
            method="cash",
            amount_minor=1,
            currency="XXX",
            received_on=cairo_today(),
            purpose="base_fee",
        )
    assert stored() == 0


@pytest.mark.parametrize(("original", "claimed"), [("upfront", None), (None, "upfront"), ("upfront", "other")])
def test_the_database_refuses_a_reversal_with_another_purpose(recorder, clock, original, claimed):
    row = paid(recorder, clock, make_client(), purpose=original)
    held = Payment.objects.get(pk=row["id"])  # guard: unscoped-ok: test

    with pytest.raises(IntegrityError), transaction.atomic():
        Payment.objects.create(  # guard: unscoped-ok: test
            client=held.client,
            kind="reversal",
            method=held.method,
            purpose=claimed,
            amount_minor=held.amount_minor,
            currency=held.currency,
            received_on=cairo_today(),
            reverses=held,
            reason="Entered by mistake",
            recorded_by=recorder.user,
            recorded_at=timezone.now(),
        )


@pytest.mark.parametrize("kind", ["payment", "refund"])
def test_a_refusal_inside_the_write_keeps_the_request_it_came_with(recorder, clock, kind):
    response = recorder.send("post", client_payments(make_client()), body(kind=kind))  # no step-up

    assert response.json()["code"] == "step_up_required"
    action = "finance.refund_recorded" if kind == "refund" else "finance.payment_recorded"
    (event,) = events(action)
    assert event.outcome == "refused" and event.request_id and event.ip
