"""Data export (decision 56): permissions, step-up, masking, formula escaping, the row cap and the audit of every
attempt."""

from __future__ import annotations

import hashlib
from datetime import date
from decimal import Decimal

import pytest
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from exports import csvfile, datasets
from finance import revenue
from finance.models import (
    CreditNote,
    Invoice,
    InvoiceLine,
    Payment,
    PaymentAllocation,
    PaymentPurposeTag,
    PaymentServiceTag,
)
from fleet.models import Client
from rbac import catalog
from tests.finance.conftest import create
from tests.fleet.conftest import make_contact

from .conftest import URL, events, export, make_client, sign_in, table

pytestmark = pytest.mark.django_db

FINANCE = {"finance.export": "all", "finance.view": "all"}
CLIENTS = {"clients.export": "all", "clients.view": "all"}
AMOUNT = 123_405


@pytest.fixture
def owner(db, clock):
    return sign_in(clock, "owner@example.test", owner=True)


def money(owner, clock):
    """A draft invoice with a commission line, a second one without, and a payment."""
    owner.step_up(clock, "finance.contract")
    rows = []
    for index, kind in enumerate(("commission", "base_fee")):
        client = make_client(name=f"Money Client {index}")
        contract = create(owner, clock, client)
        invoice = Invoice.objects.create(  # guard: unscoped-ok: test
            client=client,
            contract_version_id=contract["versions"][0]["id"],
            period=date(2027, 1, 1),
            period_start=date(2027, 1, 1),
            period_end=date(2027, 1, 31),
            currency="XXX",
            subtotal_minor=AMOUNT,
            total_minor=AMOUNT,
            built_at=timezone.now(),
        )
        InvoiceLine.objects.create(  # guard: unscoped-ok: test
            invoice=invoice, position=1, kind=kind, description="A line", amount_minor=AMOUNT
        )
        rows.append(invoice)
    Payment.objects.create(  # guard: unscoped-ok: test
        client=rows[0].client,
        kind="payment",
        method="cash",
        amount_minor=5,
        currency="XXX",
        received_on=date(2027, 2, 3),
        reference="REF-NOT-EXPORTED",
        note="NOTE-NOT-EXPORTED",
        recorded_by=owner.user,
        recorded_at=timezone.now(),
    )
    return rows


def test_the_export_permissions_are_dangerous_and_only_owners_hold_them_at_install(owner):
    for key in ("finance.export", "clients.export", "activity.export"):
        assert catalog.get(key).dangerous
    listed = owner.get("/api/exports/datasets/").json()["results"]
    assert [row["dataset"] for row in listed] == list(datasets.DATASETS)


@pytest.mark.parametrize(
    ("dataset", "held"),
    [
        ("finance", {"finance.view": "all"}),
        ("finance", {"finance.export": "all"}),
        ("finance", {"finance.export": "all", "finance.manage": "all"}),
        ("finance", {"clients.export": "all", "finance.view": "all"}),
        ("clients", {"clients.view": "all"}),
        ("clients", {"clients.export": "all"}),
        ("clients", {"finance.export": "all", "clients.view": "all"}),
        ("activity", {"activity.export": "all", "clients.view": "all"}),
        ("activity", {"clients.export": "all", "clients.business_metrics": "all"}),
    ],
)
def test_a_missing_permission_is_refused_and_audited(clock, dataset, held):
    actor = sign_in(clock, "reader@example.test", held)
    response = export(actor, clock, dataset)
    assert response.status_code == 403 and response.json()["code"] == "permission_denied", response.content
    assert actor.get("/api/exports/datasets/").json()["results"] == []
    [event] = events()
    assert event.outcome == "refused" and event.details["refusal"] == "permission_denied"
    assert event.details["dataset"] == dataset and event.details["sha256"] is None


@pytest.mark.parametrize(("dataset", "held"), [("finance", FINANCE), ("clients", CLIENTS)])
def test_each_export_needs_a_fresh_code(clock, dataset, held):
    actor = sign_in(clock, "exporter@example.test", held)
    refused = export(actor, clock, dataset, step_up=False)
    assert refused.status_code == 403 and refused.json()["purpose"] == "exports.create", refused.content
    assert export(actor, clock, dataset).status_code == 200
    again = export(actor, clock, dataset, step_up=False)
    assert again.status_code == 403 and again.json()["code"] == "step_up_required"
    assert [e.outcome for e in events()] == ["refused", "success", "refused"]
    assert events()[0].details["refusal"] == "step_up_required"


