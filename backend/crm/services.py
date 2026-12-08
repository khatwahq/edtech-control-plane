"""Writes to prospects, the reveal of a contact and the duplicate check (docs/design/crm.md §2, §4; PR C1).

Every write runs in one transaction, in the global lock order (DEVELOPMENT.md, "Lock order"):

1. the actor's account row (``rbac.services.lock_actor``), with the account row of the assignee an assignment names
   (so a role change of that person waits, or is seen), and the actor's permissions recomputed under it;
2a. crm rows: ``Prospect`` rows by ascending id (``FOR NO KEY UPDATE``); crm takes no rbac row;
3. the actor's session confirmed live (``rbac.services.require_session``);
5. the audit event (``audit.record``), last.

Each write names the prospect's ``version``; it is compared on the locked row after every authorization check and
before any other check or write: missing, 428 ``version_required``; stale, 409 ``stale_version``, nothing changed.
Every write raises the version by one.

**Scope.** ``own`` = the prospects whose ``assignee`` is the actor (§4.1). A write needs ``crm.manage`` at a scope that
covers the prospect, decided on the locked row.

**Assignment is a grant** (§4.1; SECURITY_AND_PERMISSIONS.md §6.1 rule 10). Every path that sets or changes an
assignee (assign, reassign, bulk assign, self-assignment, an assignee chosen at creation) applies three checks:

1. the actor holds ``crm.assign`` (``all`` only): 403 ``permission_denied``;
2. the new assignee holds ``crm.view`` now: 400 ``assignee_cannot_see``;
3. the actor holds, at a scope covering the prospect, every ``own``-scoped CRM permission the assignee holds
   (``crm.view``, ``crm.manage``; pending grants included, as rule 9 counts them): 403 ``assign_exceeds_actor``.

A prospect created without ``crm.assign`` is assigned to its creator (the default), and only to them. A new prospect
counts as covered by the creator's own scope (they could create it as theirs and reassign it). Unassigning needs
check 1 only. A bulk assignment (at most 50) is refused as a whole when any prospect fails.

The audit events carry ids, slugs and field NAMES only: never a name, a contact, notes or a description.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from accounts.models import StaffUser
from audit import services as audit
from core.querysets import ALL, OWN
from rbac import services as rbac

from . import contacts
from .exceptions import Conflict, Forbidden, Invalid, NotFound, StaleVersion, VersionRequired
from .models import CONTACT_FIELDS, LOST, WON, LostReason, Prospect, Source, Stage

BULK_MAX = 50
TEXT_FIELDS = ("name", "brand_name", "subject", "notes")
OWN_SCOPED = ("crm.view", "crm.manage")  # the CRM permissions that allow 'own' (rule 3 compares these)


# --- shared steps ----------------------------------------------------------------------------------------------------


def _check_version(seen: int | None, current: int) -> None:
    if seen is None:
        raise VersionRequired("Name the version this change was made on.", "version_required")
    if seen != current:
        raise StaleVersion()


def covers(scope: str | None, actor, prospect: Prospect | None) -> bool:
    """True if a permission held at ``scope`` reaches ``prospect`` for ``actor``: ``all`` always; ``own`` when the
    prospect is assigned to the actor, or is a new one (None) the actor is creating."""
    if scope == ALL:
        return True
    return scope == OWN and (prospect is None or prospect.assignee_id == actor.pk)


def _require_manage(permissions: dict[str, str], actor, prospect: Prospect | None) -> None:
    if not covers(permissions.get("crm.manage"), actor, prospect):
        raise Forbidden("You need the crm.manage permission for this prospect.", "permission_denied")


def _lock(ids: Iterable) -> dict:
    """Step 2a: the prospect rows, by ascending id."""
    wanted = sorted(set(ids), key=str)
    # guard: unscoped-ok: rows the view found through for_user, locked in id order; the service checks scope again
    rows = Prospect.objects.select_for_update(no_key=True).filter(pk__in=wanted).order_by("pk")
    found = {row.pk: row for row in rows}
    if len(found) != len(wanted):
        raise NotFound("This prospect no longer exists.", "not_found")
    return found


def _record(action: str, request, actor, prospect_id, details: dict | None = None) -> None:
    audit.record(action, actor=actor, target_type="prospect", target_id=prospect_id, request=request, details=details)


def record_throttled(action: str, request, actor, prospect_id=None, details: dict | None = None) -> None:
    """A contact request refused by the contact throttle (429): recorded as refused, so an insider trying numbers or
    copying contacts one by one shows in the audit log (§9.1)."""
    audit.record(
        action,
        actor=actor,
        target_type="prospect",
        target_id=prospect_id,
        outcome=audit.REFUSED,
        request=request,
        details={**(details or {}), "refusal": "throttled"},
    )


# --- reference data --------------------------------------------------------------------------------------------------


def _open_stage(slug: str) -> Stage:
    # guard: unscoped-ok: reference data (a pipeline stage), the same for everyone
    stage = Stage.objects.filter(slug=slug).first()
    if stage is None or stage.kind != Stage.Kind.OPEN or not stage.is_active:
        raise ValidationError({"stage": ["Choose an active open stage."]})
    return stage


def first_open_stage() -> Stage:
    # guard: unscoped-ok: reference data (a pipeline stage), the same for everyone
    stage = Stage.objects.filter(kind=Stage.Kind.OPEN, is_active=True).order_by("order", "slug").first()
    if stage is None:
        raise Conflict("The pipeline has no active open stage.", "no_open_stage")
    return stage


def _source(slug: str | None, current: str | None = None) -> str | None:
    if not slug or slug == current:
        return slug or None
    # guard: unscoped-ok: reference data (a source), the same for everyone
    if not Source.objects.filter(slug=slug, is_active=True).exists():
        raise ValidationError({"source": ["Choose an active source."]})
    return slug


def _lost_reason(slug: str, description: str) -> LostReason:
    # guard: unscoped-ok: reference data (a lost reason), the same for everyone
    reason = LostReason.objects.filter(slug=slug, is_active=True).first()
    if reason is None:
        raise ValidationError({"reason": ["Choose an active lost reason."]})
    if reason.requires_description and not description.strip():
        raise ValidationError({"description": ["This reason needs a description."]})
    return reason


# --- the duplicate check ---------------------------------------------------------------------------------------------


def find_by_contact(field: str, value: str):
    """Every prospect holding ``value`` (normalised): for ``phone``, in its phone or its WhatsApp field (one digest
    purpose); for ``email``, in its email. Unscoped: callers narrow it (the lookup) or answer only yes or no (the
    duplicate check)."""
    found = contacts.candidates(field, value)
    if field == "email":
        # guard: unscoped-ok: an exact digest match; callers scope it or answer only whether one exists
        return Prospect.objects.filter(email_digest__in=found)
    # guard: unscoped-ok: an exact digest match; callers scope it or answer only whether one exists
    return Prospect.objects.filter(phone_digest__in=found) | Prospect.objects.filter(whatsapp_digest__in=found)


def _check_duplicates(values: dict[str, str], exclude=None) -> None:
    """409 ``duplicate_contact`` when another prospect (any, whoever may see it) holds one of these contacts. The
    answer says only that one exists: never which, its name or its assignee (§9.2)."""
    for field, value in values.items():
        if not value:
            continue
        rows = find_by_contact("email" if field == "email" else "phone", value)
        if exclude is not None:
            rows = rows.exclude(pk=exclude)
        if rows.exists():
            raise Conflict("A prospect with this phone number or email address already exists.", "duplicate_contact")


# --- assignment checks (§4.1) -----------------------------------------------------------------------------------------


def _assignee(assignee_id) -> StaffUser:
    # guard: unscoped-ok: checks that the chosen staff user exists; nothing about them is shown
    user = StaffUser.objects.filter(pk=assignee_id).first()
    if user is None:
        raise Invalid("This person cannot be assigned prospects: they do not hold crm.view.", "assignee_cannot_see")
    return user


def _check_assignee(assignee: StaffUser) -> dict[str, str]:
    """Check 2, on the assignee's account row as locked (step 1); returns what rule 3 compares: every permission the
    assignee's roles give, pending ones included."""
    if "crm.view" not in rbac.effective_permissions(assignee):
        raise Invalid("This person cannot be assigned prospects: they do not hold crm.view.", "assignee_cannot_see")
    return rbac.held_permissions(assignee)


