"""The finance Settings (design/finance.md §11.2; PR F5a): one row; the default commission terms start empty and are
copied into a new contract version on request; changes need finance.manage, a fresh step-up and the version, and are
audited with field names only. Made-up numbers in ``XXX``."""

from __future__ import annotations

import re

import pytest
from django.db import connection

from accounts.services import STEP_UP_PURPOSES
from finance import finance_settings
from finance.models import CommissionTerms, ContractVersion, FinanceSettings

from .conftest import CONTRACTS, add_version, contract_path, create, events, first_version, make_client, sign_in

pytestmark = pytest.mark.django_db

URL = "/api/finance/settings/"
PURPOSE = "finance.settings"
BANDS = [{"from_students": 1, "rate_bp": 777}, {"from_students": 10_000, "rate_bp": None}]


def _has_value(text: str, value: str) -> bool:
    """The value as a whole token: a timestamp's microseconds or a random id may contain these digits by chance."""
    return re.search(rf"(?<![0-9A-Za-z-]){re.escape(value)}(?![0-9A-Za-z-])", text) is not None


DEFAULT = {"model": "student_band", "rate_bp": None, "minimum_minor": 12_345, "bands": BANDS, "currency": "XXX"}


def patch(actor, clock, body: dict, *, step_up: bool = True):
    if step_up:
        actor.step_up(clock, PURPOSE)
    version = finance_settings.current().version
    return actor.send("patch", URL, {"version": version, **body})


def test_the_purpose_is_registered():
    assert PURPOSE in STEP_UP_PURPOSES


def test_the_settings_start_empty_but_the_two_day_counts(viewer):
    response = viewer.get(URL)
    assert response.status_code == 200, response.content
    data = response.json()
    assert data["commission_terms"] is None and data["student_count_source"] is None
    assert data["payment_terms_days"] == 14 and data["overdue_proposal_days"] == 30 and data["version"] == 1
    assert FinanceSettings.objects.count() == 1  # guard: unscoped-ok: test
    viewer.get(URL)
    assert FinanceSettings.objects.count() == 1  # guard: unscoped-ok: test (one row, ever)


def test_no_commission_default_lives_in_the_model_or_the_database():
    numbers = ("commission_model", "commission_rate_bp", "commission_minimum_minor", "commission_bands")
    for name in (*numbers, "commission_currency", "student_count_source"):
        field = FinanceSettings._meta.get_field(name)
        assert not field.has_default() and field.null, name
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT column_name, column_default FROM information_schema.columns WHERE table_name = %s",
            ["finance_financesettings"],
        )
        defaults = dict(cursor.fetchall())
    assert all(defaults[name] is None for name in numbers)


def test_the_manager_changes_them_with_a_fresh_step_up_and_the_audit_names_fields_only(manager, clock):
    body = {"commission_terms": DEFAULT, "student_count_source": "active_30d", "payment_terms_days": 21}
    refused = patch(manager, clock, body, step_up=False)
    assert refused.status_code == 403 and refused.json()["code"] == "step_up_required"
    assert refused.json()["purpose"] == PURPOSE
    response = patch(manager, clock, body)
    assert response.status_code == 200, response.content
    data = response.json()
    assert data["commission_terms"] == DEFAULT and data["student_count_source"] == "active_30d"
    assert data["payment_terms_days"] == 21 and data["overdue_proposal_days"] == 30 and data["version"] == 2
    (event,) = [e for e in events("finance.settings_changed") if e.outcome == "success"]
    assert event.details == {
        "fields": [
            "commission_bands",
            "commission_currency",
            "commission_minimum_minor",
            "commission_model",
            "payment_terms_days",
            "student_count_source",
        ]
    }
    assert not any(_has_value(str(event.details), str(n)) for n in (12_345, 777, 10_000, "XXX", 21))
    again = manager.send("patch", URL, {"version": 2, "payment_terms_days": 7})
    assert again.status_code == 403 and again.json()["code"] == "step_up_required"  # the proof was used once


def test_clearing_the_default_terms(manager, clock):
    patch(manager, clock, {"commission_terms": DEFAULT})
    response = patch(manager, clock, {"commission_terms": None})
    assert response.status_code == 200 and response.json()["commission_terms"] is None
    row = finance_settings.current()
    assert row.commission_bands is None and row.commission_minimum_minor is None and row.commission_currency is None


def test_a_change_that_changes_nothing_spends_no_step_up(manager, clock):
    response = patch(manager, clock, {"payment_terms_days": 14}, step_up=False)
    assert response.status_code == 200 and response.json()["version"] == 1
    assert events("finance.settings_changed") == []