def test_finance_amounts_follow_the_invoice_pages(owner, clock):
    with_commission, without = money(owner, clock)
    reader = sign_in(clock, "exporter@example.test", FINANCE)
    rows = table(export(reader, clock, "finance"))
    by_id = {row["id"]: row for row in rows}
    assert by_id[str(with_commission.pk)]["amount"] == ""
    assert by_id[str(with_commission.pk)]["amount_hidden"] == "yes"
    assert by_id[str(without.pk)]["amount"] == "1234.05" and by_id[str(without.pk)]["currency"] == "XXX"
    [payment] = [row for row in rows if row["record_type"] == "payment"]
    assert payment["amount"] == "0.05"
    sales = sign_in(clock, "sales@example.test", {**FINANCE, "clients.business_metrics": "all"})
    full = {row["id"]: row for row in table(export(sales, clock, "finance"))}
    assert full[str(with_commission.pk)]["amount"] == "1234.05"


INVOICED, CASH = ("invoice", "credit_note"), ("payment", "refund", "reversal")


def total(rows: list[dict], column: str) -> Decimal:
    """The whole column, as a spreadsheet adds it up: an empty cell counts nothing."""
    return sum((Decimal(row[column]) for row in rows if row[column]), Decimal(0))


def test_each_whole_net_column_adds_up_over_a_mixed_file(owner, clock):
    invoice, other = money(owner, clock)  # and a payment of 0.05; the invoices are drafts
    client = other.client

    def pay(kind: str, amount: int, reverses=None) -> Payment:
        return Payment.objects.create(  # guard: unscoped-ok: test
            client=client,
            kind=kind,
            method="cash",
            purpose=reverses.purpose if reverses else "upfront",
            amount_minor=amount,
            currency="XXX",
            received_on=date(2027, 2, 3),
            reverses=reverses,
            reason="Mistake" if reverses else "",
            recorded_by=owner.user,
            recorded_at=timezone.now(),
        )

    kept, refund = pay("payment", 10_000), pay("refund", 2_500)
    mistake, wrong_refund = pay("payment", 777), pay("refund", 333)
    undone, unrefunded = pay("reversal", 777, mistake), pay("reversal", 333, wrong_refund)

    rows = table(export(owner, clock, "finance"))

    by_id = {row["id"]: row for row in rows}
    signs = {row.pk: by_id[str(row.pk)]["net_cash"] for row in (kept, refund, undone, unrefunded)}
    assert list(signs.values()) == ["100.00", "-25.00", "-7.77", "3.33"]
    assert by_id[str(invoice.pk)]["net_invoiced"] == "0.00"  # a draft
    assert by_id[str(undone.pk)]["amount"] == "7.77" and by_id[str(invoice.pk)]["amount"] == "1234.05"  # as stored
    assert total(rows, "net_cash") == Decimal("75.05")
    assert total(rows, "net_invoiced") == 0

    for row, number in ((invoice, 1), (other, 2)):
        for field, value in {
            "status": "issued", "number": f"INV-2027-000{number}", "issued_on": date(2027, 2, 1),
            "due_on": date(2027, 2, 15), "payment_terms_days": 14, "snapshot": "{}", "snapshot_sha256": "0",
            "issued_by": owner.user, "issued_at": timezone.now(),
        }.items():  # fmt: skip
            setattr(row, field, value)
        row.save()
        CreditNote.objects.create(
            invoice=row, number=f"CN-2027-000{number}", issued_on=date(2027, 2, 2), amount_minor=405, currency="XXX",
            reason="Credit", snapshot="{}", snapshot_sha256="0", issued_by=owner.user,
        )  # fmt: skip
    rows = table(export(owner, clock, "finance"))
    assert total(rows, "net_invoiced") == 2 * Decimal("1230.00") and total(rows, "net_cash") == Decimal("75.05")
    for row in rows:  # each row fills the one column it belongs to
        filled = {column for column in ("net_invoiced", "net_cash") if row[column]}
        assert filled == ({"net_invoiced"} if row["record_type"] in INVOICED else {"net_cash"})
    assert {row["record_type"] for row in rows} == {*INVOICED, *CASH} and "net_amount" not in rows[0]

    reader = sign_in(clock, "exporter@example.test", FINANCE)  # without the client's sales figures
    hidden = [row for row in table(export(reader, clock, "finance")) if row["amount_hidden"] == "yes"]
    assert {row["record_type"] for row in hidden} == {"invoice", "credit_note"}
    assert {(row["amount"], row["net_invoiced"], row["net_cash"]) for row in hidden} == {("", "", "")}


