"""The ``uat -> live`` transition (PHASES.md, "Gate: first live client"; SECURITY_AND_PERMISSIONS.md §4.4; DATA_MODEL.md
§2.1). This module is the only caller of ``fleet.services.mark_live``, the only writer of ``stage = live`` and
``went_live_at``. ``go_live`` needs ``clients.go_live``, a fresh step-up, the client's slug typed, the UAT sign-off and:

| code | check |
| --- | --- |
| ``already_live`` | not live with a go-live record already |
| ``golive_client_not_active`` | the client is active |
| ``golive_running`` | no go-live of the client is already removing its demo data |
| ``client_busy`` | no deployment of the client is unfinished, ``unknown`` and ``needs_human`` included: what was asked
for in UAT never runs on a live client |
| ``golive_no_server`` | at least one server in service |
| ``golive_server_unproven`` | **the gate**, on every server in service: its last run is ``verified``, of the release it
has installed, whose signed ``release.json`` the panel verified, and the server itself said it checked it (P10) |
| ``golive_scripts_too_old`` | every server in service said, in the last 24 hours, that its scripts can mark it Live
(``check_servers``): the demo purge comes before that step, so an unknown answer counts as no |
| ``offsite_backup_missing`` | every server in service has an ok off-site backup of the last 26 hours. Not a hard block:
an Owner may go live without it with a written reason (``owner_required`` for anybody else) |

**The demo purge** (``deployments.purge``). Passing the gates does not make the client live: ``go_live`` starts a run in
which every server in service removes its demo data and is then marked Live on the server itself. ``finish`` (the
default worker) then checks the gates again and only then, with every server confirmed, writes the record. Any server
that did not answer as expected leaves the client in UAT (``demo_purge_failed``, with the server's reason); go-live can
be asked again (``deployments.purge`` has the retry rule).

**A go-live done by hand** on the servers, without the panel, is written down by ``record_by_hand``: an Owner only, and
only when every server itself says that it is Live (``golive_server_not_live``).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, time

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.text import Truncator
from rest_framework.exceptions import ValidationError

from accounts import services as accounts
from audit import services as audit
from fleet import services as fleet
from fleet.models import Client, Server
from monitoring.models import BackupRun
from notifications import services as alerts
from notifications.models import Severity, Subject
from rbac import services as rbac
from releases.models import SignatureState

from . import prechecks, purge
from .exceptions import Conflict, Forbidden, Invalid
from .models import DemoPurge, DemoPurgeServer, Deployment, GoLive
from .services import _audited, _lock_client, _require_readers, _session

logger = logging.getLogger(__name__)

PERMISSION = PURPOSE = "clients.go_live"
_MESSAGES = {
    "already_live": "This client is already live.",
    "golive_client_not_active": "Only an active client can go live.",
    "golive_running": "Go-live is already running for this client: its servers are removing the demo data.",
    "servers_changed": "The client's servers changed while the demo data was being removed.",
    "client_busy": "A deployment of this client is unfinished or unclear: settle it before the client goes live.",
    "golive_no_server": "The client has no server in service.",
    "golive_server_unproven": "A server has no verified deployment of its installed release with a signed "
    "release.json that the server itself checked: deploy a signed release to it in UAT first.",
    "golive_scripts_too_old": "A server has not confirmed in the last 24 hours that it can be marked Live. Check the "
    "servers and read each one's answer: an unfinished deploy ends by itself, old server scripts need an update.",
    "golive_server_not_live": "A server has not said in the last 24 hours that it is Live. Check the servers first: a "
    "go-live by hand is recorded only when every server itself says Live.",
    "offsite_backup_missing": "A server has no ok off-site backup in the last 26 hours. An Owner may go live anyway "
    "with a written reason.",
}


@dataclass(frozen=True)
class ServerState:
    server: Server
    deployment: Deployment | None  # the proof, or None
    offsite_backup: bool


def _proof(client: Client, server: Server) -> Deployment | None:
    last = (
        # guard: unscoped-ok: the last run on the server (a system read), for the go-live gate
        Deployment.objects.filter(client=client, server=server, started_at__isnull=False)
        .select_related("release")
        .order_by("-started_at", "-created_at")
        .first()
    )
    proven = (
        last is not None
        and last.state == Deployment.State.VERIFIED
        and last.server_verified
        and last.release_id == server.installed_release_id
        and last.release.release_signature in (SignatureState.VERIFIED,)
        and not last.release.integrity_alert
    )
    return last if proven else None


def _offsite_ok(server: Server) -> bool:
    since = timezone.now() - prechecks.BACKUP_FRESH
    # guard: unscoped-ok: the server's recent off-site backups (a system read), for the go-live checklist
    recent = BackupRun.objects.filter(server=server, kind=BackupRun.Kind.OFFSITE, ok=True, stamp__gte=since)
    return recent.exists()


def servers_of(client: Client, *, lock: bool = False) -> list[Server]:
    servers = purge.in_service(client.pk)
    if lock:
        servers = servers.select_for_update(no_key=True)
    return list(servers.order_by("pk"))


def server_states(client: Client, *, lock: bool = False) -> list[ServerState]:
    servers = servers_of(client, lock=lock)
    return [ServerState(server, _proof(client, server), _offsite_ok(server)) for server in servers]


def _busy(client: Client) -> bool:
    # guard: unscoped-ok: whether any deployment of the client is unfinished (a system read)
    return Deployment.objects.filter(client=client, state__in=Deployment.ACTIVE).exists()


def checklist(client: Client) -> list[dict]:
    """What ``go_live`` would check now, for the screen. Read only; the sign-off is given with the request."""
    states = server_states(client)
    return [
        {"code": "golive_client_not_active", "ok": client.status == Client.Status.ACTIVE},
        {"code": "client_busy", "ok": not _busy(client)},
        {"code": "golive_no_server", "ok": bool(states)},
        {"code": "golive_server_unproven", "ok": bool(states) and all(s.deployment for s in states)},
        {"code": "golive_scripts_too_old", "ok": purge.can_be_marked_live(client, [s.server for s in states])},
        {"code": "offsite_backup_missing", "ok": bool(states) and all(s.offsite_backup for s in states),
         "owner_may_override": True},
    ]  # fmt: skip


def _running(client: Client) -> bool:
    # guard: unscoped-ok: whether a go-live of the client is under way (a system read)
    return DemoPurge.objects.filter(client=client, state=DemoPurge.State.RUNNING).exists()


def _entry(state: ServerState) -> dict:
    row = state.deployment
    return {"server": str(state.server.pk), "deployment": str(row.pk), "tag": row.release.tag}


def _refuse(code: str):
    raise prechecks.CheckRefused(_MESSAGES[code], code)


def _gates(client: Client) -> tuple[list[ServerState], bool]:
    """Every gate but the person's: the servers in service with their proof, and whether an off-site backup is missing.
    The caller holds the client's lock."""
    if client.went_live_at is not None:
        _refuse("already_live")
    if client.status != Client.Status.ACTIVE:
        _refuse("golive_client_not_active")
    if _busy(client):
        _refuse("client_busy")
    states = server_states(client, lock=True)
    if not states:
        _refuse("golive_no_server")
    if not all(state.deployment for state in states):
        _refuse("golive_server_unproven")
    return states, not all(state.offsite_backup for state in states)