def test_the_version_is_required_and_checked(manager, clock):
    manager.step_up(clock, PURPOSE)
    missing = manager.send("patch", URL, {"payment_terms_days": 20})
    assert missing.status_code == 428 and missing.json()["code"] == "version_required"
    stale = manager.send("patch", URL, {"version": 9, "payment_terms_days": 20})
    assert stale.status_code == 409 and stale.json()["code"] == "stale_version"
    assert finance_settings.current().payment_terms_days == 14


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"commission_terms": {**DEFAULT, "model": "tiered", "bands": None}}, "commission_model_retired"),
        ({"commission_terms": {**DEFAULT, "model": "percent"}}, "bands_not_student_band"),
        ({"commission_terms": {**DEFAULT, "bands": [{"from_students": 2, "rate_bp": 1}]}}, "invalid_bands"),
        (
            {
                "commission_terms": {
                    **DEFAULT,
                    "bands": [{"from_students": 1, "rate_bp": 1}, {"from_students": 1, "rate_bp": 2}],
                }
            },
            "invalid_bands",
        ),
        (
            {"commission_terms": {**DEFAULT, "bands": [{"from_students": n, "rate_bp": 1} for n in range(1, 12)]}},
            "invalid_bands",
        ),
        ({"commission_terms": {**DEFAULT, "bands": [{"from_students": 1, "rate_bp": 10_001}]}}, "invalid_bands"),
        ({"commission_terms": {**DEFAULT, "bands": [{"from_students": 1, "rate_bp": 1.5}]}}, "invalid_bands"),
        ({"commission_terms": {**DEFAULT, "bands": [{"from_students": 1}]}}, "invalid_bands"),
    ],
)
def test_the_default_terms_are_checked(manager, clock, body, code):
    response = patch(manager, clock, body)
    assert response.status_code == 400 and response.json()["code"] in (code,), response.content
    assert finance_settings.current().version == 1


@pytest.mark.parametrize(
    "body",
    [
        {"payment_terms_days": 0},
        {"payment_terms_days": 366},
        {"overdue_proposal_days": 0},
        {"overdue_proposal_days": 366},
        {"payment_terms_days": "14"},
        {"student_count_source": "everyone"},
        {"commission_terms": {**DEFAULT, "rate_bp": 7.5}},
        {"commission_terms": {**DEFAULT, "surprise": 1}},
        {"surprise": 1},
    ],
)
def test_inputs_are_closed_and_bounded(manager, clock, body):
    response = patch(manager, clock, body)
    assert response.status_code == 400, response.content
    assert finance_settings.current().version == 1


def test_the_day_counts_take_their_bounds(manager, clock):
    assert patch(manager, clock, {"payment_terms_days": 1, "overdue_proposal_days": 365}).status_code == 200
    row = finance_settings.current()
    assert (row.payment_terms_days, row.overdue_proposal_days) == (1, 365)


def test_only_finance_manage_changes_them_checked_first_and_audited(clock, viewer):
    response = viewer.send("patch", URL, {"surprise": 1})  # would be a 400: the permission answers first
    assert response.status_code == 403 and response.json()["code"] == "permission_denied"
    (event,) = events("finance.settings_changed")
    assert event.outcome == "refused" and event.details == {"refusal": "permission_denied"}


def test_nobody_without_a_finance_permission_reads_them(clock):
    other = sign_in(clock, "ops@example.test", {"clients.business_metrics": "all", "servers.costs": "all"})
    assert other.get(URL).status_code == 403


# --- a contract version from the Settings' default (design/finance.md §11.1) -----------------------------------------


def _terms_of(contract_id, version: int) -> CommissionTerms:
    # guard: unscoped-ok: test
    row = ContractVersion.objects.get(contract_id=contract_id, version=version)
    return CommissionTerms.objects.get(contract_version=row)  # guard: unscoped-ok: test


def test_a_new_version_copies_the_default_and_a_later_change_never_reaches_it(manager, clock):
    patch(manager, clock, {"commission_terms": DEFAULT})
    manager.step_up(clock, "finance.contract")
    body = {
        "client": str(make_client().pk),
        "number": "C-1",
        "first_version": first_version(),
        "commission_from_settings": True,
    }
    response = manager.send("post", CONTRACTS, body)
    assert response.status_code == 201, response.content
    stored = response.json()["versions"][0]["commission_terms"]
    assert stored["model"] == "student_band" and stored["bands"] == BANDS and stored["minimum_minor"] == 12_345
    assert stored["base"] == "paid_orders" and stored["currency"] == "XXX"
    assert events("finance.commission_terms_set")[-1].details["from_settings"] is True

    patch(manager, clock, {"commission_terms": {**DEFAULT, "minimum_minor": 1}})
    assert _terms_of(response.json()["id"], 1).minimum_minor == 12_345  # copied: the version keeps its own
    contract = manager.get(contract_path(response.json()["id"])).json()
    added = add_version(manager, clock, contract, commission_from_settings=True)
    assert added.status_code == 200, added.content
    assert _terms_of(contract["id"], 2).minimum_minor == 1


