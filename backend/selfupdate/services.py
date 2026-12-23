"""What a person does (web). Every write: an active Owner, under the account lock; the live session; for a change to
what runs, a fresh step-up with its own purpose; the audit event in the same transaction.

The approval follows the live deploy's (rule 11, ``deployments.approval``): another Owner approves, or an Owner goes
alone with a written reason (``single_holder`` while nobody else can approve, else ``owner_bypass``), with a critical
alert. It guards against mistakes and one stolen session, NOT against a compromised panel: the host cannot check it
(design/panel-self-update.md §5).

Nothing here touches the host: only the default worker reads and writes the request folders (``selfupdate.worker``)."""

from __future__ import annotations

import re
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from accounts import services as accounts
from audit import services as audit
from core.mail_ar import Ar
from notifications import services as alerts
from notifications.models import Severity, Subject
from rbac import services as rbac

from .exceptions import Conflict, Forbidden
from .models import Preview, UpdateRequest

PURPOSE_REQUEST = "panel.update_request"
PURPOSE_APPROVE = "panel.update_approve"
PURPOSE_CANCEL = "panel.update_cancel"
ALONE = "panel.update_without_second_person"

PREVIEW_FRESH = timedelta(hours=1)  # a request is made on a preview no older than this
APPROVAL_WINDOW = timedelta(hours=24)  # a request nobody approved by then expires
COMMIT = re.compile(r"[0-9a-f]{40}")

S, Rule = UpdateRequest.State, UpdateRequest.Rule


def enabled() -> bool:
    return settings.PANEL_SELF_UPDATE


def _require_enabled() -> None:
    if not enabled():
        raise Conflict("Panel self-update is switched off.", "self_update_off")


def _owner(actor, *, others=()):
    actor, _permissions = rbac.lock_actor(actor, others=others)
    if not rbac.is_owner(actor):
        raise Forbidden("Only an Owner can update the panel.", "owner_required")
    return actor


def can_approve(user) -> bool:
    return user.is_active and user.activated_at is not None and user.has_totp and rbac.is_owner(user)


def another_owner(requester) -> bool:
    return any(can_approve(user) for user in rbac.active_owners().exclude(pk=requester.pk))


def expired(row: UpdateRequest, now=None) -> bool:
    return row.state == S.WAITING and row.created_at <= (now or timezone.now()) - APPROVAL_WINDOW


def lock(pk) -> UpdateRequest | None:
    # guard: unscoped-ok: Owners only (checked by the caller); one named row, locked
    return UpdateRequest.objects.select_for_update(no_key=True).filter(pk=pk).first()


def end(row: UpdateRequest, state: str, result: str = "", **fields) -> None:
    """The one way a request leaves the active states (the caller holds its row lock)."""
    row.state, row.result, row.finished_at = state, result, timezone.now()
    for name, value in fields.items():
        setattr(row, name, value)
    row.save()


def expire_stale() -> None:
    with transaction.atomic(), audit.batch():
        # guard: unscoped-ok: a system sweep of requests nobody approved in time
        stale = UpdateRequest.objects.select_for_update(no_key=True).filter(
            state=S.WAITING, created_at__lte=timezone.now() - APPROVAL_WINDOW
        )
        for row in stale:
            end(row, S.EXPIRED)
            audit.record("panel.update_expired", actor="system", target_type="panel_update", target_id=row.pk,
                         details=details(row))  # fmt: skip


def details(row: UpdateRequest, **more) -> dict:
    return {"from_commit": row.from_commit, "to_commit": row.to_commit, "rule": row.rule, **more}


def _tell_owners(subject: str, body: str, severity: str = Severity.INFO, *, ar: Ar) -> None:
    accounts.alert_telegram(severity, subject)
    transaction.on_commit(lambda: accounts.notify_owners(subject, body, ar=ar))


