"""The shared test vector of ``edtech-monthly/1`` (design/finance.md §2.2, §2.7) and the schema's strictness. The key is
the published RFC 8032 TEST 1 key: the vector carries its public half only, and the panel refuses it from any server.
Every number is made up, in ``XXX``."""

from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path

import pytest

from finance import monthly_schema as schema
from finance import report_signature

VECTOR = json.loads((Path(__file__).parents[2] / "finance/schema/monthly-v1.json").read_text())
PAYLOAD = VECTOR["payload"].encode()
PUBLIC = bytes.fromhex(VECTOR["public_hex"])
SIG = report_signature.b64url_decode(VECTOR["sig"])


def changed(**fields) -> bytes:
    data = json.loads(PAYLOAD)
    data.update(fields)
    return json.dumps(data, separators=(",", ":")).encode()


def refused_with(payload: bytes) -> str:
    with pytest.raises(schema.Invalid) as caught:
        schema.parse(payload)
    return str(caught.value)


# --- the vector, as the note prints it ----------------------------------------------------------------------------


def test_the_vector_is_the_notes_and_verifies():
    assert VECTOR["public_hex"] == "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a"
    assert VECTOR["signed_by"] == "sha256:21fe31dfa154a261626bf854046fd2271b7bed4b6abe45aa58877ef47f9721b9"
    assert report_signature.fingerprint(PUBLIC) in (VECTOR["signed_by"],)
    assert report_signature.b64url_decode(VECTOR["public"]) in (PUBLIC,)
    assert hashlib.sha256(PAYLOAD).hexdigest() in (VECTOR["payload_sha256"],)
    assert VECTOR["payload_sha256"] == "1bcae504f9069ab9a1ac7532311b3229634a6d857f642f38e8157c778c68c194"
    assert VECTOR["signed_prefix"].encode() in (report_signature.PREFIX,) and report_signature.PREFIX in (
        b"edtech-monthly/1\n",
    )
    assert report_signature.verify(PUBLIC, SIG, PAYLOAD)
    assert VECTOR["signed_by"] in report_signature.TEST_FINGERPRINTS  # refused from any server


def test_the_vector_holds_the_public_half_only():
    assert set(VECTOR) == {
        "about",
        "signed_prefix",
        "public_hex",
        "public",
        "signed_by",
        "payload",
        "payload_sha256",
        "sig",
        "envelope",
    }
    assert set(VECTOR["envelope"]) == {"payload", "signed_by", "sig"}


def test_one_changed_payload_byte_fails():
    for index in (0, len(PAYLOAD) // 2, len(PAYLOAD) - 1):
        tampered = bytearray(PAYLOAD)
        tampered[index] ^= 0x01
        assert not report_signature.verify(PUBLIC, SIG, bytes(tampered))


def test_the_payload_without_its_prefix_fails():
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    with pytest.raises(InvalidSignature):
        Ed25519PublicKey.from_public_bytes(PUBLIC).verify(SIG, PAYLOAD)  # signed with the prefix, checked without
    other_signature = bytearray(SIG)
    other_signature[0] ^= 0x01
    assert not report_signature.verify(PUBLIC, bytes(other_signature), PAYLOAD)


def test_the_vector_parses_to_integers_with_its_period_and_totals():
    report = schema.parse(PAYLOAD)
    assert report["period"].isoformat() == "2026-11-01" and report["version"] == 1 and report["client"] == "example"
    assert report["exponents"] == {"XXX": 2}
    assert [(r["day"].isoformat(), r["method"], r["paid_minor"]) for r in report["days"]] == [
        ("2026-11-03", "INSTAPAY", 30000),
        ("2026-11-17", "DUMMY_WALLET", 15000),
    ]
    assert schema.stored_totals(report) == [
        {"currency": "XXX", "method": "DUMMY_WALLET", "paid_count": 1, "paid_minor": 15000, "exponent": 2},
        {"currency": "XXX", "method": "INSTAPAY", "paid_count": 2, "paid_minor": 30000, "exponent": 2},
    ]
    assert report["refunds"] is None and report["enrollments"] == {"purchase": 3, "free": 1, "admin": 0}


def test_the_envelope_of_the_vector_parses():
    body = json.dumps(VECTOR["envelope"]).encode()
    envelope = schema.parse_envelope(body)
    assert envelope["payload"] in (PAYLOAD,) and envelope["signature"] in (SIG,) and envelope["public"] is None
    with_public = schema.parse_envelope(json.dumps({**VECTOR["envelope"], "public": VECTOR["public"]}).encode())
    assert with_public["public"] == PUBLIC


# --- what the note's vector tests refuse ---------------------------------------------------------------------------


def test_totals_one_minor_unit_off_the_days_are_refused():
    data = json.loads(PAYLOAD)
    data["totals"][1]["paid_minor"] += 1
    assert refused_with(json.dumps(data).encode()) == "totals_mismatch"
    data = json.loads(PAYLOAD)
    data["totals"][0]["paid_count"] -= 1
    assert refused_with(json.dumps(data).encode()) == "totals_mismatch"
    data = json.loads(PAYLOAD)
    data["totals"] = data["totals"][:1]  # a method missing from the totals
    assert refused_with(json.dumps(data).encode()) == "totals_mismatch"


def test_an_added_key_is_refused():
    assert refused_with(changed(student_count=12)) == "unknown_field"
    data = json.loads(PAYLOAD)
    data["days"][0]["student_email"] = "someone@example.test"
    assert refused_with(json.dumps(data).encode()) == "unknown_field"
    data = json.loads(PAYLOAD)
    data["enrollments"]["names"] = 1
    assert refused_with(json.dumps(data).encode()) == "unknown_field"


def test_a_time_zone_other_than_cairo_is_refused():
    assert refused_with(changed(tz="UTC")) == "bad_tz"
    assert refused_with(changed(tz="Europe/London")) == "bad_tz"


# --- the rest of the schema, strictly ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fields", "refusal"),
    [
        ({"schema": "edtech-monthly/2"}, "schema_version"),
        ({"version": 0}, "out_of_range"),
        ({"version": 1.0}, "bad_number"),
        ({"version": True}, "bad_number"),
        ({"version": "1"}, "bad_number"),
        ({"cancelled_count": -1}, "out_of_range"),
        ({"pending_at_close": 0.5}, "bad_number"),
        ({"period": "2026-13"}, "bad_text"),
        ({"period": "2026-1"}, "bad_text"),
        ({"client": "Example"}, "bad_text"),
        ({"client": "an example"}, "bad_text"),
        ({"server": "not-an-id"}, "bad_text"),
        ({"generated_at": "2026-12-01 00:05:00"}, "bad_time"),
        ({"generated_at": "2026-12-01T00:05:00+02:00"}, "bad_time"),
        ({"currencies": [{"currency": "XXX", "exponent": 4}]}, "out_of_range"),
        ({"currencies": [{"currency": "xxx", "exponent": 2}]}, "bad_text"),
        ({"refunds": []}, None),
        ({"enrollments": {"purchase": 1, "free": 1}}, "missing_field"),
        ({"days": "none"}, "bad_list"),
    ],
)
def test_each_field_is_checked(fields, refusal):
    if refusal is None:
        assert schema.parse(changed(**fields))["refunds"] == []
        return
    assert refused_with(changed(**fields)) == refusal


