"""The client's support WhatsApp link in the signed features payload (INBOX_CP "Platform -> CP 21:40", point 2).

Agreed with the platform: ``support_whatsapp_url`` at the TOP LEVEL of the signed payload, beside ``client``,
``version``, ``issued_at``, ``expires_at`` and ``enabled``; OMITTED when there is no link (never ``""`` or null), so a
file without one is byte-for-byte today's five-field file; the value rule is the panel's ``fleet.validators``
SUPPORT_WHATSAPP (at most 64), the same rule the platform reads it with. A stored value that fails the rule is left out
and audited as ``omitted_invalid``; the signing goes ahead.

The link is a join credential: it is never in the audit log, a log line, an alert or the files API. Every invite code
here is made up (22 letters and digits)."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import logging
from datetime import timedelta

import pytest

from audit.models import AuditEvent
from features import signer, signing
from features.models import FeatureFile, SignEvent, SigningKey, SigningRequest
from fleet import validators
from fleet.models import Client
from tests.features import platform_verifier as platform
from tests.features.conftest import events, make_client, sign_in
from tests.features.test_signer import (
    SIGN,
    A,
    B,
    confirmed_file,
    file_of,
    later,
    make_request,
    new_kek,
    session_of,
    verify,
)
from tests.features.test_signer_vector import CLIENT, ENABLED, EXPIRES_AT, ISSUED_AT, VECTOR, VERSION, vector_key

LINK = "https://chat.whatsapp.com/MadeUpInviteCode0000AB"  # made up
OTHER = "https://chat.whatsapp.com/OtherMadeUpInvite00022"  # made up
# The exact payload bytes the panel signs for the vector's fields plus LINK (compact, sorted keys, the field at the top
# level between issued_at and version), and the sha256 of the whole signed file: Ed25519 is deterministic, so the
# vector key gives the same file every time.
WITH_LINK_PAYLOAD = (
    b'{"client":"vector-client","enabled":["interactive_questions","lecture_chapters"],"expires_at":4102444800,'
    b'"issued_at":1764800000,"support_whatsapp_url":"https://chat.whatsapp.com/MadeUpInviteCode0000AB",'
    b'"version":1764800000}'
)
WITH_LINK_FILE_SHA256 = "4b931ca41d9319a9a5587d01144c653163aee0d3bbec3e8ffb66e2ca7eeffb6e"
WITHOUT_LINK_PAYLOAD = (
    b'{"client":"vector-client","enabled":["interactive_questions","lecture_chapters"],"expires_at":4102444800,'
    b'"issued_at":1764800000,"version":1764800000}'
)
INVALID = [
    "https://chat.whatsapp.com/MadeUpInviteCode0000AB?x=1",  # a query
    "https://chat.whatsapp.com/MadeUpInviteCode0000AB/",  # a trailing slash
    "https://chat.whatsapp.com/MadeUpInviteCode0000AB\n",  # a trailing newline
    "http://chat.whatsapp.com/MadeUpInviteCode0000AB",  # not https
    "https://chat.whatsapp.com/MadeUpInviteCode019",  # 19 characters: too short
    "https://wa.me/MadeUpInviteCode0000AB",  # another host
]


@pytest.fixture
def kek(settings):
    settings.SIGN_KEK = new_kek()
    return settings.SIGN_KEK


@pytest.fixture
def key(db, kek):
    return signer.generate_key()


@pytest.fixture
def requester(db, clock):
    return sign_in(clock, "support.link.person@example.test", {SIGN: "all", "clients.view": "all"})


def _vector_file(**extra) -> bytes:
    return signer.build_file(
        vector_key(),
        client=CLIENT,
        version=VERSION,
        issued_at=ISSUED_AT,
        expires_at=EXPIRES_AT,
        enabled=ENABLED,
        **extra,
    )


def _payload_bytes(raw: bytes) -> bytes:
    return signer.b64url_decode(json.loads(raw)["payload"])


def _store(client: Client, value: str | None) -> None:
    """A value written around the model's validator (an old row, a direct write): what the signer must survive."""
    Client.objects.filter(pk=client.pk).update(support_whatsapp_url=value)  # guard: unscoped-ok: test


# --- the rule and the bytes -------------------------------------------------------------------------------------------


