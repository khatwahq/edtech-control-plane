"""Service charges (design/finance.md §4.6): recorded once per source, billed on the client's next invoice, in a second
invoice of the month when their currency is not the contract's, freed by a void, reversed once, and never lost. Neutral
names, made-up numbers in ``XXX`` (the contract's) and ``XTS`` (another currency)."""

from __future__ import annotations

import json
import uuid
from datetime import date, timedelta

import pytest
from django.db import DatabaseError, IntegrityError, connection, transaction

from finance import charges, conflicts, invoices, overdue, revenue
from finance.exceptions import Conflict, Invalid
from finance.models import Invoice, InvoiceChangeError, InvoiceLine, ServiceCharge, ServiceChargeReversal
from notifications.models import Alert
from tests.fleet.conftest import make_client

from . import test_invoices as kit
from .conftest import add_version, create, events, first_version, sign_in
from .test_invoices import (
    BASE_FEE,
    INVOICES,
    PERIOD,
    PURPOSE,
    adjust,
    contracted,
    credit,
    every_permission_but,
    issue,
    lines,
    path,
    read,
    void,
)

# the invoice tests' fixtures, shared by name (as tests/finance/test_overdue_alerts.py does)
boss = kit.boss
today = kit.today  # 3 February 2027

pytestmark = pytest.mark.django_db

FEBRUARY = date(2027, 2, 1)
PRICE = 7_321
OTHER = "XTS"


@pytest.fixture(autouse=True)
def charge_day(today, monkeypatch):
    monkeypatch.setattr(charges, "cairo_today", lambda now=None: today["day"])


def charge(actor, client, *, currency="XXX", amount=PRICE, ref=None, quantity=500, **fields) -> ServiceCharge:
    made, created = charges.record(
        actor.user,
        client=client,
        **{"service": "khatwa_ai", "kind": "extra_minutes", **fields},
        quantity=quantity,
        amount_minor=amount,
        currency=currency,
        source="aireviewer.minutes_request",
        source_ref=ref or str(uuid.uuid4()),
    )
    assert created
    return made


def of(client, currency: str, period: date = PERIOD) -> Invoice:
    # guard: unscoped-ok: test
    return Invoice.objects.exclude(status="void").get(client=client, period=period, currency=currency)


def count() -> int:
    return Invoice.objects.count()  # guard: unscoped-ok: test


def listed(actor, client) -> list[dict]:
    response = actor.get(f"/api/finance/clients/{client.pk}/charges/")
    assert response.status_code == 200, response.content
    return response.json()["results"]


def reverse(actor, clock, row: ServiceCharge, reason="Approved by mistake"):
    actor.step_up(clock, PURPOSE)
    return actor.send("post", f"/api/finance/charges/{row.pk}/reverse/", {"reason": reason})


def build(actor, clock, client, period="2027-01"):
    actor.step_up(clock, PURPOSE)
    return actor.send("post", INVOICES, {"client": str(client.pk), "period": period})


def rebuild(actor, clock, invoice):
    actor.step_up(clock, PURPOSE)
    version = Invoice.objects.get(pk=invoice.pk).version  # guard: unscoped-ok: test
    return actor.send("post", path(invoice.pk, "rebuild"), {"version": version})


# --- record ---------------------------------------------------------------------------------------------------------


def test_recording_twice_gives_the_first_charge_and_one_audit_event_without_an_amount(boss):
    client = make_client()
    first = charge(boss, client, ref="request-1")
    again, created = charges.record(
        boss.user,
        client=client,
        service="khatwa_ai",
        kind="extra_minutes",
        quantity=900,
        amount_minor=1,
        currency=OTHER,
        source="aireviewer.minutes_request",
        source_ref="request-1",
    )
    assert not created and again.pk == first.pk and again.amount_minor == PRICE and again.currency == "XXX"
    assert first.charged_on == date(2027, 2, 3) and first.created_by == boss.user
    (event,) = events("finance.charge_recorded")
    assert event.details == {
        "charge_id": str(first.pk),
        "client_id": str(client.pk),
        "service": "khatwa_ai",
        "kind": "extra_minutes",
        "source": "aireviewer.minutes_request",
    }


def test_a_reference_already_used_for_another_client_is_refused_not_swallowed(boss):
    charge(boss, make_client(), ref="request-1")
    with pytest.raises(Conflict) as refused:
        charge(boss, make_client(), ref="request-1")
    assert refused.value.code in ("source_ref_taken",)


