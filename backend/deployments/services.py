"""The deploy engine (design/phase-3.md §5, WORKFLOWS.md §2, DATA_MODEL.md §2.3; PR 3f).

**The flow.** ``request`` (``deploy.uat``/``deploy.live`` + a client and a server reader + step-up ``deploy.request``
+ a written reason) runs the pre-checks (``deployments.prechecks``) and creates a ``DeployJob`` with one ``Deployment``
per server, ``dry_running``; the ssh-worker's dry-run (``remote.deploy_jobs.dry_run``) moves each to
``awaiting_confirmation`` or ``dry_run_failed``. ``confirm`` (the requester only, step-up ``deploy.confirm``, the
client's slug typed, within 30 minutes of the dry-run) re-runs the pre-checks and sets the approval rule
(``deployments.approval``, rule 11): ``not_required``, or for a live client ``second_person`` (then ``approve`` by
another person, step-up ``deploy.approve``, naming the dry-run's digest, in the same 30 minutes), ``single_holder`` or
``owner_bypass`` (an Owner alone, with a written reason and a critical alert).
``run`` (the requester, within the same 30 minutes) queues the ssh-worker's run (``remote.deploy_jobs.run``). ``cancel``
works until the run starts.

**The ssh-worker's side** (``claim_*``/``record_*``): it has no ``DATA_KEK``, SMTP or Telegram, so it writes the
deployment's state and a ``DeployEvent`` row, and the default worker (``chain_events``) records the audit event and
opens the alert. It re-checks everything before it connects (ARCHITECTURE.md §3): the deployment's state, the
requester (active, enrolled, the permission still effective, and the session they confirmed and asked for the run in
still live: ``requester_session_ended``), the pre-checks, and that no other deployment of the client is running (per
client: one per-deploy pull password per client account at a time; the row lock on the client serializes the claims).

**After the run** (``tick``, the default worker, every minute): ``succeeded``, ``succeeded_with_warning`` and
``unchanged`` wait up to 10 minutes for the agent to report the target version (``rolled_back``: the previous one)
while the probe does not say down: then ``verified`` (``verified_rolled_back``) and the server's installed release is
recorded; else ``degraded`` and a warning. ``unknown`` and ``needs_human`` are settled only from the reported version,
stable over 3 reports after the run, never assumed (``reconciled``); ``unknown`` still unsettled 15 minutes after the
run becomes ``needs_human`` with a critical alert. A human may also ask for a reconcile re-run (``reconcile``): a new
deployment of kind ``reconcile`` that dry-runs first and runs only if that reports ``recover`` or ``unchanged``.

**The pull password** (decision 34): the ssh-worker records ``pull_access_revoked`` (True: revoke confirmed; False:
not confirmed, a critical ``deploy.pull_password_not_revoked`` alert per deployment). A run that ends with no result
(hard-killed: its ``finally`` never ran) is recorded False by the tick with the same alert, because nobody knows whether
a password was made. Only a confirmed revoke of the client's account resolves it: a late result of that run, or the
next run of the client (its new password replaced the old hash and Zot was seen to refuse it; one run per client at a
time). The registry's sweep revokes a stale password but cannot confirm it (it has no password to try), so it resolves
nothing (PHASES.md). The outbox has no order between runs: a not-confirmed revoke chained after a later confirmed one
has already settled its deployment (True) opens no alert (PR #60 review note 1).

**The first gated deploy** (GAP 11b, docs/design/first-gated-deploy.md): an Owner may ship the client's signed features
file with the first deploy of a fresh server (``request(..., first_gated_file_id=…, confirm_slug=…)``: one server, the
client's slug typed, step-up ``deploy.first_gated`` in place of ``deploy.request``). The row keeps the file
(``first_gated_file``, write-once) and every step re-checks the exception against it (``prechecks.check``'s
``first_gated``): confirm, run and the ssh-worker's claim. The dry-run must say the server is fresh in its own words
(``exitmap.fresh_dry_run``), else ``dry_run_failed`` / ``not_fresh``. ``record_run`` queues the ``first_deploy``
delivery of that file in the run's own transaction when the result is ``deployed``, and the same ssh-worker job
installs it at once (``deployments.delivery`` claims and records it; the busy rule lets that one delivery through). An
install that never starts is still ended with the alert: by the job (``first_gated_install_failed``), by the delivery
tick's queue limit (``never_started``), or by its safety net for a deploy with no delivery (``not_started``); a run
with no result later found running the release opens the same alert. Its end is recorded as
``deployment.first_gated_finished``; anything but a confirmation opens the critical
``deployment.first_gated_features_failed`` ("deployed, gated modules OFF"): the deployment still verifies normally.

**A rebuild to deliver** (GAP 8b; platform PR #205): an update to the version the server already runs, let through
by ``prechecks.rebuild_due`` after an Owner accepted a client's rebuild (``prechecks.same_version_deploy``). Its dry-run
must say images will change (exit 0 and a non-empty ``changed_services``), else ``dry_run_failed``:
``rebuild_images_unchanged`` (``[]``) or ``deploy_script_too_old`` (no ``changed_services``: a deploy.sh without #205
answers ``unchanged``). A real run's ``updated_images`` verifies like any run (the server reports the version) and is
then the delivery of the new digests; its ``unchanged`` is NOT a delivery: ``failed_nothing_changed``
(``rebuild_not_delivered``) with a warning saying so; ``rolled_back`` (20) restored the old images (verified as
``verified_rolled_back``), and nothing retries it.

**Muting**: from the run's start until 5 minutes after its result (``Deployment.mute_until``), the outside probe's down
alert for that server is not opened (``monitoring.services``); resolving is never muted.

Lock order: the actor, the client, the features file (a first gated deploy), the server rows, the deployment rows, the
session, the step-up, the audit event.
"""

from __future__ import annotations

import functools
import inspect
import logging
from dataclasses import dataclass
from datetime import timedelta

from django.db import IntegrityError, connection, transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from accounts import services as accounts
from accounts.models import StaffUser
from audit import services as audit
from features.models import FeatureFile
from fleet import services as fleet
from fleet.models import CLIENT_READERS, SERVER_READERS, Client, Server
from monitoring.models import ReportSample, ServerHealth
from notifications import services as alerts
from notifications.models import Severity, Subject
from rbac import services as rbac
from releases.models import Release

from . import approval, delivery, exitmap, prechecks
from . import endpoints as endpoints  # GAP 15: the ssh-worker's way in, remote.endpoint_jobs
from . import provisioning as prepare  # noqa: F401  (GAP 4: the ssh-worker's way in, remote.prepare_jobs)
from . import purge as purge  # go-live's demo purge: the ssh-worker's way in, remote.purge_jobs
from .exceptions import CheckRefused, Conflict, Forbidden, Invalid
from .models import DeployEvent, DeployJob, Deployment, DeploymentStep, FeatureDelivery

logger = logging.getLogger(__name__)