def test_the_panels_rule_is_the_literal_the_platform_documented():
    """Not read from the platform's code: the panel's constant is compared with the literal the platform documented in
    INBOX_CP "Platform -> CP 21:40" (2c) and in its backend/core/feature_file.py. If either side changes the rule, this
    test fails and the other side is told."""
    assert validators.SUPPORT_WHATSAPP.pattern == r"\Ahttps://chat\.whatsapp\.com/[A-Za-z0-9]{20,24}\Z"
    assert validators.SUPPORT_WHATSAPP_MAX_LENGTH == 64
    assert platform.SUPPORT_WHATSAPP.pattern == validators.SUPPORT_WHATSAPP.pattern
    assert platform.SUPPORT_WHATSAPP_MAX == validators.SUPPORT_WHATSAPP_MAX_LENGTH


def test_without_a_link_the_file_is_the_committed_vector_byte_for_byte():
    committed = (VECTOR / "features.json").read_bytes()
    assert _vector_file() == committed
    assert _vector_file(support_whatsapp_url=None) == committed
    assert _payload_bytes(committed) == WITHOUT_LINK_PAYLOAD
    assert b"support_whatsapp_url" not in _payload_bytes(committed)


def test_with_a_link_the_field_is_at_the_top_level_in_the_canonical_bytes():
    raw = _vector_file(support_whatsapp_url=LINK)
    assert _payload_bytes(raw) == WITH_LINK_PAYLOAD
    assert hashlib.sha256(raw).hexdigest() in (WITH_LINK_FILE_SHA256,)
    data = json.loads(_payload_bytes(raw))
    assert sorted(data) == ["client", "enabled", "expires_at", "issued_at", "support_whatsapp_url", "version"]
    assert data["support_whatsapp_url"] == LINK
    # the same envelope shape as the committed file: only the payload and the signature differ
    assert sorted(json.loads(raw)) == sorted(json.loads((VECTOR / "features.json").read_bytes()))


def test_the_platforms_verifier_reads_the_link_and_still_reads_old_files():
    public = platform.load_public_key((VECTOR / "public_key.txt").read_text())
    payload = platform.verify(_vector_file(support_whatsapp_url=LINK), public, client=CLIENT, now=ISSUED_AT + 60)
    assert payload == platform.Payload(CLIENT, VERSION, ISSUED_AT, EXPIRES_AT, tuple(ENABLED), LINK)
    old = platform.verify((VECTOR / "features.json").read_bytes(), public, client=CLIENT, now=ISSUED_AT + 60)
    assert old.support_whatsapp_url is None
    public_raw = signer.load_public_key((VECTOR / "public_key.txt").read_text())
    assert signer.read_signed_payload(_vector_file(support_whatsapp_url=LINK), public_raw)["enabled"] == ENABLED


@pytest.mark.parametrize("value", [None, LINK, *INVALID], ids=["none", "valid", *range(len(INVALID))])
def test_support_link_of_takes_only_a_valid_link(value):
    expected = (LINK, "included") if value == LINK else (None, "not_set" if value is None else "omitted_invalid")
    assert signer.support_link_of(Client(support_whatsapp_url=value)) == expected


def test_a_link_over_the_length_cap_is_left_out(monkeypatch):
    monkeypatch.setattr(signer, "SUPPORT_WHATSAPP_MAX_LENGTH", len(LINK) - 1)
    assert signer.support_link_of(Client(support_whatsapp_url=LINK)) == (None, "omitted_invalid")


# --- the signer -------------------------------------------------------------------------------------------------------


def _sign_and_chain(requester, client, caplog) -> tuple[FeatureFile, AuditEvent]:
    req = make_request(requester, client)
    with caplog.at_level(logging.DEBUG):
        assert signer.sign(req.pk) == SigningRequest.State.SIGNED
        signing.chain_sign_events()
    (event,) = [e for e in events("features.file_signed") if e.details["request_id"] == str(req.pk)]
    return file_of(req), event


def _never_leaks(client: Client, value: str, caplog) -> None:
    assert value not in caplog.text
    for row in AuditEvent.objects.all():  # guard: unscoped-ok: test
        assert value not in json.dumps(row.details, default=str)
    for row in SignEvent.objects.filter(target_ref=client.pk):  # guard: unscoped-ok: test
        assert value not in json.dumps(row.details, default=str) + row.alert_text + row.owners_body