@audit.refusals("panel.update_preview_requested", target_type="panel_update")
def request_preview(actor, *, to_commit: str, request=None) -> Preview:
    """Asks the host what an update to ``to_commit`` would do. It changes nothing on the host, so no step-up."""
    _require_enabled()
    if not COMMIT.fullmatch(to_commit or ""):
        raise ValidationError({"to": ["The full 40-character commit hash, in lower case."]})
    with transaction.atomic():
        actor = _owner(actor)  # also serialises one person's double click
        # guard: unscoped-ok: Owners only; whether any preview is still open
        if Preview.objects.exclude(state=Preview.State.DONE).exists():
            raise Conflict("A check is already running. Wait for its answer.", "preview_running")
        rbac.require_session(actor, request)
        row = Preview.objects.create(requested_by=actor, to_commit=to_commit)
        audit.record(
            "panel.update_preview_requested", actor=actor, target_type="panel_update", target_id=row.pk,
            request=request, details={"to_commit": to_commit},
        )  # fmt: skip
    return row


def _check_preview(preview: Preview | None) -> Preview:
    fresh_after = timezone.now() - PREVIEW_FRESH
    if preview is None or preview.state != Preview.State.DONE or preview.finished_at <= fresh_after:
        raise Conflict("Check for the update again: that check is missing, unfinished or old.", "preview_stale")
    if preview.result != "ok" or not preview.from_commit:
        raise Conflict("That check did not pass, so this update cannot be asked for.", "preview_not_ok")
    if preview.from_commit == preview.to_commit:
        raise Conflict("The panel already runs that commit.", "nothing_to_update")
    if preview.detail.get("new_env_keys"):
        message = "New settings are needed in deploy/.env first: that is a step on the server."
        raise Conflict(message, "host_step_needed")
    return preview


@audit.refusals("panel.update_requested", target_type="panel_update")
def request_update(actor, *, preview_id, alone_reason: str = "", request=None) -> UpdateRequest:
    """Owner A asks for the update a preview showed (step-up ``panel.update_request``). ``alone_reason``: the written
    reason to update without a second Owner; the request is then approved at once."""
    _require_enabled()
    reason = (alone_reason or "").strip()
    expire_stale()
    with transaction.atomic(), audit.batch():  # the alert of an Owner alone records after ours
        actor = _owner(actor)
        # guard: unscoped-ok: Owners only; the preview named by the request
        preview = _check_preview(Preview.objects.filter(pk=preview_id).first())
        # guard: unscoped-ok: Owners only; one update at a time (the unique constraint decides a race)
        if UpdateRequest.objects.filter(state__in=UpdateRequest.ACTIVE).exists():
            raise Conflict("Another update is already open.", "update_open")
        if another_owner(actor):
            rule = Rule.OWNER_BYPASS if reason else Rule.SECOND_PERSON
        elif reason:
            rule = Rule.SINGLE_HOLDER
        else:
            raise ValidationError({"alone_reason": ["No other Owner can approve this. Give a reason to update alone."]})
        rbac.require_session(actor, request)
        session = getattr(request, "staff_session", None)
        accounts.require_step_up(session, PURPOSE_REQUEST)
        alone = rule != Rule.SECOND_PERSON
        try:
            with transaction.atomic():
                row = UpdateRequest.objects.create(
                    preview=preview, from_commit=preview.from_commit, to_commit=preview.to_commit,
                    requested_by=actor, requester_session=session, rule=rule, alone_reason=reason,
                    state=S.APPROVED if alone else S.WAITING, approved_at=timezone.now() if alone else None,
                )  # fmt: skip
        except IntegrityError:
            raise Conflict("Another update is already open.", "update_open") from None
        audit.record(
            "panel.update_requested", actor=actor, target_type="panel_update", target_id=row.pk, request=request,
            details=details(row, reason_given=bool(reason)),
        )  # fmt: skip
        if alone:
            text = (
                f"An Owner asked to update the panel to {row.to_commit[:12]} without a second Owner ({rule}). "
                "It can be cancelled until the server takes it."
            )
            alerts.open_alert(ALONE, Severity.CRITICAL, subject_type=Subject.PANEL, text=text,
                              dedupe=f"{ALONE}:{row.pk}")  # fmt: skip
            _tell_owners("Panel update without a second Owner", f"{actor.email}: {text} Reason: {reason}",
                         Severity.CRITICAL,
                         ar=Ar("تحديث اللوحة من غير مالك تاني", f"طلبه: {actor.email}\nالسبب: {reason}\n\n"
                               f"من {row.from_commit[:12]} إلى {row.to_commit[:12]}"))  # fmt: skip
        else:
            _tell_owners(
                "Panel update needs a second Owner",
                f"{actor.email} asks to update the panel from {row.from_commit[:12]} to {row.to_commit[:12]}. "
                "Another Owner approves or cancels it in the panel within 24 hours.",
                ar=Ar(
                    "تحديث اللوحة محتاج موافقة مالك تاني",
                    f"{actor.email} طلب تحديث اللوحة من {row.from_commit[:12]} إلى {row.to_commit[:12]}.\n"
                    "مالك تاني يوافق أو يلغي من اللوحة خلال 24 ساعة.",
                ),
            )
    return row


