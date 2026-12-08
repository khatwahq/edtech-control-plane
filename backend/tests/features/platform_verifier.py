"""A Python port of the platform's verifier, for the shared test vector (design/signer.md §8, S-V1; phase-3.md §3.1).

Mirrors ``backend/core/feature_file.py`` of the platform repository (read at origin/main on 2026-12-08: ``verify``,
``read_signed_payload``, ``load_public_key``, ``b64url_decode``), check for check and in the same order, so a file this
accepts is one the platform's own verifier accepts. Test code only: the panel's signer never imports it. If the
platform's verifier changes, change this port in the same way (and the platform adds the same vector to its tests).
"""

from __future__ import annotations

import base64
import binascii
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
_PARSE_ERRORS = (UnicodeDecodeError, ValueError, RecursionError, OverflowError, TypeError, MemoryError)
_B64URL = re.compile(r"^[A-Za-z0-9_-]*={0,2}$")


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


def read_signed_payload(raw: bytes, public_key: Ed25519PublicKey) -> dict:
    if len(raw) > MAX_FILE_BYTES:
        raise FeatureFileError("too_large", f"{len(raw)} bytes")
    try:
        envelope = json.loads(raw.decode("utf-8"))
    except _PARSE_ERRORS as exc:
        raise FeatureFileError("bad_json", exc.__class__.__name__) from exc
    if not isinstance(envelope, dict) or envelope.get("format") != FORMAT:
        raise FeatureFileError("bad_format", f'expected an object with "format": "{FORMAT}"')
    if "signature" not in envelope or "payload" not in envelope:
        raise FeatureFileError("unsigned", 'no "signature" / "payload"')
    try:
        payload_bytes = b64url_decode(envelope["payload"])
        signature = b64url_decode(envelope["signature"])
    except (ValueError, binascii.Error) as exc:
        raise FeatureFileError("bad_encoding", exc.__class__.__name__) from exc
    try:
        public_key.verify(signature, SIGNING_PREFIX + payload_bytes)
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
    )