def test_a_client_with_a_link_gets_it_in_its_signed_file(requester, key, caplog):
    client = make_client(support_whatsapp_url=LINK)
    row, event = _sign_and_chain(requester, client, caplog)
    data = json.loads(_payload_bytes(bytes(row.content)))
    assert data["support_whatsapp_url"] == LINK and data["client"] == client.slug
    assert verify(row, client.slug).support_whatsapp_url == LINK  # the platform's verifier accepts and reads it
    # the payload is the canonical form: compact, sorted keys
    assert _payload_bytes(bytes(row.content)) == json.dumps(data, separators=(",", ":"), sort_keys=True).encode()
    assert event.details["support_whatsapp"] == "included"
    assert row.support_link_included is True
    _never_leaks(client, LINK, caplog)
    _never_leaks(client, "MadeUpInviteCode0000AB", caplog)


def test_a_client_without_a_link_gets_todays_five_field_file(requester, key, caplog):
    client = make_client()
    row, event = _sign_and_chain(requester, client, caplog)
    data = json.loads(_payload_bytes(bytes(row.content)))
    assert sorted(data) == ["client", "enabled", "expires_at", "issued_at", "version"]
    assert b"support_whatsapp_url" not in _payload_bytes(bytes(row.content))
    assert verify(row, client.slug).support_whatsapp_url is None
    assert event.details["support_whatsapp"] == "not_set"
    assert row.support_link_included is False
    # the bytes are exactly what today's build_file gives for the same fields
    private = signer._private_key(key)
    rebuilt = signer.build_file(
        private,
        client=client.slug,
        version=data["version"],
        issued_at=data["issued_at"],
        expires_at=data["expires_at"],
        enabled=data["enabled"],
    )
    assert bytes(row.content) == rebuilt


@pytest.mark.parametrize("value", INVALID, ids=range(len(INVALID)))
def test_an_invalid_stored_link_is_left_out_and_audited_and_the_file_is_signed(requester, key, caplog, value):
    client = make_client()
    _store(client, value)
    row, event = _sign_and_chain(requester, client, caplog)
    data = json.loads(_payload_bytes(bytes(row.content)))
    assert "support_whatsapp_url" not in data
    assert event.details["support_whatsapp"] == "omitted_invalid" and event.outcome == "success"
    assert row.support_link_included is False
    assert "not a valid invite link" in caplog.text  # a warning, with the client's id only
    _never_leaks(client, value.strip(), caplog)
    _never_leaks(client, "MadeUp", caplog)
    assert not SignEvent.objects.exclude(alert_kind="").exists()  # guard: unscoped-ok: no alert, no refusal


def test_the_link_is_read_when_the_file_is_signed_not_when_it_was_asked_for(requester, key, caplog):
    client = make_client(support_whatsapp_url=LINK)
    req = make_request(requester, client)
    _store(client, OTHER)  # changed after the request, before the signer runs
    signer.sign(req.pk)
    assert json.loads(_payload_bytes(bytes(file_of(req).content)))["support_whatsapp_url"] == OTHER
    second = make_client(support_whatsapp_url=LINK)
    req = make_request(requester, second)
    _store(second, None)  # cleared before the signer runs
    signer.sign(req.pk)
    assert b"support_whatsapp_url" not in _payload_bytes(bytes(file_of(req).content))


def test_a_renewal_takes_the_clients_link_as_it_is_now(key):
    client = make_client()
    confirmed_file(client, [B, A], expires_in=timedelta(days=9))  # signed before the client had a link
    _store(client, LINK)
    assert signer.renew_due() == 1
    req = SigningRequest.objects.get(kind="renewal", client=client, state="signed")  # guard: unscoped-ok: test
    payload = verify(file_of(req), client.slug)
    assert payload.enabled == (B, A) and payload.support_whatsapp_url == LINK


# --- what the screens read ------------------------------------------------------------------------------------------


