"""GAP 15: the panel endpoints a client server holds, seen and changed from the panel. When the panel moves to a new
host, every server still points at the old one: ``REGISTRY_HOST`` (the app's .env; deploy.sh pulls from it) and the
agent's report and monthly URLs. The platform's ``panel-endpoints show|set`` (v1.3.0; its EDTECH_OPS.md "Panel
endpoints") changes them over the existing edtech-ops forced command. Owners only.

**Show** (:func:`request_show`): one ``show`` job for one server; the Server sheet then shows what the server holds
and whether it matches the panel's own values (:func:`view`: a ``null`` hooks base URL is "never set", a mismatch).

**Set** (:func:`request_update`, step-up ``servers.endpoints``, the server's label, the client's slug or ``all servers``
typed): one ``set`` job per server, for one server, every server of its client or every server (a batch: one row
each, sharing ``batch``). The values are ALWAYS the panel's own (``fleet.endpoints.configured``: ``PANEL_REGISTRY_HOST``
and ``PANEL_HOOKS_BASE_URL``), checked by the platform's rules here, again when the ssh-worker claims the job, and
again in ``remote.services.endpoints_update`` just before sending. A batch skips a server that fails its checks and says
why; a single request is refused.

**The checks** (:func:`check`), each refusal with a stable code: the server is the client's, in service, its channel
usable (``prechecks.check_channel``: pin, hold, key); one job per server (``server_busy``: an active deployment,
features delivery, prepare or endpoints job; the deploy engine, deliveries and prepares refuse in turn while an
endpoints job is active); for ``set``, the panel's values are configured and valid, and when the server's registry is
not known to be the panel's already, the panel's registry must hold the images of the release the server runs
(``registry_missing_images``, naming them) and accept the client's pull account (``registry_no_pull_account``).

**The result** (:func:`parse_result`, :func:`record`): the LAST stdout line, strictly: ``step`` "panel-endpoints", the
job's ``action``, a known ``status`` and an integer ``exit_code`` equal to the session's exit status. Only
``exit_code`` and ``status`` decide (``agent`` too for exit 6, as the platform says); ``backup`` is shown, never
decided on. Exit 126 is the dispatcher's own rejection: the server's ops scripts are older than v1.3.0
(``scripts_too_old``). Exit 3 (a deploy holds the lock) is never retried by itself: the Owner sends again later. Exit 6
means the values ARE written and the agent restart failed: sending the same values again retries it. A failed ``set``
opens the warning alert ``server.endpoints_failed``; a later ``set`` that ends done resolves it.

The ssh-worker's side (``claim``/``record``) writes ``fleet.SshEvent`` rows (``server.endpoints_finished``) that the
default worker records with the alert; ``tick`` (the default worker, every minute) fails a job past its deadline.

Lock order (web): the actor, the server, the session, the step-up, the job rows, the audit events.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from accounts import services as accounts
from audit import services as audit
from fleet import services as fleet
from fleet.models import RESERVED_SLUGS, Client, Server
from rbac import services as rbac
from releases.models import MirrorState, Release, ReleaseImage

from . import prechecks
from .exceptions import CheckRefused, Conflict, Forbidden, Invalid
from .models import DemoPurgeServer, Deployment, EndpointsJob, FeatureDelivery, ServerPrepare, SiteSettingsJob

logger = logging.getLogger(__name__)

PURPOSE = "servers.endpoints"
E = EndpointsJob.State
A = EndpointsJob.Action
SSH_SHOW, SSH_SET = "remote.endpoint_jobs.show", "remote.endpoint_jobs.update"
QUEUE_LIMIT = timedelta(hours=1)  # the ssh-worker runs one task at a time: a job may wait behind deploys
RUN_LIMIT = timedelta(minutes=10)  # from the claim: the transport's 5 minutes for set, and a margin
ALL_SERVERS = "all servers"
SCOPES = ("server", "client", "all")
_SLUG = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")  # a registry account name (remote.registry's rule)
UPGRADE_FROM = "v1.3.0"  # the release whose setup ships the verb (platform PR #210)

# Every ``failure_code`` a job can end with (the frontend has a sentence for each: a test reads this tuple).
FAILURE_CODES = (
    # the job itself and the server's answer (decided on exit_code and status only)
    "timeout", "lost", "worker_error", "requester_not_owner", "no_result_line", "result_mismatch", "scripts_too_old",
    "refused_by_server", "deploy_lock_busy", "config_problem", "write_failed", "agent_restart_failed", "retag_failed",
    "unexpected_result",
    # the checks again at the claim (deployments.prechecks codes, and this module's)
    "client_archived", "server_not_of_client", "server_archived", "server_state", "host_key_not_pinned", "host_hold",
    "no_ssh_key", "server_busy", "not_configured", "invalid_registry_host", "invalid_hooks_base_url",
    "values_changed", "registry_missing_images", "registry_no_pull_account",
    # refused by the ssh-worker before or at the connection (remote.services)
    "not_ssh_worker", "job_not_found", "server_not_found", "address_not_public", "no_key", "key_unreadable",
    "host_key_unknown", "host_key_mismatch", "auth_refused", "unreachable", "bad_key", "invalid_command",
    "invalid_endpoints",
)  # fmt: skip

_MESSAGES = {
    "not_configured": "The panel's own registry host and hooks address (PANEL_REGISTRY_HOST, PANEL_HOOKS_BASE_URL) "
    "are not set on the panel host.",
    "invalid_registry_host": "The panel's own registry host (PANEL_REGISTRY_HOST) is not a value a server accepts.",
    "invalid_hooks_base_url": "The panel's own hooks address (PANEL_HOOKS_BASE_URL) is not a value a server accepts.",
    "server_busy": "Another job of this server is under way (a deployment, a features delivery, a prepare or a panel "
    "endpoints job). Try again when it has finished.",
    "registry_no_pull_account": "The panel's registry has no pull account for this client (its slug is reserved or "
    "not a registry account name), so the server could not pull from it after the change.",
    "server_has_no_client": "This server is not assigned to a client.",
}


# --- helpers ---------------------------------------------------------------------------------------------------------


def _session(request):
    return getattr(request, "staff_session", None)


def _send(name: str, job_id) -> None:
    """Sends a task by name (deployments never imports remote). The id only."""
    from celery import current_app

    try:
        current_app.send_task(name, args=[str(job_id)])
    except Exception:  # the broker is down: the tick fails the job at its deadline; nothing ran
        logger.warning("could not queue %s for endpoints job %s", name, job_id)


def _refuse(code: str, message: str = ""):
    raise CheckRefused(message or _MESSAGES.get(code, f"Refused: {code.replace('_', ' ')}."), code)


def _owner(actor) -> None:
    if not rbac.is_owner(actor):
        raise Forbidden("Only an Owner may see or change a server's panel endpoints.", "owner_required")


def _lock_server(pk) -> Server:
    # guard: unscoped-ok: the server the view found (an Owner reads every server), locked
    server = Server.objects.select_for_update(no_key=True, of=("self",)).select_related("client").filter(pk=pk).first()
    if server is None:
        raise Conflict("The server no longer exists.", "not_found")
    return server


def _read_server(pk) -> Server:
    # guard: unscoped-ok: the server the view found (an Owner reads every server), read without a lock
    server = Server.objects.select_related("client").filter(pk=pk).first()
    if server is None:
        raise Conflict("The server no longer exists.", "not_found")
    return server


def _lock(pk) -> EndpointsJob | None:
    rows = EndpointsJob.objects.select_related("server", "client")  # guard: unscoped-ok: the view's (Owner) or task's
    return rows.select_for_update(no_key=True, of=("self",)).filter(pk=pk).first()


def panel_values() -> tuple[str, str]:
    """The panel's own values, checked; ``CheckRefused`` (``not_configured``, ``invalid_*``) otherwise."""
    code = fleet.endpoint_rules.problem()
    if code:
        _refuse(code)
    return fleet.endpoint_rules.configured()