@pytest.mark.parametrize(
    "bad",
    [
        {"service": "other"},
        {"kind": "gift"},
        {"quantity": 0},
        {"quantity": 1.5},
        {"quantity": True},
        {"amount": 0},
        {"amount": -1},
        {"amount": 10.0},
        {"currency": "xx"},
        {"ref": "free text here"},
    ],
)
def test_a_charge_is_checked(boss, bad):
    with pytest.raises(Invalid):
        charge(boss, make_client(), **bad)
    assert not ServiceCharge.objects.exists()  # guard: unscoped-ok: test


# --- on the contract's invoice --------------------------------------------------------------------------------------


def test_the_next_draft_carries_an_open_charge_in_the_contracts_currency(boss, clock):
    platform = contracted(boss, clock, commission=None)
    row = charge(boss, platform.client)
    assert invoices.generate_drafts(PERIOD) == {"created": 1}
    draft = of(platform.client, "XXX")
    assert not draft.charges_only and lines(draft) == [("base_fee", BASE_FEE), ("charge", PRICE)]
    line = read(boss, draft)["lines"][1]
    assert line["description"] == "Khatwa AI: 500 extra minutes, 2027-02-03"
    assert line["basis"]["charge_id"] == str(row.pk) and line["basis"]["quantity"] == 500
    assert invoices.generate_drafts(PERIOD) == {"unchanged": 1}
    adjust(boss, clock, draft, -21)
    assert invoices.generate_drafts(PERIOD) == {"unchanged": 1}  # the order of the lines is the same: not marked
    data = issue(boss, clock, draft).json()
    assert data["total_minor"] == BASE_FEE + PRICE - 21
    assert json.loads(data["snapshot"])["lines"][1]["kind"] == "charge"
    assert invoices.verify_issued() == invoices.Verified(1, [])


def test_an_issued_charge_is_not_billed_again_and_a_void_frees_it(boss, clock, today):
    platform = contracted(boss, clock, commission=None)
    row = charge(boss, platform.client)
    invoices.generate_drafts(PERIOD)
    invoice = of(platform.client, "XXX")
    assert issue(boss, clock, invoice).status_code == 200
    (seen,) = listed(boss, platform.client)
    assert seen["state"] == "invoiced" and seen["invoice"]["number"] == "INV-2027-0001"
    today["day"] = date(2027, 3, 3)
    invoices.generate_drafts(FEBRUARY)
    february = of(platform.client, "XXX", FEBRUARY)
    assert lines(february) == [("base_fee", BASE_FEE)]
    assert void(boss, clock, invoice).status_code == 200
    (seen,) = listed(boss, platform.client)
    assert seen["state"] == "pending" and seen["invoice"] is None and seen["id"] == str(row.pk)
    assert rebuild(boss, clock, february).status_code == 200
    assert lines(february) == [("base_fee", BASE_FEE), ("charge", PRICE)]


def test_a_charge_on_two_drafts_is_issued_once(boss, clock, today):
    platform = contracted(boss, clock, commission=None)
    charge(boss, platform.client)
    invoices.generate_drafts(PERIOD)
    today["day"] = date(2027, 3, 3)
    invoices.generate_drafts(FEBRUARY)
    january, february = of(platform.client, "XXX"), of(platform.client, "XXX", FEBRUARY)
    assert issue(boss, clock, february).status_code == 200
    stale = issue(boss, clock, january)
    assert stale.status_code == 409 and stale.json()["code"] == "stale_draft"
    with pytest.raises(DatabaseError, match="billed once"):  # the database refuses it by itself too
        _raw(
            "UPDATE finance_invoice SET status = 'issued', number = 'INV-2027-0099', issued_on = now(), "
            "due_on = now(), issued_at = now(), snapshot = 'x', snapshot_sha256 = 'x' WHERE id = %s",
            [str(january.pk)],
        )
    assert rebuild(boss, clock, january).status_code == 200
    assert lines(january) == [("base_fee", BASE_FEE)] and issue(boss, clock, january).status_code == 200


# --- another currency: a second invoice of the month ----------------------------------------------------------------


