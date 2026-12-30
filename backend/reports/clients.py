"""Which clients a report is about (docs/design/reports.md §1). Who counts is ``fleet.models``' rule."""

from __future__ import annotations

from fleet.models import Client, counted_from


def asked_client(client: Client | None) -> dict | None:
    """The one client a report is asked for. ``counted`` false: it is in no total of the whole company (a trial, one of
    our own, an archived one), and the report is of its own numbers. ``counted_from``: the day it went live; a day
    before it is in none of the numbers of a counted client."""
    if client is None:
        return None
    since = None if client.status == Client.Status.ARCHIVED else counted_from(client)
    return {
        "id": str(client.pk),
        "name": client.name,
        "counted": since is not None,
        "counted_from": since.isoformat() if since else None,
    }