def last_known(server_id) -> EndpointsJob | None:
    """The server's newest job whose result line parsed: its values are what the server holds (in force after it)."""
    # guard: unscoped-ok: the server's newest job with a parsed result (an Owner's view, or a system check)
    rows = EndpointsJob.objects.filter(server_id=server_id, result_known=True)
    return rows.order_by("-finished_at", "-created_at").first()


def _busy(server: Server, *, exclude=None) -> None:
    """One job per server: an active deployment (a reconcile too), features delivery, prepare or endpoints job."""
    # guard: unscoped-ok: whether the server (locked) has a deployment under way
    if Deployment.objects.filter(server=server, state__in=Deployment.ACTIVE).exists():
        _refuse("server_busy")
    # guard: unscoped-ok: whether the server has a features delivery running or queued
    if FeatureDelivery.objects.filter(server=server, state__in=FeatureDelivery.ACTIVE).exists():
        _refuse("server_busy")
    # guard: unscoped-ok: whether the server is being prepared (key_left too)
    if ServerPrepare.objects.filter(server=server, state__in=ServerPrepare.ACTIVE).exists():
        _refuse("server_busy")
    # guard: unscoped-ok: whether a go-live is removing the server's demo data
    if DemoPurgeServer.objects.filter(server=server, state__in=DemoPurgeServer.ACTIVE).exists():
        _refuse("server_busy")
    # guard: unscoped-ok: whether the contact or payment values of the server's site are being changed
    changes = SiteSettingsJob.objects.filter(server=server, action=SiteSettingsJob.Action.SET)
    if changes.filter(state__in=SiteSettingsJob.ACTIVE).exists():
        _refuse("server_busy")
    # guard: unscoped-ok: whether the server has another endpoints job
    others = EndpointsJob.objects.filter(server=server, state__in=EndpointsJob.ACTIVE)
    if (others.exclude(pk=exclude) if exclude is not None else others).exists():
        _refuse("server_busy")


