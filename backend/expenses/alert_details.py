"""The vendor of a due-date reminder, for ``notifications.details``: ``{id, name, due_on, days_late}``, read now with
the reader's expenses permission. ``days_late`` counts from the due date the reminder is about while it is open; once
it has cleared (the expense was recorded, or the date no longer stands) it is 0. Never an amount."""

from __future__ import annotations

import uuid
from datetime import date

from finance.services import cairo_today

from .models import READERS, Vendor
from .reminders import DUE


def _parts(alert) -> tuple[uuid.UUID, date] | None:
    """The vendor and the date in ``reminders.dedupe``."""
    try:
        _kind, vendor, due = alert.dedupe.split(":")
        return uuid.UUID(vendor), date.fromisoformat(due)
    except ValueError:
        return None


def resolve(user, held, alerts) -> dict:
    key = next((key for key in READERS if key in held), None)
    if key is None:
        return {}
    parts = {alert.pk: found for alert in alerts if (found := _parts(alert)) is not None}
    vendors = Vendor.objects.for_user(user, key).filter(pk__in={vendor for vendor, _due in parts.values()})
    names = dict(vendors.values_list("pk", "name"))
    today = cairo_today()
    details = {}
    for alert in alerts:
        vendor, due = parts.get(alert.pk, (None, None))
        if vendor in names:
            late = max(0, (today - due).days) if alert.resolved_at is None else 0
            details[alert.pk] = {"vendor": {"id": str(vendor), "name": names[vendor], "due_on": due, "days_late": late}}
    return details


RESOLVERS = [{"kinds": (DUE,), "resolve": resolve}]
