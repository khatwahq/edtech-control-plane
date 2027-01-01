"""The day the token that reads the platform's images from GHCR ends (``GHCR_TOKEN_EXPIRES`` in ``deploy/.env``, a date
the person who makes the token writes down; the token itself does not say it). When it ends, no new release can be
copied into the panel's registry, so none can be deployed. Nothing else stops.

Looked at every day on the default worker: a warning alert from 14 days before, critical from 3 days before and after
the end. A later date (a new token) closes it. No date, no alert. The alert names the day, never the token."""

from __future__ import annotations

import logging
import os
from datetime import date

from django.utils import timezone

from notifications import services as alerts
from notifications.models import Severity, Subject

logger = logging.getLogger(__name__)

EXPIRES_ENV = "GHCR_TOKEN_EXPIRES"
ALERT = "releases.github_token_ending"
WARN_DAYS, CRITICAL_DAYS = 14, 3


def expires_on() -> date | None:
    """The day in the environment, or None (empty, or not a date: ``deploy/scripts/check-env.sh`` refuses that)."""
    text = os.environ.get(EXPIRES_ENV, "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        logger.warning("%s is not a date (YYYY-MM-DD)", EXPIRES_ENV)
        return None


def check(today: date | None = None) -> None:
    day = expires_on()
    left = None if day is None else (day - (today or timezone.localdate())).days
    if left is None or left > WARN_DAYS:
        alerts.resolve_alert(ALERT)
        return
    if left < 0:
        when = f"ended on {day.isoformat()}"
    elif left == 0:
        when = f"ends today ({day.isoformat()})"
    else:
        when = f"ends on {day.isoformat()}, in {left} {'day' if left == 1 else 'days'}"
    alerts.open_alert(
        ALERT,
        Severity.CRITICAL if left <= CRITICAL_DAYS else Severity.WARNING,
        subject_type=Subject.PANEL,
        text=f"The GitHub token that copies new releases into the panel {when}. Without it no new release can be "
        "deployed; the clients' sites run on. Make a new token and put it, with its end date, in deploy/.env on the "
        "panel host (deploy/RUNBOOK.md, The GHCR token).",
        dedupe=ALERT,
    )
