"""Contracts and their versions through the API (design/finance.md §1.1, §7; PR F1): the four permissions, reads
through for_user, finance.manage and a fresh step-up for every write, the version rules, the contract's end, the
client's mirrored dates, and audit events that carry no amount."""

from __future__ import annotations

import pytest

from accounts.services import STEP_UP_PURPOSES
from fleet.models import Client
from rbac import catalog as permissions

from .conftest import (
    CONTRACTS,
    PURPOSE,
    add_version,
    contract_path,
    create,
    events,
    first_version,
    make_client,
    sign_in,
    terms,
)

pytestmark = pytest.mark.django_db

FINANCE_EVENTS = (
    "finance.contract_created",
    "finance.contract_version_created",
    "finance.commission_terms_set",
    "finance.contract_ended",
)


def client_row(client) -> Client:
    return Client.objects.get(pk=client.pk)  # guard: unscoped-ok: test


def stored_contracts() -> int:
    from finance.models import Contract

    return Contract.objects.count()  # guard: unscoped-ok: test


# --- the catalog -----------------------------------------------------------------------------------------------------


def test_the_four_permissions_have_the_scopes_and_flags_of_the_note():
    view, manage = permissions.get("finance.view"), permissions.get("finance.manage")
    payment, revenue = permissions.get("finance.record_payment"), permissions.get("finance.revenue")
    assert view.scopes == ("all",) and not view.dangerous and not view.reserved
    assert manage.scopes == ("all",) and manage.dangerous and not manage.reserved
    assert payment.scopes == ("all",) and not payment.dangerous and not payment.reserved  # in use since F4
    assert revenue.scopes == ("all",) and not revenue.dangerous and not revenue.reserved  # in use since F8
    assert PURPOSE in STEP_UP_PURPOSES


def test_the_v0_money_rows_are_not_registered():
    keys = permissions.keys()
    for area in ("contracts.", "subscriptions.", "payments."):
        assert not [key for key in keys if key.startswith(area)]


# --- who may read and write ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "perms",
    [
        {"clients.view": "all"},
        {"clients.manage": "all", "clients.business_metrics": "all"},
        {"audit.view": "all", "servers.costs": "all"},
    ],
)
def test_without_a_finance_permission_nothing_is_read_or_written(clock, perms):
    client = make_client()
    actor = sign_in(clock, "no.finance@example.test", perms)
    assert actor.get(CONTRACTS).status_code == 403
    actor.step_up(clock, PURPOSE)
    response = actor.send(
        "post", CONTRACTS, {"client": str(client.pk), "number": "C-1", "first_version": first_version()}
    )
    assert response.status_code == 403 and response.json()["code"] == "permission_denied"
    assert stored_contracts() == 0
    (refusal,) = events("finance.contract_created")
    assert refusal.outcome == "refused" and refusal.details == {"refusal": "permission_denied"}


def test_finance_view_reads_every_contract_and_writes_nothing(viewer, manager, clock):
    first, second = make_client(), make_client()
    one = create(manager, clock, first)
    create(manager, clock, second)
    listed = viewer.get(CONTRACTS)
    assert listed.status_code == 200 and len(listed.json()["results"]) == 2  # scope all
    only = viewer.get(f"{CONTRACTS}?client={first.pk}").json()["results"]
    assert [c["id"] for c in only] == [one["id"]]
    assert viewer.get(contract_path(one["id"])).json()["number"] == one["number"]
    assert viewer.get(f"{CONTRACTS}?client=not-an-id").status_code == 400

    viewer.step_up(clock, PURPOSE)
    refused = viewer.send("post", contract_path(one["id"], "versions"), {**first_version(starts_on="2026-09-01")})
    assert refused.status_code == 403 and refused.json()["code"] == "permission_denied"
    ended = viewer.send("post", contract_path(one["id"], "end"), {"version": 1, "ends_on": "2026-12-31", "reason": "x"})
    assert ended.status_code == 403 and ended.json()["code"] == "permission_denied"
    assert [e.outcome for e in events("finance.contract_version_created")] == ["success", "success", "refused"]


