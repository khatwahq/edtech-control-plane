"""Invoices and credit notes (design/finance.md §1.2, §4, §9.2, §11.3; PR F5a): drafts by the beat and by a person,
the lines, adjustments, issuing with a gapless number, a due date and a salted snapshot hashed into the audit log,
void, credit notes, immutability (model and database), the overdue sweep, ``finance_verify_invoices``, and who reads
what. Neutral names, made-up numbers in ``XXX``; "today" is fixed (3 February 2027, Cairo)."""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta

import pytest
from django.core.management import CommandError, call_command
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.utils import timezone

from accounts.services import STEP_UP_PURPOSES
from finance import commission, finance_settings, invoice_views, invoices
from finance.models import (
    Adjustment,
    Contract,
    ContractVersion,
    CreditNote,
    DocumentCounter,
    Invoice,
    InvoiceChangeError,
    InvoiceLine,
    MonthlyReport,
)
from monitoring.models import BusinessDay
from rbac import catalog

from .conftest import create, events, first_version, sign_in, terms
from .monthly_kit import Platform, encode, report_dict

pytestmark = pytest.mark.django_db

TODAY = date(2027, 2, 3)
PERIOD = date(2027, 1, 1)
INVOICES = "/api/finance/invoices/"
PURPOSE = "finance.invoice"
SELLER = "Made-up Seller Co"  # the Settings' company name, set by ``contracted`` when there is none
BASE_FEE = 123_456  # conftest.first_version
HYBRID = terms()  # rate 777 bp, minimum 98 765
SALES = 31_337 + 4_242  # monthly_kit.report_dict's two days
ACTIONS = (
    "finance.invoice_drafted",
    "finance.adjustment_added",
    "finance.invoice_issued",
    "finance.invoice_voided",
    "finance.credit_note_issued",
    "finance.invoice_overdue",
)


def path(invoice_id, action: str = "") -> str:
    return f"{INVOICES}{invoice_id}/" + (f"{action}/" if action else "")


@pytest.fixture(autouse=True)
def today(monkeypatch):
    holder = {"day": TODAY}
    monkeypatch.setattr(invoices, "cairo_today", lambda now=None: holder["day"])
    monkeypatch.setattr(invoice_views, "cairo_today", lambda now=None: holder["day"])
    return holder


@pytest.fixture
def boss(db, clock):
    """finance.manage with the client's business numbers too: sees commission lines and totals."""
    return sign_in(
        clock,
        "finance.boss@example.test",
        {"finance.manage": "all", "finance.view": "all", "clients.business_metrics": "all"},
    )


def name_seller() -> None:
    """The Settings' company name, unless there is one: nothing is issued without it."""
    row = finance_settings.current()
    if not row.company_name:
        row.company_name = SELLER
        row.save()


def contracted(actor, clock, *, commission=HYBRID, **version) -> Platform:
    """A client with a ready server (for its reports) and a contract made through the API."""
    name_seller()
    platform = Platform(contract_start=None)
    create(actor, clock, platform.client, version=first_version(**version), commission=commission)
    return platform


_keys: dict = {}


def report(platform: Platform, period: str = "2027-01", version: int = 1, **changes) -> MonthlyReport:
    """An accepted report stored straight in the database (the ingest has its own tests)."""
    key = _keys.get(platform.server.pk)
    if key is None:
        key = _keys[platform.server.pk] = platform.trust()
    payload = encode(report_dict(platform.server, platform.client, period, version, **changes))
    # guard: unscoped-ok: test
    return MonthlyReport.objects.create(
        client=platform.client,
        server=platform.server,
        period=date(*(int(p) for p in period.split("-")), 1),
        version=version,
        payload=payload,
        payload_sha256=hashlib.sha256(payload).hexdigest(),
        signature=b"\0" * 64,
        signer=key,
        received_at=timezone.now(),
        totals=[],
        daily_check="ok",
    )


@pytest.fixture(autouse=True)
def _forget_keys():
    _keys.clear()
    yield
    _keys.clear()


def draft_of(platform: Platform, period: date = PERIOD) -> Invoice:
    # guard: unscoped-ok: test
    return Invoice.objects.exclude(status="void").get(client=platform.client, period=period)


def lines(invoice: Invoice) -> list[tuple[str, int]]:
    # guard: unscoped-ok: test
    return [(line.kind, line.amount_minor) for line in InvoiceLine.objects.filter(invoice=invoice).order_by("position")]


def read(actor, invoice: Invoice) -> dict:
    response = actor.get(path(invoice.pk))
    assert response.status_code == 200, response.content
    return response.json()


def issue(actor, clock, invoice: Invoice):
    actor.step_up(clock, PURPOSE)
    row = Invoice.objects.get(pk=invoice.pk)  # guard: unscoped-ok: test
    # names whatever revenue share is missing (tests/finance/test_missing_share.py has the question itself)
    named = [code for code in row.commission_notes if code in commission.TO_CONFIRM]
    return actor.send("post", path(invoice.pk, "issue"), {"version": row.version, "confirm_missing_commission": named})


def issued(actor, clock, platform: Platform) -> Invoice:
    invoices.generate_drafts(PERIOD)
    response = issue(actor, clock, draft_of(platform))
    assert response.status_code == 200, response.content
    return draft_of(platform)


def no_amount_in(details: dict, *amounts: int) -> bool:
    """No detail is one of ``amounts`` (as a number or its text), and no detail is named like an amount."""
    values = [v for value in details.values() for v in (value if isinstance(value, list) else [value])]
    texts = {str(a) for a in amounts}
    return not any(v in amounts or str(v) in texts for v in values) and not any(k.endswith("_minor") for k in details)


def test_the_purpose_is_registered():
    assert PURPOSE in STEP_UP_PURPOSES


# --- drafts -----------------------------------------------------------------------------------------------------------


