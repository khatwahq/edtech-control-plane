"""Whether the panel's own database is still backed up every night. ``deploy/scripts/backup.sh`` runs on the host, from
cron, and writes its result into a log nobody reads. After each verified backup it runs ``panel_backup_done``, which
marks the time here. ``check`` (the default worker, hourly) looks at that time only: a backup that failed, a cron line
that is gone and a host where nobody set one up all look the same, and all are said.

It tells nothing about a copy off the server, and it cannot speak when the panel itself is down."""

from __future__ import annotations

from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from notifications import services as alerts
from notifications.models import Severity, Subject

from .models import PanelBackup

ALERT = "panel.backup_missing"
LATE = timedelta(hours=26)  # nightly, with room for a slow night
LONG = timedelta(days=3)


def _row(**defaults) -> PanelBackup:
    # guard: unscoped-ok: the one row about the panel itself, no client's data
    return PanelBackup.objects.select_for_update().get_or_create(only=1, defaults=defaults)[0]


def done(now=None) -> None:
    """A backup was written and verified."""
    now = now or timezone.now()
    with transaction.atomic():
        row = _row(watched_since=now)
        row.newest_at = now
        row.save()


def check(now=None) -> None:
    """Without any backup yet, the time runs from the first look, so that a new panel gets its first night."""
    now = now or timezone.now()
    with transaction.atomic():
        row = _row(watched_since=now)
        if row.newest_at and row.newest_at > now:  # the clock was ahead then: such a mark would silence the alert
            row.watched_since, row.newest_at = now, None
            row.save()
    age = now - (row.newest_at or row.watched_since)
    if age <= LATE:
        alerts.resolve_alert(ALERT)
        return
    last = (
        f"The newest backup of the panel's database is from {timezone.localtime(row.newest_at):%Y-%m-%d %H:%M %Z}"
        if row.newest_at
        else "The panel's database has no backup that the panel knows of"
    )
    # open_alert: after three days the same alert gets critical, and nobody is told that it was resolved.
    alerts.open_alert(
        ALERT,
        Severity.CRITICAL if age > LONG else Severity.WARNING,
        dedupe=ALERT,
        text=f"{last}. It should be made every night. On the panel's server: look at the end of "
        "/var/log/control-plane-backup.log, then run deploy/scripts/backup.sh (deploy/RUNBOOK.md, step 16). "
        "The clients' sites are not affected.",
        subject_type=Subject.PANEL,
    )
