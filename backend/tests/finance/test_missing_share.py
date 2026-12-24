"""An invoice never goes out without revenue share in silence (design/finance.md §3.3): a person names every reason the
draft gives. Made-up numbers in ``XXX``; January 2027."""

from __future__ import annotations

from datetime import date

import pytest
from django.utils import timezone

from finance import commission, finance_settings, invoices
from finance.models import CommissionTerms, ContractVersion, Invoice
from monitoring.models import BusinessDay

from . import test_invoices as kit
from .conftest import add_version, events, terms
from .test_invoices import BASE_FEE, PERIOD, PURPOSE, contracted, draft_of, lines, path, report

boss = kit.boss
today = kit.today

pytestmark = pytest.mark.django_db

PERCENT = terms(model="percent", minimum_minor=None)
BAND = {"model": "student_band", "base": "paid_orders", "currency": "XXX", "rate_bp": None}
BANDS = {**BAND, "bands": [{"from_students": 1, "rate_bp": 777}]}
OTHER = [{"day": "2027-01-03", "currency": "XTS", "method": "INSTAPAY", "paid_count": 1, "paid_minor": 5}]


def post(actor, clock, draft, confirmed=None):
    actor.step_up(clock, PURPOSE)
    body = {"version": Invoice.objects.get(pk=draft.pk).version}  # guard: unscoped-ok: test
    if confirmed is not None:
        body["confirm_missing_commission"] = confirmed
    return actor.send("post", path(draft.pk, "issue"), body)


def drafted(boss, clock, reason: str):
    """A January draft that gives ``reason``."""
    given = {
        "rate_not_set": {**PERCENT, "rate_bp": None},
        "student_count_source_not_chosen": BANDS,
        "student_count_missing": BANDS,
        "negotiated_band_without_rate": {**BAND, "bands": [{"from_students": 1, "rate_bp": None}]},
        "report_missing": terms(),  # a hybrid: its minimum is not billed either
        "currency_differs": PERCENT,
        "no_terms": None,
        "model_retired": None,
    }[reason]
    platform = contracted(boss, clock, commission=given)
    if reason in ("student_count_missing", "negotiated_band_without_rate"):
        row = finance_settings.current()
        row.student_count_source = "students_total"
        row.save()
    if reason in ("negotiated_band_without_rate",):
        BusinessDay.objects.create(  # guard: unscoped-ok: test
            client=platform.client,
            day=date(2027, 1, 31),
            server=platform.server,
            sampled_at=timezone.now(),
            students_total=5,
        )
    if reason in ("model_retired",):
        # guard: unscoped-ok: test (a row as F1 stored it)
        version = ContractVersion.objects.get(contract__client=platform.client)
        CommissionTerms.objects.create(  # guard: unscoped-ok: test
            contract_version=version, model="tiered", base="paid_orders", currency="XXX", created_by=boss.user
        )
    if reason in ("currency_differs",):
        report(platform, days=OTHER, currencies=[{"currency": "XTS", "exponent": 2}])
    elif reason not in ("report_missing",):
        report(platform)
    invoices.generate_drafts(PERIOD)
    draft = draft_of(platform)
    assert draft.commission_notes == [reason]
    return draft


def test_every_reason_is_asked_about_but_a_contract_without_terms():
    assert frozenset(commission.REASONS) - commission.TO_CONFIRM == {"no_terms"}


@pytest.mark.parametrize(
    "reason",
    [
        "report_missing",
        "rate_not_set",
        "student_count_source_not_chosen",
        "student_count_missing",
        "negotiated_band_without_rate",
        "currency_differs",
        "model_retired",
    ],
)
def test_a_missing_share_is_issued_only_with_its_reason_named(boss, clock, reason):
    draft = drafted(boss, clock, reason)
    other = "rate_not_set" if reason not in ("rate_not_set",) else "report_missing"
    for confirmed in (None, [], other, [other]):
        refused = post(boss, clock, draft, confirmed)
        assert refused.status_code == 409 and refused.json()["code"] == reason
        assert refused.json()["missing_commission"] == [reason]
    assert draft_of_id(draft).status == "draft"

    done = post(boss, clock, draft, reason)  # one code as a plain string

    assert done.status_code == 200, done.content
    assert lines(draft) == [("base_fee", BASE_FEE)]
    assert events("finance.invoice_issued")[-1].details["confirmed_missing"] == [reason]


def draft_of_id(draft) -> Invoice:
    return Invoice.objects.get(pk=draft.pk)  # guard: unscoped-ok: test


def test_a_contract_without_terms_is_not_asked(boss, clock):
    draft = drafted(boss, clock, "no_terms")
    assert post(boss, clock, draft).status_code == 200
    assert "confirmed_missing" not in events("finance.invoice_issued")[-1].details


def test_a_draft_with_its_share_is_not_asked(boss, clock):
    platform = contracted(boss, clock)
    report(platform)
    invoices.generate_drafts(PERIOD)
    assert post(boss, clock, draft_of(platform)).status_code == 200
    assert "confirmed_missing" not in events("finance.invoice_issued")[-1].details


def test_several_reasons_are_all_named(boss, clock):
    platform = contracted(boss, clock, commission=PERCENT)
    contract = boss.get(f"/api/finance/contracts/?client={platform.client.pk}").json()["results"][0]
    second = {**PERCENT, "rate_bp": None}
    assert add_version(boss, clock, contract, starts_on="2027-01-16", commission_terms=second).status_code == 200
    invoices.generate_drafts(PERIOD)
    draft = draft_of(platform)
    both = ["rate_not_set", "report_missing"]
    assert draft.commission_notes == both

    for confirmed, first in ((None, "rate_not_set"), ("rate_not_set", "report_missing"), (both[1:], "rate_not_set")):
        refused = post(boss, clock, draft, confirmed)
        assert refused.status_code == 409 and refused.json()["code"] == first
        assert refused.json()["missing_commission"] == both
    assert post(boss, clock, draft, both[::-1]).status_code == 200
    assert events("finance.invoice_issued")[-1].details["confirmed_missing"] == both


@pytest.mark.parametrize("bad", ["no_terms", "anything", ["report_missing", "x"], 5, {"a": 1}, [["report_missing"]]])
def test_only_known_reasons_are_taken(boss, clock, bad):
    draft = drafted(boss, clock, "report_missing")
    answer = post(boss, clock, draft, bad)
    assert answer.status_code == 400 and "confirm_missing_commission" in answer.json()["fields"]
