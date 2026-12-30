"""The wizard's record-completeness checks (GET /api/onboarding/<id>/checks/)."""

from datetime import date

import pytest

from finance.models import Contract, Payment
from fleet.models import AccessKey, ClientContact, Server
from onboarding.models import Onboarding
from tests.onboarding.conftest import ONBOARDER, detail_url, make_client, sign_in, start

pytestmark = pytest.mark.django_db

STEPS = [
    "client",
    "contract",
    "payment",
    "server",
    "server_setup",
    "server_confirm",
    "domain",
    "team_access",
    "recovery_key",
    "prepare",
    "brand",
    "deploy",
]
COMPANY_WIDE = ("team_access", "recovery_key")  # the same for every client
FINGERPRINT = "SHA256:" + "A" * 43


def checks(actor, draft):
    response = actor.client.get(f"{detail_url(draft)}checks/")
    assert response.status_code == 200, response.content
    assert response["Cache-Control"] == "no-store"
    rows = response.json()["results"]
    assert [row["step"] for row in rows] == STEPS
    keys = {"step", "number", "code", "status", "optional"}
    assert all(set(row) == keys and row["optional"] is False for row in rows)
    assert [row["number"] for row in rows] == list(range(1, 13))
    return {row["step"]: (row["code"], row["status"]) for row in rows}


def owner_of(draft):
    return Onboarding.objects.get(pk=draft["id"]).created_by  # guard: unscoped-ok: test


def add_contract(client, user, number="C-1", ends_on=None):
    ended = {} if ends_on is None else {"ends_on": ends_on, "ended_at": "2020-02-01T00:00:00Z"}
    return Contract.objects.create(client=client, number=number, created_by=user, **ended)


def add_payment(client, user, kind="payment", **fields):
    values = {"amount_minor": 123456, "currency": "EGP", "method": "cash", "received_on": date(2020, 1, 1)}
    values |= {"recorded_by": user, "recorded_at": "2020-01-01T00:00:00Z", **fields}
    return Payment.objects.create(client=client, kind=kind, **values)


def test_an_empty_client(clock):
    actor = sign_in(clock, "onboarder@example.test", {**ONBOARDER, "finance.view": "all"})
    got = checks(actor, start(actor))
    assert got == {
        "client": ("contact_missing", "warn"),
        "contract": ("contract_missing", "warn"),
        "payment": ("payment_missing", "warn"),
        "server": ("server_missing", "blocked"),
        "server_confirm": ("host_key_missing", "blocked"),
        "domain": ("domain_missing", "blocked"),  # tests/cloudflare/test_wizard_dns.py
        "brand": ("brand_unfinished", "blocked"),
        "server_setup": ("server_missing", "blocked"),  # tests/monitoring/test_server_identity.py
        "deploy": ("hidden", "off"),  # tests/deployments/test_deploy_dryrun.py
        "prepare": ("hidden", "off"),  # Owners only (tests/deployments/test_prepare_dryrun.py)
        "team_access": ("access_key_missing", "blocked"),
        "recovery_key": ("recovery_key_missing", "blocked"),
    }


def test_complete_records_and_no_value_in_the_answer(clock):
    actor = sign_in(clock, "onboarder@example.test", {**ONBOARDER, "finance.view": "all"})
    client = make_client(domain="learn.example.test")
    draft = start(actor, client)
    ClientContact.objects.create(client=client, name="Sample Person", email="person@example.test")
    add_contract(client, owner_of(draft))
    add_payment(client, owner_of(draft))
    Server.objects.create(label="srv-one", client=client, address="192.0.2.10", ssh_host_key_fingerprint=FINGERPRINT)
    Onboarding.objects.filter(pk=draft["id"]).update(brand_done_at="2020-01-01T00:00:00Z")  # guard: unscoped-ok: test

    got = checks(actor, draft)
    assert {step for step, (_, status) in got.items() if status == "ok"} == set(STEPS) - set(COMPANY_WIDE) - {
        "prepare",
        "server_setup",
        "deploy",
        "domain",
    }
    body = actor.client.get(f"{detail_url(draft)}checks/").content.decode()
    for value in ("example.test", "192.0.2.10", "Sample", "C-1", "123456", "EGP", "srv-one", "SHA256"):
        assert value not in body


