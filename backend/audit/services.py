"""``audit.record()``: the one way to write an audit event (SECURITY_AND_PERMISSIONS.md §7).

Phase 1, PR 2: the ``AuditEvent`` table and its hash chain arrive in PR 4. Until then ``record()`` writes the event,
with the fields of DATA_MODEL.md ``AuditEvent``, as one JSON line to the ``audit`` logger. PR 4 switches this function
to the hash-chained table inside the caller's transaction; callers do not change.

Never pass a secret. As a second line of defence, ``changes`` is redacted: any key that names a secret becomes
``"<redacted>"``, whatever its type; ``fingerprint`` and ``key_version`` are kept (SECURITY §7).
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from django.utils import timezone

logger = logging.getLogger("audit")

ACTOR_TYPES = {"staff", "client", "system", "host"}
RESULTS = {"ok", "denied", "failed"}

_SECRET_KEY = re.compile(r"pass(word)?|secret|token|totp|otp|code|key|cookie|hmac|signature|nonce|ciphertext|url", re.I)
_SAFE_KEYS = {"key_version", "fingerprint", "session_id", "reason_code"}


def redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: v if k in _SAFE_KEYS else ("<redacted>" if _SECRET_KEY.search(str(k)) else redact(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


def record(
    action: str,
    *,
    actor_type: str = "staff",
    actor_id: Any = None,
    session_id: Any = None,
    ip: str | None = None,
    user_agent: str | None = None,
    target_type: str | None = None,
    target_id: Any = None,
    client_id: Any = None,
    result: str = "ok",
    reason: str = "",
    changes: dict | None = None,
    request_id: str | None = None,
    job_id: Any = None,
) -> dict:
    """Records one event and returns it (as written). ``seq``, ``prev_hash`` and ``hash`` arrive with the table."""
    if actor_type not in ACTOR_TYPES:
        raise ValueError(f"unknown actor_type {actor_type!r}")
    if result not in RESULTS:
        raise ValueError(f"unknown result {result!r}")
    event = {
        "at": timezone.now().isoformat(),
        "actor_type": actor_type,
        "actor_id": str(actor_id) if actor_id is not None else None,
        "session_id": str(session_id) if session_id is not None else None,
        "ip": ip,
        "user_agent": (user_agent or "")[:256] or None,
        "action": action,
        "target_type": target_type,
        "target_id": str(target_id) if target_id is not None else None,
        "client_id": str(client_id) if client_id is not None else None,
        "result": result,
        "reason": reason[:1000],
        "changes": redact(changes or {}),
        "request_id": request_id,
        "job_id": str(job_id) if job_id is not None else None,
    }
    logger.info("audit %s", json.dumps(event, sort_keys=True, default=str))
    return event
