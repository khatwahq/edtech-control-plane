"""Which clients a report is about (docs/design/reports.md §1). Who counts is ``fleet.models``' rule."""

from __future__ import annotations

from datetime import date

from django.utils import timezone

from fleet.models import Client, counted_from, in_totals


def clients_of(client: Client | None, day: date | None = None) -> list[Client]:
    """The clients a report adds up, by name: those that count (on ``day``, when one is given), or only the one asked
    for, counted or not. An archived one is in no report of numbers."""
    # guard: unscoped-ok: every client's name, for a reader of every client's numbers
    clients = Client.objects.exclude(status=Client.Status.ARCHIVED).order_by("name", "pk")
    return list(in_totals(clients, day) if client is None else clients.filter(pk=client.pk))


def client_since(client: Client) -> date:
    """The first day it is a client in the months of a report: the day it went live, or for one that is not counted
    (asked for alone) the day it was added."""
    return counted_from(client) or timezone.localdate(client.created_at)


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
