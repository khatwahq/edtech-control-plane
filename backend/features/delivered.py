"""Whether a client's servers run its chosen set: what each server in service confirmed, never what the panel signed or
what a server that left service once confirmed. Said only when it is certain: a wrong "delivered" is worse than a
wrong "not delivered", since nobody looks further.

A server **has the set** when the newest features file it confirmed turns on exactly the chosen features, has not
expired, and no newer file with another set may be on it (sent, and its answer not known: queued, running, lost, or a
result that is not the expected one). ``suspended_mode`` is left out: a suspension adds it, no person chooses it.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from django.utils import timezone

from fleet.models import DELIVERY_STATUSES, Client, Server

NOTHING = "nothing"  # no server in service is known to run a file of the panel (or there is no server)
OTHER = "other_set"  # none has the chosen set, and one confirmed another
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
    # guard: unscoped-ok: the deliveries of the same client's files to them; no delivery leaves this function
    rows = FeatureDelivery.objects.filter(server_id__in=ids, file__client=client)
    rows = rows.order_by("server_id", "-file__version").values_list(
        "server_id", "state", "result", "file__version", "file__enabled", "file__expires_at"
    )
    per_server: dict = {pk: [] for pk in ids}
    for pk, *delivery in rows:
        per_server[pk].append(delivery)
    now, wanted = timezone.now(), None if chosen is None else set(chosen)
    known = matching = 0
    for deliveries in per_server.values():
        confirmed = next((row for row in deliveries if row[0] == FeatureDelivery.State.CONFIRMED), None)
        if confirmed is None or confirmed[4] <= now:
            continue
        known += 1
        maybe = [row for row in deliveries if row[2] > confirmed[2] and _may_be_on(FeatureDelivery, row)]
        if wanted is not None and all(set(row[3]) - {"suspended_mode"} == wanted for row in (confirmed, *maybe)):
            matching += 1
    if matching and matching == len(ids):
        state = CURRENT
    elif matching:
        state = PARTLY
    else:
        state = OTHER if known else NOTHING
    return Delivered(state, len(ids), matching)


def _may_be_on(model, row) -> bool:
    state, result = row[0], row[1]
    return state in (model.State.UNKNOWN, *model.ACTIVE) or result in ("mismatch",)
