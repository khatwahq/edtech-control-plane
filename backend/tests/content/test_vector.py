"""The shared test vector of ``edtech-content/1`` (docs/design/client-content.md §2.1). The platform tests the same
bytes.

In ``vector/``: a public key, a content file, the same file with one byte changed, the one picture it names and the
invented catalog it was checked against. **No private key is committed, not even a test one**: as for the features
vector, the test key is derived here from a documented constant, the Ed25519 key whose 32-byte seed is
``sha256(b"edtech-content test vector v1")``. Anyone can re-derive it, so it signs nothing real."""

from __future__ import annotations

import base64
import hashlib
import json
from types import SimpleNamespace

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from content import checks, documents, payload, pictures
from features import signer
from tests.content.kit import CATALOG, LANDING, VECTOR, flat_png

SEED_TEXT = b"edtech-content test vector v1"
CHANGED_AT = 99  # one character of the payload's base64url text
LOGO = flat_png(4, 3, b"\x0a\x7f\x5a")
HEADER = {
    "client": "vector-client",
    "server": "vector-server",
    "revision": 7,
    "issued_at": 1764800000,  # 2025-12-03 22:13:20 UTC
    "min_platform": "v9.3.0",
}
DRAFT = {
    "strings": {"ar": {"home.title": "أهلاً بيك في المنصة"}, "en": {"home.greeting": "Good morning {{name}}"}},
    "contacts": {
        "phone": "+10000000000",
        "email": "hello@academy.example",
        "facebook": "https://www.facebook.com/example.academy",
    },
    "page": {"ar": {"title": "أكاديمية المثال"}, "en": {"title": "Example Academy", "description": "Lessons & exams"}},
    "landing": LANDING,
    "assets": {"logo": hashlib.sha256(LOGO).hexdigest()},
}


def key() -> Ed25519PrivateKey:
    return Ed25519PrivateKey.from_private_bytes(hashlib.sha256(SEED_TEXT).digest())


def built() -> dict[str, bytes]:
    row = SimpleNamespace(sha256=DRAFT["assets"]["logo"], size=len(LOGO), file_type="png", width=4, height=3)
    stored = {row.sha256: row}
    assert checks.problems(DRAFT, CATALOG, stored) == []
    assert documents.min_platform(DRAFT, CATALOG) in (HEADER["min_platform"],)
    body = payload.build_payload(documents.published(DRAFT, stored), **HEADER)
    good = payload.envelope(body, key().sign(payload.signed_bytes(body)))
    changed = bytearray(good)
    changed[CHANGED_AT] = ord("A") if changed[CHANGED_AT] != ord("A") else ord("B")
    return {
        "content.json": good,
        "content-one-byte-changed.json": bytes(changed),
        "logo.png": LOGO,
        "public_key.txt": payload._b64url(key().public_key().public_bytes_raw()).encode() + b"\n",
    }


def _read(name: str) -> bytes:
    return (VECTOR / name).read_bytes()


def _opened(raw: bytes) -> tuple[bytes, bytes]:
    body = json.loads(raw)
    assert list(body) == ["format", "payload", "signature"] and body["format"] == "edtech-content/1"
    return tuple(base64.urlsafe_b64decode(body[name] + "=" * (-len(body[name]) % 4)) for name in list(body)[1:])


def _public() -> Ed25519PublicKey:
    return Ed25519PublicKey.from_public_bytes(base64.urlsafe_b64decode(_read("public_key.txt").strip() + b"="))


def test_the_committed_files_are_what_the_panel_builds():
    assert {name: _read(name) for name in built()} == built()
    assert sorted(path.name for path in VECTOR.iterdir()) == sorted([*built(), "content-catalog.json"])


def test_the_payload_is_the_designs():
    body, signature = _opened(_read("content.json"))
    _public().verify(signature, b"edtech-content/1\n" + body)
    data = json.loads(body)
    assert body == json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
    assert "أهلاً".encode() in body  # Arabic as it is, not as \u escapes
    assert {name: data[name] for name in HEADER} == HEADER
    assert set(data) == {*HEADER, "strings", "contacts", "page", "landing", "assets"}
    # guard: not-a-secret: the public hash of the committed test picture
    assert data["assets"] == [
        {
            "slot": "logo",
            "sha256": hashlib.sha256(_read("logo.png")).hexdigest(),
            "bytes": len(_read("logo.png")),
            "type": "png",
            "width": 4,
            "height": 3,
        }
    ]
    made = pictures.clean(_read("logo.png"))
    assert (made.file_type, made.width, made.height) == ("png", 4, 3)


def test_one_changed_byte_is_refused():
    good, changed = _read("content.json"), _read("content-one-byte-changed.json")
    assert [i for i in range(len(good)) if good[i] != changed[i]] == [CHANGED_AT] and len(good) == len(changed)
    body, signature = _opened(changed)
    with pytest.raises(InvalidSignature):
        _public().verify(signature, payload.signed_bytes(body))


def test_a_content_signature_is_not_a_features_signature_nor_the_reverse():
    body, signature = _opened(_read("content.json"))
    with pytest.raises(InvalidSignature):
        _public().verify(signature, signer.SIGNING_PREFIX + body)
    with pytest.raises(InvalidSignature):
        _public().verify(key().sign(signer.SIGNING_PREFIX + body), payload.signed_bytes(body))
    as_features = _read("content.json").replace(b"edtech-content/1", b"edtech-features/1")
    assert signer.read_signed_payload(as_features, key().public_key().public_bytes_raw()) is None


def test_no_private_key_is_committed():
    seed = hashlib.sha256(SEED_TEXT).digest()
    for path in VECTOR.iterdir():
        data = path.read_bytes()
        assert b"PRIVATE" not in data.upper() and seed not in data and seed.hex().encode() not in data
        assert payload._b64url(seed).encode() not in data


# --- the builder ----------------------------------------------------------------------------------------------------


def test_the_largest_document_fits_the_file():
    room = payload.MAX_DOCUMENT_BYTES - len(payload.canonical({"strings": {"ar": {"k": ""}}}))
    document = {"strings": {"ar": {"k": "a" * room}}}
    assert len(payload.canonical(document)) == payload.MAX_DOCUMENT_BYTES and checks.size_problem(document) == []
    longest = {"client": "c" * 63, "server": "s" * 63, "revision": 2**63 - 1, "issued_at": 2**63 - 1}
    body = payload.build_payload(document, **longest, min_platform="v999999.999999.999999")
    assert len(payload.envelope(body, b"s" * 64)) <= payload.MAX_FILE_BYTES
    document["strings"]["ar"]["k"] += "a"
    assert checks.size_problem(document) == [{"key": "document", "code": "too_big"}]
    with pytest.raises(ValueError, match="512 KB"):
        payload.envelope(b"a" * payload.MAX_FILE_BYTES, b"")


@pytest.mark.parametrize(
    "change",
    [
        {"client": "Vector Client"},
        {"server": ""},
        {"revision": 0},
        {"revision": True},
        {"issued_at": 1.0},
        {"min_platform": "9.3"},
        {"document": {"client": "another-client"}},
    ],
)
def test_the_builder_refuses_a_header_out_of_form(change):
    with pytest.raises(ValueError):
        payload.build_payload(**{"document": {}, **HEADER, **change})