@_audited("client.went_live")
def go_live(
    actor, client: Client, *, confirm_slug: str, signed_off_on, signoff_note: str, override_reason: str = "",
    request=None,
) -> DemoPurge:  # fmt: skip
    """Ask for UAT -> Live. ``signed_off_on`` and ``signoff_note``: the client's UAT sign-off. ``override_reason``: an
    Owner's written reason to go live without a recent off-site backup (ignored when there is one). Starts the demo
    purge; ``finish`` makes the client live when every server has done it."""
    signoff_note, override_reason = (signoff_note or "").strip(), (override_reason or "").strip()
    errors = {}
    if not signoff_note:
        errors["signoff_note"] = ["Say who signed off the UAT, and how."]
    if signed_off_on > timezone.localdate():
        errors["signed_off_on"] = ["Cannot be in the future."]
    if errors:
        raise ValidationError(errors)
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        if PERMISSION not in permissions:
            raise Forbidden(f"You need the {PERMISSION} permission.", "permission_denied")
        _require_readers(permissions)
        client = _lock_client(client.pk)
        if (confirm_slug or "").strip() not in (client.slug,):
            raise Invalid("Type the client's slug exactly to confirm.", "confirmation_mismatch")
        if _running(client):
            _refuse("golive_running")
        states, waived = _gates(client)
        if not purge.can_be_marked_live(client, [state.server for state in states]):
            _refuse("golive_scripts_too_old")
        if waived:
            if not override_reason:
                _refuse("offsite_backup_missing")
            if not rbac.is_owner(actor):
                raise Forbidden("Only an Owner may go live without an off-site backup.", "owner_required")
        for state in states:
            prechecks.check_channel(client, state.server)
            if purge.server_taken(state.server):
                prechecks.refuse("server_busy")
        rbac.require_session(actor, request)
        accounts.require_step_up(_session(request), PURPOSE)
        try:
            with transaction.atomic():
                run = DemoPurge.objects.create(  # guard: unscoped-ok: system write under the locks
                    client=client, actor=actor, signed_off_on=signed_off_on, signoff_note=signoff_note,
                    override_reason=override_reason if waived else "",
                )  # fmt: skip
        except IntegrityError:
            raise Conflict(_MESSAGES["golive_running"], "golive_running") from None
        purge.start(run, [state.server for state in states])
        audit.record(
            "client.golive_requested", actor=actor, target_type="client", target_id=client.pk, request=request,
            details={"purge_id": str(run.pk), "server_ids": [str(s.server.pk) for s in states],
                     "reason_given": waived},
        )  # fmt: skip
    return run


