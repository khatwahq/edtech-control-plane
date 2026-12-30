"""Azure's free tier on the Providers tab (decision 57): how much of the month's free audio is used, and two alerts.

Everything is the service's answer; the panel keeps nothing. The service stops using the free tier at its **guard**,
which is below Microsoft's own allowance (the cap), so the percent and the alert count against the guard. What happens
there is the service's setting: ``auto`` goes on with the paid tier, ``F0`` makes recordings wait for the next month.
The month is a calendar month in **UTC**, not Cairo as in the rest of the tab.

**The alerts** (Owners only, one of each kind):

- ``aireviewer.free_minutes_low``: a warning from NEAR_PERCENT of the guard on. The service counts minutes it has
  reserved and may give some back, so it ends only below CLEAR_PERCENT: in practice with the new month.
- ``aireviewer.recordings_waiting``, critical: recordings wait and Azure has taken none for WAITING_MINUTES, for any
  reason. Both are asked: ``waiting`` still counts one that waited once and is only queued now, and ``waiting_since``
  is when it came in, so a call that worked since (``last_ok_at``) says that Azure takes them. The
  used minutes cannot say it, because the service reserves a recording only when it still fits under the guard. A
  service that does not count them: the guard is reached and the setting is ``F0``.
- ``aireviewer.azure_free_key``: the free key is refused for KEY_MINUTES. With ``auto`` everything is then paid, and
  nothing else says so. Only for the errors a person has to mend; a timeout is shown on the screen and no more.
- ``aireviewer.azure_throttled``: from THROTTLED_REPEATS answers 429 in 24 hours on, until a day without one.

A service without a free tier ends them; an answer that cannot be read changes nothing. Checked after each read of the
providers and by the hourly ``aireviewer_usage_snapshot``, both in ``web``."""

from __future__ import annotations

import logging
from datetime import timedelta

from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from audit import services as audit
from notifications import services as alerts
from notifications.models import OWNERS, Severity, Subject

from . import client as service

logger = logging.getLogger(__name__)

LOW_KIND = "aireviewer.free_minutes_low"
WAITING_KIND = "aireviewer.recordings_waiting"
KEY_KIND = "aireviewer.azure_free_key"
THROTTLED_KIND = "aireviewer.azure_throttled"
NEAR_PERCENT, CLEAR_PERCENT = 80, 70
THROTTLED_REPEATS = 5
WAITING_MINUTES = KEY_MINUTES = 10
KEY_ERRORS = ("auth", "no_credit", "not_found", "refused", "rejected")
SCREEN = "/khatwa-ai"
AZURE = "azure_speech"
_LATEST = "aireviewer.azure_tier.v2"
_KEY_SEEN = "aireviewer.azure_free_key_seen.v1"  # when the free key was first seen refused
_KEEP_SECONDS = 30 * 86_400
FRESH_SECONDS = 60


def data(row: service.Provider | None) -> dict | None:
    """The tier for the screen; None when the service does not say."""
    if row is None or row.tier is None:
        return None
    free = row.free
    return {
        "tier": row.tier,
        "setting": row.tier_setting,
        "waiting_count": row.waiting,
        "waiting_since": row.waiting_since,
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
    if row.waiting is not None:
        return row.waiting > 0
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
    now = timezone.now()
    with transaction.atomic(), audit.batch():
        if row.waiting_readable and (row.waiting is not None or row.free_readable):
            _check_waiting(row, now)
        if row.free_readable:
            _check_free(row.free, now)


def _check_waiting(row: service.Provider, now) -> None:
    since = now - timedelta(minutes=WAITING_MINUTES)
    if not _waits(row) or (row.last_ok_at is not None and row.last_ok_at > since):
        alerts.resolve_alert(WAITING_KIND)
    elif row.waiting_since is None or row.waiting_since <= since:
        _open(WAITING_KIND, Severity.CRITICAL, "Azure takes no recordings now: students' recordings wait.")


def _check_free(free: service.FreeTier | None, now) -> None:
    if free is None or _percent(free) < CLEAR_PERCENT:
        alerts.resolve_alert(LOW_KIND)
    elif _percent(free) >= NEAR_PERCENT:
        text = f"More than {NEAR_PERCENT}% of Azure's free minutes of this month are used."
        _open(LOW_KIND, Severity.WARNING, text)

    if free is None or free.error_code is None:
        cache.delete(_KEY_SEEN)
        alerts.resolve_alert(KEY_KIND)
    elif free.error_code in KEY_ERRORS:
        first = cache.get_or_set(_KEY_SEEN, now, _KEEP_SECONDS)  # guard: unscoped-ok: the cache, no model
        if now - first >= timedelta(minutes=KEY_MINUTES):
            _open(KEY_KIND, Severity.WARNING, "Azure refuses the free key, so its free minutes are not used.")

    if free is None or free.throttled_24h == 0:
        alerts.resolve_alert(THROTTLED_KIND)
    elif free.throttled_24h >= THROTTLED_REPEATS:
        text = 'Azure answered "too many requests" several times in the last 24 hours.'
        _open(THROTTLED_KIND, Severity.WARNING, text)


def _open(kind: str, severity: str, text: str) -> None:
    alerts.open_alert(kind, severity, subject_type=Subject.PANEL, text=text, dedupe=kind, audience=OWNERS, link=SCREEN)