def test_a_payment_shows_its_rate_and_its_worth_in_the_last_columns(owner, clock):
    invoice, other = money(owner, clock)

    def pay(currency: str, rate: str | None, **fields) -> Payment:
        values = {"kind": "payment", **fields}
        return Payment.objects.create(  # guard: unscoped-ok: test
            client=other.client, method="cash", amount_minor=10_000, currency=currency,
            fx_rate=Decimal(rate) if rate else None, received_on=date(2027, 2, 3), recorded_by=owner.user,
            recorded_at=timezone.now(), **values,
        )  # fmt: skip

    rated, refund = pay("XXX", "48.7300"), pay("XXX", "50", kind="refund")
    undone = pay("XXX", "48.73", kind="reversal", reverses=rated, reason="Mistake")
    plain, home = pay("XXX", None), pay("EGP", None)
    rows = {row["id"]: row for row in table(export(owner, clock, "finance"))}
    columns = list(rows[str(rated.pk)])
    assert columns[-5:] == ["settlement", "paid_amount", "open_amount", "fx_rate", "amount_egp"]
    shown = [(rows[str(row.pk)]["fx_rate"], rows[str(row.pk)]["amount_egp"]) for row in (rated, refund, undone)]
    assert shown == [("48.73", "4873.00"), ("50", "5000.00"), ("48.73", "4873.00")]
    assert [rows[str(row.pk)]["amount_egp"] for row in (plain, home)] == ["", "100.00"]
    assert (rows[str(home.pk)]["fx_rate"], rows[str(invoice.pk)]["amount_egp"]) == ("", "")


def test_an_invoice_says_what_is_paid_after_the_other_columns_of_its_row(owner, clock):
    sales, plain = money(owner, clock)
    for row, number in ((sales, 1), (plain, 2)):
        for field, value in {
            "status": "issued", "number": f"INV-2027-000{number}", "issued_on": date(2027, 2, 1),
            "due_on": date(2027, 2, 15), "payment_terms_days": 14, "snapshot": "{}", "snapshot_sha256": "0",
            "issued_by": owner.user, "issued_at": timezone.now(),
        }.items():  # fmt: skip
            setattr(row, field, value)
        row.save()
        payment = Payment.objects.create(  # guard: unscoped-ok: test
            client=row.client, kind="payment", method="cash", amount_minor=405, currency="XXX",
            received_on=date(2027, 2, 3), recorded_by=owner.user, recorded_at=timezone.now(),
        )  # fmt: skip
        PaymentAllocation.objects.create(  # guard: unscoped-ok: test
            payment=payment, invoice=row, amount_minor=405, recorded_by=owner.user, recorded_at=timezone.now()
        )
    reader = sign_in(clock, "exporter@example.test", FINANCE)
    rows = {row["id"]: row for row in table(export(reader, clock, "finance"))}
    assert list(rows[str(plain.pk)])[-5:-2] == ["settlement", "paid_amount", "open_amount"]
    assert list(rows[str(plain.pk)].values())[-5:-2] == ["partly_paid", "4.05", "1230.00"]
    assert list(rows[str(sales.pk)].values())[-5:-2] == ["partly_paid", "", ""]  # hidden with its total
    assert {tuple(row.values())[-5:-2] for row in rows.values() if row["record_type"] == "payment"} == {("", "", "")}


