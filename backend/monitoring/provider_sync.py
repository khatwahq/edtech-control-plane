"""The Contabo snapshot (decision 49): the ``worker``'s side, the only caller of ``monitoring.contabo``.

Beat asks every minute; a read of Contabo happens only when one is due (every 15 minutes, or sooner when a person
asked for a refresh), never within 5 minutes of the last one, and not for an hour or more after a 429. Nothing retries
in between: rate limits are not documented. A failed read keeps the last snapshot, with its age and the failure's fixed
code. A read that works and finds no tagged instance empties the snapshot (that is what Contabo says), and an alert says
so until a read finds one again. While any of the settings is unset nothing is sent at all.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from django.db import transaction
from django.utils import timezone

from notifications import services as alerts
from notifications.models import Severity, Subject

from . import contabo
from .models import ProviderInstance, ProviderSync

logger = logging.getLogger(__name__)

INTERVAL = timedelta(minutes=15)
MIN_GAP = timedelta(minutes=5)
BACKOFF = timedelta(hours=1)
EMPTIED = "provider.snapshot_empty"
MAX_BACKOFF = timedelta(hours=24)


def _due(state: ProviderSync, now: datetime) -> bool:
    if state.not_before is not None and now < state.not_before:
        return False
    last = state.attempted_at
    if last is None:
        return True
    if now - last < MIN_GAP:
        return False
    asked = state.requested_at is not None and state.requested_at > last
    return asked or now - last >= INTERVAL


def _claim(now: datetime) -> bool:
    """Marks the read as started under the row's lock, so two workers never read Contabo at once."""
    with transaction.atomic():
        # guard: unscoped-ok: the system's own single state row
        ProviderSync.objects.get_or_create(pk=1)
        # guard: unscoped-ok: the system's own single state row, locked
        state = ProviderSync.objects.select_for_update().get(pk=1)
        if not _due(state, now):
            return False
        state.attempted_at = now
        state.not_before = None
        state.save(update_fields=["attempted_at", "not_before"])
    return True


def _finish(**fields) -> None:
    # guard: unscoped-ok: the system's own single state row
    ProviderSync.objects.filter(pk=1).update(**fields)


def _alert(found: list, had_rows: bool) -> None:
    if found:
        alerts.resolve_alert(alerts.default_dedupe(EMPTIED, Subject.PANEL))
    elif had_rows:
        alerts.open_alert(
            EMPTIED,
            Severity.WARNING,
            subject_type=Subject.PANEL,
            text="Contabo lists no server with the panel's tag any more, so the provider list is now empty. If the "
            "servers still exist, put the tag back on them in Contabo.",
        )


def _store(found: list, now: datetime) -> None:
    with transaction.atomic():
        # guard: unscoped-ok: whether the system's snapshot held anything before this read
        had_rows = ProviderInstance.objects.exists()
        for instance in found:
            values = {name: getattr(instance, name) for name in instance.__dataclass_fields__ if name != "instance_id"}
            values["additional_ips"] = list(instance.additional_ips)
            # guard: unscoped-ok: the system writes its snapshot of the provider
            ProviderInstance.objects.update_or_create(
                instance_id=instance.instance_id, defaults={**values, "fetched_at": now}
            )
        # guard: unscoped-ok: rows of instances that no longer carry the tag leave the snapshot
        ProviderInstance.objects.exclude(instance_id__in=[instance.instance_id for instance in found]).delete()
        _finish(outcome="ok", succeeded_at=now)
        _alert(found, had_rows)


def run(now: datetime | None = None) -> str | None:
    """One read, if one is due. Returns the outcome, or None when nothing was due."""
    now = now or timezone.now()
    if not contabo.configured():
        # guard: unscoped-ok: the system's own single state row
        state, _ = ProviderSync.objects.get_or_create(pk=1)
        if state.outcome != contabo.NOT_CONFIGURED:
            _finish(outcome=contabo.NOT_CONFIGURED)
        return contabo.NOT_CONFIGURED
    if not _claim(now):
        return None
    try:
        found = contabo.tagged_instances()
    except contabo.ProviderError as exc:
        not_before = None
        if exc.reason == contabo.RATE_LIMITED:
            asked = timedelta(seconds=exc.retry_after or 0)
            not_before = now + min(max(asked, BACKOFF), MAX_BACKOFF)
        _finish(outcome=exc.reason, not_before=not_before)
        logger.warning("contabo read: %s", exc.reason)
        return exc.reason
    _store(found, now)
    return "ok"
