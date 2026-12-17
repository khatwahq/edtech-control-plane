"""Duplicate cases (docs/design/crm.md §12; PR C-A): the Deal CRM's ``LeadDuplicate``, adapted to the panel.

**Detection.** Leads sharing one phone number (E.164: the keyed digest of ``crm.contacts``, in the phone OR the WhatsApp
field: one purpose) form a group. A scan (``crm.duplicates``, ``all``) opens ONE open case per number (the database
allows one: ``crm_unique_open_duplicate_per_number``): the oldest lead is the ``primary`` and stays in the work lists,
every
other lead of the group waits in the case (``duplicate_case``: out of All, read-only) until a person decides. Deleted
and
converted leads are not scanned. A group a person already decided ("kept separate", "reassigned") is not opened again
unless a NEW lead joined it. The panel's create and edit already refuse a contact another lead holds (409
``duplicate_contact``, deleted leads included), so cases come from the scan: data that arrived before that rule, a
restore,
or a number edited in the database.

**The decisions**, each audited (``crm.duplicate_resolved``; ids and counts only) and none ever hard-deletes:

- ``keep_separate``: the waiting leads go back to the work lists, as they are;
- ``merge``: the chosen lead stays (``primary_id``, one of the case's leads); every other lead of the case goes to
  Deleted, restorable (the panel merges no fields: the chosen lead keeps its own data);
- ``reassign``: every lead of the case goes to one person (``crm.assign`` rules apply) and returns to the work lists;
- ``delete``: the chosen leads go to Deleted, restorable; if fewer than two remain the case closes as ``deleted`` and
  the remaining lead returns to the work lists.

Lock order as ``crm.services``: the actor's row (and, for a reassignment, the new owner's), the case row, the leads by
ascending id, their follow-ups, the session, the audit events.
"""

from __future__ import annotations

from collections import defaultdict

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from audit import services as audit
from core.security import constant_time_equals
from rbac import services as rbac

from . import lists, services
from .exceptions import Conflict, Forbidden, NotFound
from .models import LOST, WON, DuplicateCase, Prospect

RESOLUTIONS = ("keep_separate", "merge", "reassign", "delete")
_STATUS = {"keep_separate": "kept_separate", "merge": "merged", "reassign": "reassigned", "delete": "deleted"}


def _require(permissions: dict[str, str]) -> None:
    if "crm.duplicates" not in permissions:
        raise Forbidden("You need the crm.duplicates permission.", "permission_denied")


def cases(actor):
    return DuplicateCase.objects.for_user(actor, "crm.duplicates")


def leads_of(actor, case: DuplicateCase):
    """The leads a case holds now: its primary and the leads waiting in it (not deleted)."""
    return Prospect.objects.for_user(actor, "crm.duplicates").filter(
        Q(duplicate_case=case) | Q(pk=case.primary_id), deleted_at__isnull=True
    )


@audit.refusals("crm.duplicates_found", target_type="duplicate_case")
def scan(actor, *, request=None) -> dict:
    """Opens the cases the data holds; returns ``{"cases": new cases, "leads": leads put in a case}``."""
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        pool = (
            Prospect.objects.for_user(actor, "crm.duplicates")
            .filter(deleted_at__isnull=True, archived_at__isnull=True)
            .exclude(stage_id__in=[WON, LOST])
            .order_by("created_at", "id")
        )
        groups: dict[str, dict] = defaultdict(dict)
        waiting_in: dict = {}  # lead -> the case it waits in: a lead waits in ONE case, whatever numbers it holds
        for pk, created, phone, whatsapp, case_id in pool.values_list(
            "pk", "created_at", "phone_digest", "whatsapp_digest", "duplicate_case_id"
        ):
            for digest in {phone, whatsapp} - {""}:
                groups[digest][pk] = created
            if case_id is not None:
                waiting_in[pk] = case_id
        opened = joined = 0
        decided: list[tuple[str, set]] = []  # (number, the leads of a case already decided)
        for digest, member in (
            DuplicateCase.objects.for_user(actor, "crm.duplicates")
            .exclude(status="open")
            .values_list("phone_digest", "members")
        ):
            decided.append((digest, {member}))
        # A lead that holds two numbers (phone and WhatsApp) can sit in two groups. It waits in the FIRST case that
        # takes it (the groups go in a fixed order, and a lead already waiting somewhere keeps that case), so a second
        # scan changes nothing: before, it moved from one case to the other on every scan.
        for digest in sorted(groups):
            members = groups[digest]
            if len(members) < 2:
                continue
            ids = sorted(members, key=lambda pk: (members[pk], str(pk)))
            case = cases(actor).select_for_update(no_key=True).filter(phone_digest=digest, status="open").first()
            created = case is None
            primary_id = ids[0] if case is None else case.primary_id
            candidates = [pk for pk in ids if pk != primary_id and pk not in waiting_in]
            if case is None:
                known = {pk for done, group in decided if constant_time_equals(done, digest) for pk in group}
                if set(ids) <= known or not candidates:
                    continue  # decided before, nobody new; or every other lead waits in another case already
                case = DuplicateCase.objects.create(phone_digest=digest, primary_id=primary_id)
            rows = services._lock(ids)
            waiting = [rows[pk] for pk in candidates if rows[pk].duplicate_case_id is None]
            for prospect in waiting:
                prospect.duplicate_case = case
                prospect.version += 1
                prospect.save(update_fields=["duplicate_case", "version", "updated_at"])
                waiting_in[prospect.pk] = case.pk
            case.members.add(*ids)
            if waiting:
                joined += len(waiting)
                opened += int(created)
        if opened or joined:
            audit.record(
                "crm.duplicates_found",
                actor=actor,
                target_type="duplicate_case",
                request=request,
                details={"cases": opened, "leads": joined},
            )
    return {"cases": opened, "leads": joined}


