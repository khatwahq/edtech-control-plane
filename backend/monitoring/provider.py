"""What the panel shows of the provider (decision 49): reads of the snapshot, never a call to Contabo (import-linter
keeps this module and the views away from ``monitoring.contabo``).

An instance is linked to a panel server on every read (nothing is written to fleet): by ``provider_ref`` (the
instance's id or name, for a server whose provider is empty or Contabo), else by address. A doubtful link (two servers
match, the two rules disagree, or two instances claim one server) is no link, and says ``ambiguous``. Archived and
decommissioned servers are never linked.

Live CPU, memory and disk use do not come from Contabo (its API has none): ``usage`` is the server's own agent report,
when it has sent one.
"""

from __future__ import annotations

import ipaddress
from datetime import datetime

from django.db import transaction
from django.utils import timezone

from audit import services as audit
from fleet.models import Server

from . import status
from .models import ProviderInstance, ProviderSync, ServerHealth

PERMISSION = "servers.provider"


def _ip(value: str) -> str:
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return ""


def link(instances: list, servers: list) -> tuple[dict, set, set]:
    """``(links, ambiguous instance pks, ambiguous server pks)``; ``links`` maps an instance pk to
    ``(server, "provider_ref" | "address")``."""
    links: dict = {}
    doubtful_instances: set = set()
    doubtful_servers: set = set()
    for instance in instances:
        refs = {str(instance.instance_id), instance.name.lower()} - {""}
        ips = {ip for ip in (instance.ipv4, instance.ipv6, *instance.additional_ips) if ip}
        by_ref = [
            server
            for server in servers
            if server.provider_ref.strip().lower() in refs
            and (not server.provider.strip() or "contabo" in server.provider.lower())
        ]
        by_address = [server for server in servers if _ip(server.address) in ips]
        matches = {server.pk for server in (*by_ref, *by_address)}
        if not matches:
            continue
        chosen, matched_by = (by_ref, "provider_ref") if by_ref else (by_address, "address")
        if len(chosen) != 1 or (by_address and chosen[0] not in by_address):
            doubtful_instances.add(instance.pk)
            doubtful_servers |= matches
            continue
        links[instance.pk] = (chosen[0], matched_by)
    claims: dict = {}
    for instance_pk, (server, _) in links.items():
        claims.setdefault(server.pk, []).append(instance_pk)
    for server_pk, claimed in claims.items():
        if len(claimed) > 1:
            doubtful_servers.add(server_pk)
            doubtful_instances.update(claimed)
            for instance_pk in claimed:
                del links[instance_pk]
    return links, doubtful_instances, doubtful_servers


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def state(user) -> dict:
    row = ProviderSync.objects.for_user(user, PERMISSION).filter(pk=1).first() or ProviderSync()
    return {
        "outcome": row.outcome or "never",
        "attempted_at": _iso(row.attempted_at),
        "succeeded_at": _iso(row.succeeded_at),
        "requested_at": _iso(row.requested_at),
        "not_before": _iso(row.not_before),
    }


def _data(instance: ProviderInstance) -> dict:
    return {
        "instance_id": instance.instance_id,
        "name": instance.name,
        "display_name": instance.display_name,
        "status": instance.status,
        "region": instance.region,
        "region_name": instance.region_name,
        "data_center": instance.data_center,
        "product_id": instance.product_id,
        "product_name": instance.product_name,
        "os_type": instance.os_type,
        "vcpu": instance.vcpu,
        "ram_mb": instance.ram_mb,
        "disk_mb": instance.disk_mb,
        "ipv4": instance.ipv4,
        "ipv6": instance.ipv6,
        "additional_ips": instance.additional_ips,
        "created_date": instance.created_date,
        "cancel_date": instance.cancel_date,
        "fetched_at": _iso(instance.fetched_at),
    }


def _linkable(user, server_key: str) -> list:
    servers = Server.objects.for_user(user, server_key).filter(archived_at__isnull=True)
    return list(servers.exclude(status=Server.Status.DECOMMISSIONED))


def instances(user, server_key: str) -> list[dict]:
    rows = list(ProviderInstance.objects.for_user(user, PERMISSION).order_by("name", "instance_id"))
    links, doubtful, _ = link(rows, _linkable(user, server_key))
    results = []
    for row in rows:
        server, matched_by = links.get(row.pk, (None, None))
        results.append(
            {
                **_data(row),
                "server": {"id": str(server.pk), "label": server.label} if server else None,
                "matched_by": matched_by,
                "ambiguous": row.pk in doubtful,
            }
        )
    return results


def usage(user, server_key: str, server: Server, now: datetime) -> dict | None:
    health = ServerHealth.objects.for_user(user, server_key).filter(server=server).first()
    if health is None or health.last_report_at is None:
        return None
    values = health.current.get("values") or {}
    return {
        "reported_at": _iso(health.last_report_at),
        "fresh": status.fresh(health.last_report_at, status.REPORT_EVERY, now),
        **{name: values.get(name) for name in ("cpu_pct", "mem_used", "mem_total", "disk_pct_max")},
    }


def instance_link(user, server_key: str, server: Server) -> dict:
    """The instance linked to ``server`` (null while no single one matches), how it matched, and whether it is
    doubtful."""
    rows = list(ProviderInstance.objects.for_user(user, PERMISSION))
    links, _, doubtful = link(rows, _linkable(user, server_key))
    linked = ((row, links[row.pk][1]) for row in rows if row.pk in links and links[row.pk][0].pk == server.pk)
    found = next(linked, None)
    return {
        "instance": _data(found[0]) if found else None,
        "matched_by": found[1] if found else None,
        "ambiguous": server.pk in doubtful,
    }


def server_view(user, server_key: str, server: Server) -> dict:
    return {
        "state": state(user),
        **instance_link(user, server_key, server),
        "usage": usage(user, server_key, server, timezone.now()),
    }


def request_refresh(actor, *, request=None) -> None:
    """A person asks for a fresh read. Only the request is recorded: the worker makes the read at its next tick, and
    its limits (5 minutes between reads, the pause after a 429) still hold."""
    with transaction.atomic():
        # guard: unscoped-ok: the system's own single state row, written for a permitted actor
        ProviderSync.objects.update_or_create(pk=1, defaults={"requested_at": timezone.now()})
        audit.record(
            "provider.refresh_requested", actor=actor, target_type="provider_sync", target_id=1, request=request
        )
