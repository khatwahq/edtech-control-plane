"""The default worker's side: the only code that reaches the host's request folders. One tick: expire what nobody
approved, hand over what is due, read the answers. A request is marked dispatched BEFORE its file is written, so it is
handed over at most once."""

from __future__ import annotations

from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from accounts import services as accounts
from audit import services as audit
from core.mail_ar import Ar
from notifications import services as alerts
from notifications.models import Severity, Subject

from . import services, spool
from .models import Preview, UpdateRequest

CANCEL_WINDOW = timedelta(minutes=2)  # from the approval to the hand-over: any Owner can still cancel
DISPATCH_WINDOW = timedelta(minutes=30)  # an approval not handed over by then expires
ANSWER_WINDOW = timedelta(minutes=30)  # past the dispatcher's own 15-minute limit and its wait for a busy one
FAILED = "panel.update_failed"

S, P = UpdateRequest.State, Preview.State


def tick() -> None:
    if not services.enabled():
        return
    services.expire_stale()
    # guard: unscoped-ok: a system sweep of the open previews
    for pk in list(Preview.objects.exclude(state=P.DONE).values_list("pk", flat=True)):
        _preview(pk)
    # guard: unscoped-ok: a system sweep of the open updates
    due = UpdateRequest.objects.filter(state__in=[S.APPROVED, S.DISPATCHED]).values_list("pk", "state")
    for pk, state in list(due):
        if state == S.APPROVED:
            _dispatch(pk)
        else:
            _collect(pk)


def _preview(pk) -> None:
    with transaction.atomic():
        # guard: unscoped-ok: a system read of one preview, locked
        row = Preview.objects.select_for_update(no_key=True).filter(pk=pk).exclude(state=P.DONE).first()
        if row is None:
            return
        send = row.state == P.QUEUED
        if send:
            row.state, row.dispatched_at = P.DISPATCHED, timezone.now()
            row.save()
    if send:
        try:
            spool.write(row.pk.hex, "preview", row.to_commit)
        except OSError:
            _finish_preview(row.pk, "spool_failed")
        return
    try:
        answer = spool.read_answer(row.pk.hex, "preview", row.to_commit)
    except (spool.BadAnswer, OSError):
        _finish_preview(row.pk, "bad_answer")
        return
    if answer is not None:
        _finish_preview(row.pk, answer.result, from_commit=answer.from_commit, detail=answer.detail, log=answer.log)
    elif row.dispatched_at <= timezone.now() - ANSWER_WINDOW:
        spool.withdraw(row.pk.hex)
        _finish_preview(row.pk, "no_answer")


def _finish_preview(pk, result: str, **fields) -> None:
    with transaction.atomic():
        # guard: unscoped-ok: a system write of one preview, locked
        row = Preview.objects.select_for_update(no_key=True).filter(pk=pk).exclude(state=P.DONE).first()
        if row is None:
            return
        row.state, row.result, row.finished_at = P.DONE, result, timezone.now()
        for name, value in fields.items():
            setattr(row, name, value)
        row.save()
        audit.record(
            "panel.update_preview_finished", actor="system", target_type="panel_update", target_id=row.pk,
            details={"to_commit": row.to_commit, "from_commit": row.from_commit, "host_result": result},
        )  # fmt: skip


def _still_approved(row: UpdateRequest) -> bool:
    """Read again at the hand-over, like the ssh-worker's claim of a live deploy: the people are still Owners and the
    sessions they acted in are still live."""
    if not accounts.session_is_live(row.requester_session_id, row.requested_by_id):
        return False
    people = [row.requested_by]
    if row.rule == UpdateRequest.Rule.SECOND_PERSON:
        if row.approved_by is None or row.approved_by_id == row.requested_by_id:
            return False
        people.append(row.approved_by)
        if not accounts.session_is_live(row.approver_session_id, row.approved_by_id):
            return False
    else:
        if not row.alone_reason:
            return False
        if row.rule == UpdateRequest.Rule.SINGLE_HOLDER and services.another_owner(row.requested_by):
            return False  # someone can approve since: ask again
    return all(services.can_approve(person) for person in people)