def test_a_charge_in_another_currency_gets_its_own_invoice_of_the_month(boss, clock):
    platform = contracted(boss, clock, commission=None)
    charge(boss, platform.client, currency=OTHER)
    charge(boss, platform.client, currency=OTHER, amount=5)
    charge(boss, platform.client, amount=9)
    without = contracted(boss, clock, commission=None)
    assert invoices.generate_drafts(PERIOD) == {"created": 3}
    main, second = of(platform.client, "XXX"), of(platform.client, OTHER)
    assert lines(main) == [("base_fee", BASE_FEE), ("charge", 9)]
    assert second.charges_only and lines(second) == [("charge", PRICE), ("charge", 5)]
    assert second.total_minor == PRICE + 5 and second.contract_version_id == main.contract_version_id
    assert lines(of(without.client, "XXX")) == [("base_fee", BASE_FEE)]
    assert invoices.generate_drafts(PERIOD) == {"unchanged": 3}
    assert issue(boss, clock, main).status_code == 200
    issued = issue(boss, clock, second)
    assert issued.status_code == 200, issued.content
    assert issued.json()["currency"] == OTHER and issued.json()["number"] == "INV-2027-0002"
    assert invoices.generate_drafts(PERIOD) == {"issued": 2, "unchanged": 1}
    assert invoices.verify_issued() == invoices.Verified(2, [])


def test_the_beat_builds_the_second_invoice_after_the_first_was_issued(boss, clock):
    platform = contracted(boss, clock, commission=None)
    invoices.generate_drafts(PERIOD)
    issue(boss, clock, of(platform.client, "XXX"))
    charge(boss, platform.client, currency=OTHER)
    assert invoices.generate_drafts(PERIOD) == {"issued": 1, "created": 1}


def test_a_charge_waiting_on_a_draft_does_not_start_another_one_every_month(boss, clock, today):
    platform = contracted(boss, clock, commission=None)
    charge(boss, platform.client, currency=OTHER)
    invoices.generate_drafts(PERIOD)
    today["day"] = date(2027, 3, 3)
    assert invoices.generate_drafts(FEBRUARY) == {"created": 1}
    assert not Invoice.objects.filter(period=FEBRUARY, currency=OTHER).exists()  # guard: unscoped-ok: test
    charge(boss, platform.client, currency=OTHER, amount=5)  # a new one: February's draft takes every open charge
    invoices.generate_drafts(FEBRUARY)
    assert lines(of(platform.client, OTHER, FEBRUARY)) == [("charge", PRICE), ("charge", 5)]


def test_a_person_builds_what_the_month_misses(boss, clock):
    platform = contracted(boss, clock, commission=None)
    charge(boss, platform.client, currency=OTHER)
    first = build(boss, clock, platform.client)
    assert first.status_code == 201 and first.json()["currency"] == "XXX"  # the contract's; the other is built too
    second = of(platform.client, OTHER)
    again = build(boss, clock, platform.client)
    assert again.status_code == 409 and again.json()["code"] == "draft_exists"
    issue(boss, clock, second)
    void(boss, clock, second)
    remade = build(boss, clock, platform.client)  # the contract's invoice is there: only the freed charge's is built
    assert remade.status_code == 201 and remade.json()["currency"] == OTHER
    assert build(boss, clock, platform.client).json()["code"] == "draft_exists"


def test_an_adjustment_works_on_the_second_invoice_in_its_currency(boss, clock):
    platform = contracted(boss, clock, commission=None)
    charge(boss, platform.client, currency=OTHER)
    invoices.generate_drafts(PERIOD)
    second = of(platform.client, OTHER)
    adjust(boss, clock, second, -21)
    assert rebuild(boss, clock, second).status_code == 200
    assert lines(second) == [("charge", PRICE), ("adjustment", -21)]
    assert rebuild(boss, clock, of(platform.client, "XXX")).status_code == 200
    assert lines(of(platform.client, "XXX")) == [("base_fee", BASE_FEE)]
    assert issue(boss, clock, second).json()["total_minor"] == PRICE - 21


