"""The signed ``release.json`` (platform P10; docs/SECURITY_AND_PERMISSIONS.md §4.4, option B): **verification only**.
The panel never holds the release key's private half: the platform's release workflow signs, and each server verifies
again with the key it pins at ``/etc/edtech/release_signers``.

The signature is an OpenSSH detached signature (``ssh-keygen -Y sign``; the format is OpenSSH's PROTOCOL.sshsig), and
the panel checks it exactly as a server does (``ssh-keygen -Y verify -f <allowed_signers> -I edtech-release
-n edtech-release-v1 -s release.json.sig < release.json``), with ``cryptography`` instead of ssh-keygen, which the
backend image does not have:

- the armor ``-----BEGIN SSH SIGNATURE-----`` ... ``-----END SSH SIGNATURE-----`` around strict base64;
- the blob: the magic ``SSHSIG``, version 1, the signer's public key, the namespace, a reserved string, the hash
  algorithm and the signature, and nothing after it;
- the public key must be the pinned one, the namespace ``edtech-release-v1``, the hash ``sha512``, the key and the
  signature ``ssh-ed25519`` only;
- the Ed25519 signature covers ``SSHSIG`` + string(namespace) + string(reserved) + string("sha512") +
  string(sha512(release.json)).

The pinned key is the optional setting ``RELEASE_SIGNERS`` (worker env): one ``allowed_signers`` line, the same line a
server pins, ``edtech-release namespaces="edtech-release-v1" ssh-ed25519 <base64>``. It is public, not a secret.
Empty: nothing is verified (the mirror then marks a stored signature ``signature_unverified``).

This is the only releases module that imports ``cryptography`` (import-linter).
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import os
import re
import struct

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

SIGNERS_ENV = "RELEASE_SIGNERS"
NAMESPACE = b"edtech-release-v1"
IDENTITY = "edtech-release"
HASH = b"sha512"
KEY_TYPE = b"ssh-ed25519"
MAGIC = b"SSHSIG"
VERSION = 1
# The bounds deploy.sh reads with (``RELEASE_MAX`` and ``SIG_MAX``, platform docs/DEPLOY_SCRIPT.md "Stdin"): the
# panel stores nothing larger, so every pair it stores fits the frame.
MAX_RELEASE_JSON = 1048576
MAX_SIGNATURE = 16384
BEGIN = b"-----BEGIN SSH SIGNATURE-----"
END = b"-----END SSH SIGNATURE-----"
_SIGNERS = re.compile(r'edtech-release namespaces="edtech-release-v1" ssh-ed25519 ([A-Za-z0-9+/]{20,200}={0,2})')
_BASE64_LINE = re.compile(rb"[A-Za-z0-9+/]+={0,2}")


class SignersError(ValueError):
    """``RELEASE_SIGNERS`` is set but is not one ``allowed_signers`` line of an Ed25519 key for the release namespace.
    Its text is fixed: never the value."""


def _string(data: bytes, offset: int) -> tuple[bytes, int]:
    """One SSH wire ``string`` (uint32 length, then the bytes) at ``offset``; ValueError when it does not fit."""
    if offset + 4 > len(data):
        raise ValueError("truncated")
    (length,) = struct.unpack(">I", data[offset : offset + 4])
    end = offset + 4 + length
    if end > len(data):
        raise ValueError("truncated")
    return data[offset + 4 : end], end


def _wire(*parts: bytes) -> bytes:
    return b"".join(struct.pack(">I", len(part)) + part for part in parts)


def _ed25519_public(blob: bytes) -> bytes:
    """The 32 key bytes of an SSH ``ssh-ed25519`` public key blob; ValueError otherwise."""
    kind, offset = _string(blob, 0)
    public, offset = _string(blob, offset)
    if kind != KEY_TYPE or len(public) != 32 or offset != len(blob):
        raise ValueError("not an ssh-ed25519 key")
    Ed25519PublicKey.from_public_bytes(public)
    return public


def parse_signers(text: str) -> bytes:
    """The pinned public key (32 bytes) from one ``allowed_signers`` line (a final newline allowed)."""
    if not isinstance(text, str):
        raise SignersError("RELEASE_SIGNERS is not text")
    line = text[:-1] if text.endswith("\n") else text
    match = _SIGNERS.fullmatch(line)
    if match is None:
        raise SignersError(
            'RELEASE_SIGNERS must be one line: edtech-release namespaces="edtech-release-v1" ssh-ed25519 <base64>'
        )
    try:
        return _ed25519_public(base64.b64decode(match.group(1), validate=True))
    except (binascii.Error, ValueError):
        raise SignersError("RELEASE_SIGNERS does not hold an ssh-ed25519 public key") from None


def pinned_key() -> bytes | None:
    """The release key the panel verifies with (``RELEASE_SIGNERS``, read now), or None when it is not set. Raises
    :class:`SignersError` when it is set but malformed: a bad pin is never treated as no pin."""
    value = os.environ.get(SIGNERS_ENV, "")
    if not value.strip():
        return None
    return parse_signers(value)


def _unarmor(armored: bytes) -> bytes:
    if not isinstance(armored, bytes) or not 0 < len(armored) <= MAX_SIGNATURE or b"\r" in armored:
        raise ValueError("not an armored signature")
    lines = armored[:-1].split(b"\n") if armored.endswith(b"\n") else armored.split(b"\n")
    if len(lines) < 3 or lines[0] != BEGIN or lines[-1] != END:
        raise ValueError("not an armored signature")
    body = lines[1:-1]
    if not all(_BASE64_LINE.fullmatch(line) for line in body):
        raise ValueError("not an armored signature")
    try:
        return base64.b64decode(b"".join(body), validate=True)
    except binascii.Error:
        raise ValueError("not an armored signature") from None


def verify(public: bytes, message: bytes, armored: bytes) -> bool:
    """True when ``armored`` is a valid ``edtech-release-v1`` SSH signature of ``message`` by the Ed25519 key
    ``public`` (see the module's text). Any other input, malformed included, is False: never an exception."""
    try:
        blob = _unarmor(armored)
        if not isinstance(message, bytes) or not blob.startswith(MAGIC):
            return False
        offset = len(MAGIC)
        if offset + 4 > len(blob) or struct.unpack(">I", blob[offset : offset + 4])[0] != VERSION:
            return False
        offset += 4
        key_blob, offset = _string(blob, offset)
        namespace, offset = _string(blob, offset)
        reserved, offset = _string(blob, offset)
        hash_name, offset = _string(blob, offset)
        sig_blob, offset = _string(blob, offset)
        if offset != len(blob) or namespace != NAMESPACE or hash_name != HASH:
            return False
        if _ed25519_public(key_blob) != public:
            return False
        kind, sig_offset = _string(sig_blob, 0)
        raw, sig_offset = _string(sig_blob, sig_offset)
        # guard: not-a-secret: a release signature and digests are public (P10), not secrets
        if kind != KEY_TYPE or len(raw) != 64 or sig_offset != len(sig_blob):
            return False
        signed = MAGIC + _wire(namespace, reserved, hash_name, hashlib.sha512(message).digest())
        Ed25519PublicKey.from_public_bytes(public).verify(raw, signed)
    except (ValueError, InvalidSignature, struct.error):
        return False
    return True