def test_a_pending_finance_manage_grant_writes_nothing(clock):
    from datetime import timedelta

    from django.utils import timezone

    from tests.accounts.conftest import login, make_user, new_client
    from tests.rbac.conftest import Actor, give, make_role

    user, secret = make_user("waiting@example.test")
    give(user, make_role({"finance.manage": "all"}, effective_at=timezone.now() + timedelta(hours=24)))
    http = new_client()
    login(http, user, secret, clock)
    actor = Actor(http, user, secret, None)
    actor.step_up(clock, PURPOSE)
    response = actor.send(
        "post", CONTRACTS, {"client": str(make_client().pk), "number": "C-1", "first_version": first_version()}
    )
    assert response.status_code == 403 and stored_contracts() == 0


def test_an_owner_holds_finance_without_any_role(owner, clock):
    contract = create(owner, clock, make_client())
    assert owner.get(contract_path(contract["id"])).status_code == 200


# --- create ----------------------------------------------------------------------------------------------------------


def test_create_needs_a_fresh_single_use_step_up_and_is_audited_without_amounts(manager, clock):
    client = make_client()
    body = {
        "client": str(client.pk),
        "number": "C-2026-01",
        "first_version": first_version(signed_on="2025-12-20"),
        "commission_terms": terms(),
    }
    refused = manager.send("post", CONTRACTS, body)
    assert refused.status_code == 403 and refused.json()["code"] == "step_up_required"
    assert refused.json()["purpose"] == PURPOSE and stored_contracts() == 0

    manager.step_up(clock, PURPOSE)
    response = manager.send("post", CONTRACTS, body)
    assert response.status_code == 201, response.content
    data = response.json()
    assert data["number"] == "C-2026-01" and data["version"] == 1 and data["ends_on"] is None
    assert data["client"] == {"id": str(client.pk), "name": client.name, "slug": client.slug}
    (version,) = data["versions"]
    assert version["version"] == 1 and version["starts_on"] == "2026-01-01" and version["ends_on"] is None
    assert version["base_fee_minor"] == 123_456 and version["payment_terms_days"] is None
    assert version["commission_terms"] == {
        "model": "hybrid",
        "rate_bp": 777,
        "tiers": None,
        "bands": None,
        "minimum_minor": 98_765,
        "cap_minor": None,
        "per_order_minor": None,
        "base": "paid_orders",
        "currency": "XXX",
        "has_rate": True,
    }

    created, version_event, terms_event = (events(a)[-1] for a in FINANCE_EVENTS[:3])
    assert created.details == {"client_id": str(client.pk), "client_dates_changed": True}
    assert version_event.details == {"client_id": str(client.pk), "contract_id": data["id"], "version": 1}
    assert terms_event.details == {
        "version_id": version["id"],
        "model": "hybrid",
        "has_rate": True,
        "from_settings": False,
    }
    assert {e.target_id for e in (created, version_event, terms_event)} == {data["id"]}

    again = manager.send("post", CONTRACTS, {**body, "client": str(make_client().pk)})  # the proof was used once
    assert again.status_code == 403 and again.json()["code"] == "step_up_required"


