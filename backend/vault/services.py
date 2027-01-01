"""Encryption of secret fields and keys derived from a KEK (SECURITY_AND_PERMISSIONS.md §3).

AES-256-GCM with one KEK per purpose, read from the environment through settings: ``DATA_KEK`` (TOTP seeds, the
peppers, the audit chain; decision 33 retired HEALTH_TOKENs and heartbeat keys) and, since phase 3 PR 3e, ``SSH_KEK``
(the per-server SSH private keys, ``fleet.ServerCredential``; decision 25), which only the ssh-worker holds: ``web``
and ``worker`` run without it, and ``encrypt_ssh``/``decrypt_ssh`` then raise ``SshKekMissing``. Every encrypted value
stores ``key_version``, ``nonce``, ``ciphertext`` and ``fingerprint``; the AAD is ``table|row id|field|key_version``
(with an ``ssh|`` prefix under ``SSH_KEK``), so a ciphertext copied to another row or field, or from one KEK to the
other, does not decrypt. Plaintext never leaves this module except to the caller that asked for it; nothing here
logs.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import os
import re
from dataclasses import dataclass

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from core.security import constant_time_equals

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
    if not re.fullmatch(r"[A-Za-z0-9_-]+={0,2}", value):
        raise ImproperlyConfigured(f"{name} must be urlsafe base64")
    try:
        raw = base64.urlsafe_b64decode(value.encode("ascii"))
    except (binascii.Error, UnicodeEncodeError, ValueError) as exc:
        raise ImproperlyConfigured(f"{name} must be urlsafe base64") from exc
    if len(raw) != 32:
        raise ImproperlyConfigured(f"{name} must decode to exactly 32 bytes")
    if not constant_time_equals(base64.urlsafe_b64encode(raw).decode(), value):
        raise ImproperlyConfigured(f"{name} must be canonical urlsafe base64")
    return raw


def parse_ring(current_id: int, current: str, retired: str) -> dict[int, bytes]:
    # TOTP key versions are stored in PostgreSQL smallint columns.
    if type(current_id) is not int or not 1 <= current_id <= 32767:
        raise ImproperlyConfigured("DATA_KEK_ID must be between 1 and 32767")
    ring = {current_id: parse_kek(current)}
    for entry in retired.split(",") if retired else ():
        ident, _, encoded = entry.strip().partition(":")
        if not re.fullmatch(r"[1-9][0-9]{0,4}", ident) or int(ident) > 32767 or int(ident) in ring:
            raise ImproperlyConfigured("DATA_KEK_RETIRED needs distinct valid key ids")
        ring[int(ident)] = parse_kek(encoded, "DATA_KEK_RETIRED")
    if len(set(ring.values())) != len(ring):
        raise ImproperlyConfigured("DATA_KEK_RETIRED must not repeat key material under another key id")
    if max(ring) != current_id:
        raise ImproperlyConfigured("DATA_KEK_ID must be higher than every DATA_KEK_RETIRED key id")
    return ring


def _ring() -> dict[int, bytes]:
    return parse_ring(settings.DATA_KEK_ID, settings.DATA_KEK, settings.DATA_KEK_RETIRED)


def _digest(key: bytes, purpose: str, value: str | bytes) -> str:
    pepper = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=f"cp/{purpose}".encode()).derive(key)
    data = value.encode() if isinstance(value, str) else value
    return hmac.new(pepper, data, hashlib.sha256).hexdigest()


def keyed_digest(purpose: str, value: str | bytes) -> str:
    version = settings.DATA_KEK_ID
    return f"{version}${_digest(_ring()[version], purpose, value)}"


def verify_digest(purpose: str, value: str | bytes, stored: str) -> bool:
    ident, _, digest = stored.partition("$")
    if not re.fullmatch(r"[1-9][0-9]{0,4}", ident):
        return False
    key = _ring().get(int(ident))
    return key is not None and constant_time_equals(_digest(key, purpose, value), digest)


class UnknownKeyId(KeyError):
    """No key of the ring has this id (retired and removed, or never configured)."""


def current_key_id() -> int:
    return settings.DATA_KEK_ID


def key_ids() -> set[int]:
    return set(_ring())


def keyed_mac(purpose: str, key_id: int, data: bytes) -> str:
    """HMAC-SHA256 of ``data`` (hex) with a key derived by HKDF from the ring's key ``key_id`` for ``purpose``. Every
    key of the ring stays usable, so a value made with a retired key still verifies after a rotation."""
    key = _ring().get(key_id)
    if key is None:
        raise UnknownKeyId(key_id)
    return _digest(key, purpose, data)


def _aad(table: str, row_id: str, field: str, key_version: int) -> bytes:
    return f"{table}|{row_id}|{field}|{key_version}".encode()


def encrypt(plaintext: bytes, *, table: str, row_id: str, field: str) -> EncryptedValue:
    nonce = os.urandom(_NONCE_BYTES)
    version = settings.DATA_KEK_ID
    key = _ring()[version]
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, _aad(table, str(row_id), field, version))
    fingerprint = _digest(key, "fingerprint", plaintext)[:16]
    return EncryptedValue(version, nonce, ciphertext, fingerprint)


def decrypt(value: EncryptedValue, *, table: str, row_id: str, field: str) -> bytes:
    key = _ring().get(value.key_version)
    if key is None:
        raise DecryptionError("unknown key version")
    try:
        return AESGCM(key).decrypt(
            bytes(value.nonce), bytes(value.ciphertext), _aad(table, str(row_id), field, value.key_version)
        )
    except Exception as exc:  # InvalidTag and friends: never say more
        raise DecryptionError("value does not decrypt") from exc


# --- SSH_KEK: the per-server SSH private keys (decision 25), in the ssh-worker only ---------------------------------

SSH_KEY_VERSION = 1  # one SSH_KEK for now; its rotation (a re-wrap job) is in the Later list (PHASES.md)


class SshKekMissing(ImproperlyConfigured):
    """This process has no SSH_KEK: only the ssh-worker holds it (ARCHITECTURE.md §9)."""


def ssh_kek_configured() -> bool:
    return bool(getattr(settings, "SSH_KEK", ""))


def _ssh_kek() -> bytes:
    value = getattr(settings, "SSH_KEK", "")
    if not value:
        raise SshKekMissing("SSH_KEK is not set: SSH keys are used only in the ssh-worker")
    return parse_kek(value, "SSH_KEK")


def _ssh_aad(table: str, row_id: str, field: str, key_version: int) -> bytes:
    return b"ssh|" + _aad(table, row_id, field, key_version)


def encrypt_ssh(plaintext: bytes, *, table: str, row_id: str, field: str, fingerprint: str) -> EncryptedValue:
    """Encrypts an SSH private key with SSH_KEK. ``fingerprint`` is the key's public SHA256 fingerprint (what
    ``ssh-keygen -lf`` prints), stored beside it: public, and the only part of it ever shown."""
    key = _ssh_kek()
    nonce = os.urandom(_NONCE_BYTES)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, _ssh_aad(table, str(row_id), field, SSH_KEY_VERSION))
    return EncryptedValue(SSH_KEY_VERSION, nonce, ciphertext, fingerprint)


def decrypt_ssh(value: EncryptedValue, *, table: str, row_id: str, field: str) -> bytes:
    key = _ssh_kek()
    if value.key_version != SSH_KEY_VERSION:
        raise DecryptionError("unknown key version")
    try:
        return AESGCM(key).decrypt(
            bytes(value.nonce), bytes(value.ciphertext), _ssh_aad(table, str(row_id), field, value.key_version)
        )
    except Exception as exc:  # InvalidTag and friends: never say more
        raise DecryptionError("value does not decrypt") from exc


# --- sealed to the ssh-worker: a secret that web receives and must not be able to read again -------------------------
#
# The private half is derived from SSH_KEK, so only the ssh-worker has it and there is no new secret to keep. Web seals
# to the public half, which the ssh-worker wrote down: a fresh X25519 key for each value, HKDF over the shared secret
# and both public halves, then AES-GCM. ``context`` names what the value is for: sealed for one thing, it does not open
# for another.

_SEAL_INFO = b"cp/sealed-to-ssh-worker/v1"
_POINT = 32


def _worker_half() -> X25519PrivateKey:
    derived = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=_SEAL_INFO).derive(_ssh_kek())
    return X25519PrivateKey.from_private_bytes(derived)


def sealing_public() -> str:
    """What web seals to. Only the ssh-worker can say it (``SshKekMissing`` elsewhere)."""
    return base64.b64encode(_worker_half().public_key().public_bytes_raw()).decode()


def _seal_cipher(shared: bytes, once: bytes, public: bytes) -> AESGCM:
    info = _SEAL_INFO + b"|" + once + public
    return AESGCM(HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info).derive(shared))


def seal_to(public: str, plaintext: bytes, *, context: str) -> str:
    once, raw = X25519PrivateKey.generate(), base64.b64decode(public, validate=True)
    half, nonce = once.public_key().public_bytes_raw(), os.urandom(_NONCE_BYTES)
    cipher = _seal_cipher(once.exchange(X25519PublicKey.from_public_bytes(raw)), half, raw)
    return base64.b64encode(half + nonce + cipher.encrypt(nonce, plaintext, context.encode())).decode()


def open_sealed(sealed: str, *, context: str) -> bytes:
    worker = _worker_half()
    try:
        raw = base64.b64decode(sealed, validate=True)
        half, nonce, ciphertext = raw[:_POINT], raw[_POINT : _POINT + _NONCE_BYTES], raw[_POINT + _NONCE_BYTES :]
        shared = worker.exchange(X25519PublicKey.from_public_bytes(half))
        cipher = _seal_cipher(shared, half, worker.public_key().public_bytes_raw())
        return cipher.decrypt(nonce, ciphertext, context.encode())
    except Exception as exc:  # InvalidTag and friends: never say more
        raise DecryptionError("value does not open") from exc