PURPOSE_REQUEST, PURPOSE_CONFIRM, PURPOSE_RECONCILE = "deploy.request", "deploy.confirm", "deploy.reconcile"
PURPOSE_APPROVE = "deploy.approve"
PURPOSE_MAC_FILE = "deploy.mac_features_file"  # an Owner's first deploy of an adopted server on its Mac-signed file
PURPOSE_FIRST_GATED = "deploy.first_gated"  # GAP 11b: an Owner's first deploy of a fresh server with its features file
CONFIRM_WINDOW = timedelta(minutes=30)  # DATA_MODEL.md §2.3: awaiting confirmation expires 30 min after the dry-run
RUN_LIMIT = timedelta(minutes=30)  # a run with no result after this is unknown (the 25 min deploy limit, + margin)
MUTE_AFTER = timedelta(minutes=5)
VERIFY_WINDOW = timedelta(minutes=10)
TELL_WINDOW = timedelta(hours=1)  # how long after a deployment settled its inbox message may still be written
READY_WINDOW = timedelta(hours=1)  # how long a verified deployment may still move its server to ready
RECONCILE_WINDOW = timedelta(minutes=15)  # WORKFLOWS.md §2.4: at least 2 x HEALTH_TIMEOUT + margin
STABLE_REPORTS = 3
MAX_SERVERS = 10
SSH_DRY_RUN, SSH_RUN = "remote.deploy_jobs.dry_run", "remote.deploy_jobs.run"
S = Deployment.State
TERMINAL = frozenset(S.values) - set(Deployment.ACTIVE)
SUCCESS_STATES = ("succeeded", "succeeded_with_warning", "unchanged", "rolled_back")
TOO_OLD = (
    "This server's deploy.sh is too old to pick up rebuilt images; re-run the v1.3.0 setup (or the server already "
    "runs these images)."
)
SUCCEEDED = "deploy.succeeded"  # the inbox message of a deployment that ended well (no problem: alerts.tell)
FAILED, VERIFY_FAILED, UNSETTLED, NOT_REVOKED = (
    "deploy.failed", "deploy.verify_failed", "deploy.unknown", "deploy.pull_password_not_revoked",
)  # fmt: skip


ALONE = "deploy.live_without_second_person"


# --- helpers ---------------------------------------------------------------------------------------------------------


def _session(request):
    return getattr(request, "staff_session", None)


def _details(row: Deployment, **extra) -> dict:
    return {"job_id": str(row.job_id), "server_id": str(row.server_id), "tag": row.release.tag, **extra}


def _audited(action: str):
    """Like ``audit.refusals``, and a pre-check refusal (409, ``CheckRefused``) is recorded too, with its code."""

    def decorate(function):
        signature = inspect.signature(function)

        @functools.wraps(function)
        def wrapper(*args, **kwargs):
            try:
                return function(*args, **kwargs)
            except Exception as exc:
                code = audit.security_refusal(exc) or (exc.code if isinstance(exc, CheckRefused) else None)
                if code is not None and not (connection.in_atomic_block and connection.needs_rollback):
                    bound = signature.bind_partial(*args, **kwargs).arguments
                    target = bound.get("client") or bound.get("deployment")
                    audit.record(
                        action,
                        actor=bound.get("actor"),
                        target_type="client" if "client" in bound else "deployment",
                        target_id=getattr(target, "pk", None),
                        outcome=audit.REFUSED,
                        request=bound.get("request"),
                        details={"refusal": code},
                    )
                raise

        return wrapper

    return decorate


def _require_readers(permissions: dict) -> None:
    if not any(key in permissions for key in CLIENT_READERS) or not any(key in permissions for key in SERVER_READERS):
        raise Forbidden("You need to be able to see clients and servers to deploy.", "reader_required")


def _lock_client(pk) -> Client:
    # guard: unscoped-ok: the client the view found through for_user, locked (step 2)
    client = Client.objects.select_for_update(no_key=True).filter(pk=pk).first()
    if client is None:
        raise Conflict("The client no longer exists.", "not_found")
    return client


def _lock(pk) -> Deployment | None:
    # guard: unscoped-ok: the deployment named by the view (found through for_user) or the task, locked
    return Deployment.objects.select_for_update(no_key=True).select_related("release").filter(pk=pk).first()


def _send(name: str, deployment_id) -> None:
    """Sends an ssh-worker task by name (deployments never imports remote). The id only, never anything else."""
    from celery import current_app

    try:
        current_app.send_task(name, args=[str(deployment_id)])
    except Exception:  # the broker is down: the deployment expires or is found unknown; nothing ran
        logger.warning("could not queue %s for deployment %s", name, deployment_id)


def _settle_job(job_id) -> None:
    # guard: unscoped-ok: whether the job still has an active deployment (a system update)
    if not Deployment.objects.filter(job_id=job_id, state__in=Deployment.ACTIVE).exists():
        # guard: unscoped-ok: a system update of the job, once nothing of it is active
        jobs = DeployJob.objects.filter(pk=job_id, state=DeployJob.State.ACTIVE)
        jobs.update(state=DeployJob.State.DONE, updated_at=timezone.now())


def _set(row: Deployment, state: str, **fields) -> None:
    row.state = state
    for name, value in fields.items():
        setattr(row, name, value)
    if state in TERMINAL:
        row.settled_at = row.settled_at or timezone.now()
    row.save()
    if state in TERMINAL:
        _settle_job(row.job_id)


def _requester_only(actor, row: Deployment) -> None:
    if row.job.requested_by_id != actor.pk:
        raise Forbidden("Only the person who requested this deployment may do this.", "not_requester")


# --- the requests (web) ----------------------------------------------------------------------------------------------


def _first_gated_file(client: Client, file_id) -> FeatureFile:
    """The file named for a first gated deploy, locked (lock order: after the client, before the servers). One of
    another client, or none, is not shippable."""
    # guard: unscoped-ok: the file named in the request, locked; the pre-checks decide whether it may ship
    file = FeatureFile.objects.select_for_update(no_key=True, of=("self",)).filter(pk=file_id).first()
    if file is None or file.client_id != client.pk:
        prechecks.refuse("first_gated_file_not_shippable")
    return file