def test_no_finance_audit_event_carries_an_amount_a_rate_or_free_text(manager, clock):
    client = make_client()
    contract = create(manager, clock, client, number="REF-SECRETIVE", commission=terms())
    add_version(manager, clock, contract, base_fee_minor=555_555, commission_terms=terms(rate_bp=4321))
    manager.step_up(clock, PURPOSE)
    manager.send(
        "post",
        contract_path(contract["id"], "end"),
        {"version": 2, "ends_on": "2026-12-31", "reason": "Moved by agreement"},
    )
    recorded = [e for action in FINANCE_EVENTS for e in events(action)]
    assert {e.action for e in recorded} == set(FINANCE_EVENTS)
    amounts = {123_456, 98_765, 777, 555_555, 4321}
    for event in recorded:
        assert not any(name.endswith("_minor") or "rate_bp" in name or "amount" in name for name in event.details)
        for value in event.details.values():
            assert value not in amounts and str(value) not in {str(a) for a in amounts}, (event.action, value)
            assert not any(text in str(value) for text in ("Moved", "REF-SECRETIVE", "Standard", "Larger"))


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"surprise": 1}, "surprise"),
        ({"first_version": first_version(extra=1)}, "first_version"),
        ({"commission_terms": terms(default_rate=5)}, "commission_terms"),
        ({"first_version": first_version(base_fee_minor=10.5)}, "first_version"),
        ({"first_version": first_version(base_fee_minor=10.0)}, "first_version"),
        ({"first_version": first_version(base_fee_minor="100")}, "first_version"),
        ({"first_version": first_version(base_fee_minor=-1)}, "first_version"),
        ({"first_version": first_version(currency="xxx")}, "first_version"),
        ({"first_version": first_version(billing_period="year")}, "first_version"),
        ({"first_version": first_version(payment_terms_days=14)}, "first_version"),
        ({"commission_terms": terms(rate_bp=7.5)}, "commission_terms"),
        ({"commission_terms": terms(rate_bp=10_001)}, "commission_terms"),
        ({"commission_terms": terms(model="secret")}, "commission_terms"),
        ({"commission_terms": terms(model="per_order", per_order_minor=5.0)}, "commission_terms"),
        ({"commission_terms": terms(model="per_order", per_order_minor=-1)}, "commission_terms"),
        ({"number": ""}, "number"),
        ({"number": "N" * 41}, "number"),
    ],
)
def test_inputs_are_closed_and_amounts_are_whole_numbers(manager, clock, change, field):
    manager.step_up(clock, PURPOSE)
    body = {"client": str(make_client().pk), "number": "C-1", "first_version": first_version(), **change}
    response = manager.send("post", CONTRACTS, body)
    assert response.status_code == 400 and field in response.json()["fields"], response.content
    assert stored_contracts() == 0


@pytest.mark.parametrize(
    ("commission", "code"),
    [
        (terms(model="percent", tiers=[{"from_minor": 0, "rate_bp": 100}]), "tiers_not_tiered"),
        # the tiered model is retired for new terms (design/finance.md §11.1), whatever its tiers
        (terms(model="tiered", tiers=[{"from_minor": 0, "rate_bp": 100}]), "commission_model_retired"),
        (terms(model="tiered", tiers=None), "commission_model_retired"),
        (terms(minimum_minor=100, cap_minor=99), "cap_below_minimum"),
        (terms(per_order_minor=5), "amount_not_per_order"),
        (terms(model="per_order", per_order_minor=5), "rate_with_per_order"),  # terms() has a rate
        (terms(model="per_order", rate_bp=None, bands=[]), "bands_not_student_band"),
    ],
)
def test_commission_terms_shapes_are_checked(manager, clock, commission, code):
    manager.step_up(clock, PURPOSE)
    body = {"client": str(make_client().pk), "number": "C-1", "first_version": first_version()}
    response = manager.send("post", CONTRACTS, {**body, "commission_terms": commission})
    assert response.status_code == 400 and response.json()["code"] in (code,), response.content
    assert stored_contracts() == 0


def test_tiered_terms_stored_before_f5_stay_readable(manager, clock):
    """design/finance.md §11.1: the tiered model is retired for new terms, but a row stored earlier is still read."""
    from finance.models import CommissionTerms, ContractVersion

    contract = create(manager, clock, make_client())
    # guard: unscoped-ok: test
    version = ContractVersion.objects.get(contract_id=contract["id"])
    tiers = [{"from_minor": 0, "rate_bp": 100}, {"from_minor": 50_000, "rate_bp": 200}]
    # guard: unscoped-ok: test (a row as F1 stored it, straight in the database)
    CommissionTerms.objects.create(
        contract_version=version,
        model="tiered",
        tiers=tiers,
        base="paid_orders",
        currency="XXX",
        created_by=manager.user,
    )
    stored = manager.get(contract_path(contract["id"])).json()["versions"][0]["commission_terms"]
    assert stored["model"] == "tiered" and stored["tiers"] == tiers and stored["has_rate"] is True


