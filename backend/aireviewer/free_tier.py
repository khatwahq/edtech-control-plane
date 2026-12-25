"""Azure's free tier on the Providers tab (decision 57): how much of the month's free audio is used, and two alerts.

Everything is the service's answer; the panel keeps nothing. The service stops using the free tier at its **guard**,
which is below Microsoft's own allowance (the cap), so the percent and the alert count against the guard. What happens
there is the service's setting: ``auto`` goes on with the paid tier, ``F0`` makes recordings wait for the next month.
The month is a calendar month in **UTC**, not Cairo as in the rest of the tab.

**The alerts** (Owners only): ``aireviewer.free_minutes_low`` from NEAR_PERCENT of the guard on, critical once the guard
is reached and recordings wait. The service counts minutes it has reserved and may give some back, so the alert ends
only below CLEAR_PERCENT: in practice with the new month. ``aireviewer.azure_throttled`` from THROTTLED_REPEATS answers
429 in 24 hours on, until a day without one. A service without a free tier, or one that says nothing about it, ends
both. Checked after each read of the providers and by the hourly ``aireviewer_usage_snapshot``, both in ``web``."""

from __future__ import annotations

import logging

from django.core.cache import cache
from django.db import transaction

from audit import services as audit
from notifications import services as alerts
from notifications.models import OWNERS, Severity, Subject

from . import client as service

logger = logging.getLogger(__name__)

LOW_KIND = "aireviewer.free_minutes_low"
THROTTLED_KIND = "aireviewer.azure_throttled"
NEAR_PERCENT, CLEAR_PERCENT = 80, 70
THROTTLED_REPEATS = 5
SCREEN = "/khatwa-ai"
AZURE = "azure_speech"
_LATEST = "aireviewer.azure_tier.v1"
FRESH_SECONDS = 60


def data(row: service.Provider | None) -> dict | None:
    """The tier for the screen; None when the service does not say."""
    if row is None or row.tier is None:
        return None
    free = row.free
    return {
        "tier": row.tier,
        "setting": row.tier_setting,
        "free": {
            "used_ms": free.used_ms,
            "guard_ms": free.guard_ms,
            "cap_ms": free.cap_ms,
            "used_percent": _percent(free),
            "near": _percent(free) >= NEAR_PERCENT,
            "waiting": _waits(row),
            "throttled_24h": free.throttled_24h,
            # with "auto" a wrong free key sends everything to the paid tier, and nothing else says so
            "error_code": service.known_code(free.error_code),
            "error_at": free.error_at,
        }
        if free
        else None,
    }


def latest(*, ask: bool) -> dict | None:
    """The same for the wallets screen, at most FRESH_SECONDS old; None when nobody can say. ``ask``: whether the
    service may be asked now (it just failed another request: the reader would wait for a second timeout)."""
    kept = cache.get(_LATEST)
    if kept is None and ask:
        try:
            rows = service.list_providers()
        except service.ServiceError:
            rows = []
        check_quietly(rows)
        kept = (data(next((row for row in rows if row.id == AZURE), None)),)
        cache.set(_LATEST, kept, FRESH_SECONDS)
    return kept[0] if kept else None


def _percent(free: service.FreeTier) -> int:
    return free.used_ms * 100 // free.guard_ms if free.guard_ms else 100


def _waits(row: service.Provider) -> bool:
    return row.tier_setting == "F0" and row.free is not None and _percent(row.free) >= 100


def check_quietly(rows: list[service.Provider] | None = None) -> str | None:
    """Opens or ends the two alerts from ``rows`` (read now unless given). It never raises: whoever calls it has other
    work to do. Returns the fixed code of what went wrong, or None."""
    try:
        rows = service.list_providers() if rows is None else rows
        row = next((row for row in rows if row.id == AZURE), None)
        if row is not None:
            _check(row)
    except service.ServiceError as exc:
        # guard: not-a-secret: compares the service client's fixed error code
        return None if exc.code == service.NOT_FOUND else exc.code
    except Exception as exc:  # the type only: an error's text may quote a value
        logger.error("ai free tier check failed: %s", type(exc).__name__)
        return "internal"
    return None


def _check(row: service.Provider) -> None:
    free = row.free
    with transaction.atomic(), audit.batch():
        if free is None or _percent(free) < CLEAR_PERCENT:
            alerts.resolve_alert(LOW_KIND)
        elif _waits(row):
            _open(LOW_KIND, Severity.CRITICAL, "Azure's free minutes of this month are used up: recordings wait.")
        elif _percent(free) >= NEAR_PERCENT:
            after = "recordings wait for the next month" if row.tier_setting == "F0" else "the paid tier is used"
            text = f"Azure's free minutes of this month are more than {NEAR_PERCENT}% used. After them {after}."
            _open(LOW_KIND, Severity.WARNING, text)
        if free is None or free.throttled_24h == 0:
            alerts.resolve_alert(THROTTLED_KIND)
        elif free.throttled_24h >= THROTTLED_REPEATS:
            text = 'Azure answered "too many requests" several times in the last 24 hours.'
            _open(THROTTLED_KIND, Severity.WARNING, text)


def _open(kind: str, severity: str, text: str) -> None:
    alerts.open_alert(kind, severity, subject_type=Subject.PANEL, text=text, dedupe=kind, audience=OWNERS, link=SCREEN)