def test_the_beat_builds_one_draft_per_client_with_its_lines(boss, clock):
    platform = contracted(boss, clock)
    row = report(platform)
    other = contracted(boss, clock, commission=None)
    assert invoices.generate_drafts(PERIOD) == {"created": 2}
    invoice = draft_of(platform)
    assert invoice.status == "draft" and invoice.number is None and invoice.period == PERIOD
    assert (invoice.period_start, invoice.period_end) == (date(2027, 1, 1), date(2027, 1, 31))
    # the commission: max(98 765, 35 579 x 7.77 %) = the minimum
    assert lines(invoice) == [("base_fee", BASE_FEE), ("commission", 98_765)]
    assert invoice.total_minor == invoice.subtotal_minor == BASE_FEE + 98_765
    assert invoice.monthly_report_id == row.pk and invoice.commission_notes == []
    assert lines(draft_of(other)) == [("base_fee", BASE_FEE)]
    assert draft_of(other).commission_notes == ["no_terms"]
    drafted = events("finance.invoice_drafted")
    assert len(drafted) == 2 and {e.actor_label for e in drafted} == {"system"}
    for event in drafted:
        assert no_amount_in(event.details, BASE_FEE, 98_765, SALES)
    detail = read(boss, invoice)
    assert detail["commission"] == "shown" and detail["report"] == {"id": str(row.pk), "version": 1}
    (commission_line,) = [line for line in detail["lines"] if line["kind"] == "commission"]
    assert commission_line["basis"]["base_minor"] == SALES and commission_line["basis"]["minimum_applied"] is True


def test_the_beat_is_idempotent_and_one_invoice_per_month(boss, clock):
    platform = contracted(boss, clock)
    invoices.generate_drafts(PERIOD)
    assert invoices.generate_drafts(PERIOD) == {"unchanged": 1}
    assert Invoice.objects.filter(client=platform.client).count() == 1  # guard: unscoped-ok: test
    invoice = draft_of(platform)
    with pytest.raises(IntegrityError), transaction.atomic():  # the partial unique index
        # guard: unscoped-ok: test
        Invoice.objects.create(
            client=platform.client,
            contract_version=invoice.contract_version,
            period=PERIOD,
            period_start=PERIOD,
            period_end=PERIOD,
            currency="XXX",
            subtotal_minor=0,
            total_minor=0,
            built_at=timezone.now(),
        )


def test_the_beat_defaults_to_the_month_that_just_closed(boss, clock):
    platform = contracted(boss, clock)
    invoices.generate_drafts()
    assert draft_of(platform).period == PERIOD


def test_there_is_no_tax_line_at_all():
    assert set(InvoiceLine.Kind.values) == {"base_fee", "commission", "adjustment", "charge", "order_credit"}
    assert not any("tax" in field.name for field in Invoice._meta.get_fields())


def test_a_partial_month_is_pro_rata_and_two_versions_give_two_base_fees(boss, clock):
    late = contracted(boss, clock, starts_on="2027-01-16")
    report(late)
    invoices.generate_drafts(PERIOD)
    invoice = draft_of(late)
    assert invoice.period_start == date(2027, 1, 16)
    # 123 456 x 16 / 31 = 63 719.2 and the minimum 98 765 x 16 / 31 = 50 975.48: each rounded once
    assert lines(invoice) == [("base_fee", 63_719), ("commission", 50_975)]

    changed = contracted(boss, clock, starts_on="2026-01-01")
    contract = boss.get(f"/api/finance/contracts/?client={changed.client.pk}").json()["results"][0]
    boss.step_up(clock, "finance.contract")
    body = {**first_version(starts_on="2027-01-11", base_fee_minor=31_000), "version": contract["version"]}
    assert boss.send("post", f"/api/finance/contracts/{contract['id']}/versions/", body).status_code == 200
    invoices.generate_drafts(PERIOD)
    two = draft_of(changed)
    # 10 days of the first version, 21 of the second (which has no commission terms)
    assert lines(two)[:2] == [("base_fee", 39_825), ("base_fee", 21_000)]
    assert two.contract_version.version == 2 and set(two.commission_notes) == {"no_terms", "report_missing"}


def test_a_missing_report_or_count_leaves_the_commission_out_with_the_reason(boss, clock):
    percent = contracted(boss, clock, commission=terms(model="percent", minimum_minor=None))
    bands = {"model": "student_band", "bands": [{"from_students": 1, "rate_bp": 777}], "base": "paid_orders"}
    banded = contracted(boss, clock, commission={**bands, "currency": "XXX"})
    report(banded)
    invoices.generate_drafts(PERIOD)
    assert draft_of(percent).commission_notes == ["report_missing"]
    assert draft_of(banded).commission_notes == ["student_count_source_not_chosen"]
    detail = read(boss, draft_of(banded))
    assert detail["commission_notes"] == [
        {"code": "student_count_source_not_chosen", "text": "student count source not chosen"}
    ]


