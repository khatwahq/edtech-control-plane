"""The day the token that reads the platform's images from GHCR ends (``GHCR_TOKEN_EXPIRES`` in ``deploy/.env``, a date
the person who makes the token writes down; the token itself does not say it). When it ends, no new release can be
copied into the panel's registry, so none can be deployed. Nothing else stops.

Looked at every day on the default worker: a warning alert from 14 days before, critical from 3 days before and after
the end. A later date (a new token) closes it. No date, no alert; a value that
is not a date is one. The alert names the day, never the token."""

from __future__ import annotations

import os
from datetime import date

from django.utils import timezone

from notifications import services as alerts
from notifications.models import Severity, Subject

EXPIRES_ENV = "GHCR_TOKEN_EXPIRES"
ALERT = "releases.github_token_ending"
WARN_DAYS, CRITICAL_DAYS = 14, 3


def check(today: date | None = None) -> None:
    """The text names the day, not how many are left, so that it stays true; when it changes (a new date, the token
    ended) the alert is replaced and its readers are told. A value that is no date is an alert too: nobody would be
    warned otherwise."""
    text = os.environ.get(EXPIRES_ENV, "").strip()
    if not text:
        alerts.resolve_alert(ALERT)
        return
    try:
        day = date.fromisoformat(text)
    except ValueError:
        _say(
            Severity.WARNING,
            f"{EXPIRES_ENV} in deploy/.env on the panel host is not a date like 2027-03-31, so the panel cannot warn "
            "before the GitHub token that copies new releases ends. Correct it (deploy/RUNBOOK.md, The GHCR token).",
        )
        return
    left = (day - (today or timezone.localdate())).days
    if left > WARN_DAYS:
        alerts.resolve_alert(ALERT)
        return
    _say(
        Severity.CRITICAL if left <= CRITICAL_DAYS else Severity.WARNING,
        f"The GitHub token that copies new releases into the panel {'ended' if left < 0 else 'ends'} on "
        f"{day.isoformat()}. Without it no new release can be deployed; the clients' sites run on. Make a new token "
        "and put it, with its end date, in deploy/.env on the panel host (deploy/RUNBOOK.md, The GHCR token).",
    )


def _say(severity: str, text: str) -> None:
    alerts.say_alert(ALERT, severity, dedupe=ALERT, text=text, subject_type=Subject.PANEL)
