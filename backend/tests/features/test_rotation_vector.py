"""P-ROT: the shared rotation test vector (design/signer.md §6.1, §8 S-V7; the platform's design check, P-ROT.md §4.1
and §6), and the agreed format (Supervisor 16:40).

The committed files in ``rotation_vector/`` are two public keys, a rotation file, the features file paired with it and
the rotation file with one byte changed. **No private key is committed, not even a test one.** Both test keys are
derived here, at test time, from documented constants, so anyone can re-derive them and no server trusts them:

- the old key is S-V1's: the Ed25519 key whose 32-byte seed is ``sha256(b"edtech-features test vector v1")``;
- the new key's seed is ``sha256(b"edtech-features rotation vector v1")``.

The rotation file moves ``vector-client`` from the old key to the new one (signed by the old key); the paired file is
S-V1's set re-signed by the new key with only version, issued_at and expires_at changed. The port of the platform's
rotation rules (``platform_verifier.verify_rotation``, P-ROT.md §4.1's order) accepts the file and refuses the changed
copy. The platform commits the same bytes in its own tests (docs/PHASES.md)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from features import signer
from tests.features import platform_verifier as platform

VECTOR = Path(__file__).resolve().parent / "rotation_vector"
FEATURES_VECTOR = Path(__file__).resolve().parent / "vector"
OLD_SEED = b"edtech-features test vector v1"
NEW_SEED = b"edtech-features rotation vector v1"
CLIENT = "vector-client"
ISSUED_AT = 1764800000  # 2025-12-03 22:13:20 UTC, S-V1's issued_at
EXPIRES_AT = ISSUED_AT + 7 * 24 * 3600  # the longest lifetime the platform accepts
PAIRED_VERSION = ISSUED_AT + 1  # max(last + 1, now): S-V1's version was ISSUED_AT
PAIRED_EXPIRES_AT = ISSUED_AT + 30 * 24 * 3600
ENABLED = ["interactive_questions", "lecture_chapters"]
OLD_FINGERPRINT = "sha256:fcf6b0fd417569d6d975bc5aa980a20b6cc685deeb7e37eef9ec3ca7c222f5ed"
NEW_FINGERPRINT = "sha256:8cbd66f5d5d2cb48b1539d81ee759c662381a78b7d8cf446efbadf3a1c0fe25e"
CHANGED_AT = 98  # the byte changed in the copy: one character of the payload's base64url text
NOW = ISSUED_AT + 60
FILES = [
    "README.md",
    "features-new-key.json",
    "new_public_key.txt",
    "old_public_key.txt",
    "rotation-one-byte-changed.json",
    "rotation.json",
]


def _key(seed: bytes) -> Ed25519PrivateKey:
    return Ed25519PrivateKey.from_private_bytes(hashlib.sha256(seed).digest())


def _read(name: str) -> bytes:
    return (VECTOR / name).read_bytes()


def _public(name: str):
    return platform.load_public_key(_read(name).decode())


def _envelope(fmt: str, payload: bytes, signature: bytes) -> bytes:
    body = {"format": fmt, "payload": signer.b64url_encode(payload), "signature": signer.b64url_encode(signature)}
    return (json.dumps(body, indent=2) + "\n").encode()


def _payload_of(raw: bytes) -> bytes:
    return signer.b64url_decode(json.loads(raw)["payload"])


def _signature_of(raw: bytes) -> bytes:
    return signer.b64url_decode(json.loads(raw)["signature"])


# --- the committed bytes --------------------------------------------------------------------------------------------


def test_the_committed_files_are_reproduced_by_the_panels_signer_from_the_documented_seeds():
    old, new = _key(OLD_SEED), _key(NEW_SEED)
    old_raw, new_raw = old.public_key().public_bytes_raw(), new.public_key().public_bytes_raw()
    assert _read("old_public_key.txt") == (signer.b64url_encode(old_raw) + "\n").encode()
    assert _read("new_public_key.txt") == (signer.b64url_encode(new_raw) + "\n").encode()
    assert _read("old_public_key.txt") == (FEATURES_VECTOR / "public_key.txt").read_bytes()  # S-V1's key
    rotation = signer.build_rotation_file(
        old, client=CLIENT, new_public_raw=new_raw, issued_at=ISSUED_AT, expires_at=EXPIRES_AT
    )
    assert rotation == _read("rotation.json")
    paired = signer.build_file(
        new, client=CLIENT, version=PAIRED_VERSION, issued_at=ISSUED_AT, expires_at=PAIRED_EXPIRES_AT, enabled=ENABLED
    )
    assert paired == _read("features-new-key.json")


def test_the_format_is_the_agreed_one_byte_for_byte():
    raw = _read("rotation.json")
    assert len(raw) <= 65536 and raw.endswith(b"}\n")
    envelope = json.loads(raw)
    assert list(envelope) == ["format", "payload", "signature"] and envelope["format"] == "edtech-features-rotation/1"
    payload = _payload_of(raw)
    data = json.loads(payload)
    assert payload == json.dumps(data, separators=(",", ":"), sort_keys=True).encode()  # compact, sorted keys
    assert data == {
        "client": CLIENT,
        "expires_at": EXPIRES_AT,
        "issued_at": ISSUED_AT,
        "new_fingerprint": NEW_FINGERPRINT,
        "new_public_key": _read("new_public_key.txt").decode().strip(),
        "not_before": ISSUED_AT,  # not_before defaults to issued_at
        "old_fingerprint": OLD_FINGERPRINT,
    }
    assert len(data["new_public_key"]) == 43 and "=" not in data["new_public_key"]
    signed = b"edtech-features-rotation/1\n" + payload
    _key(OLD_SEED).public_key().verify(_signature_of(raw), signed)  # raises if not


def test_fingerprints_are_sha256_of_the_32_raw_bytes_in_lowercase_hex():
    for seed, expected in ((OLD_SEED, OLD_FINGERPRINT), (NEW_SEED, NEW_FINGERPRINT)):
        raw = _key(seed).public_key().public_bytes_raw()
        assert signer.fingerprint_of(raw) == platform.fingerprint(raw) == expected
        assert expected in ("sha256:" + hashlib.sha256(raw).hexdigest(),) and len(expected) == 71


# --- the platform's rules (port) -------------------------------------------------------------------------------------


def test_the_platforms_rotation_rules_accept_the_panels_file():
    result = platform.verify_rotation(_read("rotation.json"), _public("old_public_key.txt"), client=CLIENT, now=NOW)
    new_raw = _public("new_public_key.txt").public_bytes_raw()
    assert result == platform.RotationPayload(
        CLIENT, OLD_FINGERPRINT, new_raw, NEW_FINGERPRINT, ISSUED_AT, ISSUED_AT, EXPIRES_AT
    )


def test_the_platforms_rotation_rules_refuse_the_copy_with_one_byte_changed():
    good, changed = _read("rotation.json"), _read("rotation-one-byte-changed.json")
    assert len(good) == len(changed)
    assert [i for i in range(len(good)) if good[i] != changed[i]] == [CHANGED_AT]
    with pytest.raises(platform.FeatureFileError) as refused:
        platform.verify_rotation(changed, _public("old_public_key.txt"), client=CLIENT, now=NOW)
    assert refused.value.reason == "bad_signature"


def test_the_paired_file_verifies_with_the_new_key_only():
    """S-V7: after the rotation the server trusts the new key: the paired file verifies, and S-V1's file (the old key)
    is refused."""
    paired = platform.verify(_read("features-new-key.json"), _public("new_public_key.txt"), client=CLIENT, now=NOW)
    assert paired == platform.Payload(CLIENT, PAIRED_VERSION, ISSUED_AT, PAIRED_EXPIRES_AT, tuple(ENABLED))
    old_file = (FEATURES_VECTOR / "features.json").read_bytes()
    with pytest.raises(platform.FeatureFileError) as refused:
        platform.verify(old_file, _public("new_public_key.txt"), client=CLIENT, now=NOW)
    assert refused.value.reason == "bad_signature"
    with pytest.raises(platform.FeatureFileError):
        platform.verify(_read("features-new-key.json"), _public("old_public_key.txt"), client=CLIENT, now=NOW)
    old_version = json.loads(_payload_of(old_file))["version"]
    assert paired.version == old_version + 1 and list(paired.enabled) == json.loads(_payload_of(old_file))["enabled"]


def test_a_features_signature_never_verifies_as_a_rotation_nor_the_reverse():
    """The domain prefix: the same key, the same bytes, another format: refused both ways."""
    old_public = _public("old_public_key.txt")
    features_file = (FEATURES_VECTOR / "features.json").read_bytes()
    as_rotation = _envelope("edtech-features-rotation/1", _payload_of(features_file), _signature_of(features_file))
    with pytest.raises(platform.FeatureFileError) as refused:
        platform.verify_rotation(as_rotation, old_public, client=CLIENT, now=NOW)
    assert refused.value.reason == "bad_signature"
    rotation = _read("rotation.json")
    as_features = _envelope("edtech-features/1", _payload_of(rotation), _signature_of(rotation))
    with pytest.raises(platform.FeatureFileError) as refused:
        platform.verify(as_features, old_public, client=CLIENT, now=NOW)
    assert refused.value.reason == "bad_signature"
    # and the formats themselves are not interchangeable
    with pytest.raises(platform.FeatureFileError) as refused:
        platform.verify_rotation(features_file, old_public, client=CLIENT, now=NOW)
    assert refused.value.reason == "bad_format"
    with pytest.raises(platform.FeatureFileError) as refused:
        platform.verify(rotation, old_public, client=CLIENT, now=NOW)
    assert refused.value.reason == "bad_format"
    # the panel's own reader agrees
    old_raw = signer.load_public_key(_read("old_public_key.txt").decode())
    rotation_kw = {"fmt": signer.ROTATION_FORMAT, "prefix": signer.ROTATION_PREFIX}
    assert signer.read_signed_payload(rotation, old_raw, **rotation_kw)["new_fingerprint"] == NEW_FINGERPRINT
    assert signer.read_signed_payload(as_rotation, old_raw, **rotation_kw) is None
    assert signer.read_signed_payload(as_features, old_raw) is None
    assert signer.read_signed_payload(_read("rotation-one-byte-changed.json"), old_raw, **rotation_kw) is None


def _crafted(private: Ed25519PrivateKey, **changes) -> bytes:
    """A rotation signed by ``private`` with fields changed: the port's checks after the signature."""
    data = json.loads(_payload_of(_read("rotation.json"))) | changes
    payload = json.dumps(data, separators=(",", ":"), sort_keys=True).encode()
    return _envelope(signer.ROTATION_FORMAT, payload, private.sign(signer.ROTATION_PREFIX + payload))


