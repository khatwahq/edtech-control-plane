"""The servers whose env files are sealed to the company recovery key, for the wizard's "recovery key" step: said by the
env step of "Prepare server" (``server-env.sh``), and whether the panel's vault has a copy too (``envbackup``). A copy
sealed to an earlier key does not count: the key that opens it is not the company's any more."""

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
        prepare__server__in=servers, name=ServerPrepareStage.Name.ENV, finished_at__isnull=False
    )
    sealed = {}
    for server_id, at, summary in steps.order_by("finished_at").values_list(
        "prepare__server_id", "finished_at", "summary"
    ):
        # a step from before ``sealed_to`` was kept does not say to which key: it is not known, so it is not claimed
        if summary.get("status") == "ok" and summary.get("sealed_sha256") and summary.get("sealed_to") == tag:
            sealed[server_id] = at
    stored = envbackup.newest_copies([server.pk for server in servers])
    problems = env_copies.failures([server.pk for server in servers])
    return [
        {
            "server": str(server.pk),
            "label": server.label,
            # a copy in the vault says it too: a server prepared before its step named the key
            "sealed_at": sealed.get(server.pk) or stored.get(server.pk),
            "stored_at": stored.get(server.pk),
            "fetch_problem": problems.get(server.pk),
        }
        for server in servers
    ]
