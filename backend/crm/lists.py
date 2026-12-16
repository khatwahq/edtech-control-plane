"""The lead lists' actions: archive, unarchive, delete, restore and purge (docs/design/crm.md §12; PR C-A).

Every action has its OWN permission (``crm.archive``, ``crm.delete``, ``crm.restore``, ``crm.purge``) and none is a
default of any role. Single or bulk (at most ``BULK_MAX``, listed explicitly with each lead's ``version``), all or
nothing, in the lock order of ``crm.services``: the actor's row, the lead rows by ascending id, the leads' open
follow-ups, the session, the audit events last.

- **Archive** hides a lead from the work lists (All, Fresh, Cold, Mine, Rotated, the board); it stays readable and is
  read-only. Its open follow-ups are cancelled with it (as a lost lead's are); unarchiving does not bring them back.
- **Delete** is soft: the lead moves to the Deleted list and can be restored. A converted lead cannot be deleted (it
  is a
  client now); a lead in a duplicate case is decided through the case (``crm.duplicates``). Nothing is ever deleted by a
  job, a rule or a timer: only a person's Purge removes data.
- **Restore** brings a deleted lead back exactly as it was (an archived one back to Archived); its cancelled
  follow-ups stay cancelled.
- **Purge** deletes a lead that is already deleted, for good, with its timeline, follow-ups and rotation history. The
  caller types the confirmation word; ``crm.purge`` holders only (``all``). The database lets a timeline go only for
  a deleted lead marked ``purge_started_at`` inside this transaction (migration 0009).

Audit (ids and counts only, never a name or a contact): ``crm.prospect_archived`` / ``_unarchived`` / ``_deleted`` /
``_restored`` / ``_purged``, one per lead.
"""

from __future__ import annotations

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from audit import services as audit
from rbac import services as rbac

from . import services
from .exceptions import Conflict, Forbidden, NotFound
from .models import WON, FollowUp, Prospect, ProspectActivity

BULK_MAX = services.BULK_MAX
PURGE_WORD = "purge"  # what the person types to confirm a permanent delete


def _require_key(permissions: dict[str, str], key: str) -> None:
    if key not in permissions:
        raise Forbidden(f"You need the {key} permission.", "permission_denied")


def _lock_rows(actor, items: list[tuple], permissions: dict[str, str], key: str) -> dict:
    """The leads of ``items`` locked by ascending id; one the actor's scope for ``key`` does not reach answers 404 for
    the whole request (as an assignment does), then every version is compared."""
    if not items or len(items) > BULK_MAX:
        raise ValidationError({"items": [f"Between 1 and {BULK_MAX} leads."]})
    versions = dict(items)
    if len(versions) != len(items):
        raise ValidationError({"items": ["A lead is listed twice."]})
    rows = services._lock(versions)
    for prospect in rows.values():
        if not services.covers(permissions.get(key), actor, prospect):
            raise NotFound("This prospect no longer exists.", "not_found")
    for pk, prospect in rows.items():
        services._check_version(versions[pk], prospect.version)
    return rows


def _raise(prospect: Prospect, fields: list[str]) -> None:
    prospect.version += 1
    prospect.save(update_fields=[*fields, "version", "updated_at"])


def _record(action: str, request, actor, prospect: Prospect, bulk: bool, **details) -> None:
    services._record(action, request, actor, prospect.pk, {"bulk": bulk, **details})


def _cancel_open_followups(actor, rows, request) -> dict:
    """The open follow-ups of these leads end with them (step 2a, after every lead); returns the count per lead."""
    counts = dict.fromkeys(rows, 0)
    for followup in services._lock_open_followups(Q(prospect_id__in=list(rows))):
        services._cancel(actor, followup, request, automatic=True)
        counts[followup.prospect_id] += 1
    return counts


@audit.refusals("crm.prospect_archived", target_type="prospect")
def archive(actor, items: list[tuple], *, request=None) -> list[Prospect]:
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require_key(permissions, "crm.archive")
        rows = _lock_rows(actor, items, permissions, "crm.archive")
        for prospect in rows.values():
            if prospect.deleted_at is not None:
                raise Conflict("This lead is deleted: restore it first.", "prospect_deleted")
            if prospect.duplicate_case_id is not None:
                raise Conflict("This lead is in a duplicate case: decide the case first.", "prospect_duplicate")
            if prospect.archived_at is not None:
                raise Conflict("This lead is already archived.", "already_archived")
        cancelled = _cancel_open_followups(actor, rows, request)
        rbac.require_session(actor, request)
        now = timezone.now()
        for prospect in rows.values():
            prospect.archived_at, prospect.archived_by = now, actor
            _raise(prospect, ["archived_at", "archived_by"])
            _record(
                "crm.prospect_archived",
                request,
                actor,
                prospect,
                len(rows) > 1,
                followups_cancelled=cancelled[prospect.pk],
            )
    return list(rows.values())


