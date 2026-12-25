"""The inbox message that a client's domain is connected.

The moment is the wizard's own (``wizard_check``: ``dns_pointed``): the zone is active and the four names point at the
client's server, as Cloudflare last answered. The tick looks after it, a few minutes behind the step, the poll or the
daily read that found it, and never asks Cloudflare anything for it.

Once per domain of a client, for good (``notifications.services.tell``). ``RECENT`` keeps it news: only a domain whose
setup began lately is looked at. One connected long ago says nothing, also after a later step (a check, the proxy).
"""

from __future__ import annotations

import logging
from datetime import timedelta

from django.db.models import F

from fleet.models import Client
from notifications import services as notifications
from notifications.models import Subject

from . import wizard_check
from .models import DomainSetup

logger = logging.getLogger(__name__)

CONNECTED = "clients.domain_connected"
RECENT = timedelta(days=30)  # since the domain's setup began; new nameservers take days at most


def _dedupe(setup: DomainSetup) -> str:
    return f"{CONNECTED}:setup:{setup.pk}"


def tell_connected(now) -> None:
    """Never raises: the tick goes on whatever happens here, and the next one looks again."""
    try:
        # guard: unscoped-ok: the worker's own sweep
        found = DomainSetup.objects.filter(
            zone_status="active", created_at__gte=now - RECENT, domain=F("client__domain")
        ).exclude(client__status=Client.Status.ARCHIVED)
        setups = {_dedupe(setup): setup for setup in found.select_related("client")}
        told = notifications.told(setups)
        for setup in wizard_check.connected(row for name, row in setups.items() if name not in told):
            notifications.tell(
                CONNECTED,
                subject_type=Subject.CLIENT,
                subject_id=setup.client_id,
                text=f"The domain of client {setup.client.name} is connected and points to its server.",
                dedupe=_dedupe(setup),
                link=f"/clients/{setup.client_id}",
            )
    except Exception:
        logger.exception("could not look for connected domains")