def test_student_bands_use_the_count_of_the_months_last_reported_day(boss, clock):
    bands = [{"from_students": 1, "rate_bp": 777}, {"from_students": 10_000, "rate_bp": 555}]
    banded = contracted(
        boss, clock, commission={"model": "student_band", "bands": bands, "base": "paid_orders", "currency": "XXX"}
    )
    report(banded)
    row = finance_settings.current()
    row.student_count_source = "students_total"
    row.save()
    for day, count in ((date(2027, 1, 30), 10_000), (date(2027, 1, 31), None), (date(2027, 2, 1), 1)):
        # guard: unscoped-ok: test
        BusinessDay.objects.create(
            client=banded.client,
            day=day,
            server=banded.server,
            sampled_at=timezone.now(),
            students_total=count,
            active_30d=9_999,
        )
    invoices.generate_drafts(PERIOD)
    # the 31st has no count, February is another month: the 30th's 10 000 picks the second band
    assert lines(draft_of(banded))[1] == ("commission", (SALES * 555 * 2 + 10_000) // 20_000)
    row.student_count_source = "active_30d"
    row.save()
    invoices.generate_drafts(PERIOD)
    assert lines(draft_of(banded))[1] == ("commission", (SALES * 777 * 2 + 10_000) // 20_000)


def test_a_person_builds_and_rebuilds_a_draft_with_a_step_up(boss, clock):
    platform = contracted(boss, clock)
    body = {"client": str(platform.client.pk), "period": "2027-01"}
    refused = boss.send("post", INVOICES, body)
    assert refused.status_code == 403 and refused.json()["purpose"] == PURPOSE
    boss.step_up(clock, PURPOSE)
    built = boss.send("post", INVOICES, body)
    assert built.status_code == 201, built.content
    assert built.json()["status"] == "draft" and built.json()["commission_notes"][0]["code"] == "report_missing"
    boss.step_up(clock, PURPOSE)
    again = boss.send("post", INVOICES, body)
    assert again.status_code == 409 and again.json()["code"] == "draft_exists"
    report(platform)
    rebuilt = boss.send("post", path(built.json()["id"], "rebuild"), {"version": built.json()["version"]})
    assert rebuilt.status_code == 200, rebuilt.content  # the 409 kept the proof
    assert rebuilt.json()["commission_notes"] == [] and rebuilt.json()["version"] == built.json()["version"] + 1
    (first, second) = [e for e in events("finance.invoice_drafted") if e.outcome == "success"]
    assert first.details["rebuilt"] is False and second.details["rebuilt"] is True
    assert first.actor_id == second.actor_id == boss.user.pk


@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        ({"period": "2027-02"}, 400, "period_open"),
        ({"period": "2025-12"}, 409, "no_contract"),
        ({"period": "2027-13"}, 400, None),
        ({"period": "2027-01", "surprise": 1}, 400, None),
    ],
)
def test_building_a_draft_is_checked(boss, clock, body, status, code):
    platform = contracted(boss, clock)
    boss.step_up(clock, PURPOSE)
    response = boss.send("post", INVOICES, {"client": str(platform.client.pk), **body})
    assert response.status_code == status, response.content
    if code:
        assert response.json()["code"] in (code,)


# --- adjustments ------------------------------------------------------------------------------------------------------


def adjust(actor, clock, invoice: Invoice, amount: int, reason: str = "Report corrected after invoicing"):
    actor.step_up(clock, PURPOSE)
    version = Invoice.objects.get(pk=invoice.pk).version  # guard: unscoped-ok: test
    return actor.send(
        "post", path(invoice.pk, "adjustments"), {"version": version, "amount_minor": amount, "reason": reason}
    )


def test_an_adjustment_is_a_signed_line_audited_without_its_amount(boss, clock):
    platform = contracted(boss, clock, commission=None)
    invoices.generate_drafts(PERIOD)
    response = adjust(boss, clock, draft_of(platform), -2_345)
    assert response.status_code == 201, response.content
    invoice = draft_of(platform)
    assert lines(invoice) == [("base_fee", BASE_FEE), ("adjustment", -2_345)]
    assert invoice.total_minor == BASE_FEE - 2_345 and invoice.edited_at is not None
    (event,) = [e for e in events("finance.adjustment_added") if e.outcome == "success"]
    assert set(event.details) == {"adjustment_id", "client_id", "invoice_id", "service"}
    assert no_amount_in(event.details, 2_345) and "corrected" not in json.dumps(event.details)
    assert Adjustment.objects.get().reason == "Report corrected after invoicing"  # guard: unscoped-ok: test


@pytest.mark.parametrize(("amount", "reason"), [(0, "x"), (5, "   "), (1.5, "x"), ("5", "x"), (10**13 + 1, "x")])
def test_an_adjustment_needs_a_whole_non_zero_amount_and_a_reason(boss, clock, amount, reason):
    platform = contracted(boss, clock, commission=None)
    invoices.generate_drafts(PERIOD)
    assert adjust(boss, clock, draft_of(platform), amount, reason).status_code == 400
    assert not Adjustment.objects.exists()  # guard: unscoped-ok: test


def test_an_adjusted_draft_is_not_rebuilt_by_the_beat_but_marked(boss, clock):
    platform = contracted(boss, clock)
    invoices.generate_drafts(PERIOD)
    adjust(boss, clock, draft_of(platform), 1_000)
    before = lines(draft_of(platform))
    assert invoices.generate_drafts(PERIOD) == {"unchanged": 1}  # nothing new: no mark
    report(platform)  # newer data: the commission would change
    assert invoices.generate_drafts(PERIOD) == {"marked": 1}
    invoice = draft_of(platform)
    assert lines(invoice) == before and invoice.newer_data is True
    assert read(boss, invoice)["newer_data"] is True
    boss.step_up(clock, PURPOSE)
    rebuilt = boss.send("post", path(invoice.pk, "rebuild"), {"version": invoice.version})
    assert rebuilt.status_code == 200, rebuilt.content
    after = draft_of(platform)
    assert after.newer_data is False and after.monthly_report_id is not None
    assert lines(after) == [("base_fee", BASE_FEE), ("commission", 98_765), ("adjustment", 1_000)]  # kept


def test_an_unadjusted_draft_is_rebuilt_by_the_beat(boss, clock):
    platform = contracted(boss, clock)
    invoices.generate_drafts(PERIOD)
    report(platform)
    assert invoices.generate_drafts(PERIOD) == {"rebuilt": 1}
    assert draft_of(platform).monthly_report_id is not None


# --- issue ------------------------------------------------------------------------------------------------------------