def test_refusals_before_the_write_keep_the_step_up(manager, clock):
    client = make_client()
    create(manager, clock, client, number="C-1")
    manager.step_up(clock, PURPOSE)
    taken = manager.send(
        "post", CONTRACTS, {"client": str(client.pk), "number": "C-1", "first_version": first_version()}
    )
    assert taken.status_code == 409 and taken.json()["code"] == "number_taken"
    other = make_client()
    ok = manager.send("post", CONTRACTS, {"client": str(other.pk), "number": "C-1", "first_version": first_version()})
    assert ok.status_code == 201  # the number is per client, and the refusal did not spend the proof


def test_a_contract_needs_a_live_client_a_known_package_and_support_after_its_start(manager, clock):
    from features.models import Package

    manager.step_up(clock, PURPOSE)
    archived = make_client(status=Client.Status.ARCHIVED)
    body = {"number": "C-1", "first_version": first_version()}
    response = manager.send("post", CONTRACTS, {**body, "client": str(archived.pk)})
    assert response.status_code == 409 and response.json()["code"] == "archived"
    missing = manager.send("post", CONTRACTS, {**body, "client": "00000000-0000-4000-8000-000000000000"})
    assert missing.status_code == 404
    client = make_client(support_until="2025-12-31")
    early = manager.send("post", CONTRACTS, {**body, "client": str(client.pk)})
    assert early.status_code == 409 and early.json()["code"] == "support_before_contract"
    unknown = manager.send(
        "post",
        CONTRACTS,
        {**body, "client": str(make_client().pk), "first_version": first_version(package=str(client.pk))},
    )
    assert unknown.status_code == 400 and unknown.json()["code"] == "unknown_package"
    assert stored_contracts() == 0

    package = Package.objects.create(name="Everything", features=["exams"])  # guard: unscoped-ok: test
    good = manager.send(
        "post",
        CONTRACTS,
        {**body, "client": str(make_client().pk), "first_version": first_version(package=str(package.pk))},
    )
    assert good.status_code == 201 and good.json()["versions"][0]["package"] == str(package.pk)


# --- versions --------------------------------------------------------------------------------------------------------


def test_a_new_version_closes_the_previous_one_and_names_the_contract_version(manager, viewer, clock):
    contract = create(manager, clock, make_client(), commission=terms())
    path = contract_path(contract["id"], "versions")
    missing = manager.send("post", path, first_version(starts_on="2026-06-01"))
    assert missing.status_code == 428 and missing.json()["code"] == "version_required"

    response = add_version(manager, clock, contract)
    assert response.status_code == 200, response.content
    data = response.json()
    assert data["version"] == 2
    first, second = data["versions"]
    assert (first["version"], first["starts_on"], first["ends_on"]) == (1, "2026-01-01", "2026-05-31")
    assert (second["version"], second["starts_on"], second["ends_on"]) == (2, "2026-06-01", None)
    assert second["plan"] == "Larger" and second["commission_terms"] is None  # no terms: no commission
    assert first["commission_terms"]["rate_bp"] == 777  # unchanged
    # the viewer reads the same versions; without clients.business_metrics their terms carry no numbers (21:55)
    seen = viewer.get(contract_path(contract["id"])).json()["versions"]
    assert [{**v, "commission_terms": None} for v in seen] == [
        {**v, "commission_terms": None} for v in data["versions"]
    ]

    stale = add_version(manager, clock, contract, starts_on="2026-09-01")  # names version 1
    assert stale.status_code == 409 and stale.json()["code"] == "stale_version" and stale.json()["version"] == 2


@pytest.mark.parametrize("starts_on", ["2026-06-01", "2026-03-01", "2026-01-01", "2025-12-31"])
def test_an_overlapping_version_is_refused_and_nothing_changes(manager, clock, starts_on):
    contract = create(manager, clock, make_client())
    assert add_version(manager, clock, contract, starts_on="2026-06-01").status_code == 200
    current = manager.get(contract_path(contract["id"])).json()
    refused = add_version(manager, clock, current, starts_on=starts_on)
    assert refused.status_code == 409 and refused.json()["code"] == "version_overlap"
    assert manager.get(contract_path(contract["id"])).json() == current
    later = manager.send(
        "post",
        contract_path(contract["id"], "versions"),
        {**first_version(starts_on="2026-06-02"), "version": current["version"]},
    )
    assert later.status_code == 200  # the refusal did not spend the step-up; the next day is not an overlap
    assert [v["ends_on"] for v in later.json()["versions"]] == ["2026-05-31", "2026-06-01", None]