def test_the_net_invoiced_is_the_revenue_dashboard_s_figure(owner, clock):
    draft, other = money(owner, clock)
    other.delete()  # one client only
    amounts = {"issued": 50_000, "overdue": 7_000, "credited": 9_000, "void": 11_000, "void_credited": 13_000}

    def save(row, **values) -> None:
        for field, value in values.items():
            setattr(row, field, value)
        row.save()

    for index, (case, amount) in enumerate(amounts.items(), start=1):
        month = date(2026, index, 1)
        row = Invoice.objects.create(  # guard: unscoped-ok: test
            client=draft.client,
            contract_version=draft.contract_version,
            period=month,
            period_start=month,
            period_end=date(2026, index, 28),
            currency="XXX",
            subtotal_minor=amount,
            total_minor=amount,
            built_at=timezone.now(),
        )
        save(
            row, status="issued", number=f"INV-2026-000{index}", issued_on=month, due_on=month, payment_terms_days=14,
            snapshot="{}", snapshot_sha256="0", issued_by=owner.user, issued_at=timezone.now(),
        )  # fmt: skip
        if case.endswith("credited"):
            CreditNote.objects.create(
                invoice=row, number=f"CN-2026-000{index}", issued_on=month, amount_minor=1_234, currency="XXX",
                reason="Credit", snapshot="{}", snapshot_sha256="0", issued_by=owner.user,
            )  # fmt: skip
        if case == "overdue":
            save(row, status="overdue")
        if case.startswith("void"):
            save(
                row, status="void", voided_by=owner.user, voided_at=timezone.now(), void_reason="Wrong",
                void_reason_code=Invoice.VoidReason.values[0],
            )  # fmt: skip

    rows = table(export(owner, clock, "finance"))

    months = [date(2026, index, 1) for index in range(1, 13)]
    totals = revenue.revenue_totals(owner.user, months)
    figure = sum(totals.get(draft.client_id, month).get("XXX", 0) for month in months)
    assert figure == 50_000 + 7_000 + 9_000 - 1_234
    assert len([row for row in rows if row["record_type"] in ("invoice", "credit_note")]) == 8
    assert total(rows, "net_invoiced") * 100 == figure


def test_a_payment_says_the_purpose_and_service_that_count_now(owner, clock):
    money(owner, clock)
    payment = Payment.objects.get()  # guard: unscoped-ok: test

    def cells() -> tuple:
        [row] = [row for row in table(export(owner, clock, "finance")) if row["record_type"] == "payment"]
        return row["purpose"], row["service"]

    assert cells() == ("", "")
    # guard: unscoped-ok: test
    PaymentPurposeTag.objects.create(payment=payment, number=1, purpose="upfront", tagged_by=owner.user)
    assert cells() == ("upfront", "lms")
    # guard: unscoped-ok: test
    PaymentServiceTag.objects.create(payment=payment, number=1, service="vstream", tagged_by=owner.user)
    assert cells() == ("upfront", "vstream")


def test_finance_filters_and_free_text(owner, clock):
    with_commission, _ = money(owner, clock)
    response = export(owner, clock, "finance", {"client": str(with_commission.client_id), "period": "2027-02"})
    assert [row["record_type"] for row in table(response)] == ["payment"]
    assert b"NOT-EXPORTED" not in response.content
    [event] = events()
    assert event.details["filter_client"] == str(with_commission.client_id)
    assert event.details["filter_period"] == "2027-02" and event.details["row_count"] == 1


def test_contacts_are_always_masked_and_the_audit_holds_no_value(owner, clock):
    client = make_client(name="=HYPERLINK(1)", notes="private notes", slug="example-co")
    make_contact(client, name="+Person", email="someone@example.test", phone="+10000000099")
    make_client(name="Old", status=Client.Status.ARCHIVED)
    response = export(owner, clock, "clients")
    [row] = table(response)
    assert row["client_name"] == "'=HYPERLINK(1)" and row["contact_name"] == "'+Person"
    assert row["contact_email_masked"] == "s\u2022\u2022\u2022@\u2022\u2022\u2022"
    assert row["contact_phone_masked"] == "\u2022\u2022\u2022\u2022 99"
    body = response.content.decode()
    assert "someone@" not in body and "10000000" not in body and "private notes" not in body
    assert response["Cache-Control"] == "no-store"
    assert response["Content-Disposition"].startswith('attachment; filename="clients-')
    [event] = events()
    assert event.outcome == "success" and event.actor_id == owner.user.pk
    assert event.details["row_count"] == 1
    made = hashlib.sha256(response.content).hexdigest()
    assert [event.details["sha256"], response["X-Content-SHA256"]] == [made, made]  # guard: not-a-secret: a file hash
    stored = str(event.details)
    assert "HYPERLINK" not in stored and "someone" not in stored and "Person" not in stored
    assert len(table(export(owner, clock, "clients", {"include_archived": True}))) == 2


@pytest.mark.parametrize("start", ["=", "+", "-", "@", "\t", "\r", "\n", "\uff1d", "\uff0b", "\uff0d", "\uff20"])
def test_a_text_cell_never_starts_a_formula(start):
    assert csvfile.cell(f"{start}1+1") == f"'{start}1+1"
    for before in (
        " ",
        "  ",
        "\u3000",
        "\u00a0",
        "\u200b",
        "\u200f",
        "\ufeff",
        " \u200e ",
        "\u0301",
        "\ufe0f",
        "\u034f",
        "\u3164",
        "\u2800",
    ):
        assert csvfile.cell(f"{before}{start}1+1") == f"'{before}{start}1+1"