def _check_registry(client: Client, server: Server, registry_host: str) -> None:
    """When the server's registry is not known to be the panel's already, the panel's registry must hold the images
    of the release the server runs (``prechecks.known_version``) and accept the client's pull account. The next
    deploy pulls from it; this verb pulls nothing."""
    known = last_known(server.pk)
    if known is not None and known.result_registry_host == registry_host:
        return
    slug = client.slug or ""
    if client.status == Client.Status.ARCHIVED or slug in RESERVED_SLUGS or not _SLUG.fullmatch(slug):
        _refuse("registry_no_pull_account")
    tag = prechecks.known_version(server)
    if not tag:
        return  # nothing runs yet: the first deploy's own checks need the release in the registry anyway
    wanted = {
        "backend": f"edtech-backend:{tag}",
        "frontend": f"edtech-frontend-{client.slug}:{tag}",
        "dashboard": f"edtech-dashboard-{client.slug}:{tag}",
    }
    # guard: unscoped-ok: the release the server runs, read for the check
    release = Release.objects.filter(tag=tag).first()
    have: set = set()
    if release is not None and release.mirror_state == MirrorState.MIRRORED:
        # guard: unscoped-ok: the release's mirrored images (the backend's, and this client's), read for the check
        rows = ReleaseImage.objects.filter(release=release).filter(Q(client__isnull=True) | Q(client=client))
        have = set(rows.values_list("app", flat=True))
    missing = [name for app, name in wanted.items() if app not in have]
    if missing:
        _refuse(
            "registry_missing_images",
            f"The panel's registry does not hold every image of {tag}, which this server runs: missing "
            f"{', '.join(missing)}. Mirror the release first, or its next deploy could not pull.",
        )


def check(server: Server, action: str, *, exclude=None, values: tuple[str, str] | None = None) -> tuple[str, str]:
    """Every check of one job, in the module's order; returns the values a ``set`` sends ("", "" for ``show``)."""
    client = server.client
    if client is None:
        _refuse("server_has_no_client")
    if client.status == Client.Status.ARCHIVED:
        prechecks.refuse("client_archived")
    prechecks.check_channel(client, server)
    _busy(server, exclude=exclude)
    if action != A.SET:
        return "", ""
    registry, hooks = panel_values()
    if values is not None and values != (registry, hooks):
        _refuse("values_changed", "The panel's own values changed after this update was confirmed: confirm it again.")
    _check_registry(client, server, registry)
    return registry, hooks