def test_a_missing_key_is_refused():
    data = json.loads(PAYLOAD)
    del data["refunds"]
    assert refused_with(json.dumps(data).encode()) == "missing_field"


def test_rows_are_checked():
    def with_day(**row):
        data = json.loads(PAYLOAD)
        data["days"][0].update(row)
        return json.dumps(data).encode()

    assert refused_with(with_day(day="2026-10-31")) == "day_outside_period"
    assert refused_with(with_day(day="2026-11-31")) == "bad_time"
    assert refused_with(with_day(currency="EGX")) == "unknown_currency"  # not listed in currencies
    assert refused_with(with_day(method="instapay")) == "bad_text"
    assert refused_with(with_day(method="Bank transfer")) == "bad_text"
    assert refused_with(with_day(paid_minor=300.5)) == "bad_number"
    assert refused_with(with_day(paid_minor=10**13 + 1)) == "out_of_range"
    data = json.loads(PAYLOAD)
    data["days"].append(dict(data["days"][0]))
    assert refused_with(json.dumps(data).encode()) == "duplicate_row"
    data = json.loads(PAYLOAD)
    data["currencies"].append({"currency": "XXX", "exponent": 2})
    assert refused_with(json.dumps(data).encode()) == "duplicate_row"


def test_json_tricks_are_refused():
    assert refused_with(b"not json") == "not_json"
    assert refused_with(b"[]") == "bad_shape"
    assert refused_with(PAYLOAD.replace(b'"version":1', b'"version":1,"version":2')) == "duplicate_key"
    assert refused_with(PAYLOAD.replace(b'"cancelled_count":1', b'"cancelled_count":NaN')) == "not_json"
    assert refused_with(PAYLOAD.replace(b'"cancelled_count":1', b'"cancelled_count":1e0')) == "bad_number"
    assert refused_with(b"\xff\xfe") == "not_json"


@pytest.mark.parametrize(
    "envelope",
    [
        {},
        {"payload": "", "signed_by": VECTOR["signed_by"], "sig": VECTOR["sig"]},
        {**VECTOR["envelope"], "extra": 1},
        {**VECTOR["envelope"], "signed_by": "sha1:abc"},
        {**VECTOR["envelope"], "sig": VECTOR["sig"][:-4]},
        {**VECTOR["envelope"], "sig": VECTOR["sig"] + "=="},
        {**VECTOR["envelope"], "payload": base64.b64encode(PAYLOAD).decode()},  # padded, standard alphabet
        {**VECTOR["envelope"], "public": "AAAA"},
        {**VECTOR["envelope"], "public": None},
        {**VECTOR["envelope"], "signed_by": 5},
    ],
)
def test_a_bad_envelope_is_refused(envelope):
    with pytest.raises(schema.Invalid) as caught:
        schema.parse_envelope(json.dumps(envelope).encode())
    assert str(caught.value) == "bad_envelope"