def test_a_version_needs_a_step_up(manager, clock):
    contract = create(manager, clock, make_client())
    response = manager.send(
        "post",
        contract_path(contract["id"], "versions"),
        {**first_version(starts_on="2026-06-01"), "version": 1},
    )
    assert response.status_code == 403 and response.json()["code"] == "step_up_required"
    assert len(manager.get(contract_path(contract["id"])).json()["versions"]) == 1
    assert events("finance.contract_version_created")[-1].details == {"refusal": "step_up_required"}


# --- the contract's end and the client's dates ---------------------------------------------------------------------


def test_ending_a_contract_once_with_a_reason_and_the_client_dates_follow(manager, clock):
    client = make_client()
    contract = create(manager, clock, client)
    stored = client_row(client)
    assert (str(stored.contract_start), stored.contract_end) == ("2026-01-01", None)
    assert stored.version == 2  # the mirror raised the client's version
    path = contract_path(contract["id"], "end")

    manager.step_up(clock, PURPOSE)
    no_reason = manager.send("post", path, {"version": 1, "ends_on": "2026-12-31", "reason": "  "})
    assert no_reason.status_code == 400
    early = manager.send("post", path, {"version": 1, "ends_on": "2025-12-31", "reason": "Ended"})
    assert early.status_code == 400 and early.json()["code"] == "ends_before_version"
    ended = manager.send("post", path, {"version": 1, "ends_on": "2026-12-31", "reason": "Ended by both sides"})
    assert ended.status_code == 200, ended.content
    data = ended.json()
    assert data["ends_on"] == "2026-12-31" and data["end_reason"] == "Ended by both sides" and data["version"] == 2
    assert data["versions"][0]["ends_on"] == "2026-12-31"
    assert str(client_row(client).contract_end) == "2026-12-31"
    assert events("finance.contract_ended")[-1].details == {
        "client_id": str(client.pk),
        "reason_given": True,
        "client_dates_changed": True,
    }

    manager.step_up(clock, PURPOSE)
    again = manager.send("post", path, {"version": 2, "ends_on": "2027-12-31", "reason": "Again"})
    assert again.status_code == 409 and again.json()["code"] == "already_ended"
    more = manager.send(
        "post", contract_path(contract["id"], "versions"), {**first_version(starts_on="2026-06-01"), "version": 2}
    )
    assert more.status_code == 409 and more.json()["code"] == "contract_ended"


def test_a_clients_contracts_never_overlap_and_its_dates_follow_the_newest(manager, clock):
    client = make_client()
    first = create(manager, clock, client, number="C-1")
    manager.step_up(clock, PURPOSE)
    body = {"client": str(client.pk), "number": "C-2", "first_version": first_version(starts_on="2027-01-01")}
    open_ended = manager.send("post", CONTRACTS, body)
    assert open_ended.status_code == 409 and open_ended.json()["code"] == "contract_overlap"
    end = {"version": 1, "ends_on": "2027-01-01", "reason": "Renewed"}
    assert manager.send("post", contract_path(first["id"], "end"), end).status_code == 200
    manager.step_up(clock, PURPOSE)
    overlapping = manager.send("post", CONTRACTS, body)  # the first ends on the new one's start
    assert overlapping.status_code == 409 and overlapping.json()["code"] == "contract_overlap"
    second = manager.send("post", CONTRACTS, {**body, "first_version": first_version(starts_on="2027-01-02")})
    assert second.status_code == 201
    stored = client_row(client)
    assert (str(stored.contract_start), stored.contract_end) == ("2027-01-02", None)


# --- the business-numbers rule (decision 33, design/finance.md §7.1): F1 shows no sales figure ------------------------

