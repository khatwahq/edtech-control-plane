"""Whether a client's servers run its chosen set: what each server in service confirmed, never what the panel signed or
what a server that left service once confirmed. Said only when it is certain: a wrong "delivered" is worse than a
wrong "not delivered", since nobody looks further.

Each server's deliveries are read from the newest back to its last confirmation. It **has the set** when the file it
confirmed there is this client's, has not expired and turns on exactly the chosen features, and nothing sent since may
have changed that: a later file with another set whose answer is not known (queued, running or lost), or a server that
reported another file than the one sent, or said two things at once (nobody knows which it has), until it confirms
one again. A file the installer refused in the end changed nothing. ``suspended_mode`` is left out: a suspension adds
it, no person does.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import NamedTuple

from django.utils import timezone

from fleet.models import DELIVERY_STATUSES, Client, Server

NOTHING = "nothing"  # no server in service, or not certain for any of them what it runs
OTHER = "other_set"  # none has the chosen set, and one surely runs another
PARTLY = "partly"  # some have it, some do not or it is not certain
CURRENT = "current"  # every server in service has it


@dataclass(frozen=True)
class Delivered:
    state: str
    in_service: int
    matching: int


def of(client: Client, chosen: Iterable[str] | None) -> Delivered:
    """In two queries, whatever the number of servers and files. The caller has read ``client`` through its scope."""
    from deployments.models import FeatureDelivery  # here: deployments imports this app's models

    # guard: unscoped-ok: the servers of a client the caller may read; only their number leaves this function
    servers = Server.objects.filter(client=client, status__in=DELIVERY_STATUSES, archived_at__isnull=True)
    ids = list(servers.values_list("pk", flat=True))
    # guard: unscoped-ok: those servers' deliveries (another client's too, from before a move); none leaves this module
    rows = FeatureDelivery.objects.filter(server_id__in=ids).order_by("server_id", "-created_at")
    rows = rows.values_list(
        "server_id", "state", "result", "file_id", "file__client_id", "file__enabled", "file__expires_at"
    )
    per_server: dict = {pk: [] for pk in ids}
    for pk, *delivery in rows:
        per_server[pk].append(Sent(*delivery))
    now, wanted = timezone.now(), None if chosen is None else set(chosen)
    sets = [_set_on(rows, client.pk, now) for rows in per_server.values()]
    matching = sum(1 for found in sets if found is not None and found == wanted)
    if matching and matching == len(ids):
        state = CURRENT
    elif matching:
        state = PARTLY
    else:
        state = OTHER if any(found is not None for found in sets) else NOTHING
    return Delivered(state, len(ids), matching)


class Sent(NamedTuple):
    state: str
    result: str
    file_id: object
    client_id: object
    enabled: list
    expires_at: datetime

    @property
    def chosen(self) -> set[str]:
        return set(self.enabled) - {"suspended_mode"}


def _set_on(rows: list[Sent], client_id, now: datetime) -> set[str] | None:
    """The set the server surely runs, from its deliveries, newest first; None when that is not certain."""
    # here: deployments imports this app's models
    from deployments.models import INSTALLER_REFUSED, NOT_SENT
    from deployments.models import FeatureDelivery as D

    refused, maybe = set(), []
    for row in rows:
        if row.state == D.State.CONFIRMED:
            certain = (
                row.client_id == client_id and row.expires_at > now and all(m == (client_id, row.chosen) for m in maybe)
            )
            return row.chosen if certain else None
        if row.result in ("mismatch", "result_disagrees"):
            return None
        if row.result in (INSTALLER_REFUSED, *NOT_SENT):
            refused.add(row.file_id)
        elif row.file_id not in refused and row.state in (D.State.UNKNOWN, *D.ACTIVE):
            maybe.append((row.client_id, row.chosen))
    return None