@_audited("deployment.requested")
def request(
    actor, client: Client, *, release_id, server_ids, reason: str, first_gated_file_id=None, confirm_slug: str = "",
    mac_features_file: bool = False, request=None,
) -> DeployJob:  # fmt: skip
    """A new job for ``client``: every server in ``server_ids`` passes the pre-checks, then a dry-run is queued for
    each. One active job per client (``client_busy``); one active deployment per server (``server_busy``).

    ``first_gated_file_id`` (GAP 11b): an Owner's first deploy of ONE fresh server with the client's signed features
    file, the client's slug typed (``confirm_slug``) and step-up ``deploy.first_gated`` instead of ``deploy.request``.
    A plain request refused ``features_file_not_confirmed`` answers ``first_gated_available`` (and, when true, what
    the dialog shows: ``prechecks.first_gated_offer``).

    ``mac_features_file``: an Owner's first deploy of ONE adopted server below v1.3.0, saying that its Mac-signed
    features file is installed (``prechecks``); the slug typed and step-up ``deploy.mac_features_file``. The same
    refusal answers ``mac_features_file_available``."""
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError({"reason": ["Give a reason."]})
    ids = list(dict.fromkeys(server_ids or []))
    if not ids or len(ids) != len(server_ids) or len(ids) > MAX_SERVERS:
        raise Invalid(f"Name 1 to {MAX_SERVERS} different servers.", "invalid_servers")
    gated = first_gated_file_id is not None
    if gated and len(ids) != 1:
        raise Invalid("A first deploy with a features file names exactly one server.", "invalid_servers")
    if mac_features_file and (gated or len(ids) != 1):
        raise Invalid("A deploy on the Mac-signed features file names one server and no file.", "invalid_servers")
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        prechecks.check_person(permissions, client)
        _require_readers(permissions)
        owner = rbac.is_owner(actor)
        if gated and not owner:
            raise Forbidden("Only an Owner may deploy a fresh server with its features file.", "owner_required")
        if mac_features_file and not owner:
            raise Forbidden("Only an Owner may deploy on the Mac-signed features file.", "owner_required")
        client = _lock_client(client.pk)
        if (gated or mac_features_file) and (confirm_slug or "").strip() not in (client.slug,):
            raise Invalid("Type the client's slug exactly to confirm.", "confirmation_mismatch")
        file = _first_gated_file(client, first_gated_file_id) if gated else None
        # guard: unscoped-ok: the release named in the request; the pre-checks decide whether it may be deployed
        release = Release.objects.filter(pk=release_id).first()
        if release is None:
            raise Invalid("No such release.", "unknown_release")
        # guard: unscoped-ok: the servers named in the request, locked; each must be the client's (pre-checks)
        servers = list(Server.objects.select_for_update(no_key=True).filter(pk__in=ids).order_by("pk"))
        if len(servers) != len(ids):
            raise Invalid("No such server.", "unknown_server")
        try:
            kinds = {
                server.pk: prechecks.check(
                    permissions, client, server, release, first_gated=file, mac_file=mac_features_file, owner=owner
                )
                for server in servers
            }
        except CheckRefused as exc:
            if exc.code in ("features_file_not_confirmed",):
                exc.extra = {
                    **prechecks.first_gated_offer(client, servers, release, owner=owner),
                    **prechecks.mac_file_offer(servers, owner=owner),
                }
            raise
        rbac.require_session(actor, request)
        purpose = PURPOSE_FIRST_GATED if gated else PURPOSE_MAC_FILE if mac_features_file else PURPOSE_REQUEST
        accounts.require_step_up(_session(request), purpose)
        try:
            with transaction.atomic():
                job = DeployJob.objects.create(  # guard: unscoped-ok: system write under the locks
                    client=client, release=release, requested_by=actor, reason=reason
                )
                rows = [
                    Deployment.objects.create(  # guard: unscoped-ok: as above
                        job=job,
                        client=client,
                        server=server,
                        release=release,
                        kind=kinds[server.pk],
                        stage=client.stage,
                        from_version=prechecks.known_version(server),
                        backup_unverified_no_agent=prechecks.BACKUP_UNVERIFIED in prechecks.warnings(server),
                        first_gated_file=file,
                        mac_features_file=mac_features_file,
                    )
                    for server in servers
                ]
        except IntegrityError:
            prechecks.refuse("client_busy")  # a concurrent request won the unique index
        for row in rows:
            audit.record(
                "deployment.requested",
                actor=actor,
                target_type="deployment",
                target_id=row.pk,
                request=request,
                details=_details(row, kind=row.kind, stage=row.stage, reason_given=True, adopt=row.mac_features_file),
            )
            if file is not None:
                audit.record(
                    "deployment.first_gated_requested", actor=actor, target_type="deployment", target_id=row.pk,
                    request=request, details=_details(row, file_id=str(file.pk), version=file.version,
                                                      sha256=file.sha256),
                )  # fmt: skip
        transaction.on_commit(lambda: [_send(SSH_DRY_RUN, row.pk) for row in rows])
    return job


def _confirm_window(row: Deployment) -> None:
    if row.dry_run_at is None or timezone.now() > row.dry_run_at + CONFIRM_WINDOW:  # the tick marks it expired
        raise Conflict("The dry-run is more than 30 minutes old: request the deployment again.", "expired")


def _recheck(permissions: dict, row: Deployment, *, owner: bool = False) -> None:
    client, server = row.client, row.server
    if row.kind == Deployment.Kind.RECONCILE:
        prechecks.check_reconcile(permissions, client, server, row.release, original=row.reconciles)
    else:
        prechecks.check(permissions, client, server, row.release, job=row.job, deployment=row,
                        first_gated=row.first_gated_file, mac_file=row.mac_features_file, owner=owner)  # fmt: skip


def _choose_rule(actor, row: Deployment, reason: str) -> str:
    """Rule 11 at the confirmation. ``reason``: an Owner's written reason to deploy without a second person."""
    if not approval.needs_approval(row):
        return Deployment.ApprovalRule.NOT_REQUIRED
    if not row.server_verified:
        prechecks.refuse("server_release_unverified")
    owner = rbac.is_owner(actor)
    if reason and not owner:
        raise Forbidden("Only an Owner may deploy without a second person.", "owner_required")
    if approval.anyone_eligible(actor):
        return Deployment.ApprovalRule.OWNER_BYPASS if reason else Deployment.ApprovalRule.SECOND_PERSON
    if not owner:
        prechecks.refuse("approver_required")
    if not reason:
        raise ValidationError({"reason": ["Nobody else can approve this. Give a reason to deploy alone."]})
    return Deployment.ApprovalRule.SINGLE_HOLDER


@_audited("deployment.approved")
def confirm(actor, deployment: Deployment, *, confirm_slug: str, reason: str = "", request=None) -> Deployment:
    """The requester confirms after the dry-run by typing the client's slug, with a step-up, and the approval rule is
    set (rule 11). ``second_person`` then waits for ``approve``."""
    reason = (reason or "").strip()
    with transaction.atomic(), audit.batch():  # the alert of an Owner alone records after ours
        actor, permissions = rbac.lock_actor(actor)
        _lock_client(deployment.client_id)
        row = _lock(deployment.pk)
        if row is None or row.state != S.AWAITING_CONFIRMATION:
            raise Conflict("This deployment is not waiting for a confirmation.", "wrong_state")
        _requester_only(actor, row)
        if (confirm_slug or "").strip() not in (row.client.slug,):
            raise Invalid("Type the client's slug exactly to confirm.", "confirmation_mismatch")
        _recheck(permissions, row, owner=rbac.is_owner(actor))
        _confirm_window(row)
        rule = _choose_rule(actor, row, reason)
        rbac.require_session(actor, request)
        accounts.require_step_up(_session(request), PURPOSE_CONFIRM)
        alone = rule in (Deployment.ApprovalRule.SINGLE_HOLDER, Deployment.ApprovalRule.OWNER_BYPASS)
        _set(row, S.APPROVED, approval_rule=rule, confirmed_by=actor, confirmed_at=timezone.now(),
             approval_reason=reason if alone else "", requester_session=_session(request))  # fmt: skip
        audit.record(
            "deployment.approved",
            actor=actor,
            target_type="deployment",
            target_id=row.pk,
            request=request,
            details=_details(row, approval_rule=row.approval_rule),
        )
        if alone:
            _alert(ALONE, Severity.CRITICAL, row.pk, row.server_id,
                   f"An Owner confirmed a deployment of {row.release.tag} to the live server {_label(row)} without a "
                   f"second person ({rule}).")  # fmt: skip
    return row