def _check_rule_3(permissions: dict[str, str], actor, assignee_held: dict[str, str], prospect: Prospect | None):
    for key in OWN_SCOPED:
        if assignee_held.get(key) == OWN and not covers(permissions.get(key), actor, prospect):
            raise Forbidden(
                "You cannot give someone access to this prospect that you do not have yourself.",
                "assign_exceeds_actor",
            )


def _require_assign(permissions: dict[str, str]) -> None:
    if permissions.get("crm.assign") != ALL:
        raise Forbidden("You need the crm.assign permission.", "permission_denied")


# --- create and edit -------------------------------------------------------------------------------------------------

_DEFAULT = object()  # no assignee chosen: the creator


@audit.refusals("crm.prospect_created", target_type="prospect")
def create_prospect(actor, *, data: dict, assignee_id=_DEFAULT, request=None) -> Prospect:
    """``data``: ``name`` and optionally ``brand_name``, ``subject``, ``notes``, ``source`` (slug), ``stage`` (an
    active open stage's slug; default the first), ``phone``, ``whatsapp``, ``email`` (normalised). ``assignee_id``:
    leave it out for the creator, None for unassigned, or a staff user's id."""
    chosen = assignee_id is not _DEFAULT and assignee_id != actor.pk
    target = _assignee(assignee_id) if chosen and assignee_id is not None else None
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor, others=[target.pk] if target else [])
        _require_manage(permissions, actor, None)
        if chosen:
            _require_assign(permissions)
            if target is not None:
                held = _check_assignee(StaffUser.objects.get(pk=target.pk))  # guard: unscoped-ok: locked (step 1)
                _check_rule_3(permissions, actor, held, None)
        rbac.require_session(actor, request)
        stage = _open_stage(data["stage"]) if data.get("stage") else first_open_stage()
        source = _source(data.get("source"))
        values = {field: data.get(field) or "" for field in CONTACT_FIELDS}
        _check_duplicates(values)
        pk = uuid.uuid4()
        sealed: dict = {}
        for field, value in values.items():
            sealed.update(contacts.seal(pk, field, value))
        prospect = Prospect.objects.create(
            id=pk,
            **{name: data.get(name) or "" for name in TEXT_FIELDS},
            source_id=source,
            stage=stage,
            assignee_id=(target.pk if target else None) if chosen else actor.pk,
            created_by=actor,
            **sealed,
        )
        _record(
            "crm.prospect_created",
            request,
            actor,
            prospect.pk,
            {
                "assignee_id": str(prospect.assignee_id) if prospect.assignee_id else None,
                "source": source,
                "stage": stage.slug,
                "contacts": sorted(field for field, value in values.items() if value),
            },
        )
    return prospect