def can_record_by_hand(client: Client) -> bool:
    """For the screen: every server in service says it is Live while the client is not. Read only."""
    if client.went_live_at is not None or client.status != Client.Status.ACTIVE:
        return False
    servers = servers_of(client)
    return bool(servers) and len(purge.said_live(client, servers)) == len(servers) and not _running(client)


@_audited("client.golive_recorded")
def record_by_hand(
    actor, client: Client, *, confirm_slug: str, went_live_on, signed_off_on, signoff_note: str, reason: str,
    demo_data_removed: bool, request=None,
) -> None:  # fmt: skip
    """Write down a go-live that was done on the client's servers by hand, without the panel. Nothing runs on any
    server. An Owner only, with a written ``reason``: the gate that ``go_live`` has (a verified deployment of a signed
    release) cannot be asked for here. What stands in its place is each server's own answer of the last 24 hours that
    it IS Live (``check_servers`` asks them); the panel cannot see that the demo data is gone, so the Owner says so.

    ``went_live_on``: the real day. The client counts in the company's numbers from that day."""
    signoff_note, reason = (signoff_note or "").strip(), (reason or "").strip()
    today, errors = timezone.localdate(), {}
    if not signoff_note:
        errors["signoff_note"] = ["Say who signed off the UAT, and how."]
    if not reason:
        errors["reason"] = ["Say why it was done by hand, and by whom."]
    if not demo_data_removed:
        errors["demo_data_removed"] = ["Confirm that the demo data was removed from the servers."]
    if went_live_on > today:
        errors["went_live_on"] = ["Cannot be in the future."]
    elif went_live_on < timezone.localdate(client.created_at):
        errors["went_live_on"] = ["Cannot be before the client was added to the panel."]
    if signed_off_on > went_live_on:
        errors["signed_off_on"] = ["Cannot be after the go-live."]
    if errors:
        raise ValidationError(errors)
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        if PERMISSION not in permissions:
            raise Forbidden(f"You need the {PERMISSION} permission.", "permission_denied")
        _require_readers(permissions)
        if not rbac.is_owner(actor):
            raise Forbidden("Only an Owner may record a go-live that was done by hand.", "owner_required")
        client = _lock_client(client.pk)
        if (confirm_slug or "").strip() not in (client.slug,):
            raise Invalid("Type the client's slug exactly to confirm.", "confirmation_mismatch")
        if _running(client):
            _refuse("golive_running")
        if client.went_live_at is not None:
            _refuse("already_live")
        if client.status != Client.Status.ACTIVE:
            _refuse("golive_client_not_active")
        if _busy(client):  # what was asked for in UAT never runs on a live client
            _refuse("client_busy")
        servers = servers_of(client, lock=True)
        if not servers:
            _refuse("golive_no_server")
        said = purge.said_live(client, servers)
        if any(server.pk not in said for server in servers):
            _refuse("golive_server_not_live")
        rbac.require_session(actor, request)
        accounts.require_step_up(_session(request), PURPOSE)
        waived = not all(_offsite_ok(server) for server in servers)
        offsite = GoLive.OffsiteBackup.WAIVED if waived else GoLive.OffsiteBackup.OK
        GoLive.objects.create(  # guard: unscoped-ok: system write under the locks
            client=client, actor=actor, signed_off_on=signed_off_on, signoff_note=signoff_note, by_hand=True,
            offsite_backup=offsite, override_reason=reason,
            proof=[{"server": str(server.pk), "check": str(said[server.pk].pk),
                    "tag": prechecks.known_version(server)} for server in servers],
        )  # fmt: skip
        # midday of an earlier day: the same day in every zone that reads it
        at = None if went_live_on == today else timezone.make_aware(datetime.combine(went_live_on, time(12)))
        fleet.mark_live(client, offsite_backup_waived=waived, at=at)
        alerts.resolve_alert(f"{PARTIAL_ALERT}:client:{client.pk}")
        audit.record(
            "client.golive_recorded", actor=actor, target_type="client", target_id=client.pk, request=request,
            details={"went_live_on": went_live_on.isoformat(), "signed_off_on": signed_off_on.isoformat(),
                     "offsite_backup": str(offsite), "server_ids": [str(server.pk) for server in servers]},
        )  # fmt: skip
        subject = f"{client.name} is now live"
        body = (f"{actor.email} recorded that the client {client.name} went live on {went_live_on}, done by hand on "
                f"its servers. Every server says it is Live. The Owner's written reason is in the panel.")  # fmt: skip
        if waived:
            body += " WARNING: no recent off-site backup."
        transaction.on_commit(lambda: accounts.notify_owners(subject, body))