@_audited("deployment.second_approved")
def approve(actor, deployment: Deployment, *, confirm_slug: str, dry_run_digest: str, request=None) -> Deployment:
    """The second person's approval of a live deployment (rule 11): ``deploy.approve``, not the requester and not
    recently linked with them, the client's slug typed, step-up ``deploy.approve``. It names the dry-run's digest: the
    approval is bound to the version and the plan the approver saw."""
    with transaction.atomic():
        # guard: unscoped-ok: the requester of the deployment the view found, to lock both accounts in id order
        requester = StaffUser.objects.get(pk=deployment.job.requested_by_id)
        if actor.pk == requester.pk:
            raise Forbidden("You asked for this deployment. Another person must approve it.", "self_approval")
        actor, permissions = rbac.lock_actor(actor, others=[requester.pk])
        if approval.APPROVE not in permissions:
            raise Forbidden("You need the deploy.approve permission.", "permission_denied")
        _lock_client(deployment.client_id)
        row = _lock(deployment.pk)
        waiting = row is not None and row.state == S.APPROVED and row.approved_by_id is None
        if not waiting or row.approval_rule != Deployment.ApprovalRule.SECOND_PERSON:
            raise Conflict("This deployment is not waiting for a second approval.", "wrong_state")
        requester.refresh_from_db()
        if not approval.eligible(actor, requester):
            raise Forbidden(
                "You cannot approve this person's deployment: one of you invited the other, or they gave you the "
                "approval permission, in the last 30 days.",
                "approver_not_eligible",
            )
        if (confirm_slug or "").strip() not in (row.client.slug,):
            raise Invalid("Type the client's slug exactly to confirm.", "confirmation_mismatch")
        if not row.dry_run_digest or (dry_run_digest or "") not in (row.dry_run_digest,):
            raise Conflict("The plan you approve is not this deployment's dry-run.", "dry_run_mismatch")
        _recheck(rbac.effective_permissions(requester), row, owner=rbac.is_owner(requester))
        _confirm_window(row)
        rbac.require_session(actor, request)
        accounts.require_step_up(_session(request), PURPOSE_APPROVE)
        _save(row, {"approved_by": actor, "approved_at": timezone.now(), "approver_session": _session(request)})
        audit.record(
            "deployment.second_approved", actor=actor, target_type="deployment", target_id=row.pk, request=request,
            details=_details(row, approval_rule=row.approval_rule, dry_run_digest=row.dry_run_digest),
        )  # fmt: skip
    return row


