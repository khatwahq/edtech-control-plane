"""S-V1 (design/signer.md §8; design/phase-3.md §3.1): the shared test vector.

The committed files in ``vector/`` are a public key, a file signed by the panel's signer code (``features.signer
.build_file``) and the same file with one byte changed. **No private key is committed, not even a test one**: the test
key is derived here, at test time, from a documented constant seed: the Ed25519 private key whose 32-byte seed is
``sha256(b"edtech-features test vector v1")``. Anyone can re-derive it, so it signs nothing real; no server trusts it.

The platform's verifier (``backend/core/feature_file.py``, ported check for check in ``platform_verifier.py``) accepts
the file and refuses the changed one. The platform adds the same vector to its own tests (docs/PHASES.md)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from features import signer
from tests.features import platform_verifier as platform

VECTOR = Path(__file__).resolve().parent / "vector"
SEED_TEXT = b"edtech-features test vector v1"
CLIENT = "vector-client"
VERSION = ISSUED_AT = 1764800000  # 2025-12-03 22:13:20 UTC
EXPIRES_AT = 4102444800  # 2100-01-01 00:00:00 UTC: the vector never expires
ENABLED = ["interactive_questions", "lecture_chapters"]
CHANGED_AT = 89  # the byte changed in the second file: one character of the payload's base64url text


def vector_key() -> Ed25519PrivateKey:
    return Ed25519PrivateKey.from_private_bytes(hashlib.sha256(SEED_TEXT).digest())


def _read(name: str) -> bytes:
    return (VECTOR / name).read_bytes()


def test_the_committed_file_is_reproduced_by_the_panels_signer_from_the_documented_seed():
    key = vector_key()
    public = signer.b64url_encode(key.public_key().public_bytes_raw())
    assert _read("public_key.txt").decode().strip() in (public,)
    rebuilt = signer.build_file(
        key, client=CLIENT, version=VERSION, issued_at=ISSUED_AT, expires_at=EXPIRES_AT, enabled=ENABLED
    )
    assert rebuilt == _read("features.json")


def test_the_platforms_verifier_accepts_the_panels_file():
    public = platform.load_public_key(_read("public_key.txt").decode())
    payload = platform.verify(_read("features.json"), public, client=CLIENT, now=ISSUED_AT + 60)
    assert payload == platform.Payload(CLIENT, VERSION, ISSUED_AT, EXPIRES_AT, tuple(ENABLED))


def test_the_platforms_verifier_refuses_the_file_with_one_byte_changed():
    good, changed = _read("features.json"), _read("features-one-byte-changed.json")
    assert len(good) == len(changed)
    assert [i for i in range(len(good)) if good[i] != changed[i]] == [CHANGED_AT]
    public = platform.load_public_key(_read("public_key.txt").decode())
    with pytest.raises(platform.FeatureFileError) as refused:
        platform.verify(changed, public, client=CLIENT, now=ISSUED_AT + 60)
    assert refused.value.reason == "bad_signature"


def test_the_platforms_verifier_refuses_the_file_for_another_client_or_key():
    public = platform.load_public_key(_read("public_key.txt").decode())
    with pytest.raises(platform.FeatureFileError) as refused:
        platform.verify(_read("features.json"), public, client="another-client", now=ISSUED_AT + 60)
    assert refused.value.reason == "wrong_client"
    other = Ed25519PrivateKey.generate().public_key()
    with pytest.raises(platform.FeatureFileError) as refused:
        platform.verify(_read("features.json"), other, client=CLIENT, now=ISSUED_AT + 60)
    assert refused.value.reason == "bad_signature"


def test_the_panels_own_verifier_agrees(db):
    """features.signer.read_signed_payload (the base check) agrees with the platform on both files."""
    public_raw = signer.load_public_key(_read("public_key.txt").decode())
    assert signer.read_signed_payload(_read("features.json"), public_raw)["enabled"] == ENABLED
    assert signer.read_signed_payload(_read("features-one-byte-changed.json"), public_raw) is None


def test_no_private_key_is_committed():
    for path in VECTOR.iterdir():
        text = path.read_bytes()
        assert b"PRIVATE" not in text.upper() and hashlib.sha256(SEED_TEXT).digest() not in text
        assert signer.b64url_encode(hashlib.sha256(SEED_TEXT).digest()).encode() not in text
    assert sorted(p.name for p in VECTOR.iterdir()) == [
        "features-one-byte-changed.json",
        "features.json",
        "public_key.txt",
    ]