def test_issuing_numbers_dates_and_snapshots_the_invoice(boss, clock):
    platform = contracted(boss, clock)
    row = report(platform)
    invoices.generate_drafts(PERIOD)
    draft = draft_of(platform)
    refused = boss.send("post", path(draft.pk, "issue"), {"version": draft.version})
    assert refused.status_code == 403 and refused.json()["purpose"] == PURPOSE
    response = issue(boss, clock, draft)
    assert response.status_code == 200, response.content
    data = response.json()
    assert data["status"] == "issued" and data["number"] == "INV-2027-0001"
    assert data["issued_on"] == "2027-02-03" and data["due_on"] == "2027-02-17" and data["payment_terms_days"] == 14
    invoice = draft_of(platform)
    snapshot = json.loads(invoice.snapshot)
    assert len(bytes.fromhex(snapshot["salt"])) == 32
    assert snapshot["number"] == "INV-2027-0001" and snapshot["total_minor"] == BASE_FEE + 98_765
    assert snapshot["report"] == {"id": str(row.pk), "version": 1, "payload_sha256": row.payload_sha256}
    assert snapshot["client"] == {
        "id": str(platform.client.pk),
        "name": platform.client.name,
        "slug": platform.client.slug,
    }
    assert [line["kind"] for line in snapshot["lines"]] == ["base_fee", "commission"]
    assert invoice.snapshot_sha256 in (hashlib.sha256(invoice.snapshot.encode()).hexdigest(),)
    assert invoice.snapshot == json.dumps(snapshot, sort_keys=True, separators=(",", ":"))
    (event,) = [e for e in events("finance.invoice_issued") if e.outcome == "success"]
    assert event.details == {
        "invoice_id": str(invoice.pk),
        "client_id": str(platform.client.pk),
        "number": "INV-2027-0001",
        "period": "2027-01",
        "snapshot_sha256": invoice.snapshot_sha256,
        "report_id": str(row.pk),
        "report_version": 1,
    }
    second = contracted(boss, clock, commission=None)
    invoices.generate_drafts(PERIOD)
    assert issue(boss, clock, draft_of(second)).json()["number"] == "INV-2027-0002"
    again = issue(boss, clock, draft_of(platform))
    assert again.status_code == 409 and again.json()["code"] == "not_a_draft"


def test_two_salts_never_repeat(boss, clock):
    first, second = contracted(boss, clock, commission=None), contracted(boss, clock, commission=None)
    a, b = issued(boss, clock, first), issued(boss, clock, second)
    assert json.loads(a.snapshot)["salt"] != json.loads(b.snapshot)["salt"]


def test_the_due_date_uses_the_versions_payment_terms_else_the_settings_copied_at_issue(boss, clock):
    row = finance_settings.current()
    row.payment_terms_days = 30
    row.save()
    plain = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, plain)
    assert invoice.payment_terms_days == 30 and invoice.due_on == TODAY + timedelta(days=30)
    row.refresh_from_db()
    row.payment_terms_days = 5
    row.save()
    assert draft_of(plain).due_on == TODAY + timedelta(days=30)  # copied: a later change never reaches it

    own = Platform(contract_start=None)
    contract = Contract.objects.create(client=own.client, number="C-own", created_by=boss.user)  # guard: unscoped-ok
    ContractVersion(
        contract=contract,
        version=1,
        starts_on=date(2026, 1, 1),
        plan="Standard",
        base_fee_minor=1,
        currency="XXX",
        billing_period="month",
        payment_terms_days=7,
        created_by=boss.user,
    ).save()
    assert issued(boss, clock, own).due_on == TODAY + timedelta(days=7)


def test_a_failed_issue_never_burns_a_number(boss, clock, monkeypatch):
    platform = contracted(boss, clock, commission=None)
    invoices.generate_drafts(PERIOD)
    draft = draft_of(platform)
    stale = boss.send("post", path(draft.pk, "issue"), {"version": draft.version + 5})
    assert stale.status_code == 409 and stale.json()["code"] == "stale_version"

    def broken(*args, **kwargs):
        raise RuntimeError("the snapshot failed")

    original = invoices._snapshot
    monkeypatch.setattr(invoices, "_snapshot", broken)
    with pytest.raises(RuntimeError):
        issue(boss, clock, draft)  # after the number was taken: the whole issue rolls back
    monkeypatch.setattr(invoices, "_snapshot", original)
    assert draft_of(platform).status == "draft" and draft_of(platform).number is None
    assert DocumentCounter.objects.filter(last__gt=0).count() == 0  # guard: unscoped-ok: test
    assert issue(boss, clock, draft).json()["number"] == "INV-2027-0001"


def test_issuing_is_refused_while_the_flag_is_off(boss, clock, settings):
    platform = contracted(boss, clock, commission=None)
    invoices.generate_drafts(PERIOD)
    settings.FINANCE_ISSUING_ENABLED = False
    response = issue(boss, clock, draft_of(platform))
    assert response.status_code == 409 and response.json()["code"] == "issuing_disabled"
    (event,) = events("finance.invoice_issued")
    assert event.outcome == "refused" and event.details == {"refusal": "issuing_disabled"}
    assert draft_of(platform).status == "draft"
    settings.FINANCE_ISSUING_ENABLED = True
    assert (
        boss.send("post", path(draft_of(platform).pk, "issue"), {"version": draft_of(platform).version}).status_code
        == 200
    )


def test_a_negative_or_empty_draft_is_not_issued(boss, clock):
    platform = contracted(boss, clock, commission=None)
    invoices.generate_drafts(PERIOD)
    adjust(boss, clock, draft_of(platform), -(BASE_FEE + 1))
    response = issue(boss, clock, draft_of(platform))
    assert response.status_code == 409 and response.json()["code"] == "negative_total"
    empty = contracted(boss, clock, commission=None, base_fee_minor=None)
    invoices.generate_drafts(PERIOD)
    response = issue(boss, clock, draft_of(empty))
    assert response.status_code == 409 and response.json()["code"] == "empty_invoice"


def test_an_issued_invoice_carries_its_adjustments_and_a_void_reopens_them(boss, clock, today):
    platform = contracted(boss, clock, commission=None)
    invoices.generate_drafts(PERIOD)
    adjust(boss, clock, draft_of(platform), 500)
    invoice = issued(boss, clock, platform)
    adjustment = Adjustment.objects.get()  # guard: unscoped-ok: test
    assert adjustment.invoice_id == invoice.pk
    today["day"] = date(2027, 3, 3)
    invoices.generate_drafts(date(2027, 2, 1))
    assert lines(draft_of(platform, date(2027, 2, 1))) == [("base_fee", BASE_FEE)]  # carried: not open
    void(boss, clock, invoice)
    invoices.build_for_system(platform.client.pk, date(2027, 2, 1))
    assert lines(draft_of(platform, date(2027, 2, 1)))[-1] == ("adjustment", 500)  # open again


