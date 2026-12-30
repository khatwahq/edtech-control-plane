"""The wizard's first deploy step (``GET /api/onboarding/<id>/checks/``): does a release run on one of the client's
servers already, or what would refuse its first deploy now?

The dry run is the request's own ``prechecks.check``, which creates and runs nothing; it stops at the first refusal, so
one code is answered. The release is not chosen yet: the newest the client may receive, else the newest of all (whose
refusal says what is missing). Answered to a holder of the client's deploy permission only (``deploy.uat``, or
``deploy.live``); anyone else gets ``hidden``. The request still decides.
"""

from __future__ import annotations

from fleet.models import Client, Server
from rbac import services as rbac
from releases.models import Release

from . import prechecks
from .exceptions import CheckRefused, Forbidden

OK = "ok"
BLOCKED = "blocked"
WARN = "warn"
OFF = "off"

# the best answer over the client's servers wins, in this order; anything else is a refusal of the newest server
ORDER = ("release_running", "ready_to_deploy", "ready_with_features_file", "client_busy", "server_busy")
STATUS = {"release_running": OK, **dict.fromkeys(ORDER[1:], WARN)}


def _release_for(client: Client) -> Release | None:
    eligible = prechecks.eligible_releases(client, limit=1)
    if eligible:
        return eligible[0]
    # guard: unscoped-ok: releases are not client data; only a refusal code about one leaves this module
    rows = Release.objects.filter(withdrawn=False, integrity_alert=False, prerelease=False)
    newest = rows.order_by("-published_at", "-tag")[:50]
    return max(
        (row for row in newest if prechecks.semver(row.tag)), key=lambda r: prechecks.semver(r.tag), default=None
    )


def _of(user, permissions: dict, client: Client, server: Server, release: Release | None) -> str:
    if prechecks.known_version(server):
        return "release_running"
    if release is None:
        return "no_release"
    owner = rbac.is_owner(user)
    try:
        prechecks.check(permissions, client, server, release, owner=owner)
    except (CheckRefused, Forbidden) as refusal:
        reason = refusal.code
        if reason != "features_file_not_confirmed":
            return reason
        # an Owner may ship the signed file with a fresh server's first deploy
        if not prechecks.first_gated_offer(client, [server], release, owner=owner)["first_gated_available"]:
            return reason
        try:
            file = prechecks.shippable_file(client)
            prechecks.check(permissions, client, server, release, first_gated=file, owner=owner)
        except (CheckRefused, Forbidden) as other:
            return other.code
        return "ready_with_features_file"
    return "ready_to_deploy"


def _in_use(client_ids):
    # guard: unscoped-ok: the servers of clients whose deploy permission the caller holds (checked by the callers)
    servers = Server.objects.select_related("installed_release").filter(client_id__in=client_ids)
    # one with a domain of its own (a test server) is not the one the wizard deploys to
    return servers.filter(archived_at__isnull=True, domain="").exclude(status=Server.Status.DECOMMISSIONED)


def statuses(user, client_ids, held) -> dict:
    """``{client id: status}``: ``ok`` exactly when ``check`` says a release runs, with no dry run of the others."""
    # guard: unscoped-ok: the clients of onboardings the caller may read; only a status leaves this module
    clients = Client.objects.filter(pk__in=client_ids)
    found = {client.pk: BLOCKED if prechecks.permission_for(client) in held else OFF for client in clients}
    servers = list(_in_use([pk for pk, status in found.items() if status != OFF]))
    reported = prechecks.reported_versions([server.pk for server in servers])
    for server in servers:
        if prechecks.known_version(server, reported.get(server.pk, "")):
            found[server.client_id] = STATUS["release_running"]
    return found


def check(user, client_id) -> tuple[str, str]:
    # guard: unscoped-ok: the client of an onboarding the caller may read; only a code leaves this module
    client = Client.objects.select_related("pinned_release").filter(pk=client_id).first()
    if client is None:  # cannot happen through an onboarding (its client is protected): fail closed all the same
        return "client_missing", BLOCKED
    permissions = rbac.effective_permissions(user)
    if prechecks.permission_for(client) not in permissions:
        return "hidden", OFF
    servers = list(_in_use([client_id]).order_by("-created_at"))
    if not servers:
        return "server_missing", BLOCKED
    release = _release_for(client)
    codes = [_of(user, permissions, client, server, release) for server in servers]
    best = next((found for found in ORDER if found in codes), codes[0])
    return best, STATUS.get(best, BLOCKED)