def _targets(server: Server, scope: str) -> list[Server]:
    if scope == "server":
        return [server]
    # guard: unscoped-ok: an Owner's batch over the servers in service (of the client, or all)
    rows = Server.objects.select_related("client").filter(
        archived_at__isnull=True, status__in=prechecks.IN_SERVICE, client__isnull=False
    )
    if scope == "client":
        rows = rows.filter(client_id=server.client_id)
    return list(rows.order_by("pk"))  # the lock order of deploys and deliveries: by primary key


def _confirm(server: Server, scope: str, typed: str) -> None:
    typed = (typed or "").strip()
    expected = {
        "server": server.label,
        "client": server.client.slug if server.client is not None else None,
        "all": ALL_SERVERS,
    }[scope]
    if expected is None or typed not in (expected,):
        raise Invalid("Type the confirmation exactly as shown.", "confirmation_mismatch")


def _details(row: EndpointsJob, **extra) -> dict:
    return {"job_id": str(row.pk), "action": row.action, "batch_id": str(row.batch) if row.batch else "", **extra}


def _create(actor, server: Server, action: str, values: tuple[str, str], batch) -> EndpointsJob:
    try:
        with transaction.atomic():
            return EndpointsJob.objects.create(  # guard: unscoped-ok: system write under the server's lock
                server=server,
                client=server.client,
                action=action,
                batch=batch,
                requested_by=actor,
                registry_host=values[0],
                hooks_base_url=values[1],
                deadline=timezone.now() + QUEUE_LIMIT,
            )
    except IntegrityError:
        _refuse("server_busy")


# --- the Owner's requests (web) --------------------------------------------------------------------------------------


@audit.refusals("server.endpoints_requested", target_type="server", target_arg="server")
def request_show(actor, server: Server, *, request=None) -> EndpointsJob:
    """One look at what the server holds now (``panel-endpoints show``): nothing changes on the server."""
    with transaction.atomic():
        actor, _permissions = rbac.lock_actor(actor)
        _owner(actor)
        server = _lock_server(server.pk)
        check(server, A.SHOW)
        rbac.require_session(actor, request)
        row = _create(actor, server, A.SHOW, ("", ""), None)
        audit.record(
            "server.endpoints_requested", actor=actor, target_type="server", target_id=server.pk, request=request,
            details=_details(row, scope="server"),
        )  # fmt: skip
        transaction.on_commit(lambda: _send(SSH_SHOW, row.pk))
    return row


@dataclass(frozen=True)
class Skipped:
    server_id: object
    label: str
    code: str
    message: str


@audit.refusals("server.endpoints_requested", target_type="server", target_arg="server")
def request_update(actor, server: Server, *, scope: str, confirm: str, request=None) -> tuple[list, list[Skipped]]:
    """``panel-endpoints set`` with the panel's own values: one job for ``server``, or one per server in service of its
    client (``client``) or of every client (``all``). A single request is refused by the first failed check; a batch
    skips such servers and says why, and is refused when none is left."""
    if scope not in SCOPES:
        raise Invalid("Choose this server, its client's servers or all servers.", "invalid_scope")
    with transaction.atomic():
        actor, _permissions = rbac.lock_actor(actor)
        _owner(actor)
        # a batch locks its servers one by one in primary-key order (as deploys and deliveries do), so two requests
        # never wait on each other; a single update locks its one server
        server = _lock_server(server.pk) if scope == "server" else _read_server(server.pk)
        _confirm(server, scope, confirm)
        values = panel_values()
        targets = _targets(server, scope)
        if scope == "server":
            check(server, A.SET)
        rbac.require_session(actor, request)
        accounts.require_step_up(_session(request), PURPOSE)
        batch = None if scope == "server" else uuid.uuid4()
        created, skipped = [], []
        for target in targets:
            locked = server if scope == "server" else _lock_server(target.pk)
            if scope != "server":
                try:
                    with transaction.atomic():
                        check(locked, A.SET)
                        row = _create(actor, locked, A.SET, values, batch)
                except CheckRefused as exc:
                    skipped.append(Skipped(locked.pk, locked.label, exc.code, str(exc.detail)))
                    continue
            else:
                row = _create(actor, locked, A.SET, values, batch)
            created.append(row)
        if not created:
            first = skipped[0].message if skipped else "There is no server in service to update."
            raise CheckRefused(f"No server can be updated. {first}", "no_server_to_update")
        for row in created:  # the audit events last (lock order)
            audit.record(
                "server.endpoints_requested", actor=actor, target_type="server", target_id=row.server_id,
                request=request, details=_details(row, scope=scope),
            )  # fmt: skip
        for skip in skipped:  # each server the batch skipped: its id and code only
            audit.record(
                "server.endpoints_requested", actor=actor, target_type="server", target_id=skip.server_id,
                outcome=audit.REFUSED, request=request,
                details={"action": A.SET, "batch_id": str(batch), "scope": scope, "refusal": skip.code},
            )  # fmt: skip
        ids = [row.pk for row in created]
        transaction.on_commit(lambda: [_send(SSH_SET, pk) for pk in ids])
    return created, skipped