@audit.refusals("crm.prospect_unarchived", target_type="prospect")
def unarchive(actor, items: list[tuple], *, request=None) -> list[Prospect]:
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require_key(permissions, "crm.archive")
        rows = _lock_rows(actor, items, permissions, "crm.archive")
        for prospect in rows.values():
            if prospect.deleted_at is not None:
                raise Conflict("This lead is deleted: restore it first.", "prospect_deleted")
            if prospect.archived_at is None:
                raise Conflict("This lead is not archived.", "not_archived")
        rbac.require_session(actor, request)
        for prospect in rows.values():
            prospect.archived_at = prospect.archived_by = None
            _raise(prospect, ["archived_at", "archived_by"])
            _record("crm.prospect_unarchived", request, actor, prospect, len(rows) > 1)
    return list(rows.values())


@audit.refusals("crm.prospect_deleted", target_type="prospect")
def delete(actor, items: list[tuple], *, request=None) -> list[Prospect]:
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require_key(permissions, "crm.delete")
        rows = _lock_rows(actor, items, permissions, "crm.delete")
        _check_deletable(rows.values())
        cancelled = _cancel_open_followups(actor, rows, request)
        rbac.require_session(actor, request)
        now = timezone.now()
        for prospect in rows.values():
            _soft_delete(actor, prospect, now)
            _record(
                "crm.prospect_deleted",
                request,
                actor,
                prospect,
                len(rows) > 1,
                followups_cancelled=cancelled[prospect.pk],
            )
    return list(rows.values())


def _check_deletable(prospects) -> None:
    for prospect in prospects:
        if prospect.deleted_at is not None:
            raise Conflict("This lead is already deleted.", "already_deleted")
        if prospect.stage_id == WON:
            raise Conflict("This lead is converted: it is a client now and is never deleted.", "already_converted")
        if prospect.duplicate_case_id is not None:
            raise Conflict("This lead is in a duplicate case: decide the case first.", "prospect_duplicate")


def _soft_delete(actor, prospect: Prospect, now) -> None:
    prospect.deleted_at, prospect.deleted_by = now, actor
    _raise(prospect, ["deleted_at", "deleted_by"])


@audit.refusals("crm.prospect_restored", target_type="prospect")
def restore(actor, items: list[tuple], *, request=None) -> list[Prospect]:
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require_key(permissions, "crm.restore")
        rows = _lock_rows(actor, items, permissions, "crm.restore")
        for prospect in rows.values():
            if prospect.deleted_at is None:
                raise Conflict("This lead is not deleted.", "not_deleted")
        rbac.require_session(actor, request)
        for prospect in rows.values():
            prospect.deleted_at = prospect.deleted_by = None
            _raise(prospect, ["deleted_at", "deleted_by"])
            _record("crm.prospect_restored", request, actor, prospect, len(rows) > 1)
    return list(rows.values())


@audit.refusals("crm.prospect_purged", target_type="prospect")
def purge(actor, items: list[tuple], *, confirm: str, request=None) -> int:
    """Deletes already-deleted leads for good. ``confirm`` must be the typed word (400 ``confirmation_mismatch``)."""
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require_key(permissions, "crm.purge")
        if confirm.strip().lower() != PURGE_WORD:
            raise ValidationError({"confirm": [f"Type {PURGE_WORD} to confirm."]})
        rows = _lock_rows(actor, items, permissions, "crm.purge")
        for prospect in rows.values():
            if prospect.deleted_at is None:
                raise Conflict("Only a deleted lead can be deleted for good: delete it first.", "not_deleted")
        rbac.require_session(actor, request)
        for pk, prospect in rows.items():
            prospect.purge_started_at = timezone.now()
            prospect.save(update_fields=["purge_started_at", "updated_at"])
            followups = FollowUp.objects.for_user(actor, "crm.purge").filter(prospect_id=pk).delete()[0]
            activities = ProspectActivity.objects.for_user(actor, "crm.purge").purge_of(pk)
            prospect.delete()  # clears the instance's pk: the event names the id it had
            services._record(
                "crm.prospect_purged",
                request,
                actor,
                pk,
                {"bulk": len(rows) > 1, "activities": activities, "followups": followups},
            )
    return len(rows)
