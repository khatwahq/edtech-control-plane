"""The monthly report's signature (design/finance.md §2.3): Ed25519, **verification only**. The panel never holds a
report key's private half: it is generated on the client server and never leaves it.

The signed bytes are ``edtech-monthly/1\\n`` followed by the payload bytes (domain separation: a signature over any
other kind of message can never be a valid monthly report). The payload is kept and checked as the exact bytes
received; it is never re-serialised, so no JSON canonical form is needed.

This is the only finance module that imports ``cryptography`` (import-linter); ``features.signer`` keeps the only
Ed25519 signing API.
"""

from __future__ import annotations

import base64
import hashlib
import re

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

PREFIX = b"edtech-monthly/1\n"
SALES_PREFIX = b"edtech-sales/1\n"  # the platform's sales events: the same key, its own domain separation
SALES_TOTALS_PREFIX = b"edtech-sales-totals/1\n"  # its signed monthly totals (finance.sales_totals)
LEARNING_PREFIX = b"edtech-learning/1\n"  # the daily learning document (learning.document)
PUBLIC_BYTES = 32
SIGNATURE_BYTES = 64
_B64URL = re.compile(r"^[A-Za-z0-9_-]*$")

# RFC 8032 §7.1 "TEST 1": its private half is printed in the RFC. The test vector (finance/schema/monthly-v1.json)
# uses it; no server may, so the ingest refuses this fingerprint whenever it is presented (``test_key``).
TEST_FINGERPRINTS = frozenset({"sha256:21fe31dfa154a261626bf854046fd2271b7bed4b6abe45aa58877ef47f9721b9"})


def b64url_decode(text: str) -> bytes | None:
    """Unpadded base64url to bytes, strictly (no padding, no other alphabet, no impossible length), or None."""
    if not isinstance(text, str) or not _B64URL.fullmatch(text) or len(text) % 4 == 1:
        return None
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except ValueError:
        return None


def fingerprint(public: bytes) -> str:
    return "sha256:" + hashlib.sha256(public).hexdigest()


def valid_public(public: bytes) -> bool:
    if len(public) != PUBLIC_BYTES:
        return False
    try:
        Ed25519PublicKey.from_public_bytes(public)
    except ValueError:
        return False
    return True


def verify(public: bytes, signature: bytes, payload: bytes, prefix: bytes = PREFIX) -> bool:
    """True when ``signature`` is the Ed25519 signature of the key ``public`` over ``prefix`` and ``payload``."""
    # guard: not-a-secret: compares lengths with the fixed Ed25519 lengths
    if len(public) != PUBLIC_BYTES or len(signature) != SIGNATURE_BYTES:
        return False
    try:
        Ed25519PublicKey.from_public_bytes(public).verify(signature, prefix + payload)
    except (InvalidSignature, ValueError):
        return False
    return True