def test_the_database_keeps_one_invoice_per_client_month_and_currency(boss, clock):
    platform = contracted(boss, clock, commission=None)
    charge(boss, platform.client, currency=OTHER)
    invoices.generate_drafts(PERIOD)
    for row, charges_only in ((of(platform.client, OTHER), True), (of(platform.client, "XXX"), False)):
        row.pk, row.charges_only, row._state.adding = uuid.uuid4(), charges_only, True
        with pytest.raises(IntegrityError), transaction.atomic():
            row.save(force_insert=True)
    second = of(platform.client, "XXX")  # nor a second contract invoice of the month in a third currency
    second.pk, second.currency, second._state.adding = uuid.uuid4(), "XBA", True
    with pytest.raises(IntegrityError, match="finance_invoice_one_per_month"), transaction.atomic():
        second.save(force_insert=True)


def test_a_contract_that_moves_to_the_charges_currency_is_refused_in_words_and_never_breaks_the_beat(boss, clock):
    client = contracted(boss, clock, commission=None).client
    contract = boss.get(f"/api/finance/contracts/?client={client.pk}").json()["results"][0]
    charge(boss, client, currency=OTHER)
    invoices.generate_drafts(PERIOD)
    assert add_version(boss, clock, contract, starts_on="2027-01-01", currency=OTHER).status_code == 200
    counts = invoices.generate_drafts(PERIOD)
    assert counts == {"marked": 1, "unchanged": 1}
    refused = rebuild(boss, clock, of(client, "XXX"))
    assert refused.status_code == 409 and refused.json()["code"] == "currency_invoice_exists"
    second = of(client, OTHER)
    issue(boss, clock, second)
    void(boss, clock, second)
    assert rebuild(boss, clock, of(client, "XXX")).status_code == 200
    assert lines(of(client, OTHER)) == [("base_fee", BASE_FEE), ("charge", PRICE)]


def test_a_client_without_a_charge_still_gets_one_invoice_when_the_contract_changes_currency(boss, clock):
    """As before service charges: an issued month is never invoiced again in the contract's new currency."""
    client = contracted(boss, clock, commission=None).client
    contract = boss.get(f"/api/finance/contracts/?client={client.pk}").json()["results"][0]
    invoices.generate_drafts(PERIOD)
    issue(boss, clock, of(client, "XXX"))
    assert add_version(boss, clock, contract, starts_on="2027-01-01", currency=OTHER).status_code == 200
    assert invoices.generate_drafts(PERIOD) == {"issued": 1}
    assert build(boss, clock, client).json()["code"] == "already_issued"
    assert count() == 1


# --- no contract in force -------------------------------------------------------------------------------------------


def test_a_charge_without_a_contract_stays_pending_and_visible_until_there_is_one(boss, clock, today):
    client = make_client(contract_start=None)
    charge(boss, client)
    assert invoices.generate_drafts(PERIOD) == {}
    refused = build(boss, clock, client)
    assert refused.status_code == 409 and refused.json()["code"] == "no_contract"
    (seen,) = listed(boss, client)
    assert seen["state"] == "pending" and seen["waiting_for"] == "contract" and count() == 0
    create(boss, clock, client, version=first_version(starts_on="2027-02-01"))
    (seen,) = listed(boss, client)
    assert seen["state"] == "pending" and seen["waiting_for"] is None
    today["day"] = date(2027, 3, 3)
    invoices.generate_drafts(FEBRUARY)
    assert lines(of(client, "XXX", FEBRUARY)) == [("base_fee", BASE_FEE), ("charge", PRICE)]
    (seen,) = listed(boss, client)
    assert seen["state"] == "pending" and [d["period"] for d in seen["drafts"]] == ["2027-02"]


# --- reverse --------------------------------------------------------------------------------------------------------


def test_a_reversed_charge_leaves_the_draft_and_is_reversed_once(boss, clock):
    platform = contracted(boss, clock, commission=None)
    row = charge(boss, platform.client)
    invoices.generate_drafts(PERIOD)
    draft = of(platform.client, "XXX")
    response = reverse(boss, clock, row)
    assert response.status_code == 201, response.content
    data = response.json()
    assert data["state"] == "reversed" and data["reversal"]["reason"] == "Approved by mistake"
    (event,) = [e for e in events("finance.charge_reversed") if e.outcome == "success"]
    assert "Approved by mistake" not in json.dumps(event.details) and event.details["reason_given"] is True
    assert read(boss, draft)["newer_data"] is True
    assert issue(boss, clock, draft).json()["code"] == "stale_draft"
    again = reverse(boss, clock, row)
    assert again.status_code == 409 and again.json()["code"] == "already_reversed"
    assert invoices.generate_drafts(PERIOD) == {"rebuilt": 1}
    assert lines(draft) == [("base_fee", BASE_FEE)] and read(boss, draft)["newer_data"] is False