# --- the workers' side -----------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Claim:
    job_id: object
    server_id: object
    action: str


def _end(row: EndpointsJob, state: str, code: str = "") -> None:
    row.state, row.failure_code = state, code[:48]
    row.finished_at, row.deadline = timezone.now(), None
    row.version += 1
    row.save()
    _finished_event(row)


def _finished_event(row: EndpointsJob) -> None:
    """``server.endpoints_finished`` through the ssh-worker's outbox: the default worker records it and, for a ``set``,
    opens (failed) or resolves (done) the warning alert (``fleet._endpoints_alert``). Fixed codes and typed result
    fields only."""
    label = row.server.label
    alert = ""
    if row.action == A.SET and row.state == E.FAILED:
        alert = (
            f"Updating the panel endpoints of server {label} failed ({row.failure_code}). Open the server's sheet: "
            "Panel endpoints."
        )
    fleet.ssh_event(
        "server.endpoints_finished",
        actor=audit.SYSTEM,
        server_id=row.server_id,
        details=_details(
            row,
            state=row.state,
            failure=row.failure_code,
            result_status=row.result_status,
            result_exit=row.result_exit_code,
            retagged=row.result_retagged,
            untagged=row.result_untagged,
            agent=row.result_agent,
        ),
        alert_text=alert,
    )


def claim(job_id) -> Claim | None:
    """The ssh-worker takes the job once: the requester still an Owner, and every check again (the values still the
    panel's own and the ones confirmed). A failed check ends the job ``failed`` with its code; nothing is sent."""
    with transaction.atomic():
        row = _lock(job_id)
        if row is None or row.state != E.QUEUED or row.claimed_at is not None:
            return None
        server = _lock_server(row.server_id)
        code = ""
        if not rbac.is_owner(row.requested_by):
            code = "requester_not_owner"
        elif server.client_id != row.client_id:
            code = "server_not_of_client"
        else:
            values = (row.registry_host, row.hooks_base_url) if row.action == A.SET else None
            try:
                check(server, row.action, exclude=row.pk, values=values)
            except CheckRefused as exc:
                code = exc.code
        if code:
            _end(row, E.FAILED, code)
            return None
        row.state, row.claimed_at = E.RUNNING, timezone.now()
        row.deadline = row.claimed_at + RUN_LIMIT
        row.version += 1
        row.save()
        return Claim(row.pk, row.server_id, row.action)


@dataclass(frozen=True)
class Result:
    status: str
    exit_code: int
    registry_host: str = ""
    hooks_base_url: str = ""
    report_url: str = ""
    monthly_url: str = ""
    retagged: int | None = None
    untagged: int | None = None
    agent: str = ""
    backup: str = ""


STATUSES = ("ok", "unchanged", "updated", "refused", "busy", "failed")
AGENTS = ("restarted", "not_enabled", "restart_failed", "not_run")
_URL_MAX = 220


def _reject_constant(value: str):
    raise ValueError("non-standard JSON constant")