def test_an_adjustment_on_two_drafts_is_issued_once(boss, clock, today):
    platform = contracted(boss, clock, commission=None)
    invoices.generate_drafts(PERIOD)
    adjust(boss, clock, draft_of(platform), 500)
    today["day"] = date(2027, 3, 3)
    invoices.generate_drafts(date(2027, 2, 1))  # the open adjustment is on February's draft too
    assert issue(boss, clock, draft_of(platform, date(2027, 2, 1))).status_code == 200
    stale = issue(boss, clock, draft_of(platform))
    assert stale.status_code == 409 and stale.json()["code"] == "stale_draft"


# --- void and credit notes --------------------------------------------------------------------------------------------


def void(actor, clock, invoice: Invoice, reason: str = "Sent to the wrong address", code: str = "issued_in_error"):
    actor.step_up(clock, PURPOSE)
    version = Invoice.objects.get(pk=invoice.pk).version  # guard: unscoped-ok: test
    return actor.send("post", path(invoice.pk, "void"), {"version": version, "reason": reason, "reason_code": code})


def test_a_void_keeps_the_number_and_the_month_can_be_invoiced_again(boss, clock):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    response = void(boss, clock, invoice)
    assert response.status_code == 200, response.content
    data = response.json()
    assert data["status"] == "void" and data["number"] == "INV-2027-0001"
    assert data["void_reason"] == "Sent to the wrong address" and data["void_reason_code"] == "issued_in_error"
    (event,) = [e for e in events("finance.invoice_voided") if e.outcome == "success"]
    assert event.details == {
        "invoice_id": str(invoice.pk),
        "client_id": str(platform.client.pk),
        "number": "INV-2027-0001",
        "reason_kind": "issued_in_error",
    }
    again = void(boss, clock, invoice)
    assert again.status_code == 409 and again.json()["code"] == "already_void"
    invoices.generate_drafts(PERIOD)
    replacement = draft_of(platform)
    assert replacement.pk != invoice.pk
    assert issue(boss, clock, replacement).json()["number"] == "INV-2027-0002"  # never reused


@pytest.mark.parametrize(("reason", "code"), [("", "issued_in_error"), ("x", "because"), ("x" * 501, "other")])
def test_a_void_needs_a_reason_and_a_known_code(boss, clock, reason, code):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    assert void(boss, clock, invoice, reason, code).status_code == 400
    assert draft_of(platform).status == "issued"


def test_a_draft_is_not_voided(boss, clock):
    platform = contracted(boss, clock, commission=None)
    invoices.generate_drafts(PERIOD)
    response = void(boss, clock, draft_of(platform))
    assert response.status_code == 409 and response.json()["code"] == "not_issued"


def credit(actor, clock, invoice: Invoice, amount: int, reason: str = "Goodwill", **said):
    actor.step_up(clock, PURPOSE)
    version = Invoice.objects.get(pk=invoice.pk).version  # guard: unscoped-ok: test
    return actor.send(
        "post", path(invoice.pk, "credit-notes"), {"version": version, "amount_minor": amount, "reason": reason, **said}
    )


def test_credit_notes_have_their_own_series_and_never_exceed_the_total(boss, clock):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    response = credit(boss, clock, invoice, 23_456)
    assert response.status_code == 201, response.content
    (note,) = response.json()["credit_notes"]
    assert note["number"] == "CN-2027-0001" and note["amount_minor"] == 23_456 and note["reason"] == "Goodwill"
    stored = CreditNote.objects.get()  # guard: unscoped-ok: test
    snapshot = json.loads(stored.snapshot)
    assert len(bytes.fromhex(snapshot["salt"])) == 32 and snapshot["invoice"]["number"] == "INV-2027-0001"
    assert stored.snapshot_sha256 in (hashlib.sha256(stored.snapshot.encode()).hexdigest(),)
    (event,) = [e for e in events("finance.credit_note_issued") if e.outcome == "success"]
    assert event.details["number"] == "CN-2027-0001" and event.details["snapshot_sha256"] in (stored.snapshot_sha256,)
    assert no_amount_in(event.details, 23_456) and "Goodwill" not in json.dumps(event.details)
    over = credit(boss, clock, invoice, BASE_FEE - 23_456 + 1)
    assert over.status_code == 409 and over.json()["code"] == "credit_exceeds_total"
    rest = credit(boss, clock, invoice, BASE_FEE - 23_456)
    assert rest.status_code == 201 and rest.json()["credit_notes"][1]["number"] == "CN-2027-0002"
    refused = void(boss, clock, invoice)
    assert refused.status_code == 409 and refused.json()["code"] == "has_credit_notes"


def test_a_credit_note_needs_an_issued_invoice_a_positive_amount_and_a_reason(boss, clock):
    platform = contracted(boss, clock, commission=None)
    invoices.generate_drafts(PERIOD)
    draft = draft_of(platform)
    assert credit(boss, clock, draft, 5).json()["code"] == "not_issued"
    invoice = issued(boss, clock, platform)
    for amount, reason in ((0, "x"), (-5, "x"), (5, ""), (1.5, "x")):
        assert credit(boss, clock, invoice, amount, reason).status_code == 400
    assert not CreditNote.objects.exists()  # guard: unscoped-ok: test


# --- immutability: the model and the database -------------------------------------------------------------------------


def test_the_model_refuses_to_change_an_issued_invoice(boss, clock):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    invoice.total_minor = 1
    with pytest.raises(InvoiceChangeError):
        invoice.save()
    invoice = draft_of(platform)
    with pytest.raises(InvoiceChangeError):
        invoice.delete()
    invoice.status = "draft"
    with pytest.raises(InvoiceChangeError):
        invoice.save()
    rows = Invoice.objects.filter(pk=invoice.pk)  # guard: unscoped-ok: test
    for attempt in (
        lambda: rows.update(total_minor=1),
        rows.delete,
        lambda: Invoice.objects.bulk_update([invoice], ["total_minor"]),
    ):
        with pytest.raises(InvoiceChangeError):
            attempt()
    note = credit(boss, clock, invoice, 5).json()["credit_notes"][0]
    stored = CreditNote.objects.get(pk=note["id"])  # guard: unscoped-ok: test
    for attempt in (stored.save, stored.delete):
        with pytest.raises(InvoiceChangeError):
            attempt()
    adjustment = Adjustment(client=platform.client, amount_minor=1, currency="XXX", reason="x", created_by=boss.user)
    with pytest.raises(InvoiceChangeError):
        adjustment.delete()


