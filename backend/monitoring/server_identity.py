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


def _snapshot(user, servers: list, held):
    """The provider's part, read once for every server: an answer that holds for all of them, or
    ``(rows, links, doubtful servers)``."""
    if "servers.provider" not in held:
        return "hidden", OFF
    # guard: unscoped-ok: the system's own single state row
    state = ProviderSync.objects.filter(pk=1).first()
    if state is not None and state.outcome == "not_configured":
        return "provider_not_configured", OFF
    if state is None or state.succeeded_at is None:
        return "provider_never_read", WARN
    rows = list(ProviderInstance.objects.for_user(user, provider.PERMISSION))
    links, _, doubtful = provider.link(rows, servers)
    return rows, links, doubtful


def _provider(server: Server, snapshot) -> tuple[str, str]:
    if len(snapshot) == 2:
        return snapshot
    rows, links, doubtful = snapshot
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


def _answers(user, client_ids, held) -> dict:
    """``{client id: (code, status)}``, in a number of queries that does not depend on the number of clients."""
    servers = list(_in_service().order_by("-created_at"))
    answers: dict = {client_id: [] for client_id in client_ids}
    snapshot = None
    for server in (row for row in servers if row.client_id in answers):
        problem = _identity_problem(server, servers)
        if problem:
            answers[server.client_id].append((problem, BLOCKED))
            continue
        snapshot = snapshot or _snapshot(user, servers, held)
        answers[server.client_id].append(_provider(server, snapshot))
    return {
        client_id: next((answer for answer in found if answer[1] == OK), found[0])
        if found
        else ("server_missing", BLOCKED)
        for client_id, found in answers.items()
    }


def check(user, client_id) -> tuple[str, str]:
    return _answers(user, [client_id], rbac.effective_permissions(user))[client_id]


def statuses(user, client_ids, held) -> dict:
    return {client_id: status for client_id, (_, status) in _answers(user, client_ids, held).items()}