def test_an_explicit_body_overrides_the_default(manager, clock):
    patch(manager, clock, {"commission_terms": DEFAULT})
    explicit = {"model": "percent", "rate_bp": 222, "base": "paid_orders", "currency": "XXX"}
    manager.step_up(clock, "finance.contract")
    body = {
        "client": str(make_client().pk),
        "number": "C-1",
        "first_version": first_version(),
        "commission_terms": explicit,
        "commission_from_settings": True,
    }
    response = manager.send("post", CONTRACTS, body)
    stored = response.json()["versions"][0]["commission_terms"]
    assert stored["model"] == "percent" and stored["rate_bp"] == 222 and stored["bands"] is None
    assert events("finance.commission_terms_set")[-1].details["from_settings"] is False


def test_the_default_currency_when_empty_is_the_versions(manager, clock):
    patch(manager, clock, {"commission_terms": {"model": "flat", "minimum_minor": 5}})
    contract = create(manager, clock, make_client(), version=first_version(currency="XXY"))
    added = add_version(manager, clock, contract, currency="XXY", commission_from_settings=True)
    assert added.status_code == 200, added.content
    assert _terms_of(contract["id"], 2).currency == "XXY"


def test_without_a_default_there_is_nothing_to_copy(manager, clock):
    manager.step_up(clock, "finance.contract")
    body = {
        "client": str(make_client().pk),
        "number": "C-1",
        "first_version": first_version(),
        "commission_from_settings": True,
    }
    response = manager.send("post", CONTRACTS, body)
    assert response.status_code == 409 and response.json()["code"] == "no_default_terms"
    again = manager.send("post", CONTRACTS, {**body, "commission_from_settings": False})
    assert again.status_code == 201  # the refusal kept the step-up proof


def test_the_copy_flag_is_a_json_boolean(manager, clock):
    manager.step_up(clock, "finance.contract")
    body = {
        "client": str(make_client().pk),
        "number": "C-1",
        "first_version": first_version(),
        "commission_from_settings": "yes",
    }
    response = manager.send("post", CONTRACTS, body)
    assert response.status_code == 400 and "commission_from_settings" in response.json()["fields"]


@pytest.mark.parametrize(
    ("commission", "code"),
    [
        ({"model": "student_band", "bands": [{"from_students": 0, "rate_bp": 1}]}, "invalid_bands"),
        ({"model": "percent", "rate_bp": 1, "bands": BANDS}, "bands_not_student_band"),
        ({"model": "tiered", "tiers": [{"from_minor": 0, "rate_bp": 1}]}, "commission_model_retired"),
    ],
)
def test_contract_terms_bands_are_checked_too(manager, clock, commission, code):
    manager.step_up(clock, "finance.contract")
    body = {
        "client": str(make_client().pk),
        "number": "C-1",
        "first_version": first_version(),
        "commission_terms": {**commission, "base": "paid_orders", "currency": "XXX"},
    }
    response = manager.send("post", CONTRACTS, body)
    assert response.status_code == 400 and response.json()["code"] in (code,), response.content


def test_student_band_terms_are_stored_with_their_bands(manager, clock):
    given = {"model": "student_band", "bands": BANDS, "rate_bp": 111, "base": "paid_orders", "currency": "XXX"}
    contract = create(manager, clock, make_client(), commission=given)
    stored = contract["versions"][0]["commission_terms"]
    assert stored["bands"] == BANDS and stored["rate_bp"] == 111 and stored["has_rate"] is True


# --- the default terms' numbers come only with clients.business_metrics too (Supervisor, 16 Dec 00:05) --------------

NUMBERS = ("rate_bp", "tiers", "bands", "minimum_minor", "cap_minor")


@pytest.mark.parametrize("perms", [{"finance.view": "all"}, {"finance.manage": "all"}])
def test_without_business_metrics_the_default_numbers_are_left_out(manager, clock, perms):
    patch(manager, clock, {"commission_terms": DEFAULT})
    reader = sign_in(clock, "settings.hidden@example.test", perms)
    response = reader.get(URL)
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["commission"] == "hidden"
    assert body["commission_terms"] == {"model": "student_band", "currency": "XXX"}
    text = response.content.decode()
    for key in NUMBERS:
        assert f'"{key}"' not in text
    for value in ("12345", "777", "10000"):
        assert not _has_value(text, value)