def _value(data: dict, key: str, ok) -> str | None:
    """A value field: a string that passes ``ok`` → itself; ``null`` → ""; anything else → None (the line is junk)."""
    value = data.get(key, "missing")
    if value is None:
        return ""
    if isinstance(value, str) and ok(value):
        return value
    return None


def _url_ok(suffix: str):
    return lambda value: value.endswith(suffix) and fleet.endpoint_rules.hooks_base_url_ok(value.removesuffix(suffix))


def parse_result(lines: list[str], action: str) -> Result | None:
    """The result line: the LAST line, one JSON object with ``step`` "panel-endpoints", the job's ``action``, a known
    ``status``, an integer ``exit_code`` and every value field of its documented type (a value that is not ``null``
    must pass the platform's own rule). None when anything is off: the job then fails ``no_result_line``. Extra keys
    are ignored; the backup path is kept as plain text, bounded, and never decided on."""
    if not lines:
        return None
    try:
        data = json.loads(lines[-1], parse_constant=_reject_constant)
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("step") != "panel-endpoints" or data.get("action") != action:
        return None
    status, code = data.get("status"), data.get("exit_code")
    if status not in STATUSES or type(code) is not int:
        return None
    registry = _value(data, "registry_host", fleet.endpoint_rules.registry_host_ok)
    hooks = _value(data, "hooks_base_url", fleet.endpoint_rules.hooks_base_url_ok)
    report = _value(data, "report_url", _url_ok("/hooks/report/"))
    monthly = _value(data, "monthly_url", _url_ok("/hooks/monthly/"))
    if None in (registry, hooks, report, monthly):
        return None
    retagged, untagged = data.get("retagged"), data.get("untagged")
    agent, backup = data.get("agent"), data.get("backup")
    if type(retagged) is not int or type(untagged) is not int or agent not in AGENTS:
        return None
    if backup is not None and not isinstance(backup, str):
        return None
    backup = "".join(ch for ch in (backup or "") if ch.isascii() and ch.isprintable())[:200]
    return Result(status, code, registry, hooks, report, monthly, retagged, untagged, agent, backup)


# exit_code → (the statuses it may carry, the failure code; "" = done)
_OUTCOMES = {
    0: (("ok", "unchanged", "updated"), ""),
    2: (("refused",), "refused_by_server"),
    3: (("busy",), "deploy_lock_busy"),
    4: (("failed",), "config_problem"),
    5: (("failed",), "write_failed"),
    6: (("updated", "unchanged"), "agent_restart_failed"),
    7: (("failed",), "retag_failed"),
}
DONE_STATUSES = {A.SHOW: ("ok",), A.SET: ("unchanged", "updated")}
DISPATCH_REJECTED = 126
# the outcomes whose result line counts as known (``last_known``, the registry precheck): exit 0 with ok / unchanged /
# updated, and exit 6 (updated / unchanged: the values were written, only the agent's restart failed). Never a
# mismatch, an unexpected result or a failure.
KNOWN_OUTCOMES = ("", "agent_restart_failed")


def outcome_code(result: Result, action: str) -> str:
    """The job's failure code from the result line's ``exit_code`` and ``status`` ("" = done)."""
    statuses, code = _OUTCOMES.get(result.exit_code, ((), "unexpected_result"))
    if result.status not in statuses:
        return "unexpected_result"
    if result.exit_code == 0 and result.status not in DONE_STATUSES[action]:
        return "unexpected_result"
    if result.exit_code == 6 and (action != A.SET or result.agent != "restart_failed"):
        return "unexpected_result"
    return code