CONTRACT_FIELDS = {
    "id", "client", "number", "ends_on", "end_reason", "ended_at", "version", "created_at", "commission", "versions",
}  # fmt: skip
VERSION_FIELDS = {
    "id",
    "version",
    "starts_on",
    "ends_on",
    "plan",
    "package",
    "base_fee_minor",
    "upfront_minor",
    "currency",
    "billing_period",
    "payment_terms_days",
    "signed_on",
    "created_at",
    "commission_terms",
}
LIST_FIELDS = {"status", "status_notes", "current"}  # the list's own (finance.contract_list; test_contract_list)
NUMBERS = {"rate_bp", "tiers", "bands", "minimum_minor", "cap_minor", "per_order_minor"}
TERMS_FIELDS = {"model", "base", "currency", "has_rate", *NUMBERS}


def test_answers_carry_contract_terms_only_never_a_sales_figure(manager, clock):
    client = make_client()
    create(manager, clock, client, commission=terms())
    plain = sign_in(clock, "finance.reader@example.test", {"finance.view": "all"})
    business = sign_in(
        clock, "finance.business@example.test", {"finance.view": "all", "clients.business_metrics": "all"}
    )
    answers = [actor.get(CONTRACTS).json()["results"] for actor in (plain, business)]
    for (contract,) in answers:
        assert set(contract) == CONTRACT_FIELDS | LIST_FIELDS and set(contract["client"]) == {"id", "name", "slug"}
        (version,) = contract["versions"]
        assert set(version) == VERSION_FIELDS
    assert answers[1][0]["commission"] == "shown"
    assert set(answers[1][0]["versions"][0]["commission_terms"]) == TERMS_FIELDS


@pytest.mark.parametrize(
    "perms",
    [
        {"finance.view": "all"},  # lacking clients.business_metrics
        {"finance.manage": "all"},
        {"finance.view": "all", "finance.manage": "all", "servers.costs": "all", "clients.manage": "all"},
    ],
)
def test_without_business_metrics_the_contracts_read_leaves_out_the_commission_numbers(manager, clock, perms):
    """Supervisor, 15 Dec 21:55: a rate with the base fee and a payment's amount lets a reader work back to the client's
    sales, so the terms' numbers come only with clients.business_metrics too, on the list and on one contract."""
    client = make_client()
    made = create(manager, clock, client, commission=terms(cap_minor=200_000))
    reader = sign_in(clock, "finance.nobiz@example.test", perms)
    for body in (reader.get(CONTRACTS).json()["results"][0], reader.get(contract_path(made["id"])).json()):
        assert body["commission"] == "hidden"
        assert set(body["versions"][0]["commission_terms"]) == TERMS_FIELDS - NUMBERS
        assert body["versions"][0]["commission_terms"]["model"] == "hybrid"
    text = reader.get(CONTRACTS).content.decode()
    assert not any(f'"{key}"' in text for key in NUMBERS)


# --- F1 review: the permission is checked before the request is read or a contract looked up (PR F2) -----------------


@pytest.mark.parametrize("perms", [{"finance.view": "all"}, {"clients.manage": "all"}])
def test_without_finance_manage_a_bad_body_or_a_missing_contract_is_403_never_400_or_404(clock, manager, perms):
    contract = create(manager, clock, make_client())
    actor = sign_in(clock, "no.manage@example.test", perms)
    missing = "00000000-0000-4000-8000-000000000042"
    attempts = [
        (CONTRACTS, {"client": "not-an-id"}, "finance.contract_created"),  # invalid: would be a 400
        (contract_path(missing, "versions"), first_version(), "finance.contract_version_created"),  # would be 404
        (contract_path(missing, "end"), {"ends_on": "x"}, "finance.contract_ended"),  # both
        (contract_path(contract["id"], "versions"), {"unknown": 1}, "finance.contract_version_created"),
    ]
    for path, body, action in attempts:
        before = len(events(action))
        response = actor.send("post", path, body)
        assert response.status_code == 403 and response.json()["code"] == "permission_denied", path
        refused = events(action)[before:]
        assert [(e.outcome, e.details) for e in refused] == [("refused", {"refusal": "permission_denied"})]


def test_with_finance_manage_the_answers_stay_400_and_404(clock, manager):
    missing = "00000000-0000-4000-8000-000000000042"
    assert manager.send("post", CONTRACTS, {"client": "not-an-id"}).status_code == 400
    manager.step_up(clock, PURPOSE)
    response = manager.send("post", contract_path(missing, "versions"), {**first_version(), "version": 1})
    assert response.status_code == 404