OTHER = Ed25519PrivateKey.from_private_bytes(hashlib.sha256(b"edtech-features rotation vector other").digest())
OTHER_RAW = OTHER.public_key().public_bytes_raw()


@pytest.mark.parametrize(
    ("changes", "now", "reason"),
    [
        ({"client": "another-client"}, NOW, "wrong_client"),
        ({"client": ""}, NOW, "bad_payload"),
        ({"old_fingerprint": platform.fingerprint(OTHER_RAW)}, NOW, "stale_rotation"),
        ({"new_fingerprint": platform.fingerprint(OTHER_RAW)}, NOW, "bad_new_key"),
        ({"new_public_key": signer.b64url_encode(OTHER_RAW) + "="}, NOW, "bad_new_key"),
        ({"new_public_key": signer.b64url_encode(b"x" * 31)}, NOW, "bad_new_key"),
        (
            {"new_public_key": "_read_old_", "new_fingerprint": OLD_FINGERPRINT},
            NOW,
            "same_key",
        ),
        ({"issued_at": True}, NOW, "bad_payload"),
        ({"expires_at": -1}, NOW, "bad_payload"),
        ({"not_before": ISSUED_AT - 1}, NOW, "bad_payload"),
        ({"not_before": EXPIRES_AT}, NOW, "bad_payload"),
        ({}, ISSUED_AT - 301, "not_yet_valid"),
        ({"not_before": ISSUED_AT + 3600}, ISSUED_AT + 3600 - 301, "not_yet_valid"),
        ({}, EXPIRES_AT, "expired"),
        ({"expires_at": EXPIRES_AT + 1}, NOW, "lifetime_too_long"),
    ],
)
def test_the_ported_rules_refuse_in_their_order(changes, now, reason):
    if changes.get("new_public_key") == "_read_old_":
        changes = changes | {"new_public_key": _read("old_public_key.txt").decode().strip()}
    raw = _crafted(_key(OLD_SEED), **changes)
    with pytest.raises(platform.FeatureFileError) as refused:
        platform.verify_rotation(raw, _public("old_public_key.txt"), client=CLIENT, now=now)
    assert refused.value.reason == reason