def test_the_only_charge_of_a_second_invoice_reversed_leaves_an_empty_draft_that_is_never_issued(boss, clock):
    platform = contracted(boss, clock, commission=None)
    row = charge(boss, platform.client, currency=OTHER)
    invoices.generate_drafts(PERIOD)
    reverse(boss, clock, row)
    second = of(platform.client, OTHER)
    assert rebuild(boss, clock, second).status_code == 200
    assert lines(second) == [] and issue(boss, clock, second).json()["code"] == "empty_invoice"


def test_a_charge_on_an_issued_invoice_is_not_reversed_until_it_is_void(boss, clock):
    platform = contracted(boss, clock, commission=None)
    row = charge(boss, platform.client)
    invoices.generate_drafts(PERIOD)
    invoice = of(platform.client, "XXX")
    issue(boss, clock, invoice)
    refused = reverse(boss, clock, row)
    assert refused.status_code == 409 and refused.json()["code"] == "charge_invoiced"
    with pytest.raises(DatabaseError, match="not reversed"), transaction.atomic():
        # guard: unscoped-ok: test
        ServiceChargeReversal.objects.create(charge=row, reason="x", reversed_by=boss.user)
    void(boss, clock, invoice)
    assert reverse(boss, clock, row).status_code == 201


def test_who_reads_and_who_reverses(boss, clock, viewer):
    client = make_client()
    row = charge(boss, client)
    outsider = sign_in(clock, "everything.else@example.test", every_permission_but("finance.view", "finance.manage"))
    assert outsider.get(f"/api/finance/clients/{client.pk}/charges/").status_code == 403
    (seen,) = listed(viewer, client)
    assert seen["amount_minor"] == PRICE and seen["quantity"] == 500
    assert viewer.get(f"/api/finance/clients/{uuid.uuid4()}/charges/").status_code == 404
    for actor in (outsider, viewer):
        assert reverse(actor, clock, row).status_code == 403
        assert reverse(actor, clock, ServiceCharge(pk=uuid.uuid4())).status_code == 403  # never a 404 first
    assert len([e for e in events("finance.charge_reversed") if e.outcome == "refused"]) == 4
    bare = boss.send("post", f"/api/finance/charges/{row.pk}/reverse/", {"reason": "x"})
    assert bare.status_code == 403 and bare.json()["code"] == "step_up_required"
    assert reverse(boss, clock, row, reason=" ").status_code == 400
    assert reverse(boss, clock, ServiceCharge(pk=uuid.uuid4())).status_code == 404


# --- append-only ----------------------------------------------------------------------------------------------------


def _raw(sql: str, params=()) -> None:
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute(sql, params)


def test_charges_and_reversals_never_change(boss, clock):
    client = make_client()
    row = charge(boss, client)
    reverse(boss, clock, row)
    row.amount_minor = 1
    for change in (row.save, row.delete, ServiceCharge.objects.all().delete):  # guard: unscoped-ok: test
        with pytest.raises(InvoiceChangeError):
            change()
    with pytest.raises(InvoiceChangeError):
        ServiceCharge.objects.update(amount_minor=1)  # guard: unscoped-ok: test
    for sql in (
        "UPDATE finance_servicecharge SET amount_minor = 1",
        "DELETE FROM finance_servicecharge",
        "TRUNCATE finance_servicecharge CASCADE",
        "UPDATE finance_servicechargereversal SET reason = 'y'",
        "DELETE FROM finance_servicechargereversal",
        "TRUNCATE finance_servicechargereversal",
    ):
        with pytest.raises(DatabaseError, match="are kept"):
            _raw(sql)


def test_a_line_bills_only_its_own_clients_charge_at_its_price(boss, clock):
    platform = contracted(boss, clock, commission=None)
    invoices.generate_drafts(PERIOD)
    draft = of(platform.client, "XXX")
    for row, amount in ((charge(boss, make_client()), PRICE), (charge(boss, platform.client), PRICE + 1)):
        with pytest.raises(DatabaseError, match="charge line bills"), transaction.atomic():
            # guard: unscoped-ok: test
            InvoiceLine.objects.create(
                invoice=draft, position=9, kind="charge", description="x", amount_minor=amount, charge=row
            )