def test_the_files_api_says_only_whether_the_link_is_included(requester, key):
    with_link, without = make_client(support_whatsapp_url=LINK), make_client()
    for client in (with_link, without):
        signer.sign(make_request(requester, client).pk)
    for client, included in ((with_link, True), (without, False)):
        response = requester.get(f"/api/clients/{client.pk}/features/files/")
        assert response.status_code == 200
        (row,) = response.json()["results"]
        assert row["support_link_included"] is included
        assert "MadeUpInviteCode0000AB" not in response.content.decode()
        requests = requester.get(f"/api/clients/{client.pk}/features/requests/").content.decode()
        assert "MadeUpInviteCode0000AB" not in requests


def test_a_file_whose_bytes_do_not_parse_shows_not_included():
    assert FeatureFile(content=b"not json").support_link_included is False
    assert FeatureFile(content=b'{"payload": "%%%"}').support_link_included is False
    assert FeatureFile(content=_vector_file(support_whatsapp_url=LINK)).support_link_included is True
    assert FeatureFile(content=(VECTOR / "features.json").read_bytes()).support_link_included is False


# --- what changed against the previous file; the hold's seal and notice ----------------------------------------------


@pytest.fixture
def suspender(db, clock):
    return sign_in(clock, "support.link.suspender@example.test", {"clients.suspend": "all", "clients.view": "all"})


def _confirmed_with_link(client, enabled, link):
    """A confirmed base file whose payload carries ``link`` (signed by the active key)."""
    row = confirmed_file(client, enabled, expires_in=timedelta(days=9))
    data = json.loads(_payload_bytes(bytes(row.content)))
    private = signer._private_key(SigningKey.objects.get(state="active"))
    content = signer.build_file(
        private,
        client=client.slug,
        version=data["version"],
        issued_at=data["issued_at"],
        expires_at=data["expires_at"],
        enabled=data["enabled"],
        support_whatsapp_url=link,
    )
    FeatureFile.objects.filter(pk=row.pk).update(content=content)  # guard: unscoped-ok: test setup
    return row


def _renewal_event(client) -> dict:
    signer.renew_due()
    signing.chain_sign_events()
    req = SigningRequest.objects.get(kind="renewal", client=client, state="signed")  # guard: unscoped-ok: test
    (event,) = [e for e in events("features.file_signed") if e.details["request_id"] == str(req.pk)]
    return event.details


def test_a_renewal_after_a_link_edit_records_that_the_link_changed(key):
    client = make_client()
    confirmed_file(client, [A], expires_in=timedelta(days=9))  # the base has no link
    _store(client, LINK)  # edited since
    details = _renewal_event(client)
    assert (details["support_whatsapp"], details["support_whatsapp_changed"]) == ("included", True)
    assert "MadeUpInviteCode0000AB" not in json.dumps(details, default=str)


@pytest.mark.parametrize(
    ("base", "now", "changed"),
    [(LINK, LINK, False), (None, None, False), (LINK, OTHER, True), (LINK, None, True)],
    ids=["same-link", "no-link", "another-link", "link-removed"],
)
def test_a_renewal_records_whether_the_link_differs_from_the_base(key, base, now, changed):
    client = make_client()
    if base:
        _confirmed_with_link(client, [A], base)
    else:
        confirmed_file(client, [A], expires_in=timedelta(days=9))
    _store(client, now)
    details = _renewal_event(client)
    assert details["support_whatsapp_changed"] is changed
    assert "MadeUp" not in json.dumps(details, default=str)


def test_a_first_file_with_a_link_is_a_change_and_one_without_is_not(requester, key, caplog):
    _row, event = _sign_and_chain(requester, make_client(support_whatsapp_url=LINK), caplog)
    assert event.details["support_whatsapp_changed"] is True
    _row, event = _sign_and_chain(requester, make_client(), caplog)
    assert event.details["support_whatsapp_changed"] is False


def test_the_restart_seal_never_covers_the_link_and_the_link_seal_does(requester, key):
    client = make_client(status=Client.Status.SUSPENDED)
    req = make_request(requester, client, [A], kind="suspend")
    base = signer.Plan([A, "suspended_mode"], True, signer.Base("none"), [])
    at = signer.timezone.now()
    seal = signer._hold_seal(req, base, at)
    for link in (LINK, OTHER):  # a link alone never makes another restart seal
        assert seal == signer._hold_seal(req, dataclasses.replace(base, support_link=link), at)
    link_seals = {signer._hold_link_seal(req, link, at) for link in (None, LINK, OTHER)}
    assert len(link_seals) == 3 and signer._hold_link_seal(req, LINK, at) in link_seals
    assert "support_link=" not in repr(dataclasses.replace(base, support_link=LINK))  # never in a repr