def test_the_ported_rules_refuse_another_key_a_replay_oversize_and_junk():
    old_public = _public("old_public_key.txt")
    with pytest.raises(platform.FeatureFileError) as refused:  # signed by a key this server does not trust
        platform.verify_rotation(_read("rotation.json"), OTHER.public_key(), client=CLIENT, now=NOW)
    assert refused.value.reason == "bad_signature"
    with pytest.raises(platform.FeatureFileError) as refused:  # the installer's rotation_state (P-ROT.md §4.3)
        platform.verify_rotation(_read("rotation.json"), old_public, client=CLIENT, now=NOW, last_issued_at=ISSUED_AT)
    assert refused.value.reason == "rotation_rollback"
    platform.verify_rotation(_read("rotation.json"), old_public, client=CLIENT, now=NOW, last_issued_at=ISSUED_AT - 1)
    with pytest.raises(platform.FeatureFileError) as refused:
        platform.verify_rotation(b" " * 65537, old_public, client=CLIENT, now=NOW)
    assert refused.value.reason == "too_large"
    with pytest.raises(platform.FeatureFileError) as refused:
        platform.verify_rotation(b"not json", old_public, client=CLIENT, now=NOW)
    assert refused.value.reason == "bad_json"


def test_no_private_key_is_committed():
    seeds = [hashlib.sha256(seed).digest() for seed in (OLD_SEED, NEW_SEED)]
    for path in VECTOR.iterdir():
        text = path.read_bytes()
        assert b"PRIVATE" not in text.upper()
        for seed in seeds:
            assert seed not in text and seed.hex().encode() not in text
            assert signer.b64url_encode(seed).encode() not in text
    assert sorted(p.name for p in VECTOR.iterdir()) == FILES