@_audited("client.golive_servers_checked")
def check_servers(actor, client: Client, *, request=None) -> None:
    """Ask every server in service whether it can be marked Live. Read only on the servers; the answers come later."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        if PERMISSION not in permissions:
            raise Forbidden(f"You need the {PERMISSION} permission.", "permission_denied")
        _require_readers(permissions)
        client = _lock_client(client.pk)
        if client.went_live_at is not None:
            _refuse("already_live")
        if _running(client):
            _refuse("golive_running")
        servers = servers_of(client)
        if not servers:
            _refuse("golive_no_server")
        rbac.require_session(actor, request)
        purge.ask_servers(actor, client, servers)
        audit.record(
            "client.golive_servers_checked", actor=actor, target_type="client", target_id=client.pk, request=request,
            details={"server_ids": [str(server.pk) for server in servers]},
        )  # fmt: skip


def _counted(counts: dict) -> list[str]:
    return [f"{label}={n}" for label, n in sorted(counts.items())]  # the audit log holds no mappings


def _audit_servers(run: DemoPurge, rows: list[DemoPurgeServer]) -> None:
    """One event per server for the dry run and one for the apply: ids, counts, the digest and the backup's id."""
    for row in rows:
        base = {"purge_id": str(run.pk), "server_id": str(row.server_id)}
        if row.plan_sha256:  # none: the dry run failed, or a retry found the server Live already
            audit.record(
                "client.demo_purge_dry_run", actor=run.actor, target_type="client", target_id=run.client_id,
                details={**base, "counts": _counted(row.planned), "kept": row.kept, "plan_sha256": row.plan_sha256},
            )  # fmt: skip
        if row.applied:
            audit.record(
                "client.demo_purge_applied", actor=run.actor, target_type="client", target_id=run.client_id,
                details={**base, "counts": _counted(row.deleted), "kept": row.kept, "backup_id": row.backup_id},
            )  # fmt: skip
        if row.may_have_removed:
            audit.record(
                "client.demo_purge_unconfirmed", actor=run.actor, target_type="client", target_id=run.client_id,
                details={**base, "counts": _counted(row.planned), "reason": row.failure_code,
                         "backup_id": row.backup_id},
            )  # fmt: skip
        if row.none_left:
            audit.record(
                "client.demo_purge_verified", actor=run.actor, target_type="client", target_id=run.client_id,
                details={**base, "left": 0, "kept": row.kept},
            )  # fmt: skip
        if row.stage_live:
            audit.record(
                "client.server_marked_live", actor=run.actor, target_type="client", target_id=run.client_id,
                details=base,
            )  # fmt: skip