def _held_suspension(suspender, link):
    client = make_client(status=Client.Status.SUSPENDED, support_whatsapp_url=link)
    if link:
        _confirmed_with_link(client, [A], link)
    else:
        confirmed_file(client, [A], expires_in=timedelta(days=9))
    req = make_request(suspender, client, [A], kind="suspend")
    assert signer.sign(req.pk) == "held"
    req.refresh_from_db()
    return client, req


def _link_notices(client) -> list[SignEvent]:
    return list(
        SignEvent.objects.filter(target_ref=client.pk, action="features.hold_link_changed")
    )  # guard: unscoped-ok: test


def test_repeated_link_edits_during_a_hold_notify_each_time_and_never_move_its_end(suspender, key, monkeypatch):
    """(a) Someone who may edit the client cannot postpone an Owner's suspension: every link-only change tells the
    Owners ("support link changed", never the link), the hold keeps its start and end, and the file is signed at the
    original end with the link as it is then."""
    client, req = _held_suspension(suspender, LINK)
    started = req.hold_started_at
    for minutes, value in ((3, OTHER), (6, None), (9, LINK), (12, OTHER)):  # inside the suspend's 15-minute hold
        later(monkeypatch, minutes)
        _store(client, value)
        assert signer.sign(req.pk) == "held"
        assert signer.sign(req.pk) == "held"  # again, nothing changed: no second notice
    req.refresh_from_db()
    assert req.hold_started_at == started  # the end has not moved
    assert len(_link_notices(client)) == 4
    signing.chain_sign_events()
    assert len(events("features.hold_started")) == 1 and len(events("features.hold_link_changed")) == 4
    for row in _link_notices(client):
        assert "support link changed" in row.owners_body and row.owners_subject
        text = row.owners_body + row.owners_subject + json.dumps(row.details, default=str)
        assert "MadeUp" not in text and "chat.whatsapp.com" not in text
    for event in events("features.hold_link_changed"):
        assert set(event.details) == {"request_id", "kind"}
    later(monkeypatch, 16)  # the original end
    assert signer.sign(req.pk) == "signed"
    assert verify(file_of(req), client.slug).support_whatsapp_url == OTHER  # the latest link
    assert len(events("features.hold_started")) == 1


def test_a_content_change_during_a_hold_still_restarts_it(suspender, key, monkeypatch, clock):
    """(b) Anything but the link, here the request's requester rewritten by web, starts the hold again as before.
    (Rewritten into an un-suspend it would be signed at once, as any un-suspend is: owner, 17 Dec.)"""
    client, req = _held_suspension(suspender, LINK)
    later(monkeypatch, 8)
    other = sign_in(clock, "other.suspender@example.test", {"clients.suspend": "all", "clients.view": "all"})
    req.requested_by, req.step_up_session_ref = other.user, session_of(other.user).pk  # web rewrites the row (T5)
    req.save(update_fields=["requested_by", "step_up_session_ref", "updated_at"])
    later(monkeypatch, 16)
    assert signer.sign(req.pk) == "held"
    assert not FeatureFile.objects.filter(request=req).exists()  # guard: unscoped-ok: test
    signing.chain_sign_events()
    assert len(events("features.hold_started")) == 2
    assert not _link_notices(client)


def test_a_running_hold_without_a_link_and_without_a_link_seal_stays_valid(suspender, key, monkeypatch):
    """(c) A hold started before the link seal existed (blank) for a client with no link: still valid, no notice, and
    signed at its end."""
    client, req = _held_suspension(suspender, None)
    SigningRequest.objects.filter(pk=req.pk).update(hold_link_seal="")  # guard: unscoped-ok: test (an older row)
    later(monkeypatch, 16)
    assert signer.sign(req.pk) == "signed"
    assert not _link_notices(client)
    assert len(SignEvent.objects.filter(action="features.hold_started")) == 1  # guard: unscoped-ok: test
    assert verify(file_of(req), client.slug).support_whatsapp_url is None