def _raw(sql: str, params=()) -> None:
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute(sql, params)


def test_the_database_refuses_every_change_to_issued_documents_whatever_the_client(boss, clock):
    platform = contracted(boss, clock, commission=None)
    invoices.generate_drafts(PERIOD)
    adjust(boss, clock, draft_of(platform), 500)
    invoice = issued(boss, clock, platform)
    credit(boss, clock, invoice, 5)
    pk = str(invoice.pk)
    refused = [
        ("UPDATE finance_invoice SET total_minor = 1 WHERE id = %s", [pk]),
        ("UPDATE finance_invoice SET snapshot = 'x' WHERE id = %s", [pk]),
        ("UPDATE finance_invoice SET number = 'INV-2027-0009' WHERE id = %s", [pk]),
        ("UPDATE finance_invoice SET status = 'draft' WHERE id = %s", [pk]),
        ("DELETE FROM finance_invoice WHERE id = %s", [pk]),
        ("TRUNCATE finance_invoice CASCADE", []),
        ("UPDATE finance_invoiceline SET amount_minor = 1 WHERE invoice_id = %s", [pk]),
        ("DELETE FROM finance_invoiceline WHERE invoice_id = %s", [pk]),
        (
            "INSERT INTO finance_invoiceline (id, created_at, updated_at, invoice_id, position, kind, description, "
            "amount_minor, basis) VALUES (gen_random_uuid(), now(), now(), %s, 9, 'base_fee', 'x', 1, '{}')",
            [pk],
        ),
        ("TRUNCATE finance_invoiceline CASCADE", []),  # CASCADE: a billed order references it
        ("UPDATE finance_creditnote SET amount_minor = 1", []),
        ("DELETE FROM finance_creditnote", []),
        ("TRUNCATE finance_creditnote CASCADE", []),  # CASCADE: a send record (PR F9) references it
        ("UPDATE finance_adjustment SET amount_minor = 1", []),
        ("UPDATE finance_adjustment SET invoice_id = NULL", []),
        ("DELETE FROM finance_adjustment", []),
        ("TRUNCATE finance_adjustment CASCADE", []),
        ("UPDATE finance_documentcounter SET last = last + 2", []),
        ("UPDATE finance_documentcounter SET last = last - 1", []),
        ("DELETE FROM finance_documentcounter", []),
        ("TRUNCATE finance_documentcounter", []),
    ]
    for sql, params in refused:
        with pytest.raises(DatabaseError, match=r"never|kept|only moves|stays on it"):
            _raw(sql, params)
    assert draft_of(platform).snapshot_sha256 in (invoice.snapshot_sha256,)


def test_the_database_allows_only_the_status_moves(boss, clock):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    pk = str(invoice.pk)
    _raw("UPDATE finance_invoice SET status = 'overdue', version = version + 1 WHERE id = %s", [pk])
    with pytest.raises(DatabaseError, match="never changes"):
        _raw("UPDATE finance_invoice SET status = 'issued' WHERE id = %s", [pk])
    _raw(
        "UPDATE finance_invoice SET status = 'void', voided_at = now(), void_reason = 'x' WHERE id = %s",
        [pk],
    )
    with pytest.raises(DatabaseError, match="void invoice never changes"):
        _raw("UPDATE finance_invoice SET void_reason = 'y' WHERE id = %s", [pk])


def test_a_draft_and_its_lines_may_change(boss, clock):
    platform = contracted(boss, clock, commission=None)
    invoices.generate_drafts(PERIOD)
    pk = str(draft_of(platform).pk)
    _raw("UPDATE finance_invoiceline SET description = 'x' WHERE invoice_id = %s", [pk])
    _raw("DELETE FROM finance_invoiceline WHERE invoice_id = %s", [pk])
    _raw("DELETE FROM finance_invoice WHERE id = %s", [pk])
    assert not Invoice.objects.exists()  # guard: unscoped-ok: test


# --- finance_verify_invoices ------------------------------------------------------------------------------------------


def test_finance_verify_invoices_passes_and_catches_a_tampered_snapshot(boss, clock, capsys):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    credit(boss, clock, invoice, 5)
    call_command("finance_verify_invoices")
    assert "OK: 2 issued document(s) checked, 0 failed" in capsys.readouterr().out
    tampered = invoice.snapshot.replace(f'"total_minor":{BASE_FEE}', '"total_minor":1')
    assert tampered != invoice.snapshot
    with connection.cursor() as cursor:  # what someone with database access could do: past the trigger
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("ALTER TABLE finance_invoice DISABLE TRIGGER finance_invoice_frozen")
        cursor.execute("UPDATE finance_invoice SET snapshot = %s WHERE id = %s", [tampered, str(invoice.pk)])
        cursor.execute("ALTER TABLE finance_invoice ENABLE TRIGGER finance_invoice_frozen")
    with pytest.raises(CommandError, match="1 failed"):
        call_command("finance_verify_invoices")
    err = capsys.readouterr().err
    assert "FAILED invoice INV-2027-0001: the snapshot does not match its SHA-256" in err
    assert str(BASE_FEE) not in err


