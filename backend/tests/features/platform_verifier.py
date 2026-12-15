"""A Python port of the platform's verifier, for the shared test vector (design/signer.md §8, S-V1; phase-3.md §3.1).

Mirrors ``backend/core/feature_file.py`` of the platform repository (read at origin/main on 2026-12-08: ``verify``,
``read_signed_payload``, ``load_public_key``, ``b64url_decode``), check for check and in the same order, so a file this
accepts is one the platform's own verifier accepts. Test code only: the panel's signer never imports it. If the
platform's verifier changes, change this port in the same way (and the platform adds the same vector to its tests).

``support_whatsapp_url`` (the optional top-level field, platform main at 2026-12-10: ``SUPPORT_WHATSAPP``,
``support_link``): read only after the signature, the same allow-list as the panel's ``fleet.validators``; a value
outside it is None, never a failure.

``verify_rotation`` (P-ROT): the platform has not built it yet. It follows the format agreed with the platform
(Supervisor 16:40) and the check order of the platform's design check, P-ROT.md §4.1, check for check, with its reason
codes. The fields' types are checked right after the signature (``bad_payload``), as ``verify`` does for a features
file. When the platform's ``feature_file.verify_rotation`` lands, change this port to match it exactly.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
from dataclasses import dataclass

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

FORMAT = "edtech-features/1"
SIGNING_PREFIX = b"edtech-features/1\n"
MAX_FILE_BYTES = 64 * 1024
MAX_CLOCK_SKEW = 300
MAX_INT = 2**63 - 1
ROTATION_FORMAT = "edtech-features-rotation/1"
ROTATION_PREFIX = b"edtech-features-rotation/1\n"
MAX_ROTATION_LIFETIME = 7 * 24 * 3600
_KEY_TEXT = re.compile(r"^[A-Za-z0-9_-]{43}$")
_PARSE_ERRORS = (UnicodeDecodeError, ValueError, RecursionError, OverflowError, TypeError, MemoryError)
_B64URL = re.compile(r"^[A-Za-z0-9_-]*={0,2}$")
SUPPORT_WHATSAPP = re.compile(r"\Ahttps://chat\.whatsapp\.com/[A-Za-z0-9]{20,24}\Z")
SUPPORT_WHATSAPP_MAX = 64


def support_link(value) -> str | None:
    if isinstance(value, str) and len(value) <= SUPPORT_WHATSAPP_MAX and SUPPORT_WHATSAPP.match(value):
        return value
    return None


class FeatureFileError(ValueError):
    def __init__(self, reason: str, detail: str = ""):
        self.reason = reason
        super().__init__(f"{reason}: {detail}" if detail else reason)


@dataclass(frozen=True)
class Payload:
    client: str
    version: int
    issued_at: int
    expires_at: int
    enabled: tuple[str, ...]
    support_whatsapp_url: str | None = None


def b64url_decode(text: str) -> bytes:
    if not isinstance(text, str) or not _B64URL.match(text):
        raise ValueError("not base64url")
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def load_public_key(text: str) -> Ed25519PublicKey:
    try:
        cleaned = (text or "").strip()
        raw = base64.b64decode(cleaned, validate=True) if ("+" in cleaned or "/" in cleaned) else b64url_decode(cleaned)
        if len(raw) != 32:
            raise ValueError(f"{len(raw)} bytes, expected 32")
        return Ed25519PublicKey.from_public_bytes(raw)
    except (ValueError, binascii.Error) as exc:
        raise FeatureFileError("bad_public_key", str(exc)) from exc


def _int(data: dict, name: str, minimum: int = 0) -> int:
    value = data.get(name)
    if type(value) is not int or not minimum <= value <= MAX_INT:
        raise FeatureFileError("bad_payload", f'"{name}" must be an integer from {minimum} to 2^63-1')
    return value


def read_signed_payload(
    raw: bytes, public_key: Ed25519PublicKey, *, fmt: str = FORMAT, prefix: bytes = SIGNING_PREFIX
) -> dict:
    if len(raw) > MAX_FILE_BYTES:
        raise FeatureFileError("too_large", f"{len(raw)} bytes")
    try:
        envelope = json.loads(raw.decode("utf-8"))
    except _PARSE_ERRORS as exc:
        raise FeatureFileError("bad_json", exc.__class__.__name__) from exc
    if not isinstance(envelope, dict) or envelope.get("format") != fmt:
        raise FeatureFileError("bad_format", f'expected an object with "format": "{fmt}"')
    if "signature" not in envelope or "payload" not in envelope:
        raise FeatureFileError("unsigned", 'no "signature" / "payload"')
    try:
        payload_bytes = b64url_decode(envelope["payload"])
        signature = b64url_decode(envelope["signature"])
    except (ValueError, binascii.Error) as exc:
        raise FeatureFileError("bad_encoding", exc.__class__.__name__) from exc
    try:
        public_key.verify(signature, prefix + payload_bytes)
    except InvalidSignature as exc:
        raise FeatureFileError("bad_signature") from exc
    try:
        data = json.loads(payload_bytes.decode("utf-8"))
    except _PARSE_ERRORS as exc:
        raise FeatureFileError("bad_payload", exc.__class__.__name__) from exc
    if not isinstance(data, dict):
        raise FeatureFileError("bad_payload", "payload is not an object")
    return data


def verify(raw: bytes, public_key: Ed25519PublicKey, *, client: str, now: float, grace: int = 0) -> Payload:
    data = read_signed_payload(raw, public_key)
    if not isinstance(data.get("client"), str) or not data["client"]:
        raise FeatureFileError("bad_payload", '"client" must be a non-empty string')
    version = _int(data, "version", minimum=1)
    issued_at = _int(data, "issued_at")
    expires_at = _int(data, "expires_at")
    enabled = data.get("enabled")
    if not isinstance(enabled, list) or not all(isinstance(k, str) for k in enabled):
        raise FeatureFileError("bad_payload", '"enabled" must be a list of strings')
    if data["client"] != client:
        raise FeatureFileError("wrong_client", f"the file is signed for another client, this server is {client!r}")
    if expires_at <= issued_at:
        raise FeatureFileError("bad_payload", "expires_at is not after issued_at")
    if issued_at > now + MAX_CLOCK_SKEW:
        raise FeatureFileError("not_yet_valid", f"issued_at {issued_at} is in the future")
    if now >= expires_at + max(grace, 0):
        raise FeatureFileError("expired", f"expired at {expires_at}")
    return Payload(
        client=data["client"],
        version=version,
        issued_at=issued_at,
        expires_at=expires_at,
        enabled=tuple(dict.fromkeys(enabled)),
        support_whatsapp_url=support_link(data.get("support_whatsapp_url")),
    )


# --- P-ROT: the rotation file (P-ROT.md §4.1) -----------------------------------------------------------------------


@dataclass(frozen=True)
class RotationPayload:
    client: str
    old_fingerprint: str
    new_public_key: bytes  # the 32 raw bytes
    new_fingerprint: str
    issued_at: int
    not_before: int
    expires_at: int


def fingerprint(public_raw: bytes) -> str:
    """``"sha256:" + hex(SHA-256(32 raw public key bytes))`` (P-ROT.md §4.1, Q2)."""
    return "sha256:" + hashlib.sha256(public_raw).hexdigest()


def _raw(public_key: Ed25519PublicKey) -> bytes:
    return public_key.public_bytes_raw()


def verify_rotation(
    raw: bytes, trusted_key: Ed25519PublicKey, *, client: str, now: float, last_issued_at: int | None = None
) -> RotationPayload:
    """P-ROT.md §4.1's checks, in its order. ``last_issued_at`` is the installer's ``rotation_state`` (check 11, §4.3);
    None when no rotation was ever accepted."""
    # 1. the envelope and the signature against the currently trusted key, before any field is read
    data = read_signed_payload(raw, trusted_key, fmt=ROTATION_FORMAT, prefix=ROTATION_PREFIX)
    for name in ("client", "old_fingerprint", "new_public_key", "new_fingerprint"):
        if not isinstance(data.get(name), str) or not data[name]:
            raise FeatureFileError("bad_payload", f'"{name}" must be a non-empty string')
    issued_at = _int(data, "issued_at")
    not_before = _int(data, "not_before")
    expires_at = _int(data, "expires_at")
    # 2. this server's client
    if data["client"] != client:
        raise FeatureFileError("wrong_client", f"the rotation is for another client, this server is {client!r}")
    # 3. it rotates away from the key this server trusts now
    if data["old_fingerprint"] != fingerprint(_raw(trusted_key)):
        raise FeatureFileError("stale_rotation", "old_fingerprint is not the trusted key")
    # 4. the new key: 32 bytes as 43 base64url characters, and its fingerprint
    text = data["new_public_key"]
    try:
        if not _KEY_TEXT.match(text):
            raise ValueError("not 43 base64url characters")
        new_raw = b64url_decode(text)
        if len(new_raw) != 32:
            raise ValueError("not 32 bytes")
        Ed25519PublicKey.from_public_bytes(new_raw)
    except (ValueError, binascii.Error) as exc:
        raise FeatureFileError("bad_new_key", str(exc)) from exc
    if fingerprint(new_raw) != data["new_fingerprint"]:
        raise FeatureFileError("bad_new_key", "new_fingerprint does not match new_public_key")
    # 5. a new key
    if new_raw == _raw(trusted_key):
        raise FeatureFileError("same_key")
    # 6. times in order
    if not issued_at <= not_before < expires_at:
        raise FeatureFileError("bad_payload", "issued_at <= not_before < expires_at does not hold")
    # 7. and 8. not from the future, not before not_before
    if issued_at > now + MAX_CLOCK_SKEW:
        raise FeatureFileError("not_yet_valid", f"issued_at {issued_at} is in the future")
    if now < not_before - MAX_CLOCK_SKEW:
        raise FeatureFileError("not_yet_valid", f"not before {not_before}")
    # 9. not expired
    if now >= expires_at:
        raise FeatureFileError("expired", f"expired at {expires_at}")
    # 10. short-lived: a buggy or compromised signer cannot mint a long-lived rotation
    if expires_at - issued_at > MAX_ROTATION_LIFETIME:
        raise FeatureFileError("lifetime_too_long", f"{expires_at - issued_at} s")
    # 11. anti-replay (the installer's rotation_state, §4.3)
    if last_issued_at is not None and issued_at <= last_issued_at:
        raise FeatureFileError("rotation_rollback", f"issued_at {issued_at} <= {last_issued_at}")
    return RotationPayload(
        data["client"], data["old_fingerprint"], new_raw, data["new_fingerprint"], issued_at, not_before, expires_at
    )