def _dispatch(pk) -> None:
    with transaction.atomic(), audit.batch():
        row = services.lock(pk)
        if row is None or row.state != S.APPROVED:
            return
        age = timezone.now() - row.approved_at
        if age < CANCEL_WINDOW:
            return
        if age > DISPATCH_WINDOW:
            services.end(row, S.EXPIRED)
            audit.record("panel.update_expired", actor="system", target_type="panel_update", target_id=row.pk,
                         details=services.details(row))  # fmt: skip
            return
        if not _still_approved(row):
            services.end(row, S.REFUSED, "approver_not_eligible")
            audit.record("panel.update_refused", actor="system", target_type="panel_update", target_id=row.pk,
                         details=services.details(row, host_result=row.result))  # fmt: skip
            _report(row)
            return
        row.state, row.dispatched_at = S.DISPATCHED, timezone.now()
        row.save()
        audit.record("panel.update_dispatched", actor="system", target_type="panel_update", target_id=row.pk,
                     details=services.details(row))  # fmt: skip
    try:
        spool.write(row.pk.hex, "run", row.from_commit, row.to_commit)
    except OSError:
        _close(row.pk, S.REFUSED, "spool_failed")


def _collect(pk) -> None:
    # guard: unscoped-ok: a system read of one open update
    row = UpdateRequest.objects.filter(pk=pk, state=S.DISPATCHED).first()
    if row is None:
        return
    try:
        answer = spool.read_answer(row.pk.hex, "run", row.to_commit)
    except (spool.BadAnswer, OSError):
        _close(row.pk, S.NO_ANSWER, "bad_answer")
        return
    if answer is not None:
        state = S.FINISHED if answer.state == "finished" else S.REFUSED
        _close(row.pk, state, answer.result, detail=answer.detail, log=answer.log)
    elif row.dispatched_at <= timezone.now() - ANSWER_WINDOW:
        spool.withdraw(row.pk.hex)
        _close(row.pk, S.NO_ANSWER, "no_answer")


def _close(pk, state: str, result: str, **fields) -> None:
    with transaction.atomic(), audit.batch():
        row = services.lock(pk)
        if row is None or row.state != S.DISPATCHED:
            return
        services.end(row, state, result, **fields)
        sha = row.detail.get("dispatcher_sha256")
        told = services.details(row, host_result=result, **({"dispatcher_sha256": sha} if sha else {}))
        if state == S.FINISHED:
            audit.record("panel.update_finished", actor="system", target_type="panel_update", target_id=row.pk,
                         details=told)  # fmt: skip
        else:
            audit.record("panel.update_refused", actor="system", target_type="panel_update", target_id=row.pk,
                         details=told)  # fmt: skip
        _report(row)


def _report(row: UpdateRequest) -> None:
    ok = row.state == S.FINISHED and row.result == "ok"
    text = (
        f"Panel updated to {row.to_commit[:12]}."
        if ok
        else f"Panel update to {row.to_commit[:12]} did not finish: {row.state} ({row.result})."
    )
    if not ok:
        alerts.open_alert(FAILED, Severity.CRITICAL if row.state != S.REFUSED else Severity.WARNING,
                          subject_type=Subject.PANEL, text=text, dedupe=f"{FAILED}:{row.pk}")  # fmt: skip
    accounts.alert_telegram(Severity.INFO if ok else Severity.WARNING, text)
    text_ar = (
        f"اللوحة اتحدثت إلى {row.to_commit[:12]}."
        if ok
        else f"تحديث اللوحة إلى {row.to_commit[:12]} ما اكتملش. افتح صفحة تحديث اللوحة وشوف السبب."
    )
    ar = Ar("نتيجة تحديث اللوحة", text_ar)
    transaction.on_commit(lambda: accounts.notify_owners("Panel update result", text, ar=ar))