@audit.refusals("crm.prospect_updated", target_type="prospect", target_arg="prospect")
def update_prospect(actor, prospect: Prospect, *, changes: dict, version: int | None, request=None) -> Prospect:
    """``changes``: any of the text fields, ``source`` (slug or None) and the contacts (normalised; "" clears one).
    The stage, the assignee and the lost fields have their own actions."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        prospect = _lock([prospect.pk])[prospect.pk]
        _require_manage(permissions, actor, prospect)
        _check_version(version, prospect.version)
        rbac.require_session(actor, request)
        fields = sorted(name for name in TEXT_FIELDS if name in changes and getattr(prospect, name) != changes[name])
        if "source" in changes and (changes["source"] or None) != prospect.source_id:
            prospect.source_id = _source(changes["source"], prospect.source_id)
            fields.append("source")
        updated = {
            field: changes[field] or ""
            for field in CONTACT_FIELDS
            if field in changes and not contacts.matches(prospect, field, changes[field] or "")
        }
        _check_duplicates(updated, exclude=prospect.pk)
        for name in TEXT_FIELDS:
            if name in fields:
                setattr(prospect, name, changes[name])
        sealed: dict = {}
        for field, value in updated.items():
            sealed.update(contacts.seal(prospect.pk, field, value))
        for name, value in sealed.items():
            setattr(prospect, name, value)
        fields = sorted([*fields, *updated])
        if fields:
            prospect.version += 1
            stored = [name for name in fields if name in (*TEXT_FIELDS, "source")] + list(sealed)
            prospect.save(update_fields=[*stored, "version", "updated_at"])
            _record("crm.prospect_updated", request, actor, prospect.pk, {"fields": fields})
    return prospect


# --- the pipeline: stage, lost, reopen -------------------------------------------------------------------------------


def _pipeline_write(actor, prospect: Prospect, version, request) -> tuple:
    actor, permissions = rbac.lock_actor(actor)
    prospect = _lock([prospect.pk])[prospect.pk]
    _require_manage(permissions, actor, prospect)
    _check_version(version, prospect.version)
    return actor, prospect


def _require_open(prospect: Prospect) -> None:
    if prospect.stage_id == WON:
        raise Conflict("This prospect is converted: its stage is final.", "already_converted")
    if prospect.stage_id == LOST:
        raise Conflict("This prospect is lost: reopen it first.", "prospect_lost")


@audit.refusals("crm.stage_changed", target_type="prospect", target_arg="prospect")
def change_stage(actor, prospect: Prospect, *, stage: str, version: int | None, request=None) -> Prospect:
    """Any open stage to any other active open stage (the board's move). Lost has its own action (a reason);
    converted only by the conversion (PR C6)."""
    with transaction.atomic():
        actor, prospect = _pipeline_write(actor, prospect, version, request)
        _require_open(prospect)
        target = _open_stage(stage)
        rbac.require_session(actor, request)
        if target.slug != prospect.stage_id:
            previous = prospect.stage_id
            prospect.stage = target
            prospect.version += 1
            prospect.save(update_fields=["stage", "version", "updated_at"])
            _record("crm.stage_changed", request, actor, prospect.pk, {"from_stage": previous, "to_stage": target.slug})
    return prospect


@audit.refusals("crm.prospect_lost", target_type="prospect", target_arg="prospect")
def mark_lost(
    actor, prospect: Prospect, *, reason: str, description: str = "", version: int | None, request=None
) -> Prospect:
    with transaction.atomic():
        actor, prospect = _pipeline_write(actor, prospect, version, request)
        _require_open(prospect)
        lost_reason = _lost_reason(reason, description)
        rbac.require_session(actor, request)
        previous = prospect.stage_id
        prospect.stage_id = LOST
        prospect.lost_reason = lost_reason
        prospect.lost_description = description.strip()
        prospect.lost_at = timezone.now()
        prospect.version += 1
        prospect.save(update_fields=["stage", "lost_reason", "lost_description", "lost_at", "version", "updated_at"])
        _record(
            "crm.prospect_lost",
            request,
            actor,
            prospect.pk,
            {"reason": lost_reason.slug, "from_stage": previous, "description_given": bool(prospect.lost_description)},
        )
    return prospect


@audit.refusals("crm.prospect_reopened", target_type="prospect", target_arg="prospect")
def reopen(actor, prospect: Prospect, *, version: int | None, request=None) -> Prospect:
    """A lost prospect back to the first active open stage; the lost fields are cleared."""
    with transaction.atomic():
        actor, prospect = _pipeline_write(actor, prospect, version, request)
        if prospect.stage_id != LOST:
            raise Conflict("Only a lost prospect can be reopened.", "not_lost")
        stage = first_open_stage()
        rbac.require_session(actor, request)
        prospect.stage = stage
        prospect.lost_reason = None
        prospect.lost_description = ""
        prospect.lost_at = None
        prospect.version += 1
        prospect.save(update_fields=["stage", "lost_reason", "lost_description", "lost_at", "version", "updated_at"])
        _record("crm.prospect_reopened", request, actor, prospect.pk, {"to_stage": stage.slug})
    return prospect


# --- assignment -------------------------------------------------------------------------------------------------------


@audit.refusals("crm.prospect_assigned", target_type="prospect")
def assign(actor, items: list[tuple], *, assignee_id, bulk: bool = False, request=None) -> list[Prospect]:
    """Sets the assignee of every prospect in ``items`` (``(prospect id, version)`` pairs, at most ``BULK_MAX``) to
    ``assignee_id`` (None: unassigned). All or nothing: one prospect that fails a check refuses them all. The caller
    found each prospect through ``for_user``; the actor must still see each under the lock."""
    if not items or len(items) > BULK_MAX:
        raise ValidationError({"items": [f"Between 1 and {BULK_MAX} prospects."]})
    versions = dict(items)
    if len(versions) != len(items):
        raise ValidationError({"items": ["A prospect is listed twice."]})
    target = _assignee(assignee_id) if assignee_id is not None else None
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor, others=[target.pk] if target else [])
        _require_assign(permissions)
        held = None
        if target is not None:
            held = _check_assignee(StaffUser.objects.get(pk=target.pk))  # guard: unscoped-ok: locked (step 1)
        rows = _lock(versions)
        for prospect in rows.values():
            if not any(covers(permissions.get(key), actor, prospect) for key in OWN_SCOPED):
                raise NotFound("This prospect no longer exists.", "not_found")  # the actor no longer sees it
            if held is not None:
                _check_rule_3(permissions, actor, held, prospect)
        for pk, prospect in rows.items():
            _check_version(versions[pk], prospect.version)
        rbac.require_session(actor, request)
        changed = []
        for prospect in rows.values():
            if prospect.assignee_id == (target.pk if target else None):
                continue
            previous = prospect.assignee_id
            prospect.assignee = target
            prospect.version += 1
            prospect.save(update_fields=["assignee", "version", "updated_at"])
            changed.append((prospect, previous))
        with audit.batch():
            for prospect, previous in changed:
                _record(
                    "crm.prospect_assigned",
                    request,
                    actor,
                    prospect.pk,
                    {
                        "assignee_id": str(target.pk) if target else None,
                        "previous_assignee_id": str(previous) if previous else None,
                        "bulk": bulk,
                    },
                )
    return list(rows.values())


# --- the reveal -------------------------------------------------------------------------------------------------------


@audit.refusals("crm.contact_revealed", target_type="prospect", target_arg="prospect")
def reveal(actor, prospect: Prospect, *, field: str, request=None) -> str:
    """One contact of one prospect, in clear, for a holder of ``crm.manage`` covering it (§2.6, §4.2). Audited
    (``crm.contact_revealed``: the field's name only). The view throttles it first."""
    if field not in CONTACT_FIELDS:
        raise ValidationError({"field": [f"One of {', '.join(CONTACT_FIELDS)}."]})
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        # guard: unscoped-ok: the prospect the view found through for_user; scope checked again just below
        prospect = Prospect.objects.filter(pk=prospect.pk).first()
        if prospect is None:
            raise NotFound("This prospect no longer exists.", "not_found")
        _require_manage(permissions, actor, prospect)
        rbac.require_session(actor, request)
        value = contacts.unseal(prospect, field)
        if value is None:
            raise NotFound("This prospect has no such contact.", "contact_not_set")
        _record("crm.contact_revealed", request, actor, prospect.pk, {"field": field})
    return value
