"""Constant-time comparison for secrets (decision 9). Never compare a secret with == or !=."""

import hmac


def constant_time_equals(expected: str | bytes | None, given: str | bytes | None) -> bool:
    """True only if both values are present, of the same kind, and equal; the time taken does not reveal where they
    differ. ``str`` values are compared as UTF-8 bytes, so non-ASCII input is accepted (``hmac.compare_digest`` alone
    raises on non-ASCII ``str``)."""
    if expected is None or given is None:
        return False
    if isinstance(expected, str) and isinstance(given, str):
        return hmac.compare_digest(expected.encode("utf-8"), given.encode("utf-8"))
    if isinstance(expected, bytes) and isinstance(given, bytes):
        return hmac.compare_digest(expected, given)
    return False