@audit.refusals("panel.update_approved", target_type="panel_update")
def approve(actor, update_id, *, to_commit: str, request=None) -> UpdateRequest:
    """A second Owner approves (never the requester; step-up ``panel.update_approve``). ``to_commit`` binds the
    approval to the commit the approver saw."""
    _require_enabled()
    expire_stale()
    with transaction.atomic():
        # guard: unscoped-ok: Owners only; the requester, to lock both accounts in id order
        found = UpdateRequest.objects.filter(pk=update_id).values_list("requested_by_id", flat=True).first()
        if found is not None and found == actor.pk:
            raise Forbidden("You asked for this update. Another Owner must approve it.", "self_approval")
        actor = _owner(actor, others=[found] if found else [])
        row = lock(update_id)
        if row is None or row.state != S.WAITING or expired(row):
            raise Conflict("This update is not waiting for an approval. Reload the page.", "not_approvable")
        if (to_commit or "") != row.to_commit:
            raise Conflict("The commit you approve is not this request's.", "commit_mismatch")
        if not can_approve(row.requested_by):
            raise Conflict("The person who asked is no longer an Owner.", "requester_not_eligible")
        rbac.require_session(actor, request)
        session = getattr(request, "staff_session", None)
        accounts.require_step_up(session, PURPOSE_APPROVE)
        row.state, row.approved_by, row.approved_at = S.APPROVED, actor, timezone.now()
        row.approver_session = session
        row.save()
        audit.record(
            "panel.update_approved", actor=actor, target_type="panel_update", target_id=row.pk, request=request,
            details=details(row, requester_id=row.requested_by_id, approver_id=actor.pk),
        )  # fmt: skip
        _tell_owners(
            "Panel update approved",
            f"{actor.email} approved the update to {row.to_commit[:12]} asked by {row.requested_by.email}. "
            "It can be cancelled until the server takes it.",
            ar=Ar(
                "تمت الموافقة على تحديث اللوحة",
                f"{actor.email} وافق على التحديث إلى {row.to_commit[:12]} اللي طلبه {row.requested_by.email}. "
                "تقدر تلغيه لحد ما السيرفر يستلمه.",
            ),
        )
    return row


@audit.refusals("panel.update_cancelled", target_type="panel_update")
def cancel(actor, update_id, *, request=None) -> UpdateRequest:
    """Any Owner, until the worker takes it (step-up ``panel.update_cancel``). Works with the switch off too."""
    with transaction.atomic():
        actor = _owner(actor)
        row = lock(update_id)
        if row is None or row.state not in (S.WAITING, S.APPROVED):
            raise Conflict("This update can no longer be cancelled.", "not_cancellable")
        rbac.require_session(actor, request)
        accounts.require_step_up(getattr(request, "staff_session", None), PURPOSE_CANCEL)
        end(row, S.CANCELLED, cancelled_by=actor)
        audit.record(
            "panel.update_cancelled", actor=actor, target_type="panel_update", target_id=row.pk, request=request,
            details=details(row),
        )  # fmt: skip
        _tell_owners(
            "Panel update cancelled",
            f"{actor.email} cancelled the update to {row.to_commit[:12]}.",
            ar=Ar("اتلغى تحديث اللوحة", f"{actor.email} لغى التحديث إلى {row.to_commit[:12]}."),
        )
    return row