@pytest.mark.parametrize("text", ["", "  ", " Vendor A", "\u200fمحمد", "3 = 1+2", "a@example.test", "01-02"])
def test_an_ordinary_text_cell_stays_as_it_is(text):
    assert csvfile.cell(text) == text


def test_numbers_stay_numbers():
    assert csvfile.cell(Decimal("-12.50")) == "-12.50" and csvfile.cell(-3) == "-3"


@pytest.mark.parametrize("contacts", [0, 3])
def test_over_the_cap_is_refused_never_cut(owner, clock, monkeypatch, contacts):
    monkeypatch.setattr(datasets, "MAX_ROWS", 2)
    first = make_client()
    make_client()
    for _ in range(contacts):
        make_contact(first)
    if not contacts:
        assert len(table(export(owner, clock, "clients"))) == 2  # exactly the cap
        make_client()
    response = export(owner, clock, "clients")
    assert response.status_code == 409 and response.json()["code"] == "too_many_rows", response.content
    assert events()[-1].details["refusal"] == "too_many_rows" and events()[-1].details["sha256"] is None


def test_the_cap_counts_every_kind_of_finance_row(owner, clock, monkeypatch):
    money(owner, clock)
    monkeypatch.setattr(datasets, "MAX_ROWS", 2)
    response = export(owner, clock, "finance")
    assert response.status_code == 409 and response.json()["code"] == "too_many_rows", response.content


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ({"dataset": "secret words", "format": "csv"}, "unknown_dataset"),
        ({"dataset": "clients", "format": "pdf"}, "unknown_format"),
        ({"dataset": "clients", "format": "csv", "language": "fr"}, "unknown_language"),
        ({"dataset": "clients", "format": "csv", "filters": {"search": "someone"}}, "invalid_filters"),
        ({"dataset": "clients", "format": "csv", "filters": {"status": "someone"}}, "invalid_filters"),
        ({"dataset": "clients", "format": "csv", "filters": ["someone"]}, "invalid_filters"),
        ({"dataset": "clients", "format": "csv", "columns": ["notes"]}, "invalid_request"),
    ],
)
def test_a_bad_request_is_refused_and_audited_without_the_callers_text(owner, body, expected):
    response = owner.send("post", URL, body)
    assert response.status_code == 400 and response.json()["code"] == expected, response.content
    [event] = events()
    assert event.outcome == "refused" and event.details["refusal"] == expected
    assert "someone" not in str(event.details) and "secret words" not in str(event.details)


def test_attempts_are_throttled_and_the_refusal_audited(owner):
    cache.clear()
    body = {"dataset": "clients", "format": "csv"}
    answers = [owner.send("post", URL, body).status_code for _ in range(11)]
    assert answers == [403] * 10 + [429]
    assert events()[-1].details["refusal"] == "throttled" and len(events()) == 11


def test_anonymous_is_refused(client):
    assert client.post(URL, {}, content_type="application/json").status_code in (401, 403)


@pytest.mark.parametrize(
    ("body", "content_type"),
    [
        ("{bad", "application/json"),
        ("[1", "application/json; charset=utf-8"),
        ("dataset=finance", "text/plain"),
        ("dataset=finance&format=csv", "application/x-www-form-urlencoded"),
        (
            '--b\r\nContent-Disposition: form-data; name="dataset"\r\n\r\nfinance\r\n--b--\r\n',
            "multipart/form-data; boundary=b",
        ),
        ("<dataset/>", "application/xml"),
        (b"\xff\xfe", "application/json"),
    ],
)
def test_a_body_that_is_not_json_is_refused_and_audited_like_any_bad_request(clock, body, content_type):
    """As a browser sends it: the CSRF check runs, and reads the body before the view does."""
    actor = sign_in(clock, "exporter@example.test", FINANCE)
    actor.client.handler.enforce_csrf_checks = True
    actor.client.get("/api/auth/csrf/")
    token = actor.client.cookies[settings.CSRF_COOKIE_NAME].value
    before = len(events())
    refused = actor.client.post(URL, body, content_type=content_type)
    assert refused.status_code == 403 and refused.json()["code"] == "csrf_failed"
    assert len(events()) == before  # not the person's own page: nothing is written in their name
    answer = actor.client.post(URL, body, content_type=content_type, headers={"X-CSRFToken": token})
    assert (answer.status_code, answer.json()["code"]) == (400, "invalid_request")
    assert len(events()) == before + 1
    assert str(body) not in str(events()[-1].details)
