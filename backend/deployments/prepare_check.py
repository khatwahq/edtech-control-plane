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


def _of(server: Server, release_ready: bool) -> str:
    if server.status not in provisioning.STATES:  # past Prepare (ready or in maintenance)
        return "server_in_service"
    # guard: unscoped-ok: the newest prepare's state, for an Owner (checked by the caller)
    states = ServerPrepare.objects.filter(server=server).order_by("-created_at").values_list("state", flat=True)
    latest = states.first()
    if latest == ServerPrepare.State.OK:
        return "prepared"
    if latest == ServerPrepare.State.KEY_LEFT:
        return "prepared_key_left"
    codes = provisioning.blockers(server, release_ready=release_ready)
    if "prepare_in_progress" in codes:
        return "prepare_in_progress"
    return codes[0] if codes else "ready_to_prepare"


def check(user, client_id) -> tuple[str, str]:
    if not rbac.is_owner(user):
        return "hidden", OFF
    # guard: unscoped-ok: an Owner (checked above) reads any server
    servers = Server.objects.select_related("client").filter(client_id=client_id, archived_at__isnull=True)
    servers = servers.exclude(status=Server.Status.DECOMMISSIONED).order_by("-created_at")
    servers = list(servers)
    if not servers:
        return "server_missing", BLOCKED
    release_ready = provisioning.has_usable_release()  # the same for every server
    codes = [_of(server, release_ready) for server in servers]
    best = next((code for code in ORDER if code in codes), None)
    if best is None:
        return codes[0], BLOCKED  # the newest server's first blocker
    return best, STATUS.get(best, WARN)
