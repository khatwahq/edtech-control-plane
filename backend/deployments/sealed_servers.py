"""The servers whose env files are sealed to the company recovery key, for the wizard's "recovery key" step: said by the
env step of "Prepare server" (``server-env.sh``), and whether the panel's vault has a copy too (``envbackup``). A copy
sealed to an earlier key does not count as sealed: the key that opens it is not the company's any more. The row says so
(``sealed_with``), because that earlier key is still needed for as long as a copy is locked with it."""

from __future__ import annotations

from envbackup import services as envbackup
from fleet.models import Server

from . import env_copies
from .models import ServerPrepareStage

READERS = ("servers.view", "servers.manage")


def of_client(user, client_id, held) -> list[dict]:
    """One row for each server of the client that the reader may see and that is in use, by its label."""
    key = next((key for key in READERS if key in held), None)
    tag = envbackup.configured_tag()
    if key is None or not tag:
        return []
    servers = Server.objects.for_user(user, key).filter(client_id=client_id, archived_at__isnull=True)
    servers = list(servers.exclude(status=Server.Status.DECOMMISSIONED).order_by("label", "pk"))
    # guard: unscoped-ok: the env steps of servers the reader reads
    steps = ServerPrepareStage.objects.filter(
        prepare__client=client_id,
        prepare__server__in=servers,
        name=ServerPrepareStage.Name.ENV,
        finished_at__isnull=False,
    )
    sealed, sealed_with = {}, {}
    for server_id, at, summary in steps.order_by("finished_at").values_list(
        "prepare__server_id", "finished_at", "summary"
    ):
        if summary.get("status") != "ok" or not summary.get("sealed_sha256"):
            continue
        # a step from before ``sealed_to`` was kept does not say to which key: it is not known, so it is not claimed
        if summary.get("sealed_to") == tag:
            sealed[server_id] = at
        if server_id not in sealed:
            sealed_with[server_id] = "older" if summary.get("sealed_to") else None
    stored = envbackup.newest_copies(client_id, [server.pk for server in servers])
    problems = env_copies.failures(client_id, [server.pk for server in servers])
    return [
        {
            "server": str(server.pk),
            "label": server.label,
            "status": server.status,
            # a copy in the vault says it too: a server prepared before its step named the key
            "sealed_at": sealed.get(server.pk) or stored.get(server.pk),
            "sealed_with": "current" if server.pk in sealed or server.pk in stored else sealed_with.get(server.pk),
            "stored_at": stored.get(server.pk),
            "fetch_problem": problems.get(server.pk),
        }
        for server in servers
    ]