def record(job_id, outcome, *, refusal: str = "") -> None:
    """What the session returned. Exit 126 is the dispatcher's rejection (``scripts_too_old``); otherwise the result
    line decides (:func:`outcome_code`), and its values are kept only when it is a clean ok / unchanged / updated
    (``KNOWN_OUTCOMES``)."""
    with transaction.atomic():
        row = _lock(job_id)
        if row is None or row.state != E.RUNNING:
            return
        if outcome is None:
            _end(row, E.FAILED, refusal or "worker_error")
            return
        row.exit_status, row.lost = outcome.exit_status, bool(outcome.lost)
        if outcome.lost:
            _end(row, E.FAILED, "lost")
            return
        if outcome.exit_status == DISPATCH_REJECTED:
            _end(row, E.FAILED, "scripts_too_old")
            return
        result = parse_result(outcome.lines, row.action)
        if result is None:
            _end(row, E.FAILED, "no_result_line")
            return
        if result.exit_code != outcome.exit_status:
            _end(row, E.FAILED, "result_mismatch")
            return
        code = outcome_code(result, row.action)
        if code in KNOWN_OUTCOMES:  # a clean ok / unchanged / updated line: its values are what the server holds
            row.result_known = True
            row.result_status, row.result_exit_code = result.status, result.exit_code
            row.result_registry_host, row.result_hooks_base_url = result.registry_host, result.hooks_base_url
            row.result_report_url, row.result_monthly_url = result.report_url, result.monthly_url
            row.result_retagged, row.result_untagged = result.retagged, result.untagged
            row.result_agent, row.result_backup = result.agent, result.backup
        _end(row, E.FAILED if code else E.DONE, code)


def tick(now=None) -> int:
    """Beat (with the prepare tick): a job still queued or running past its deadline ends ``failed`` / ``timeout``. A
    ``set`` that timed out while running may have changed the server: its result is unknown, and a ``show`` tells."""
    now = now or timezone.now()
    # guard: unscoped-ok: system sweep over endpoints jobs past their deadline
    rows = EndpointsJob.objects.filter(state__in=EndpointsJob.ACTIVE, deadline__lte=now)
    late = list(rows.values_list("pk", flat=True))
    done = 0
    for pk in late:
        with transaction.atomic():
            row = _lock(pk)
            if row is None or row.state not in EndpointsJob.ACTIVE:
                continue
            _end(row, E.FAILED, "timeout")
            done += 1
    return done


# --- what the Server sheet shows -------------------------------------------------------------------------------------


def job_data(row: EndpointsJob | None) -> dict | None:
    if row is None:
        return None
    return {
        "id": str(row.pk),
        "action": row.action,
        "state": row.state,
        "failure_code": row.failure_code,
        "batch": str(row.batch) if row.batch else None,
        "registry_host": row.registry_host,
        "hooks_base_url": row.hooks_base_url,
        "created_at": row.created_at,
        "finished_at": row.finished_at,
        "exit_status": row.exit_status,
        "result": None
        if not row.result_known
        else {
            "status": row.result_status,
            "exit_code": row.result_exit_code,
            "retagged": row.result_retagged,
            "untagged": row.result_untagged,
            "agent": row.result_agent,
            "backup": row.result_backup,
        },
    }


def view(server: Server) -> dict:
    """The panel's own values, what the server holds (its newest parsed result line) and whether they match. A server
    never looked at matches nothing yet (``known`` false); a ``null`` hooks base URL is "never set": a mismatch."""
    registry, hooks = fleet.endpoint_rules.configured()
    problem = fleet.endpoint_rules.problem()
    known = last_known(server.pk)
    current = None
    mismatch = []
    if known is not None:
        current = {
            "registry_host": known.result_registry_host or None,
            "hooks_base_url": known.result_hooks_base_url or None,
            "report_url": known.result_report_url or None,
            "monthly_url": known.result_monthly_url or None,
            "seen_at": known.finished_at or known.created_at,
        }
        if not problem:
            if known.result_registry_host != registry:
                mismatch.append("registry_host")
            if known.result_hooks_base_url != hooks:
                mismatch.append("hooks_base_url")
    # guard: unscoped-ok: the server's newest job, for an Owner
    latest = EndpointsJob.objects.filter(server=server).order_by("-created_at").first()
    client = server.client
    return {
        "server": {"id": str(server.pk), "label": server.label, "status": server.status},
        "client": None if client is None else {"id": str(client.pk), "name": client.name, "slug": client.slug},
        "panel": {"registry_host": registry, "hooks_base_url": hooks, "problem": problem},
        "current": current,
        "mismatch": mismatch,
        "latest": job_data(latest),
        "confirm": {"server": server.label, "client": client.slug if client is not None else "", "all": ALL_SERVERS},
        "upgrade_from": UPGRADE_FROM,
    }