def test_finance_verify_invoices_catches_a_rehashed_snapshot(boss, clock, capsys):
    """Changing the snapshot and its hash together does not help: the audit log holds the issued hash."""
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    tampered = invoice.snapshot.replace(f'"total_minor":{BASE_FEE}', '"total_minor":1')
    digest = hashlib.sha256(tampered.encode()).hexdigest()
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("ALTER TABLE finance_invoice DISABLE TRIGGER finance_invoice_frozen")
        cursor.execute(
            "UPDATE finance_invoice SET snapshot = %s, snapshot_sha256 = %s WHERE id = %s",
            [tampered, digest, str(invoice.pk)],
        )
        cursor.execute("ALTER TABLE finance_invoice ENABLE TRIGGER finance_invoice_frozen")
    with pytest.raises(CommandError):
        call_command("finance_verify_invoices")
    assert "no matching finance.invoice_issued event" in capsys.readouterr().err


# --- overdue ----------------------------------------------------------------------------------------------------------


def test_the_sweep_marks_overdue_from_the_day_after_the_due_date(boss, clock, today):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    assert invoice.due_on == date(2027, 2, 17)
    today["day"] = date(2027, 2, 17)
    assert invoices.sweep_overdue(today["day"]) == 0 and read(boss, invoice)["days_overdue"] == 0
    today["day"] = date(2027, 2, 18)
    assert read(boss, invoice)["days_overdue"] == 1
    assert invoices.sweep_overdue(today["day"]) == 1
    assert invoices.sweep_overdue(today["day"]) == 0  # once
    data = read(boss, invoice)
    assert data["status"] == "overdue" and data["days_overdue"] == 1
    (event,) = events("finance.invoice_overdue")
    assert event.details == {
        "invoice_id": str(invoice.pk),
        "client_id": str(platform.client.pk),
        "number": "INV-2027-0001",
    }
    today["day"] = date(2027, 3, 19)
    assert read(boss, invoice)["days_overdue"] == 30
    void(boss, clock, invoice)
    assert read(boss, invoice)["days_overdue"] == 0  # a void invoice is never overdue


def test_the_beat_tasks_run(boss, clock, today):
    from finance import tasks

    platform = contracted(boss, clock, commission=None)
    tasks.generate_invoice_drafts()
    assert draft_of(platform).status == "draft"
    issue(boss, clock, draft_of(platform))
    today["day"] = date(2027, 3, 1)
    tasks.sweep_overdue_invoices()
    assert draft_of(platform).status == "overdue"


def test_beat_schedules_the_drafts_on_the_third_and_the_sweep_daily(settings):
    drafts = settings.CELERY_BEAT_SCHEDULE["finance-invoice-drafts"]
    assert drafts["task"] == "finance.tasks.generate_invoice_drafts"
    schedule = drafts["schedule"]
    assert schedule.day_of_month == {3} and schedule.hour == {6} and schedule.minute == {0}
    sweep = settings.CELERY_BEAT_SCHEDULE["finance-overdue-invoices"]
    assert sweep["task"] == "finance.tasks.sweep_overdue_invoices" and len(sweep["schedule"].day_of_month) == 31


# --- who reads and writes what ----------------------------------------------------------------------------------------


def every_permission_but(*excluded: str) -> dict:
    return {p.key: p.widest for p in catalog.permissions() if p.key not in excluded}


def test_every_new_endpoint_refuses_a_user_without_finance_view_whatever_else_they_hold(boss, clock):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    outsider = sign_in(clock, "everything.else@example.test", every_permission_but("finance.view", "finance.manage"))
    for url in (INVOICES, path(invoice.pk), "/api/finance/settings/"):
        assert outsider.get(url).status_code == 403, url
    writes = [
        ("post", INVOICES, {"client": str(platform.client.pk), "period": "2027-01"}, "finance.invoice_drafted"),
        ("post", path(invoice.pk, "rebuild"), {"version": 1}, "finance.invoice_drafted"),
        ("post", path(invoice.pk, "adjustments"), {"amount_minor": 1, "reason": "x"}, "finance.adjustment_added"),
        ("post", path(invoice.pk, "issue"), {"version": 1}, "finance.invoice_issued"),
        ("post", path(invoice.pk, "void"), {"surprise": 1}, "finance.invoice_voided"),
        ("post", path(invoice.pk, "credit-notes"), {}, "finance.credit_note_issued"),
        ("patch", "/api/finance/settings/", {"payment_terms_days": 3}, "finance.settings_changed"),
    ]
    for method, url, body, action in writes:
        outsider.step_up(clock, PURPOSE)
        response = outsider.send(method, url, body)
        assert response.status_code == 403 and response.json()["code"] == "permission_denied", url
        refused = [e for e in events(action) if e.outcome == "refused" and e.actor_id == outsider.user.pk]
        assert refused, action


def test_a_finance_reader_reads_but_never_writes(boss, clock, viewer):
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    listed = viewer.get(INVOICES).json()["results"]
    assert [row["number"] for row in listed] == ["INV-2027-0001"]
    for url, body in (
        (path(invoice.pk, "void"), {"version": 1, "reason": "x", "reason_code": "other"}),
        (path(invoice.pk, "credit-notes"), {"version": 1, "amount_minor": 1, "reason": "x"}),
    ):
        viewer.step_up(clock, PURPOSE)
        assert viewer.send("post", url, body).status_code == 403
    assert draft_of(platform).status == "issued"


def test_the_commission_and_the_totals_that_reveal_it_need_business_metrics_too(boss, clock, viewer):
    platform = contracted(boss, clock)
    report(platform)
    invoice = issued(boss, clock, platform)
    plain = read(viewer, invoice)
    assert plain["commission"] == "hidden" and plain["total_minor"] is None and plain["subtotal_minor"] is None
    assert plain["snapshot"] is None
    (hidden,) = [line for line in plain["lines"] if line["kind"] == "commission"]
    assert hidden["amount_minor"] is None and hidden["basis"] is None
    (base,) = [line for line in plain["lines"] if line["kind"] == "base_fee"]
    assert base["amount_minor"] == BASE_FEE
    assert viewer.get(INVOICES).json()["results"][0]["total_minor"] is None
    full = read(boss, invoice)
    assert full["commission"] == "shown" and full["total_minor"] == BASE_FEE + 98_765 and full["snapshot"]
    without = contracted(boss, clock, commission=None)
    assert read(viewer, issued(boss, clock, without))["total_minor"] == BASE_FEE  # nothing to hide