PARTIAL_ALERT = "clients.golive_partial"


def _partial_text(name: str, servers: list[str]) -> str:
    """In both languages: whoever reads it has to act. It claims no earlier go-live, because a check alone can find such
    a server. Long names are cut, so that both sentences fit an alert whole."""
    client, labels = Truncator(name).chars(45), Truncator(", ".join(servers)).chars(80)
    return (
        f"العميل {client} لسه في UAT، بس السيرفرات دي متعلّمة Live أو ممكن تكون: {labels}. "
        "اطلب الانتقال لـ Live، أو سجّله لو اتعمل بالإيد. | "
        f"Client {client} is still in UAT, but these servers are or may be marked Live: {labels}. "
        "Ask for go-live, or record it if it was done by hand."
    )


def _partial(client: Client) -> list[str]:
    """The servers in service that are, or may be, marked Live while the client is not. The alert says the same: it is
    opened, closed, or replaced when it names others. The caller holds the client's lock."""
    dedupe, found = f"{PARTIAL_ALERT}:client:{client.pk}", []
    if client.status != Client.Status.ARCHIVED and client.stage != Client.Stage.LIVE:
        live = purge.marked_live(client.pk)
        rows = purge.in_service(client.pk).order_by("label").values_list("pk", "label")
        found = [label for pk, label in rows if live.get(pk, "no") != "no"]
    if not found:
        alerts.resolve_alert(dedupe)
        return []
    alerts.say_alert(
        PARTIAL_ALERT,
        Severity.CRITICAL,
        subject_type=Subject.CLIENT,
        subject_id=client.pk,
        text=_partial_text(client.name, found),
        dedupe=dedupe,
        link=f"/clients/{client.pk}",
    )
    return found


def watch() -> None:
    """Beat: the half-way alert follows what changes outside a run, as a server taken out of service, a client archived,
    or a check that a person asked for. A client whose go-live runs now is left alone: one server is Live before the
    next one by design, and ``finish`` looks at it."""
    # guard: unscoped-ok: a system sweep over the clients whose alert is open or that have a server known as Live
    running = DemoPurge.objects.filter(state=DemoPurge.State.RUNNING).values("client_id")
    asked = alerts.open_subjects(PARTIAL_ALERT) | purge.clients_with_live_servers()
    # guard: unscoped-ok: the same system sweep
    for pk in Client.objects.filter(pk__in=asked).exclude(pk__in=running).values_list("pk", flat=True):
        try:
            with transaction.atomic(), audit.batch():
                client = _lock_client(pk)
                # guard: unscoped-ok: whether one started meanwhile
                if not DemoPurge.objects.filter(client_id=pk, state=DemoPurge.State.RUNNING).exists():
                    _partial(client)
        except Exception:
            logger.exception("the go-live watch failed for client %s", pk)


def _close(run: DemoPurge, state: str, code: str = "") -> None:
    run.state, run.failure_code, run.finished_at = state, code[:48], timezone.now()
    run.save()


