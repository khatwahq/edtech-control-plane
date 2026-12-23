"""The wizard's domain step: do the client's four names (``dns.NAMES``) point at its server?

Read only, from what the panel stored at its last Cloudflare step (the DNS plan and the records it wrote): no call to
Cloudflare and no lookup, so a change made at Cloudflare since is not seen. A client with no zone on the panel's
Cloudflare account is ``dns_external``: a warning, and a person checks that the address records point at the server
(whether Cloudflare is required is the owner's decision; if it is, that warning becomes ``blocked``).

The zone and its records need ``clients.view`` or ``clients.domain.manage``. A fixed code and a status only.
"""

from __future__ import annotations

from fleet.models import DELIVERY_STATUSES, Client, Server
from rbac import services as rbac

from . import dns
from .models import READERS, DomainRecord, DomainSetup

OK = "ok"
BLOCKED = "blocked"
WARN = "warn"
OFF = "off"


def _at(name: str, domain: str, address: str, content: str) -> bool:
    """Whether ``content`` sends ``name`` to the server: its address, or for ``www`` the domain itself."""
    if name == "www" and content.lower().rstrip(".") == domain:
        return True
    return dns._same("A", content, address)


def _pointed(setup: DomainSetup, name: str, address: str, planned: dict, written: dict) -> bool:
    record = written.get(dns.fqdn(name, setup.domain))
    stored = record is not None and _at(name, setup.domain, address, record.content)
    item = planned.get(name)
    if item is None:
        return stored
    if item["action"] == dns.KEEP:  # already right when last read: the panel wrote nothing
        return _at(name, setup.domain, address, item["content"])
    if item["action"] in (dns.CREATE, dns.UPDATE):
        return stored
    # somebody else's record: written only if the person confirmed exactly it
    return item["action"] == dns.CONFIRM and item["ref"] in (setup.params.get("confirm") or []) and stored


def _records(setup: DomainSetup, addresses: list[str]) -> bool:
    """Whether all four names point at one of the client's servers."""
    planned = {item["key"]: item for item in setup.plan}
    # guard: unscoped-ok: the panel's own rows of a setup the caller may read
    written = {record.name: record for record in DomainRecord.objects.filter(setup=setup)}
    return any(all(_pointed(setup, name, address, planned, written) for name in dns.NAMES) for address in addresses)


def check(user, client_id) -> tuple[str, str]:
    # guard: unscoped-ok: the client of an onboarding the caller may read; only a code leaves this module
    client = Client.objects.filter(pk=client_id).first()
    domain = (client.domain or "").strip().lower().rstrip(".") if client else ""
    if not domain:
        return "domain_missing", BLOCKED
    permissions = rbac.effective_permissions(user)
    if not any(key in permissions for key in READERS):
        return "hidden", OFF
    # guard: unscoped-ok: a domain reader was just checked (scope all)
    setup = DomainSetup.objects.filter(client_id=client_id, domain=domain).first()
    if setup is None or not setup.zone_id:
        return "dns_external", WARN
    if setup.action_state in (DomainSetup.ActionState.QUEUED, DomainSetup.ActionState.RUNNING):
        return "dns_step_running", WARN
    if setup.action_state == DomainSetup.ActionState.FAILED:
        return "dns_step_failed", WARN
    if setup.zone_status != "active":
        return "zone_not_active", WARN
    # guard: unscoped-ok: the client's servers, compared with the records; no address leaves this module
    servers = Server.objects.filter(client_id=client_id, archived_at__isnull=True)
    servers = servers.exclude(status=Server.Status.DECOMMISSIONED)
    if _records(setup, [server.address for server in servers if server.address]):
        return "dns_pointed", OK
    if not any(server.status in DELIVERY_STATUSES for server in servers):
        return "dns_waiting_for_server", WARN  # the panel writes records only for a provisioned server or later
    return "dns_records_incomplete", BLOCKED