@_audited("deployment.run_requested")
def run(actor, deployment: Deployment, *, request=None) -> Deployment:
    """Queues the confirmed run on the ssh-worker (the requester, within 30 minutes of the dry-run)."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _lock_client(deployment.client_id)
        row = _lock(deployment.pk)
        if row is None or row.state != S.APPROVED:
            raise Conflict("Confirm this deployment first.", "wrong_state")
        _requester_only(actor, row)
        _recheck(permissions, row, owner=rbac.is_owner(actor))
        _confirm_window(row)
        refusal = approval.refusal(row, actor)
        if refusal:
            prechecks.refuse(refusal)
        rbac.require_session(actor, request)
        _set(row, S.QUEUED, requester_session=_session(request))
        audit.record(
            "deployment.run_requested", actor=actor, target_type="deployment", target_id=row.pk, request=request,
            details=_details(row),
        )  # fmt: skip
        transaction.on_commit(lambda: _send(SSH_RUN, row.pk))
    return row


@_audited("deployment.cancelled")
def cancel(actor, deployment: Deployment, *, request=None) -> Deployment:
    """Ends a deployment before its run starts (the requester, or anyone holding the client's deploy permission)."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _lock_client(deployment.client_id)  # lock order: the client before the deployment, like the worker's claim
        row = _lock(deployment.pk)
        if row is None or row.state not in (S.DRY_RUNNING, S.AWAITING_CONFIRMATION, S.APPROVED, S.QUEUED):
            raise Conflict("Only a deployment that has not started can be cancelled.", "wrong_state")
        if prechecks.permission_for(row.client) not in permissions:
            raise Forbidden("You need the client's deploy permission.", "permission_denied")
        rbac.require_session(actor, request)
        previous = row.state
        _set(row, S.CANCELLED)
        audit.record(
            "deployment.cancelled", actor=actor, target_type="deployment", target_id=row.pk, request=request,
            details=_details(row, previous_state=previous),
        )  # fmt: skip
    return row


@_audited("deployment.reconcile_requested")
def reconcile(actor, deployment: Deployment, *, request=None) -> Deployment:
    """A reconcile re-run of an ``unknown`` or ``needs_human`` deployment (WORKFLOWS.md §2.4): the same target, a
    dry-run first, no new approval; it runs only if the dry-run reports ``recover`` or ``unchanged``."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require_readers(permissions)
        _lock_client(deployment.client_id)
        original = _lock(deployment.pk)
        if original is None or original.state not in (S.UNKNOWN, S.NEEDS_HUMAN):
            raise Conflict("Only an unknown or unclear deployment can be reconciled.", "wrong_state")
        prechecks.check_reconcile(permissions, original.client, original.server, original.release, original=original)
        rbac.require_session(actor, request)
        accounts.require_step_up(_session(request), PURPOSE_RECONCILE)
        try:
            with transaction.atomic():
                row = Deployment.objects.create(  # guard: unscoped-ok: system write under the locks
                    job=original.job, client=original.client, server=original.server, release=original.release,
                    kind=Deployment.Kind.RECONCILE, reconciles=original, stage=original.stage,
                    from_version=original.from_version,
                )  # fmt: skip
        except IntegrityError:
            raise Conflict("A reconcile of this deployment is already active.", "reconcile_busy") from None
        audit.record(
            "deployment.reconcile_requested", actor=actor, target_type="deployment", target_id=row.pk,
            request=request, details=_details(row, reconciles_id=str(original.pk)),
        )  # fmt: skip
        transaction.on_commit(lambda: _send(SSH_DRY_RUN, row.pk))
    return row


# --- the ssh-worker's side (no audit, no alert: DeployEvent rows) -----------------------------------------------------


@dataclass(frozen=True)
class Claim:
    deployment_id: object
    server_id: object
    release_id: object
    slug: str


def _event(row: Deployment, action: str, details: dict, *, outcome=audit.SUCCESS, alert=None) -> None:
    kind, severity, text = alert or ("", "", "")
    DeployEvent.objects.create(  # guard: unscoped-ok: the ssh-worker's own outbox row (a system write)
        action=action,
        deployment=row,
        outcome=outcome,
        details=audit.clean_details(action, _details(row, **details), outcome),
        alert_kind=kind,
        alert_severity=severity,
        alert_text=text[:500],
    )
    transaction.on_commit(_send_chain)


def _send_chain() -> None:
    from . import tasks

    try:
        tasks.chain_events.delay()
    except Exception:  # beat chains it within a minute
        logger.warning("could not queue chain_events; beat will chain the deploy events")


def _write_steps(deployment_id, phase: str, steps, *, start: int = 0, ignore_conflicts: bool = False) -> None:
    rows = [
        DeploymentStep(
            deployment_id=deployment_id, phase=phase, seq=n, step=s.step, status=s.status, exit_status=s.exit_status,
            duration_ms=s.duration_ms,
        )
        for n, s in enumerate(steps, start)
    ]  # fmt: skip
    # guard: unscoped-ok: system write of the parsed step lines
    DeploymentStep.objects.bulk_create(rows, ignore_conflicts=ignore_conflicts)


def _steps(row: Deployment, phase: str, parsed: exitmap.Parsed) -> None:
    _write_steps(row.pk, phase, parsed.steps)


MAX_STEPS = exitmap.MAX_STEPS


def parse_steps(lines: list[str]) -> list[exitmap.Step]:
    """The steps in ``lines``, read as the final result's are (for ``remote.live_steps``)."""
    return exitmap.parse(lines).steps


def save_live_steps(deployment_id, start: int, steps: list[exitmap.Step]) -> bool:
    """Steps ``start``, ``start + 1``... of a run still going on (``remote.live_steps``), for the page only: no state,
    result or event depends on them, and ``record_run`` replaces them. False, and nothing written, once the deployment
    is no longer ``running``. They stay when the run's output was lost. The row lock keeps this apart from
    ``record_run`` and the tick. They come first: this never waits for the lock (an error, for the caller to ignore),
    and the limits below end a save that hangs, so it cannot hold the lock against them."""
    with transaction.atomic():
        with connection.cursor() as cursor:  # guard: unscoped-ok: two settings of this transaction; reads no row
            cursor.execute("SET LOCAL statement_timeout = '2s'")
            cursor.execute("SET LOCAL idle_in_transaction_session_timeout = '2s'")
        # guard: unscoped-ok: the running deployment the ssh-worker claimed, locked
        running = Deployment.objects.select_for_update(no_key=True, nowait=True).filter(
            pk=deployment_id, state=S.RUNNING
        )
        if running.values_list("pk", flat=True).first() is None:
            return False
        _write_steps(deployment_id, DeploymentStep.Phase.RUN, steps, start=start, ignore_conflicts=True)
    return True


def _label(row: Deployment) -> str:
    return f"{row.server.label} ({row.client.name})"


def claim_dry_run(deployment_id) -> Claim | None:
    with transaction.atomic():
        row = _lock(deployment_id)
        if row is None or row.state != S.DRY_RUNNING or row.dry_run_at is not None:
            return None  # cancelled, or a redelivered task: nothing to do
        row.dry_run_at = timezone.now()
        row.save(update_fields=["dry_run_at", "updated_at"])
        return Claim(row.pk, row.server_id, row.release_id, row.client.slug)


def record_dry_run(deployment_id, outcome, *, refusal: str = "") -> None:
    parsed = exitmap.parse(outcome.lines if outcome is not None else [])
    exit_status, lost = (outcome.exit_status, outcome.lost) if outcome is not None else (None, False)
    mapped = exitmap.map_dry_run(exit_status, lost, parsed) if not refusal else None
    with transaction.atomic():
        row = _lock(deployment_id)
        if row is None:
            return
        _steps(row, DeploymentStep.Phase.DRY_RUN, parsed)
        result = refusal or mapped.result
        if row.state != S.DRY_RUNNING:
            state = row.state  # cancelled meanwhile: the result is recorded, nothing moves
        elif mapped is None or not mapped.ok:
            state = S.DRY_RUN_FAILED
        elif row.client.stage == Client.Stage.LIVE and not parsed.server_verified:
            # decision 55: a live server must say itself that it checked the signed release.json (P10)
            state, result = S.DRY_RUN_FAILED, "server_release_unverified"
        elif row.kind == Deployment.Kind.RECONCILE:
            state = S.AWAITING_CONFIRMATION if (mapped.recover or mapped.unchanged) else S.CLOSED
        elif mapped.recover:
            state, result = S.DRY_RUN_FAILED, "unfinished_switch"  # an earlier switch is unfinished: reconcile it
        elif row.first_gated_file_id is not None and not exitmap.fresh_dry_run(exit_status, lost, parsed):
            state, result = S.DRY_RUN_FAILED, "not_fresh"  # GAP 11b: the server does not say it is fresh
        elif prechecks.same_version_deploy(row) and not mapped.changed:
            # GAP 8b: a rebuild to deliver goes on only when the server says its images will change
            state = S.DRY_RUN_FAILED
            result = "rebuild_images_unchanged" if mapped.changed is not None else "deploy_script_too_old"
        else:
            state = S.AWAITING_CONFIRMATION
        fields = {
            "dry_run_at": timezone.now(),
            "dry_run_digest": parsed.digest,
            "dry_run_result": result,
            "server_verified": parsed.server_verified,
        }
        if state != row.state:
            _set(row, state, refusal=refusal, **fields)
        else:
            _save(row, fields)
        _event(
            row, "deployment.dry_run_finished",
            {"state": state, "result": result, "exit_status": exit_status, "lost": lost,
             "recover": bool(mapped and mapped.recover), "unchanged": bool(mapped and mapped.unchanged),
             "changed_services": list(mapped.changed) if mapped and mapped.changed is not None else None},
            outcome=audit.REFUSED if refusal else audit.SUCCESS,
        )  # fmt: skip


def _changed(parsed: exitmap.Parsed) -> list[str] | None:
    """GAP 8b: the services whose images a same-version run changed, from its result line (None: not said)."""
    changed = (parsed.result or {}).get("changed")
    return list(changed) if changed is not None else None


def _save(row: Deployment, fields: dict) -> None:
    for name, value in fields.items():
        setattr(row, name, value)
    row.save()


def _requester_refusal(row: Deployment) -> str:
    user = StaffUser.objects.filter(pk=row.job.requested_by_id).first()  # guard: unscoped-ok: re-read the requester
    if user is None or not user.is_active or user.activated_at is None:
        return "requester_inactive"
    if not user.has_totp:
        return "requester_not_enrolled"
    if not accounts.session_is_live(row.requester_session_id, user.pk):
        return "requester_session_ended"
    try:
        _recheck(rbac.effective_permissions(user), row, owner=rbac.is_owner(user))
    except (CheckRefused, Forbidden) as exc:
        return exc.code
    return ""


def claim_run(deployment_id) -> Claim | None:
    """The ssh-worker's re-validation (ARCHITECTURE.md §3), then ``running``. A refusal ends the deployment with
    nothing run (``failed_nothing_changed``)."""
    with transaction.atomic():
        # guard: unscoped-ok: re-reads the client of the deployment the task names, to lock it first
        client_id = Deployment.objects.filter(pk=deployment_id).values_list("client_id", flat=True).first()
        if client_id is None:
            return None
        _lock_client(client_id)
        row = _lock(deployment_id)
        if row is None or row.state != S.QUEUED:
            return None
        refusal = _requester_refusal(row)
        # guard: unscoped-ok: per client, one run at a time (the client row is locked above)
        if not refusal and Deployment.objects.filter(client_id=client_id, state=S.RUNNING).exists():
            refusal = "client_busy"
        if not refusal:
            # guard: unscoped-ok: re-reads the requester, for rule 11 (_requester_refusal found them usable)
            refusal = approval.refusal(row, StaffUser.objects.get(pk=row.job.requested_by_id))
        if refusal:
            _set(row, S.FAILED_NOTHING_CHANGED, refusal=refusal, finished_at=timezone.now())
            _event(
                row,
                "deployment.finished",
                {"state": row.state, "result": refusal, "exit_status": None, "lost": False, "running_version": ""},
                outcome=audit.REFUSED,
            )
            return None
        now = timezone.now()
        # went ahead with the pre-checks' warning (GAP 9): a server without the agent, its backups unseen
        unverified = row.kind != Deployment.Kind.RECONCILE and prechecks.BACKUP_UNVERIFIED in prechecks.warnings(
            row.server
        )
        _set(row, S.RUNNING, started_at=now, mute_until=now + RUN_LIMIT + MUTE_AFTER,
             backup_unverified_no_agent=unverified)  # fmt: skip
        _event(row, "deployment.started", {"backup_unverified_no_agent": unverified})
        return Claim(row.pk, row.server_id, row.release_id, row.client.slug)


def record_run(deployment_id, outcome, *, refusal: str = "", revoked: bool | None = None) -> None:
    """The run's result. ``refusal``: refused before anything ran (by ``remote`` or the registry); ``outcome`` None
    without a refusal: the worker failed during the run (``unknown``)."""
    parsed = exitmap.parse(outcome.lines if outcome is not None else [])
    if refusal:
        mapped = exitmap.Mapped(S.FAILED_NOTHING_CHANGED, refusal, Severity.CRITICAL)
    elif outcome is None:
        mapped = exitmap.Mapped(S.UNKNOWN, "worker_error", Severity.CRITICAL)
    else:
        mapped = exitmap.map_run(outcome.exit_status, outcome.lost, parsed)
    # GAP 11b: a first gated deploy queues its features delivery in this same transaction, so the lock order starts
    # with its client, file and server (they never change: read unlocked first)
    # guard: unscoped-ok: the ids of the deployment the task names, read unlocked (they never change)
    gated = Deployment.objects.filter(pk=deployment_id, first_gated_file__isnull=False).values_list(
        "client_id", "first_gated_file_id", "server_id"
    ).first()  # fmt: skip
    with transaction.atomic():
        file = server = None
        if gated is not None:
            _lock_client(gated[0])
            file = delivery.lock_file(gated[1])
            # guard: unscoped-ok: the deployment's server, locked (after the file, before the deployment)
            server = Server.objects.select_for_update(no_key=True).get(pk=gated[2])
        row = _lock(deployment_id)
        if row is None:
            return
        if row.state != S.RUNNING:
            if revoked is True and row.pull_access_revoked is False:  # a late result: the tick found it unknown
                _save(row, {"pull_access_revoked": True})
                _event(row, "deployment.pull_password_revoked", {"confirmed": True})
            return
        now = timezone.now()
        if parsed.steps or (outcome is not None and not outcome.lost):
            # guard: unscoped-ok: a system write of the locked deployment's own steps
            DeploymentStep.objects.filter(deployment=row, phase=DeploymentStep.Phase.RUN).delete()  # save_live_steps'
            _steps(row, DeploymentStep.Phase.RUN, parsed)  # the whole output's: the truth
        # else the output was lost with the session or the worker: the steps saved while it ran are all that tells the
        # person who reconciles how far it got, so they stay
        rebuild_missed = prechecks.same_version_deploy(row) and mapped.state in ("unchanged",)
        if rebuild_missed:  # GAP 8b: the rebuilt images were not picked up: never recorded as delivered
            mapped = exitmap.Mapped(S.FAILED_NOTHING_CHANGED, "rebuild_not_delivered", Severity.WARNING)
        state = S.VERIFYING if mapped.state in SUCCESS_STATES else mapped.state
        expected = (
            (row.release.tag if mapped.state != "rolled_back" else mapped.running) if state == S.VERIFYING else ""
        )
        _set(
            row, state, result=mapped.result, refusal=refusal, exit_status=getattr(outcome, "exit_status", None),
            lost=bool(getattr(outcome, "lost", False)), running_version=mapped.running, expected_version=expected,
            finished_at=now, mute_until=now + MUTE_AFTER, verify_until=now + VERIFY_WINDOW,
            pull_access_revoked=revoked,
        )  # fmt: skip
        alert = None
        if mapped.severity in (Severity.WARNING, Severity.CRITICAL):
            text = f"Deployment of {row.release.tag} to server {_label(row)}: {mapped.state} ({mapped.result})."
            if rebuild_missed:
                text = (f"Deployment of {row.release.tag} to server {_label(row)} did not deliver the client's rebuilt "
                        f"images: deploy.sh answered unchanged. {TOO_OLD}")  # fmt: skip
            alert = (FAILED, mapped.severity, text)
        _event(
            row, "deployment.finished",
            {"state": mapped.state, "result": mapped.result, "exit_status": row.exit_status, "lost": row.lost,
             "running_version": mapped.running, "changed_services": _changed(parsed)},
            outcome=audit.REFUSED if refusal else audit.SUCCESS, alert=alert,
        )  # fmt: skip
        if revoked is not None:
            alert = None
            if not revoked:
                alert = (
                    NOT_REVOKED,
                    Severity.CRITICAL,
                    f"The registry pull password of the deployment to server "
                    f"{_label(row)} could not be confirmed revoked. The sweep retries; check the registry.",
                )
            _event(row, "deployment.pull_password_revoked", {"confirmed": revoked}, alert=alert)
        if row.reconciles_id is not None:
            original = _lock(row.reconciles_id)
            if original is not None and original.state in (S.UNKNOWN, S.NEEDS_HUMAN):
                _set(original, S.RECONCILED, result=f"rerun_{mapped.state}"[:32])
        if file is not None:
            # in the run's own transaction: a worker that dies before the install leaves a queued delivery, which the
            # tick fails (never_started) with the critical alert; a run that did not deploy says so, once
            delivery.create_first_deploy(row, file, server)


def start_first_gated_delivery(deployment_id):
    """GAP 11b, in the ssh-worker right after ``record_run``: the id of the deployment's ``first_deploy`` delivery
    while it is still queued (``record_run`` queued it with the result ``deployed``), for the same job to claim and
    run at once; None for any other deployment. A read only."""
    # guard: unscoped-ok: the queued delivery linked to the deployment the task names (a system read)
    found = FeatureDelivery.objects.filter(deployment_id=deployment_id, state=FeatureDelivery.State.QUEUED)
    return found.values_list("pk", flat=True).first()


def first_gated_install_failed(deployment_id) -> None:
    """GAP 11b: the ssh-worker could not start or finish the install of a first gated deploy's file in its job. Ended
    now, with the critical alert (``deployments.delivery.abandon_first_deploy``)."""
    delivery.abandon_first_deploy(deployment_id)


def claim_delivery(delivery_id) -> delivery.Claim | None:
    """The ssh-worker's claim of a features delivery (PR 3h; ``remote.feature_jobs``): ``deployments.delivery``."""
    return delivery.claim(delivery_id)


def record_delivery(delivery_id, outcome, *, refusal: str = "") -> None:
    """The ssh-worker's result of a features delivery: ``deployments.delivery.record``."""
    delivery.record(delivery_id, outcome, refusal=refusal)


# --- the default worker: chain the events, expire, verify, reconcile --------------------------------------------------


def _record_event(row: DeployEvent) -> None:
    """One audit event per outbox row, the action written out (the audit call-site scan reads literal names)."""
    common = {"actor": audit.SYSTEM, "target_type": "deployment", "target_id": row.deployment_id,
              "outcome": row.outcome, "details": row.details}  # fmt: skip
    if row.action in (DeployEvent.Action.DRY_RUN_FINISHED,):
        audit.record("deployment.dry_run_finished", **common)
    elif row.action in (DeployEvent.Action.STARTED,):
        audit.record("deployment.started", **common)
    elif row.action in (DeployEvent.Action.FINISHED,):
        audit.record("deployment.finished", **common)
    elif row.action in (DeployEvent.Action.PULL_REVOKED,):
        audit.record("deployment.pull_password_revoked", **common)
    elif row.action in (DeployEvent.Action.FIRST_GATED_FINISHED,):
        audit.record("deployment.first_gated_finished", **common)
    else:
        raise ValueError(f"unknown deploy event {row.action!r}")


def _alert(kind: str, severity: str, deployment_id, server_id, text: str) -> None:
    alerts.open_alert(kind, severity, subject_type=Subject.SERVER, subject_id=server_id, text=text,
                      dedupe=f"{kind}:deployment:{deployment_id}")  # fmt: skip


def _settle_unrevoked(deployment_id) -> None:
    """A confirmed revoke of a client's account (``deployment_id``'s): its own not-revoked alert is resolved, and so is
    every other deployment of the client still recorded not confirmed (False), because the account's hash is now a
    discarded value that Zot was seen to apply. Each is recorded True with the deployment that confirmed it."""
    alerts.resolve_alert(f"{NOT_REVOKED}:deployment:{deployment_id}")
    # guard: unscoped-ok: the client of the deployment whose revoke was confirmed (a system read)
    client_id = Deployment.objects.filter(pk=deployment_id).values_list("client_id", flat=True).first()
    # guard: unscoped-ok: the client's other deployments whose revoke is not confirmed (a system sweep)
    others = Deployment.objects.filter(client_id=client_id, pull_access_revoked=False).exclude(pk=deployment_id)
    for pk in others.values_list("pk", flat=True):
        other = _lock(pk)
        if other is None or other.pull_access_revoked is not False:
            continue
        _save(other, {"pull_access_revoked": True})
        audit.record(
            "deployment.pull_password_revoked", actor=audit.SYSTEM, target_type="deployment", target_id=other.pk,
            details=_details(other, confirmed=True, confirmed_by_deployment_id=str(deployment_id)),
        )  # fmt: skip
        alerts.resolve_alert(f"{NOT_REVOKED}:deployment:{other.pk}")


def _settled_meanwhile(row: DeployEvent) -> bool:
    """A not-revoked alert whose deployment is already recorded revoked (True): a later confirmed revoke of the
    client's account was chained first (the outbox has no order between runs) and settled it, so opening the alert
    now would leave it open with nothing to resolve it. The deployment row is locked, so a settle running at the same
    time either comes first (seen here) or waits for this alert and resolves it."""
    if row.alert_kind not in (NOT_REVOKED,):
        return False
    deployment = _lock(row.deployment_id)
    return deployment is not None and deployment.pull_access_revoked is True


def chain_events(limit: int = 500) -> int:
    # guard: unscoped-ok: system sweep over the ssh-worker's pending outbox rows
    ids = list(DeployEvent.objects.filter(chained_at__isnull=True).values_list("pk", flat=True)[:limit])
    done = 0
    for pk in ids:
        try:
            with transaction.atomic(), audit.batch():
                # guard: unscoped-ok: one pending outbox row, locked; another worker chaining it skips it
                row = DeployEvent.objects.select_for_update(skip_locked=True).filter(pk=pk, chained_at=None).first()
                if row is None:
                    continue
                if row.alert_kind and not _settled_meanwhile(row):
                    # guard: unscoped-ok: the server of the event's deployment, for the alert's subject
                    server_id = Deployment.objects.filter(pk=row.deployment_id).values_list("server_id", flat=True)[0]
                    _alert(row.alert_kind, row.alert_severity, row.deployment_id, server_id, row.alert_text)
                row.chained_at = timezone.now()
                row.save(update_fields=["chained_at", "updated_at"])
                _record_event(row)
                if row.action in (DeployEvent.Action.PULL_REVOKED,) and row.details.get("confirmed") is True:
                    _settle_unrevoked(row.deployment_id)
                done += 1
        except Exception:
            logger.exception("could not record deploy event %s; it stays pending", pk)
    return done


def _stable_version(server_id, after) -> str:
    """The version the last ``STABLE_REPORTS`` reports after ``after`` agree on, or ""."""
    # guard: unscoped-ok: a system read of the server's reports, to settle a deployment
    rows = ReportSample.objects.filter(server_id=server_id, sampled_at__gt=after, late=False).order_by("-sampled_at")
    versions = [((d or {}).get("release") or {}).get("version") for d in rows.values_list("detail", flat=True)[:3]]
    if len(versions) < STABLE_REPORTS or len(set(versions)) != 1 or not prechecks.semver(versions[0]):
        return ""
    return versions[0]


def _probe_down(server_id) -> bool:
    # guard: unscoped-ok: a system read of the probe's down state
    return bool(ServerHealth.objects.filter(server_id=server_id).values_list("down", flat=True).first())


def _verify(row: Deployment, now) -> None:
    # guard: unscoped-ok: a system read of the server's last report, for verify
    health = ServerHealth.objects.filter(server_id=row.server_id).first()
    reported = prechecks.reported_version(row.server_id)
    fresh = health is not None and health.last_report_at and health.last_report_at > row.finished_at
    ok = fresh and not health.down and reported and reported in (row.expected_version,)
    if not ok and now < row.verify_until:
        return
    state = (S.VERIFIED_ROLLED_BACK if row.result == "rolled_back" else S.VERIFIED) if ok else S.DEGRADED
    _set(row, state)
    audit.record(
        "deployment.verified", actor=audit.SYSTEM, target_type="deployment", target_id=row.pk,
        outcome=audit.SUCCESS if ok else audit.REFUSED,
        details=_details(row, state=state, expected=row.expected_version, reported=reported or None),
    )  # fmt: skip
    if ok:
        # guard: unscoped-ok: the release row of the verified version, to record it on the server
        release_id = Release.objects.filter(tag=row.expected_version).values_list("pk", flat=True).first()
        if release_id is not None:
            fleet.record_deployed(row.server_id, release_id)
    else:
        text = (f"Deployment of {row.release.tag} to server {_label(row)} finished, but the server did not report "
                f"{row.expected_version} within 10 minutes (it reports {reported or 'nothing'}).")  # fmt: skip
        _alert(VERIFY_FAILED, Severity.WARNING, row.pk, row.server_id, text)


def _first_gated_unrecorded(row: Deployment) -> None:
    """GAP 11b: a first gated deploy whose run had no result, found running its release afterwards: the release runs
    but its features file was never installed (the run's job installs only after ``deployed``). The same critical
    alert as a failed install."""
    file = row.first_gated_file
    text = (f"Release {row.release.tag} is running on server {_label(row)} after a run with no result, but its "
            f"features file version {file.version} was never installed: gated modules are OFF. Deliver the file again "
            "from the client's features file page.")  # fmt: skip
    _alert(delivery.FIRST_GATED_ALERT, Severity.CRITICAL, row.pk, row.server_id, text)


def _observe(row: Deployment, now) -> None:
    """Never assume success: an unknown or unclear deployment settles only from a stable reported version."""
    after = row.finished_at or row.started_at or row.created_at
    version = "" if _probe_down(row.server_id) else _stable_version(row.server_id, after)
    if version and version in (row.release.tag, row.from_version):
        result = "succeeded_unrecorded" if version in (row.release.tag,) else "not_switched_or_rolled_back"
        _set(row, S.RECONCILED, result=result, running_version=version)
        if result in ("succeeded_unrecorded",) and row.first_gated_file_id is not None:
            _first_gated_unrecorded(row)
        audit.record(
            "deployment.reconciled", actor=audit.SYSTEM, target_type="deployment", target_id=row.pk,
            details=_details(row, state=S.RECONCILED, result=result, reported=version),
        )  # fmt: skip
        alerts.resolve_alert(f"{UNSETTLED}:deployment:{row.pk}")
        return
    if row.state == S.UNKNOWN and now > after + RECONCILE_WINDOW:
        _set(row, S.NEEDS_HUMAN)
        text = (
            f"Deployment of {row.release.tag} to server {_label(row)} is still unknown 15 minutes after its run "
            "ended: nothing confirms what runs there. Reconcile it, or check the server (BREAK_GLASS.md §3)."
        )
        _alert(UNSETTLED, Severity.CRITICAL, row.pk, row.server_id, text)


def tick(now=None) -> None:
    """Beat, every minute, on the default worker."""
    now = now or timezone.now()
    chain_events()
    # guard: unscoped-ok: system sweep over deployments that wait on time
    due = Deployment.objects.filter(
        Q(state__in=(S.AWAITING_CONFIRMATION, S.APPROVED), dry_run_at__lt=now - CONFIRM_WINDOW)
        | Q(state=S.RUNNING, started_at__lt=now - RUN_LIMIT)
        | Q(state__in=(S.VERIFYING, S.UNKNOWN, S.NEEDS_HUMAN))
        | Q(state=S.DRY_RUNNING, created_at__lt=now - CONFIRM_WINDOW)
    ).values_list("pk", flat=True)
    for pk in list(due[:200]):
        try:
            with transaction.atomic(), audit.batch():
                row = _lock(pk)
                if row is None:
                    continue
                if row.state in (S.AWAITING_CONFIRMATION, S.APPROVED, S.DRY_RUNNING):
                    _set(row, S.EXPIRED)
                elif row.state == S.RUNNING:  # the worker died: never assume anything
                    _set(row, S.UNKNOWN, result="no_result", finished_at=now, mute_until=now + MUTE_AFTER,
                         pull_access_revoked=False)  # fmt: skip
                    audit.record(
                        "deployment.finished", actor=audit.SYSTEM, target_type="deployment", target_id=row.pk,
                        details=_details(row, state=S.UNKNOWN, result="no_result", exit_status=None, lost=True,
                                         running_version=""),
                    )  # fmt: skip
                    _alert(FAILED, Severity.CRITICAL, row.pk, row.server_id,
                           f"Deployment of {row.release.tag} to server {_label(row)}: no result 30 minutes after "
                           "it started (the worker stopped?). Its state is unknown.")  # fmt: skip
                    audit.record(
                        "deployment.pull_password_revoked", actor=audit.SYSTEM, target_type="deployment",
                        target_id=row.pk, details=_details(row, confirmed=False),
                    )  # fmt: skip
                    _alert(NOT_REVOKED, Severity.CRITICAL, row.pk, row.server_id,
                           f"The run of the deployment to server {_label(row)} ended with no result, so its registry "
                           "pull password may not have been revoked. The registry's sweep revokes it past its "
                           "deadline but cannot confirm it; check the registry. The next confirmed revoke for this "
                           "client resolves this alert.")  # fmt: skip
                elif row.state == S.VERIFYING:
                    _verify(row, now)
                else:
                    _observe(row, now)
        except Exception:
            logger.exception("deploy tick failed for deployment %s", pk)
    _ready_verified_servers(now)
    _tell_succeeded(now)


def _tell_succeeded(now) -> None:
    """The inbox message of each deployment that succeeded: ``verified``, so the server itself reported the version.
    Once per deployment (``alerts.tell``), after the loop and outside its transactions: it can undo nothing. None for
    one whose run opened an alert (a warning step included), which has said how it ended, and none for a first gated
    deploy until its features file is installed. A rollback is ``verified_rolled_back``, never this."""
    try:
        # guard: unscoped-ok: system sweep over just-verified deployments
        alerted = DeployEvent.objects.filter(deployment=OuterRef("pk"), alert_kind__in=(FAILED, NOT_REVOKED))
        # guard: unscoped-ok: the same sweep: the first gated deploy's own delivery
        installed = FeatureDelivery.objects.filter(deployment=OuterRef("pk"), state=FeatureDelivery.State.CONFIRMED)
        rows = (
            # guard: unscoped-ok: the same sweep
            Deployment.objects.filter(state=S.VERIFIED, settled_at__gte=now - TELL_WINDOW)
            .exclude(Exists(alerted))
            .filter(Q(first_gated_file__isnull=True) | Exists(installed))
            .select_related("server", "client")
            .order_by("settled_at", "pk")
        )
        found = {f"{SUCCEEDED}:deployment:{row.pk}": row for row in rows}
        told = alerts.told(found)
        for dedupe, row in found.items():
            if dedupe not in told:
                alerts.tell(
                    SUCCEEDED, subject_type=Subject.SERVER, subject_id=row.server_id, dedupe=dedupe,
                    text=f"Deployment finished: server {_label(row)} runs {row.expected_version}.",
                    link=f"/deployments/{row.pk}",
                )  # fmt: skip
    except Exception:
        logger.exception("could not look for deployments that succeeded")


def _ready_verified_servers(now) -> None:
    """Decision 54: a ``provisioned`` server with a ``verified`` deployment becomes ``ready``. After the loop, so no
    deployment row is held while the client and server are locked (the module's lock order); retried by later ticks
    for ``READY_WINDOW``, and never applied to older history."""
    # guard: unscoped-ok: system sweep over just-verified deployments of servers still provisioned
    verified = Deployment.objects.filter(
        state=S.VERIFIED, settled_at__gte=now - READY_WINDOW, server__status=Server.Status.PROVISIONED,
        server__archived_at__isnull=True,
    ).values_list("pk", "server_id", "job__client_id")  # fmt: skip
    for pk, server_id, client_id in list(verified[:200]):
        try:
            fleet.ready_after_verified_deploy(server_id, client_id, pk)
        except Exception:
            logger.exception("could not move server %s to ready after deployment %s", server_id, pk)
