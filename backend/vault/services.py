"""Encryption of secret fields and keys derived from a KEK (SECURITY_AND_PERMISSIONS.md §3).

AES-256-GCM with one KEK per purpose, read from the environment through settings. Phase 1 has ``DATA_KEK`` only (TOTP
seeds; later HEALTH_TOKENs and heartbeat keys); ``SSH_KEK`` arrives with the ssh-worker. Every encrypted value stores
``key_version``, ``nonce``, ``ciphertext`` and ``fingerprint``; the AAD is ``table|row id|field|key_version``, so a
ciphertext copied to another row or field does not decrypt. Plaintext never leaves this module except to the caller
that asked for it; nothing here logs.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import os
from dataclasses import dataclass

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

KEY_VERSION = 1  # stored with every value; a rotation job (Later list) re-wraps old versions
_NONCE_BYTES = 12


class DecryptionError(Exception):
    """The value does not decrypt with this KEK for this row and field (tampered, moved or wrong key)."""


@dataclass(frozen=True)
class EncryptedValue:
    key_version: int
    nonce: bytes
    ciphertext: bytes
    fingerprint: str


def parse_kek(value: str, name: str = "DATA_KEK") -> bytes:
    """A KEK is 32 random bytes, urlsafe-base64 encoded (``python -c "import secrets, base64;
    print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"``)."""
    if not value:
        raise ImproperlyConfigured(f"{name} is missing")
    try:
        raw = base64.urlsafe_b64decode(value.encode("ascii"))
    except (binascii.Error, UnicodeEncodeError, ValueError) as exc:
        raise ImproperlyConfigured(f"{name} must be urlsafe base64") from exc
    if len(raw) != 32:
        raise ImproperlyConfigured(f"{name} must decode to exactly 32 bytes")
    return raw


def _data_kek() -> bytes:
    return parse_kek(settings.DATA_KEK)


def derive_key(purpose: str) -> bytes:
    """A 32-byte key for one purpose (a pepper, a fingerprint key), derived from DATA_KEK with HKDF-SHA256."""
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=f"cp/{purpose}".encode()).derive(_data_kek())


def keyed_digest(purpose: str, value: str | bytes) -> str:
    """HMAC-SHA256 of ``value`` with the key for ``purpose``, hex. For values stored only as a digest (recovery
    codes, single-use link tokens, session secrets)."""
    data = value.encode("utf-8") if isinstance(value, str) else value
    return hmac.new(derive_key(purpose), data, hashlib.sha256).hexdigest()


def _aad(table: str, row_id: str, field: str, key_version: int) -> bytes:
    return f"{table}|{row_id}|{field}|{key_version}".encode()


def encrypt(plaintext: bytes, *, table: str, row_id: str, field: str) -> EncryptedValue:
    nonce = os.urandom(_NONCE_BYTES)
    ciphertext = AESGCM(_data_kek()).encrypt(nonce, plaintext, _aad(table, str(row_id), field, KEY_VERSION))
    fingerprint = keyed_digest("fingerprint", plaintext)[:16]
    return EncryptedValue(KEY_VERSION, nonce, ciphertext, fingerprint)


def decrypt(value: EncryptedValue, *, table: str, row_id: str, field: str) -> bytes:
    if value.key_version != KEY_VERSION:
        raise DecryptionError("unknown key version")
    try:
        return AESGCM(_data_kek()).decrypt(
            bytes(value.nonce), bytes(value.ciphertext), _aad(table, str(row_id), field, value.key_version)
        )
    except Exception as exc:  # InvalidTag and friends: never say more
        raise DecryptionError("value does not decrypt") from exc