@pytest.fixture
def clerk(db, clock):
    """finance.manage WITHOUT the client's business numbers: a commission line and the totals are hidden from it."""
    return sign_in(clock, "finance.clerk@example.test", {"finance.manage": "all", "finance.view": "all"})


def test_a_hidden_total_cannot_be_probed_through_a_credit_note_or_issuing(boss, clock, clerk):
    """Review of F5a: credit_exceeds_total and negative_total compare against the total, so they came before the
    step-up and answered 409 or 403 by amount: a binary search revealed the hidden total, so the commission and the
    client's sales. Issuing or crediting an invoice with a commission line now needs clients.business_metrics,
    checked first, whatever the amount and with no step-up taken."""
    platform = contracted(boss, clock)
    report(platform)
    invoice = issued(boss, clock, platform)
    version = Invoice.objects.get(pk=invoice.pk).version  # guard: unscoped-ok: test
    for amount in (1, BASE_FEE + 98_765, BASE_FEE + 98_766, 10**9):
        body = {"version": version, "amount_minor": amount, "reason": "Goodwill"}
        response = clerk.send("post", path(invoice.pk, "credit-notes"), body)
        assert (response.status_code, response.json()["code"]) == (403, "business_numbers_hidden"), amount
    clerk.step_up(clock, PURPOSE)
    response = clerk.send(
        "post", path(invoice.pk, "credit-notes"), {"version": version, "amount_minor": 1, "reason": "x"}
    )
    assert response.json()["code"] == "business_numbers_hidden"
    assert not CreditNote.objects.exists()  # guard: unscoped-ok: test
    second = contracted(boss, clock)
    report(second)
    invoices.generate_drafts(PERIOD)
    draft = draft_of(second)
    response = clerk.send("post", path(draft.pk, "issue"), {"version": draft.version})
    assert (response.status_code, response.json()["code"]) == (403, "business_numbers_hidden")
    assert draft_of(second).status == "draft"


def test_a_credit_notes_amount_is_hidden_where_the_total_is(boss, clock, clerk):
    platform = contracted(boss, clock)
    report(platform)
    invoice = issued(boss, clock, platform)
    assert credit(boss, clock, invoice, BASE_FEE + 98_765).status_code == 201  # a full credit note: the total
    (note,) = read(clerk, invoice)["credit_notes"]
    assert note["amount_minor"] is None and note["number"] == "CN-2027-0001"
    assert read(boss, invoice)["credit_notes"][0]["amount_minor"] == BASE_FEE + 98_765


def test_without_a_commission_line_a_finance_manager_issues_and_credits_as_before(boss, clock, clerk):
    platform = contracted(boss, clock, commission=None)
    invoices.generate_drafts(PERIOD)
    assert issue(clerk, clock, draft_of(platform)).status_code == 200
    invoice = draft_of(platform)
    over = credit(clerk, clock, invoice, BASE_FEE + 1)
    assert over.status_code == 409 and over.json()["code"] == "credit_exceeds_total"  # nothing is hidden here
    response = credit(clerk, clock, invoice, 5)
    assert response.status_code == 201 and response.json()["credit_notes"][0]["amount_minor"] == 5


def test_lists_filter_by_client_period_and_status(boss, clock):
    first = contracted(boss, clock, commission=None)
    second = contracted(boss, clock, commission=None)
    issued(boss, clock, first)
    assert len(boss.get(INVOICES).json()["results"]) == 2
    assert [r["client"]["id"] for r in boss.get(f"{INVOICES}?client={second.client.pk}").json()["results"]] == [
        str(second.client.pk)
    ]
    assert len(boss.get(f"{INVOICES}?status=issued").json()["results"]) == 1
    assert len(boss.get(f"{INVOICES}?period=2027-01").json()["results"]) == 2
    assert boss.get(f"{INVOICES}?period=2027-1").status_code == 400
    assert boss.get(f"{INVOICES}?status=paid").status_code == 400
    assert boss.get(f"{INVOICES}?client=nope").status_code == 400
    assert boss.get(path("00000000-0000-4000-8000-000000000000")).status_code == 404


def test_no_audit_event_of_an_invoice_carries_an_amount_or_free_text(boss, clock):
    platform = contracted(boss, clock)
    report(platform)
    invoices.generate_drafts(PERIOD)
    adjust(boss, clock, draft_of(platform), 4_321, "Secret words")
    invoice = issued(boss, clock, platform)
    credit(boss, clock, invoice, 1_234, "Other words")
    for action in ACTIONS[:5]:
        for event in events(action):
            assert no_amount_in(event.details, BASE_FEE, 98_765, 4_321, 1_234, SALES), (action, event.details)
            assert "words" not in json.dumps(event.details)
    assert {e.action for action in ACTIONS for e in events(action)} == set(ACTIONS) - {
        "finance.invoice_voided",
        "finance.invoice_overdue",
    }


def test_there_is_no_paid_status_yet():
    """Payments carry no invoice link (PR F4): nothing can say an invoice is paid, so no status claims it."""
    assert "paid" not in Invoice.Status.values


def test_a_stale_write_names_the_current_version(boss, clock):
    platform = contracted(boss, clock, commission=None)
    invoices.generate_drafts(PERIOD)
    draft = draft_of(platform)
    boss.step_up(clock, PURPOSE)
    response = boss.send("post", path(draft.pk, "rebuild"), {"version": draft.version + 1})
    assert response.status_code == 409 and response.json()["code"] == "stale_version"
    missing = boss.send("post", path(draft.pk, "rebuild"), {})
    assert missing.status_code == 428


def test_the_snapshot_is_stable_text(boss, clock):
    """``finance_verify_invoices`` re-hashes the exact text: it is stored as text, not as re-serialised JSON."""
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    fresh = Invoice.objects.get(pk=invoice.pk)  # guard: unscoped-ok: test
    assert fresh.snapshot == invoice.snapshot and isinstance(fresh.snapshot, str)
    assert datetime.fromisoformat(json.loads(fresh.snapshot)["issued_on"]).date() == TODAY