@pytest.mark.parametrize(
    ("extra", "contract", "payment"),
    [
        ({}, ("hidden", "off"), ("hidden", "off")),
        ({"clients.view": "all", "clients.business_metrics": "all"}, ("hidden", "off"), ("hidden", "off")),
        ({"finance.record_payment": "all"}, ("hidden", "off"), ("payment_recorded", "ok")),
        ({"finance.view": "all"}, ("contract_recorded", "ok"), ("payment_recorded", "ok")),
    ],
)
def test_finance_facts_need_finance_permissions(clock, extra, contract, payment):
    actor = sign_in(clock, "onboarder@example.test", {**ONBOARDER, **extra})
    client = make_client()
    draft = start(actor, client)
    add_contract(client, owner_of(draft))
    add_payment(client, owner_of(draft))
    got = checks(actor, draft)
    assert (got["contract"], got["payment"]) == (contract, payment)


def test_records_that_do_not_count(clock):
    actor = sign_in(clock, "onboarder@example.test", {**ONBOARDER, "finance.view": "all"})
    client = make_client()
    other = make_client("other-co", "Other Co", domain="other.example.test")
    draft = start(actor, client)
    user = owner_of(draft)
    ClientContact.objects.create(client=client, name="No way to reach")
    add_contract(client, user, ends_on=date(2020, 1, 31))
    paid = add_payment(client, user)
    add_payment(client, user, "reversal", reverses=paid, reason="entered twice")
    add_payment(client, user, "refund")
    Server.objects.create(label="gone", client=client, address="192.0.2.11", status="decommissioned")
    Server.objects.create(label="bare", client=client)
    # another client's records
    add_contract(other, user)
    add_payment(other, user)
    Server.objects.create(label="theirs", client=other, address="192.0.2.12", ssh_host_key_fingerprint=FINGERPRINT)

    got = checks(actor, draft)
    assert got["client"] == ("contact_missing", "warn")
    assert got["contract"] == ("contract_ended", "warn")
    assert got["payment"] == ("payment_missing", "warn")
    assert got["server"] == ("address_missing", "blocked")
    assert got["server_confirm"] == ("host_key_missing", "blocked")
    assert got["domain"] == ("domain_missing", "blocked")


def test_a_refunded_payment_does_not_count(clock):
    actor = sign_in(clock, "onboarder@example.test", {**ONBOARDER, "finance.view": "all"})
    client = make_client()
    draft = start(actor, client)
    user = owner_of(draft)
    add_payment(client, user)
    refund = add_payment(client, user, "refund")
    assert checks(actor, draft)["payment"] == ("payment_refunded", "warn")
    add_payment(client, user, "reversal", reverses=refund, reason="not sent back")
    assert checks(actor, draft)["payment"] == ("payment_recorded", "ok")


@pytest.mark.parametrize(
    ("refunded", "currency", "expected"),
    [
        (123455, "EGP", ("payment_recorded", "ok")),
        (200000, "EGP", ("payment_refunded", "warn")),
        (123456, "USD", ("payment_recorded", "ok")),
    ],
)
def test_refunds_are_netted_within_one_currency(clock, refunded, currency, expected):
    actor = sign_in(clock, "onboarder@example.test", {**ONBOARDER, "finance.view": "all"})
    client = make_client()
    draft = start(actor, client)
    add_payment(client, owner_of(draft))
    add_payment(client, owner_of(draft), "refund", amount_minor=refunded, currency=currency)
    assert checks(actor, draft)["payment"] == expected


@pytest.mark.parametrize(
    ("perms", "status"),
    [(None, 401), ({}, 403), ({"clients.view": "all", "clients.manage": "all", "finance.view": "all"}, 403)],
)
def test_who_may_read_the_checks(clock, client, perms, status):
    onboarder = sign_in(clock, "onboarder@example.test", ONBOARDER)
    url = f"{detail_url(start(onboarder))}checks/"
    http = client if perms is None else sign_in(clock, "other@example.test", perms).client
    assert http.get(url).status_code == status


def test_unknown_onboarding_and_writes(clock):
    actor = sign_in(clock, "onboarder@example.test", ONBOARDER)
    draft = start(actor)
    assert actor.client.get("/api/onboarding/00000000-0000-0000-0000-000000000000/checks/").status_code == 404
    assert actor.send("post", f"{detail_url(draft)}checks/", {}).status_code == 405


def test_the_two_company_wide_steps(clock, settings):
    actor = sign_in(clock, "onboarder@example.test", ONBOARDER)
    draft = start(actor, make_client())
    settings.ENV_BACKUP_RECIPIENT = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI" + "A" * 43
    key = AccessKey.objects.create(  # guard: unscoped-ok: test
        name="Sara", public_line="ssh-ed25519 AAAA", fingerprint=FINGERPRINT, added_by=owner_of(draft)
    )
    got = checks(actor, draft)
    assert got["team_access"] == ("access_key_listed", "ok") and got["recovery_key"] == ("recovery_key_set", "ok")
    key.removed_at = key.created_at
    key.save()
    assert checks(actor, draft)["team_access"] == ("access_key_missing", "blocked")
