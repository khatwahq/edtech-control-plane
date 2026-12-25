"""The per-client "Powered by Khatwa" switch (owner request). ON is the default and leaves the signed features file
byte-for-byte as before; OFF adds ``"powered_by_khatwa": false`` at the top level of the payload, which platforms that
do not know the field ignore."""

from __future__ import annotations

import json

import pytest
from django.db import connection

from features import signer, signing
from features.models import SigningRequest
from fleet.models import Client
from tests.features import platform_verifier as platform
from tests.features.conftest import events, make_client, sign_in
from tests.features.test_signer import SIGN, A, confirmed_file, file_of, make_request, new_kek, verify
from tests.features.test_signer_vector import CLIENT, ENABLED, EXPIRES_AT, ISSUED_AT, VECTOR, VERSION, vector_key

FIVE = ["client", "enabled", "expires_at", "issued_at", "version"]


@pytest.fixture
def key(db, settings):
    settings.SIGN_KEK = new_kek()
    return signer.generate_key()


@pytest.fixture
def requester(db, clock):
    return sign_in(clock, "switcher@example.test", {SIGN: "all", "clients.view": "all"})


def path(client) -> str:
    return f"/api/clients/{client.pk}/features/powered-by/"


def switch(actor, clock, client, shown, *, step_up=True, reason="Agreed with the client", version=1):
    if step_up:
        actor.step_up(clock, SIGN)
    body = {"powered_by_khatwa": shown, "reason": reason}
    if version is not None:
        body["version"] = version
    return actor.send("post", path(client), body)


def payload(raw) -> dict:
    return json.loads(signer.b64url_decode(json.loads(bytes(raw))["payload"]))


def signed(requester, client) -> tuple[dict, dict]:
    req = make_request(requester, client)
    assert signer.sign(req.pk) == SigningRequest.State.SIGNED
    signing.chain_sign_events()
    (event,) = [e for e in events("features.file_signed") if e.details["request_id"] == str(req.pk)]
    row = file_of(req)
    assert verify(row, client.slug).version == row.version  # the platform's verifier accepts it
    return payload(row.content), event.details


def vector_file(**extra) -> bytes:
    return signer.build_file(
        vector_key(),
        client=CLIENT,
        version=VERSION,
        issued_at=ISSUED_AT,
        expires_at=EXPIRES_AT,
        enabled=ENABLED,
        **extra,
    )


def test_on_is_the_committed_vector_byte_for_byte_and_off_only_adds_false():
    committed = (VECTOR / "features.json").read_bytes()
    assert vector_file() == committed
    assert vector_file(powered_by_khatwa=True) == committed
    off = vector_file(powered_by_khatwa=False)
    assert payload(off) == {**payload(committed), "powered_by_khatwa": False}
    public = platform.load_public_key((VECTOR / "public_key.txt").read_text())
    accepted = platform.verify(off, public, client=CLIENT, now=ISSUED_AT + 60)
    assert accepted == platform.verify(committed, public, client=CLIENT, now=ISSUED_AT + 60)


def test_a_client_is_on_by_default_in_the_database_too(db):
    client = make_client()
    with connection.cursor() as cursor:  # the column's own default: rows written by code that predates the switch
        cursor.execute(
            "SELECT column_default FROM information_schema.columns "
            "WHERE table_name = 'fleet_client' AND column_name = 'powered_by_khatwa'"
        )
        assert cursor.fetchone() == ("true",)
    assert Client.objects.get(pk=client.pk).powered_by_khatwa is True  # guard: unscoped-ok: test


def test_the_signer_writes_the_field_only_while_the_switch_is_off(requester, clock, key):
    on, off = make_client(), make_client()
    data, details = signed(requester, on)
    assert sorted(data) == FIVE and "powered_by_khatwa" not in details

    assert switch(requester, clock, off, False).status_code == 200
    data, details = signed(requester, off)
    assert data["powered_by_khatwa"] is False and sorted(data) == sorted([*FIVE, "powered_by_khatwa"])
    assert details["powered_by_khatwa"] is False


def test_a_renewal_carries_the_switch_as_it_is_now(key):
    client = make_client()
    confirmed_file(client, [A], expires_in=signer.timedelta(days=9))
    Client.objects.filter(pk=client.pk).update(powered_by_khatwa=False)  # guard: unscoped-ok: test setup
    signer.renew_due()
    req = SigningRequest.objects.get(kind="renewal", client=client, state="signed")  # guard: unscoped-ok: test
    assert payload(file_of(req).content)["powered_by_khatwa"] is False


def test_switching_is_recorded_audited_and_versioned(requester, clock):
    client = make_client()
    assert requester.get(path(client)).json() == {"client": str(client.pk), "powered_by_khatwa": True, "version": 1}
    response = switch(requester, clock, client, False)
    assert response.status_code == 200, response.content
    assert response.json() == {"client": str(client.pk), "powered_by_khatwa": False, "version": 2}
    assert switch(requester, clock, client, True, version=2).json()["powered_by_khatwa"] is True
    first, second = [e for e in events("features.powered_by_set") if e.outcome == "success"]
    assert first.details == {"powered_by_khatwa": False, "reason_given": True}
    assert second.details["powered_by_khatwa"] is True and "Agreed" not in str(second.details)
    assert not SigningRequest.objects.exists()  # guard: unscoped-ok: test (it signs nothing by itself)


def test_switching_needs_a_step_up_a_reason_the_version_and_a_change(requester, clock):
    client = make_client()
    response = switch(requester, clock, client, False, step_up=False)
    assert response.status_code == 403 and response.json()["code"] == "step_up_required"
    assert switch(requester, clock, client, False, reason="  ").status_code == 400
    assert switch(requester, clock, client, False, version=None).status_code == 428
    response = switch(requester, clock, client, False, version=9)
    assert response.status_code == 409 and response.json()["current"]["version"] == 1, response.content
    assert switch(requester, clock, client, True).status_code == 400  # already on
    Client.objects.filter(pk=client.pk).update(status=Client.Status.ARCHIVED)  # guard: unscoped-ok: test setup
    assert switch(requester, clock, client, False).status_code in (404, 409)
    assert Client.objects.get(pk=client.pk).powered_by_khatwa is True  # guard: unscoped-ok: test


@pytest.mark.parametrize(
    "perms",
    [{SIGN: "all"}, {"clients.view": "all"}, {"features.manage": "all", "clients.manage": "all"}],
    ids=["no-client-reader", "no-sign", "manage-is-not-sign"],
)
def test_switching_needs_features_sign_and_a_client_reader(db, clock, perms):
    actor = sign_in(clock, "someone@example.test", perms)
    client = make_client()
    assert switch(actor, clock, client, False, step_up=False).status_code == 403
    assert Client.objects.get(pk=client.pk).powered_by_khatwa is True  # guard: unscoped-ok: test