def _close(actor, case: DuplicateCase, status: str, now) -> None:
    case.status, case.resolved_by, case.resolved_at = status, actor, now
    case.version += 1
    case.save(update_fields=["status", "resolved_by", "resolved_at", "version", "updated_at"])


def _release(prospects) -> None:
    for prospect in prospects:
        if prospect.duplicate_case_id is not None:
            prospect.duplicate_case = None
            prospect.version += 1
            prospect.save(update_fields=["duplicate_case", "version", "updated_at"])


@audit.refusals("crm.duplicate_resolved", target_type="duplicate_case")
def resolve(
    actor,
    case_id,
    *,
    resolution: str,
    version: int | None,
    primary_id=None,
    lead_ids=(),
    assignee_id=None,
    request=None,
) -> DuplicateCase:
    if resolution not in RESOLUTIONS:
        raise ValidationError({"resolution": [f"One of {', '.join(RESOLUTIONS)}."]})
    target = services._assignee(assignee_id) if resolution == "reassign" and assignee_id is not None else None
    with transaction.atomic(), audit.batch():
        # step 1 as every crm assignment: the new owner's account row is taken with the actor's, BEFORE the case and the
        # leads (it used to be taken inside ``assign``, after them: the reverse of the global order)
        actor, permissions = rbac.lock_actor(actor, others=[target.pk] if target else [])
        _require(permissions)
        case = cases(actor).select_for_update(no_key=True).filter(pk=case_id).first()
        if case is None:
            raise NotFound("This duplicate case no longer exists.", "not_found")
        services._check_version(version, case.version)
        if case.status != "open":
            raise Conflict("This case is already decided.", "case_closed")
        ids = list(leads_of(actor, case).values_list("pk", flat=True))
        rows = services._lock(ids)
        chosen = _chosen(resolution, ids, primary_id, lead_ids)
        gone = [rows[pk] for pk in ids if pk in chosen]
        for prospect in gone:
            _check_converted(prospect)
        cancelled = lists._cancel_open_followups(actor, {p.pk: p for p in gone}, request)
        rbac.require_session(actor, request)
        now = timezone.now()
        status = _STATUS[resolution]
        for prospect in gone:
            prospect.duplicate_case = None
            lists._soft_delete(actor, prospect, now)
            services._record(
                "crm.prospect_deleted",
                request,
                actor,
                prospect.pk,
                {"bulk": len(gone) > 1, "followups_cancelled": cancelled[prospect.pk], "via": "duplicate_case"},
            )
        remaining = [rows[pk] for pk in ids if pk not in chosen]
        new_primary = case.primary_id
        if resolution == "merge":
            new_primary = primary_id
        elif case.primary_id in chosen and remaining:
            new_primary = remaining[0].pk
        if resolution == "reassign":
            _release(remaining)
            # a lead that was lost or archived after the case opened stays as it is: it cannot be assigned
            workable = [p for p in remaining if p.stage_id != LOST and p.archived_at is None]
            if not workable:
                raise ValidationError(
                    {"assignee": ["Every lead left in this case is lost or archived: nothing to give."]}
                )
            fresh = [(p.pk, p.version) for p in workable]
            services.assign(actor, fresh, assignee_id=assignee_id, bulk=len(fresh) > 1, request=request)
        elif resolution == "delete" and len(remaining) >= 2:
            _release([p for p in remaining if p.pk == new_primary])  # the primary never waits
            case.primary_id = new_primary
            case.version += 1
            case.save(update_fields=["primary", "version", "updated_at"])
            _record(actor, case, resolution, request, len(ids), new_primary)
            return case
        else:
            _release(remaining)
        case.primary_id = new_primary
        _close(actor, case, status, now)
        case.save(update_fields=["primary", "updated_at"])
        _record(actor, case, resolution, request, len(ids), new_primary)
    return case


def _check_converted(prospect: Prospect) -> None:
    if prospect.stage_id == WON:
        raise Conflict("This lead is converted: it is a client now and is never deleted.", "already_converted")


def _chosen(resolution: str, ids: list, primary_id, lead_ids) -> set:
    """The leads this decision deletes (none for keep_separate and reassign)."""
    if resolution == "merge":
        if primary_id not in ids:
            raise ValidationError({"primary_id": ["One of the leads of this case."]})
        return {pk for pk in ids if pk != primary_id}
    if resolution == "delete":
        picked = set(lead_ids)
        if not picked or not picked <= set(ids):
            raise ValidationError({"lead_ids": ["One or more of the leads of this case."]})
        return picked
    return set()


def _record(actor, case: DuplicateCase, resolution: str, request, leads: int, primary) -> None:
    audit.record(
        "crm.duplicate_resolved",
        actor=actor,
        target_type="duplicate_case",
        target_id=case.pk,
        request=request,
        details={"resolution": resolution, "leads": leads, "primary_id": str(primary) if primary else None},
    )