def finish(purge_id) -> str | None:
    """The default worker, once no server is left to run: the client goes live, or stays in UAT and says why. Once
    only; None when there is nothing to finish yet (or any more)."""
    with transaction.atomic(), audit.batch():
        # guard: unscoped-ok: the run a task names, by id
        client_id = DemoPurge.objects.filter(pk=purge_id).values_list("client_id", flat=True).first()
        if client_id is None:
            return None
        client = _lock_client(client_id)
        # guard: unscoped-ok: the run, locked after its client
        run = DemoPurge.objects.select_for_update(of=("self",)).select_related("actor").get(pk=purge_id)
        rows = list(run.servers.select_related("server").order_by("server_id"))  # guard: unscoped-ok: the run's rows
        if run.state != DemoPurge.State.RUNNING or any(row.state in DemoPurgeServer.ACTIVE for row in rows):
            return None
        stopped = [row for row in rows if row.state == DemoPurgeServer.State.FAILED]
        # the server the run failed on, not one that was only left out because of it
        # guard: not-a-secret: one of the fixed failure codes
        failed = next((row for row in stopped if row.failure_code != purge.NOT_RUN), None)
        code, states, waived = "", [], False
        if not purge.same_servers(run, rows) and failed is None:  # no server was marked Live after the change
            code = "servers_changed"
        elif failed is not None:
            code = failed.failure_code
        elif not all(row.purged for row in rows):  # never a live client with demo data left on a server
            code = "demo_data_left"
        elif not all(row.stage_live for row in rows):  # never a live client with a server that did not confirm
            code = "stage_not_live"
        else:
            try:
                states, waived = _gates(client)
                if {state.server.pk for state in states} != {row.server_id for row in rows}:
                    _refuse("servers_changed")
                if waived and not (run.override_reason and rbac.is_owner(run.actor)):
                    _refuse("offsite_backup_missing")
                if not (run.actor.is_active and PERMISSION in rbac.effective_permissions(run.actor)):
                    code = "requester_not_allowed"
            except prechecks.CheckRefused as exc:
                code = exc.code
        _audit_servers(run, rows)
        if code:
            _close(run, DemoPurge.State.FAILED, code)
            audit.record(
                "client.demo_purge_failed", actor=run.actor, target_type="client", target_id=client.pk,
                outcome=audit.REFUSED,
                details={"purge_id": str(run.pk), "refusal": "demo_purge_failed", "reason": code,
                         "server_id": str(failed.server_id) if failed is not None else ""},
            )  # fmt: skip
            where = f" on server {failed.server.label}" if failed is not None else ""
            subject = f"{client.name} did not go live"
            body = f"Go-live failed{where} ({code}). The client is still in UAT; ask for go-live again."
            if purge.demo_data_removed(client) != "no":  # by this attempt or an earlier one
                body += " Demo data was or may have been removed already, by this attempt or an earlier one."
            if half := _partial(client):
                body += f" Marked Live already, or maybe: {', '.join(half)}."
            transaction.on_commit(lambda: accounts.notify_owners(subject, body))
            return run.state
        offsite = GoLive.OffsiteBackup.WAIVED if waived else GoLive.OffsiteBackup.OK
        GoLive.objects.create(  # guard: unscoped-ok: system write under the locks
            client=client, actor=run.actor, signed_off_on=run.signed_off_on, signoff_note=run.signoff_note,
            offsite_backup=offsite, override_reason=run.override_reason if waived else "",
            proof=[_entry(state) for state in states],
        )  # fmt: skip
        fleet.mark_live(client, offsite_backup_waived=waived)
        _close(run, DemoPurge.State.DONE)
        alerts.resolve_alert(f"{PARTIAL_ALERT}:client:{client.pk}")
        audit.record(
            "client.went_live", actor=run.actor, target_type="client", target_id=client.pk,
            details={
                "gate": "passed", "signed_off_on": run.signed_off_on.isoformat(), "offsite_backup": str(offsite),
                "reason_given": waived, "server_ids": [str(s.server.pk) for s in states],
                "deployment_ids": [str(s.deployment.pk) for s in states], "purge_id": str(run.pk),
            },
        )  # fmt: skip
        subject = f"{client.name} is now live"
        body = f"{run.actor.email} moved the client {client.name} from UAT to Live. UAT sign-off: {run.signed_off_on}."
        kept = sum(row.kept for row in rows)
        if kept:
            body += f" {kept} demo course(s) that real users use were kept."
        if waived:
            body += " WARNING: no recent off-site backup. The Owner's written reason is in the panel."
        transaction.on_commit(lambda: accounts.notify_owners(subject, body))
    return run.state
