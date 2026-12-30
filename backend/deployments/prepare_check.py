"""The wizard's Prepare step (``GET /api/onboarding/<id>/checks/``): has one of the client's servers been prepared, or
what would refuse a prepare now (``provisioning.blockers``, the request's own rules).

Owners only, as Prepare itself: anyone else is answered ``hidden``. Reads only; a fixed code and a status.
"""

from __future__ import annotations

from fleet.models import Server
from rbac import services as rbac

from . import provisioning
from .models import ServerPrepare

OK = "ok"
BLOCKED = "blocked"
WARN = "warn"
OFF = "off"

# the best answer over the client's servers wins, in this order
ORDER = ("server_in_service", "prepared", "prepared_key_left", "ready_to_prepare", "prepare_in_progress")
STATUS = {"server_in_service": OK, "prepared": OK}


def _latest(servers: list) -> dict:
    """``{server id: the state of its newest prepare}``, in one query."""
    # guard: unscoped-ok: the newest prepare's state, for an Owner (checked by the callers)
    rows = ServerPrepare.objects.filter(server__in=servers).order_by("server_id", "-created_at").distinct("server_id")
    return dict(rows.values_list("server_id", "state"))


def _settled(server: Server, latest) -> str | None:
    """What is already behind the server, or None: a prepare is still to run, or to run again."""
    if server.status not in provisioning.STATES:  # past Prepare (ready or in maintenance)
        return "server_in_service"
    return {ServerPrepare.State.OK: "prepared", ServerPrepare.State.KEY_LEFT: "prepared_key_left"}.get(latest)


def _of(server: Server, latest, release_ready: bool) -> str:
    settled = _settled(server, latest)
    if settled:
        return settled
    codes = provisioning.blockers(server, release_ready=release_ready)
    if "prepare_in_progress" in codes:
        return "prepare_in_progress"
    return codes[0] if codes else "ready_to_prepare"


def _in_use(client_ids) -> list:
    # guard: unscoped-ok: an Owner (checked by the callers) reads any server
    servers = Server.objects.select_related("client").filter(client_id__in=client_ids, archived_at__isnull=True)
    servers = servers.filter(domain="")  # a test server with a domain of its own is not the one the wizard sets up
    return list(servers.exclude(status=Server.Status.DECOMMISSIONED).order_by("-created_at"))


def statuses(user, client_ids, held) -> dict:
    """``{client id: status}``: ``ok`` exactly when ``check`` says so, without judging what a prepare would refuse."""
    if not rbac.is_owner(user):
        return dict.fromkeys(client_ids, OFF)
    servers = _in_use(client_ids)
    latest = _latest(servers)
    found = dict.fromkeys(client_ids, BLOCKED)
    for server in servers:
        if STATUS.get(_settled(server, latest.get(server.pk))) == OK:
            found[server.client_id] = OK
    return found


def check(user, client_id) -> tuple[str, str]:
    if not rbac.is_owner(user):
        return "hidden", OFF
    servers = _in_use([client_id])
    if not servers:
        return "server_missing", BLOCKED
    release_ready = provisioning.has_usable_release()  # the same for every server
    latest = _latest(servers)
    codes = [_of(server, latest.get(server.pk), release_ready) for server in servers]
    best = next((code for code in ORDER if code in codes), None)
    if best is None:
        return codes[0], BLOCKED  # the newest server's first blocker
    return best, STATUS.get(best, WARN)
