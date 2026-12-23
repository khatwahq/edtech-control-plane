"""The wizard's server setup step: is the recorded address a server that can be this client's?

The address must be public, not the panel host's own and on one server only, and a pinned SSH host key on one server
only; then the instance in the provider snapshot (``provider.link``, never a call to Contabo): running, not being
cancelled, Linux. The snapshot names the OS family only: the exact release is NOT verified here, only over SSH when the
server is prepared and confirmed. Over the client's servers: the first good one answers, else the newest.

The provider's part needs ``servers.provider``. Reads only; a fixed code and a status, never an address or a name.
"""

from __future__ import annotations

import ipaddress

from django.conf import settings

from cloudflare import services as cloudflare
from fleet.models import Server
from rbac import services as rbac

from . import provider
from .models import ProviderInstance, ProviderSync

OK = "ok"
BLOCKED = "blocked"
WARN = "warn"
OFF = "off"


def _in_service():
    # guard: unscoped-ok: a system read; only codes about them leave this module
    return Server.objects.filter(archived_at__isnull=True).exclude(status=Server.Status.DECOMMISSIONED)


def _identity_problem(server: Server, others: list) -> str | None:
    if not server.address:
        return "address_missing"
    try:
        address = ipaddress.ip_address(server.address)
    except ValueError:
        return "address_not_public"
    if not address.is_global and not getattr(settings, "REMOTE_ALLOW_PRIVATE_ADDRESSES", False):
        return "address_not_public"
    if cloudflare.is_panel_address(address):
        return "address_is_panel"
    for other in others:
        if other.pk != server.pk and provider._ip(other.address) == str(address):
            return "address_duplicate"
    pin = server.ssh_host_key_fingerprint  # public: the same one twice means one machine recorded twice, or a copy
    if pin and any(other.pk != server.pk and other.ssh_host_key_fingerprint == pin for other in others):
        return "host_key_duplicate"
    return None


def _provider(user, server: Server, servers: list) -> tuple[str, str]:
    if "servers.provider" not in rbac.effective_permissions(user):
        return "hidden", OFF
    # guard: unscoped-ok: the system's own single state row
    state = ProviderSync.objects.filter(pk=1).first()
    if state is not None and state.outcome == "not_configured":
        return "provider_not_configured", OFF
    if state is None or state.succeeded_at is None:
        return "provider_never_read", WARN
    rows = list(ProviderInstance.objects.for_user(user, provider.PERMISSION))
    links, _, doubtful = provider.link(rows, servers)
    if server.pk in doubtful:
        return "provider_ambiguous", WARN
    found = next((row for row in rows if row.pk in links and links[row.pk][0].pk == server.pk), None)
    if found is None:
        return "provider_not_found", WARN
    if found.cancel_date:
        return "provider_cancel_scheduled", WARN
    if found.status.lower() != "running":
        return "provider_not_running", WARN
    if found.os_type and found.os_type.lower() != "linux":
        return "provider_os_not_linux", WARN
    return "provider_matched", OK


def check(user, client_id) -> tuple[str, str]:
    servers = list(_in_service().order_by("-created_at"))
    answers = []
    for server in (row for row in servers if row.client_id == client_id):
        problem = _identity_problem(server, servers)
        answers.append((problem, BLOCKED) if problem else _provider(user, server, servers))
    if not answers:
        return "server_missing", BLOCKED
    return next((answer for answer in answers if answer[1] == OK), answers[0])