def test_with_business_metrics_the_default_numbers_are_there(manager, clock):
    patch(manager, clock, {"commission_terms": DEFAULT})
    body = manager.get(URL).json()
    assert body["commission"] == "shown" and body["commission_terms"] == DEFAULT
    reader = sign_in(clock, "settings.sales@example.test", {"finance.view": "all", "clients.business_metrics": "all"})
    assert reader.get(URL).json()["commission_terms"] == DEFAULT


def test_a_writer_without_business_metrics_cannot_change_the_default_terms(manager, clock):
    patch(manager, clock, {"commission_terms": DEFAULT})
    writer = sign_in(clock, "settings.writer@example.test", {"finance.manage": "all"})
    for terms in (None, {"model": "student_band", "currency": "XXX"}, DEFAULT):
        writer.step_up(clock, PURPOSE)
        response = writer.send("patch", URL, {"version": finance_settings.current().version, "commission_terms": terms})
        assert response.status_code == 403 and response.json()["code"] == "permission_denied", response.content
    row = finance_settings.current()
    assert row.version == 2 and row.commission_minimum_minor == 12_345 and row.commission_bands == BANDS
    assert any(e.outcome == "refused" for e in events("finance.settings_changed"))


def test_that_writer_still_saves_the_rest_and_the_answer_hides_the_numbers(manager, clock):
    patch(manager, clock, {"commission_terms": DEFAULT})
    writer = sign_in(clock, "settings.writer@example.test", {"finance.manage": "all"})
    writer.step_up(clock, PURPOSE)
    response = writer.send("patch", URL, {"version": finance_settings.current().version, "payment_terms_days": 21})
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["commission"] == "hidden" and body["commission_terms"] == {"model": "student_band", "currency": "XXX"}
    assert body["payment_terms_days"] == 21
    row = finance_settings.current()
    assert (
        row.commission_minimum_minor == 12_345
        and row.commission_bands == BANDS
        and row.commission_model == "student_band"
    )


def test_a_new_version_still_copies_the_real_defaults_for_a_writer_without_business_metrics(manager, clock):
    patch(manager, clock, {"commission_terms": DEFAULT})
    writer = sign_in(clock, "settings.writer@example.test", {"finance.manage": "all"})
    writer.step_up(clock, "finance.contract")
    body = {
        "client": str(make_client().pk),
        "number": "C-9",
        "first_version": first_version(),
        "commission_from_settings": True,
    }
    response = writer.send("post", CONTRACTS, body)
    assert response.status_code == 201, response.content
    stored = response.json()["versions"][0]["commission_terms"]
    assert all(key not in stored for key in NUMBERS)  # the answer hides them
    row = _terms_of(response.json()["id"], 1)  # the server copied the real ones
    assert row.model == "student_band" and row.minimum_minor == 12_345 and row.bands == BANDS


def test_malformed_terms_from_a_writer_without_business_metrics_are_an_audited_403_not_a_400(manager, clock):
    patch(manager, clock, {"commission_terms": DEFAULT})
    writer = sign_in(clock, "settings.writer@example.test", {"finance.manage": "all"})
    before = len([e for e in events("finance.settings_changed") if e.outcome == "refused"])
    for terms in ("nonsense", {"model": "no-such-model", "bands": 5}, []):
        response = writer.send("patch", URL, {"version": 2, "commission_terms": terms})
        assert response.status_code == 403 and response.json()["code"] == "permission_denied", response.content
    assert len([e for e in events("finance.settings_changed") if e.outcome == "refused"]) == before + 3


def test_change_rechecks_business_metrics_under_the_lock(manager, clock):
    from django.test import RequestFactory

    from accounts.models import StaffUser
    from finance.exceptions import Forbidden

    patch(manager, clock, {"commission_terms": DEFAULT})
    writer = sign_in(clock, "settings.writer2@example.test", {"finance.manage": "all"})
    user = StaffUser.objects.get(email="settings.writer2@example.test")  # guard: unscoped-ok: test
    with pytest.raises(Forbidden):
        finance_settings.change(
            user, changes={"commission_terms": None}, version=2, request=RequestFactory().patch("/")
        )
    assert finance_settings.current().commission_minimum_minor == 12_345
    assert writer  # the writer holds finance.manage, so only the terms check refused
