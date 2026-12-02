"""TOTP (RFC 6238 over RFC 4226): SHA-1, 6 digits, 30 s steps, a window of ±1 step. Pure functions; replay is
refused by the caller through ``StaffUser.last_totp_step``. Codes are compared in constant time."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import struct
import time
from urllib.parse import quote, urlencode

from core.security import constant_time_equals

DIGITS = 6
PERIOD = 30
WINDOW = 1
SECRET_BYTES = 20  # 160 bits, the RFC 4226 recommendation
ISSUER = "Control Plane"


def new_secret() -> bytes:
    return os.urandom(SECRET_BYTES)


def _clock() -> float:
    return time.time()


def current_step(now: float | None = None) -> int:
    return int((_clock() if now is None else now) // PERIOD)


def code_at(secret: bytes, step: int) -> str:
    digest = hmac.new(secret, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(number % (10**DIGITS)).zfill(DIGITS)


def matching_step(secret: bytes, code: str, *, now: float | None = None, after_step: int | None = None) -> int | None:
    """The step (within ±WINDOW of now) whose code equals ``code``, if it is later than ``after_step``; else None.
    Every candidate is compared, so the time taken does not depend on which one matched."""
    code = (code or "").strip().replace(" ", "")
    if len(code) != DIGITS or not code.isdigit():
        return None
    step_now = current_step(now)
    found = None
    for step in range(step_now - WINDOW, step_now + WINDOW + 1):
        if constant_time_equals(code_at(secret, step), code) and (after_step is None or step > after_step):
            found = step if found is None else max(found, step)
    return found


def provisioning_uri(secret: bytes, account: str) -> str:
    encoded = base64.b32encode(secret).decode("ascii").rstrip("=")
    query = urlencode({"secret": encoded, "issuer": ISSUER, "algorithm": "SHA1", "digits": DIGITS, "period": PERIOD})
    return f"otpauth://totp/{quote(ISSUER)}:{quote(account)}?{query}"