# --- the other readers of invoices ----------------------------------------------------------------------------------


def test_the_second_invoice_goes_overdue_and_is_proposed_about_by_itself(boss, clock, today):
    platform = contracted(boss, clock, commission=None)
    charge(boss, platform.client, currency=OTHER)
    invoices.generate_drafts(PERIOD)
    main, second = of(platform.client, "XXX"), of(platform.client, OTHER)
    issue(boss, clock, main)
    issue(boss, clock, second)
    credit(boss, clock, main, BASE_FEE)  # nothing owed on the contract's invoice
    second.refresh_from_db()
    today["day"] = second.due_on + timedelta(days=30)
    assert invoices.sweep_overdue() == 1  # the credited one is not late (design/finance.md §1.9)
    # guard: unscoped-ok: test
    proposals = Alert.objects.filter(kind=overdue.PROPOSAL_KIND).values_list("dedupe", flat=True)
    assert list(proposals) == [overdue.proposal_dedupe(second.pk)]


def test_an_issued_charges_invoice_does_not_make_the_months_report_invoiced(boss, clock):
    platform = contracted(boss, clock, commission=None)
    charge(boss, platform.client, currency=OTHER)
    invoices.generate_drafts(PERIOD)
    issue(boss, clock, of(platform.client, OTHER))
    assert not conflicts.invoiced(platform.client.pk, PERIOD)
    issue(boss, clock, of(platform.client, "XXX"))
    assert conflicts.invoiced(platform.client.pk, PERIOD)


def test_revenue_keeps_the_two_currencies_apart(boss, clock):
    platform = contracted(boss, clock, commission=None)
    charge(boss, platform.client, currency=OTHER)
    invoices.generate_drafts(PERIOD)
    for currency in ("XXX", OTHER):
        issue(boss, clock, of(platform.client, currency))
    reader = sign_in(clock, "finance.revenue@example.test", {"finance.revenue": "all"})
    totals = revenue.revenue_totals(reader.user, [FEBRUARY])
    assert totals.get(platform.client.pk, FEBRUARY) == {"XXX": BASE_FEE, OTHER: PRICE}


# --- the service of a line (design/finance.md §1.8) ------------------------------------------------------------------


def test_every_line_says_its_service_and_the_snapshot_does_not_change(boss, clock):
    platform = contracted(boss, clock)
    kit.report(platform)
    charge(boss, platform.client)
    invoices.generate_drafts(PERIOD)
    invoice = of(platform.client, "XXX")
    adjust(boss, clock, invoice, -500)  # no service named: LMS
    boss.step_up(clock, PURPOSE)
    version = Invoice.objects.get(pk=invoice.pk).version  # guard: unscoped-ok: test
    body = {"version": version, "amount_minor": 700, "reason": "Hours", "service": "vstream"}
    assert boss.send("post", path(invoice.pk, "adjustments"), body).status_code == 201
    assert [e.details["service"] for e in events("finance.adjustment_added")] == ["lms", "vstream"]
    assert issue(boss, clock, invoice).status_code == 200

    data = read(boss, invoice)
    assert [(line["kind"], line["service"]) for line in data["lines"]] == [
        ("base_fee", "lms"),
        ("commission", "lms"),
        ("charge", "khatwa_ai"),
        ("adjustment", "lms"),
        ("adjustment", "vstream"),
    ]
    issued = json.loads(data["snapshot"])["lines"]
    assert [set(line) for line in issued] == [{"kind", "description", "amount_minor", "basis"}] * 5
    assert [set(line["basis"]) for line in issued[3:]] == [{"adjustment_id"}] * 2  # as before: no service written


def test_an_adjustment_s_service_is_a_known_one_and_never_changes(boss, clock):
    platform = contracted(boss, clock)
    invoices.generate_drafts(PERIOD)
    invoice = of(platform.client, "XXX")
    boss.step_up(clock, PURPOSE)
    body = {"version": invoice.version, "amount_minor": 700, "reason": "Hours", "service": "crm"}
    assert boss.send("post", path(invoice.pk, "adjustments"), body).status_code == 400
    adjust(boss, clock, invoice, 700)
    with pytest.raises(DatabaseError, match="never changes"), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("UPDATE finance_adjustment SET service = 'vstream'")
