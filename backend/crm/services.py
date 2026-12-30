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

**Activities and follow-ups (PR C2, §2.3, §2.4).** Every change of a prospect the services make writes its system
activity (``created``, ``stage_changed``, ``assigned``, ``lost``, ``reopened``) in the same transaction. People log
activities and notes (``crm.manage`` covering the prospect); the timeline is append-only. A follow-up's writes take,
after the prospect's row (step 2a), the follow-up rows by ascending id, and name the FOLLOW-UP's ``version``. Logging
an activity or setting a follow-up appends and names no version, unless the same request moves the prospect's stage
(the prospect's ``version``) or completes a follow-up (that follow-up's ``version``).

A follow-up's assignee must be able to see its prospect: the prospect's assignee needs no check; anyone else is a grant
like an assignment and passes the three checks above, check 2 at scope ``all`` (they are not the prospect's assignee,
so ``own`` would not show it to them). Reassigning a prospect moves its open follow-ups assigned to the previous
assignee to the new one, in the same transaction; marking it lost cancels its open follow-ups.

Audit details of activities and follow-ups: ids, kinds and flags only, never an activity's text or a follow-up's title.

**A lost prospect allows only Reopen** (§2.2: ``lost`` → reopen is its one transition). Editing it, logging an activity
or a note on it, setting a follow-up on it, assigning it (one, or in a bulk assignment, which is then refused as a
whole) and revealing its contacts answer 409 ``prospect_lost``, recorded as refused. The refusal comes after the
authorization checks and the version check, on the locked row, before anything is written. Moving its stage or marking
it lost again answers 409 ``prospect_lost`` as before (not recorded). A converted prospect is not affected.

**The conversion (PR C6, §3)** makes a fleet client of an open prospect, in one transaction: the actor's row (step 1),
the prospect (step 2a), then fleet's own ``create_client`` and ``add_contact`` (step 2b: the new ``Client`` row), all
inside ``audit.batch()`` so the audit head is the last lock. ``fleet`` never imports ``crm``; ``crm`` calls fleet's
services, so every fleet rule (slug, reserved names, audit, registry sync) holds as for a client made by hand.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import date, datetime, time, timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from accounts.models import StaffUser
from audit import services as audit
from core.currencies import require_listed
from core.querysets import ALL, OWN
from fleet import services as fleet
from fleet.models import CLIENT_READERS, Client
from rbac import services as rbac

from . import contacts
from .exceptions import AuditedConflict, Conflict, Forbidden, Invalid, NotFound, StaleVersion, VersionRequired
from .models import (
    BODY_MAX,
    CONTACT_FIELDS,
    DUE,
    LOST,
    OUTCOMES,
    OVERDUE,
    OVERDUE_TAB,
    PEOPLE_KINDS,
    PROSPECT_READERS,
    TIMED_KINDS,
    TODAY_TAB,
    WON,
    FollowUp,
    LostReason,
    Priority,
    Prospect,
    ProspectActivity,
    Source,
    Stage,
    followup_status,
    status_filter,
    tab_filter,
)

BULK_MAX = 50
TEXT_FIELDS = ("name", "brand_name", "subject", "notes")
ESTIMATE_FIELDS = ("estimate_minor", "estimate_currency")
OWN_SCOPED = ("crm.view", "crm.manage")  # the CRM permissions that allow 'own' (rule 3 compares these)
BACKDATE_MAX = timedelta(days=30)  # an activity may be logged up to 30 days late, never ahead (§2.3)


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


def _lock_open_followups(condition: Q) -> list[FollowUp]:
    """Step 2a, after the prospects: the open follow-ups matching ``condition`` (of prospects the caller locked and
    checked), by ascending id."""
    if not condition:
        return []
    # guard: unscoped-ok: follow-ups of prospects locked and checked by the caller (the scope follows the prospect)
    rows = FollowUp.objects.select_for_update(no_key=True).filter(condition).open().order_by("pk")
    return list(rows)


def _lock_followup(prospect: Prospect, pk) -> FollowUp:
    """Step 2a, after its prospect: one follow-up of that prospect, open or not."""
    # guard: unscoped-ok: a follow-up of the prospect the caller locked and checked (the scope follows the prospect)
    followup = FollowUp.objects.select_for_update(no_key=True).filter(pk=pk, prospect_id=prospect.pk).first()
    if followup is None:
        raise NotFound("This follow-up no longer exists.", "not_found")
    return followup


def _system(prospect: Prospect, kind: str, actor, **facts) -> ProspectActivity:
    """The system activity of a change the services made, in its transaction (§2.3)."""
    return ProspectActivity.objects.create(
        prospect=prospect, kind=kind, occurred_at=timezone.now(), author=actor, **facts
    )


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


def packages():
    """The features packages a lead may point at (§2.8), read through the relation, so crm imports no features code
    (as finance does)."""
    # guard: unscoped-ok: reference data (package names) for a lead's form; callers show the id and the name only
    return Prospect._meta.get_field("package").related_model.objects.all()


def _package(package_id, current=None):
    """An archived package stays on a lead that has it (``current``) and cannot be newly chosen. Unknown and archived
    answer the same."""
    if package_id is None or package_id == current:
        return package_id
    if not packages().filter(pk=package_id, archived_at__isnull=True).exists():
        raise ValidationError({"package": ["Choose an active package."]})
    return package_id


def _estimate(data: dict, prospect: Prospect | None = None) -> dict:
    """The estimate after ``data`` (what it leaves out stays as on ``prospect``): an amount and its currency, or
    neither. A currency the lead does not have yet must be on the list (``core.currencies``)."""
    amount = data.get("estimate_minor", prospect.estimate_minor if prospect else None)
    currency = data.get("estimate_currency", prospect.estimate_currency if prospect else "") or ""
    if amount is None and currency:
        raise ValidationError({"estimate_minor": ["Give the amount and its currency together, or neither."]})
    if amount is not None and not currency:
        raise ValidationError({"estimate_currency": ["Give the amount and its currency together, or neither."]})
    require_listed(currency, "estimate_currency", kept=prospect.estimate_currency if prospect else None)
    return {"estimate_minor": amount, "estimate_currency": currency}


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
    active open stage's slug; default the first), ``phone``, ``whatsapp``, ``email`` (normalised), ``estimate_minor``
    with ``estimate_currency``, and ``package`` (an active package's id). ``assignee_id``: leave it out for the
    creator, None for unassigned, or a staff user's id."""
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
        estimate = _estimate(data)
        package_id = _package(data.get("package"))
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
            priority=data.get("priority") or Priority.MEDIUM,
            package_id=package_id,
            **estimate,
            stage=stage,
            assignee_id=(target.pk if target else None) if chosen else actor.pk,
            created_by=actor,
            **sealed,
        )
        _system(prospect, "created", actor, to_stage=stage.slug, assignee_id=prospect.assignee_id)
        given = [name for name in ESTIMATE_FIELDS if estimate[name] not in (None, "")]
        given += ["package"] if package_id else []
        given += ["priority"] if prospect.priority != Priority.MEDIUM else []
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
                **({"fields": sorted(given)} if given else {}),  # names only: never the amount
            },
        )
    return prospect


@audit.refusals("crm.prospect_updated", target_type="prospect", target_arg="prospect")
def update_prospect(actor, prospect: Prospect, *, changes: dict, version: int | None, request=None) -> Prospect:
    """``changes``: any of the text fields, ``source`` (slug or None), the estimate (``_estimate``), ``package`` (an id
    or None) and the contacts (normalised; "" clears one).
    The stage, the assignee and the lost fields have their own actions."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        prospect = _lock([prospect.pk])[prospect.pk]
        _require_manage(permissions, actor, prospect)
        _check_version(version, prospect.version)
        _require_not_lost(prospect)
        rbac.require_session(actor, request)
        fields = sorted(name for name in TEXT_FIELDS if name in changes and getattr(prospect, name) != changes[name])
        if "source" in changes and (changes["source"] or None) != prospect.source_id:
            prospect.source_id = _source(changes["source"], prospect.source_id)
            fields.append("source")
        for name, value in _estimate(changes, prospect).items():
            if value != getattr(prospect, name):
                setattr(prospect, name, value)
                fields.append(name)
        if changes.get("priority") and changes["priority"] != prospect.priority:
            prospect.priority = changes["priority"]
            fields.append("priority")
        if "package" in changes and changes["package"] != prospect.package_id:
            prospect.package_id = _package(changes["package"], prospect.package_id)
            fields.append("package")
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
            stored = [name for name in fields if name not in CONTACT_FIELDS] + list(sealed)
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
        _move(actor, prospect, target, request)
    return prospect


def _bulk(items: list[tuple]) -> dict:
    """``{prospect id: version}`` of a bulk request: 1 to ``BULK_MAX`` prospects, none twice."""
    if not items or len(items) > BULK_MAX:
        raise ValidationError({"items": [f"Between 1 and {BULK_MAX} prospects."]})
    versions = dict(items)
    if len(versions) != len(items):
        raise ValidationError({"items": ["A prospect is listed twice."]})
    return versions


@audit.refusals("crm.stage_changed", target_type="prospect")
def change_stages(actor, items: list[tuple], *, stage: str, request=None) -> list[Prospect]:
    """``change_stage`` for up to ``BULK_MAX`` prospects (``(id, version)`` pairs), all or nothing: one that fails a
    check refuses them all. The caller found each through ``for_user``; the actor must still reach each under the
    lock. Returns the ones that moved."""
    versions = _bulk(items)
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        rows = _lock(versions)
        for prospect in rows.values():
            _require_manage(permissions, actor, prospect)
        for pk, prospect in rows.items():
            _check_version(versions[pk], prospect.version)
        for prospect in rows.values():
            _require_open(prospect)
        target = _open_stage(stage)
        rbac.require_session(actor, request)
        moving = [prospect for prospect in rows.values() if prospect.stage_id != target.slug]
        for prospect in moving:
            _move(actor, prospect, target, request)
    return moving


def _move(actor, prospect: Prospect, target: Stage, request) -> None:
    """Moves an open prospect (locked, checked) to another open stage, with its activity and audit event."""
    if target.slug == prospect.stage_id:
        return
    previous = prospect.stage_id
    prospect.stage = target
    prospect.version += 1
    prospect.save(update_fields=["stage", "version", "updated_at"])
    _system(prospect, "stage_changed", actor, from_stage=previous, to_stage=target.slug)
    _record("crm.stage_changed", request, actor, prospect.pk, {"from_stage": previous, "to_stage": target.slug})


@audit.refusals("crm.prospect_lost", target_type="prospect", target_arg="prospect")
def mark_lost(
    actor, prospect: Prospect, *, reason: str, description: str = "", version: int | None, request=None
) -> Prospect:
    with transaction.atomic(), audit.batch():
        actor, prospect = _pipeline_write(actor, prospect, version, request)
        _require_open(prospect)
        lost_reason = _lost_reason(reason, description)
        followups = _lock_open_followups(Q(prospect_id=prospect.pk))  # its open follow-ups end with it (§2.4)
        rbac.require_session(actor, request)
        _lose(actor, prospect, lost_reason, description, followups, request)
    return prospect


def _lose(actor, prospect: Prospect, reason: LostReason, description: str, followups, request) -> None:
    """Marks an open prospect (locked, checked) lost and cancels ``followups``, its open ones."""
    previous = prospect.stage_id
    prospect.stage_id = LOST
    prospect.lost_reason = reason
    prospect.lost_description = description.strip()
    prospect.lost_at = timezone.now()
    prospect.version += 1
    prospect.save(update_fields=["stage", "lost_reason", "lost_description", "lost_at", "version", "updated_at"])
    _system(prospect, "lost", actor, from_stage=previous, to_stage=LOST)
    for followup in followups:
        _cancel(actor, followup, request, automatic=True)
    _record(
        "crm.prospect_lost",
        request,
        actor,
        prospect.pk,
        {"reason": reason.slug, "from_stage": previous, "description_given": bool(prospect.lost_description)},
    )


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
        _system(prospect, "reopened", actor, from_stage=LOST, to_stage=stage.slug)
        _record("crm.prospect_reopened", request, actor, prospect.pk, {"to_stage": stage.slug})
    return prospect


# --- assignment -------------------------------------------------------------------------------------------------------


@audit.refusals("crm.prospect_assigned", target_type="prospect")
def assign(actor, items: list[tuple], *, assignee_id, bulk: bool = False, request=None) -> list[Prospect]:
    """Sets the assignee of every prospect in ``items`` (``(prospect id, version)`` pairs, at most ``BULK_MAX``) to
    ``assignee_id`` (None: unassigned). All or nothing: one prospect that fails a check refuses them all. The caller
    found each prospect through ``for_user``; the actor must still see each under the lock."""
    versions = _bulk(items)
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
        for prospect in rows.values():
            _require_not_lost(prospect)  # one lost prospect refuses the whole request
        new_id = target.pk if target else None
        # step 2a, after every prospect: the open follow-ups assigned to the previous assignee move with them (§2.4)
        moves = Q()
        for prospect in rows.values():
            if target is not None and prospect.assignee_id not in (None, new_id):
                moves |= Q(prospect_id=prospect.pk, assignee_id=prospect.assignee_id)
        moving: dict = {pk: [] for pk in rows}
        for followup in _lock_open_followups(moves):
            moving[followup.prospect_id].append(followup)
        rbac.require_session(actor, request)
        changed = []
        for prospect in rows.values():
            if prospect.assignee_id == new_id:
                continue
            previous = prospect.assignee_id
            prospect.assignee = target
            prospect.version += 1
            prospect.save(update_fields=["assignee", "version", "updated_at"])
            for followup in moving[prospect.pk]:
                followup.assignee = target
                followup.reminded_at = None  # the new assignee has not been reminded of it (PR C5)
                followup.version += 1
                followup.save(update_fields=["assignee", "reminded_at", "version", "updated_at"])
            _system(prospect, "assigned", actor, assignee_id=new_id, previous_assignee_id=previous)
            changed.append((prospect, previous))
        with audit.batch():
            for prospect, previous in changed:
                _record(
                    "crm.prospect_assigned",
                    request,
                    actor,
                    prospect.pk,
                    {
                        "assignee_id": str(new_id) if new_id else None,
                        "previous_assignee_id": str(previous) if previous else None,
                        "bulk": bulk,
                        "followups_moved": len(moving[prospect.pk]),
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
        prospect = _lock([prospect.pk])[prospect.pk]
        _require_manage(permissions, actor, prospect)
        _require_not_lost(prospect)  # to call a lost prospect back, reopen it first (§2.2)
        rbac.require_session(actor, request)
        value = contacts.unseal(prospect, field)
        if value is None:
            raise NotFound("This prospect has no such contact.", "contact_not_set")
        _system(prospect, "revealed", actor, outcome=field)  # on the lead's timeline too: who saw the number, when
        _record("crm.contact_revealed", request, actor, prospect.pk, {"field": field})
    return value


# --- activities (§2.3) -----------------------------------------------------------------------------------------------


def _check_activity(data: dict, now: datetime) -> dict:
    """The rules of a logged activity that the serializer cannot see alone: the outcome of its kind, the text of a
    note, a duration only for calls, meetings and demos, and the time (up to 30 days ago, never ahead)."""
    kind = data["kind"]
    if kind not in PEOPLE_KINDS:
        raise ValidationError({"kind": [f"One of {', '.join(PEOPLE_KINDS)}."]})
    outcome = data.get("outcome") or ""
    if kind in OUTCOMES and outcome not in OUTCOMES[kind]:
        raise ValidationError({"outcome": [f"One of {', '.join(OUTCOMES[kind])}."]})
    if kind not in OUTCOMES and outcome:
        raise ValidationError({"outcome": ["A note has no outcome."]})
    body = (data.get("body") or "").strip()
    if len(body) > BODY_MAX:
        raise ValidationError({"body": [f"At most {BODY_MAX} characters."]})
    if kind == "note" and not body:
        raise ValidationError({"body": ["A note needs its text."]})
    duration = data.get("duration_minutes")
    if duration is not None and kind not in TIMED_KINDS:
        raise ValidationError({"duration_minutes": ["Only a call, a meeting or a demo has a duration."]})
    occurred_at = data.get("occurred_at") or now
    if occurred_at > now:
        raise ValidationError({"occurred_at": ["Not in the future: a planned step is a follow-up."]})
    if occurred_at < now - BACKDATE_MAX:
        raise ValidationError({"occurred_at": ["At most 30 days ago."]})
    return {"kind": kind, "outcome": outcome, "body": body, "duration_minutes": duration, "occurred_at": occurred_at}


def _append_activity(actor, prospect: Prospect, values: dict, request) -> ProspectActivity:
    activity = ProspectActivity.objects.create(prospect=prospect, author=actor, **values)
    if prospect.last_activity_at is None or activity.occurred_at > prospect.last_activity_at:
        prospect.last_activity_at = activity.occurred_at  # not an edit: the version stays (§2.1)
        prospect.save(update_fields=["last_activity_at"])
    _record(
        "crm.activity_logged", request, actor, prospect.pk, {"activity_id": str(activity.pk), "kind": values["kind"]}
    )
    return activity


def _followup_target(data: dict | None):
    """The staff user a new follow-up names, when it names one (None: the default, the prospect's assignee)."""
    if not data or data.get("assignee") is None:
        return None
    return _assignee(data["assignee"])


@audit.refusals("crm.activity_logged", target_type="prospect", target_arg="prospect")
def log_activity(
    actor,
    prospect: Prospect,
    *,
    data: dict,
    stage: str | None = None,
    version: int | None = None,
    completes: tuple | None = None,
    next_followup: dict | None = None,
    lost: dict | None = None,
    request=None,
) -> dict:
    """Logs what a person did (``data``: ``kind``, ``outcome``, ``occurred_at``, ``duration_minutes``, ``body``) and,
    in the same transaction (the Deal CRM's "action with a reminder date", §2.3): moves the stage (``stage``, with the
    prospect's ``version``), completes one open follow-up of the prospect (``completes``: ``(id, version)``) and sets
    the next one (``next_followup``: as ``set_followup``'s ``data``). ``lost`` (``reason``, ``description``; with the
    prospect's ``version``) marks it lost instead: then there is no stage to move to and no next step, and its other
    open follow-ups are cancelled. Returns ``activity``, ``completed`` and ``next_followup``."""
    if lost is not None and (stage is not None or next_followup is not None):
        raise ValidationError({"lost": ["A lost prospect has no next stage and no next follow-up."]})
    target = _followup_target(next_followup)
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor, others=[target.pk] if target else [])
        prospect = _lock([prospect.pk])[prospect.pk]
        _require_manage(permissions, actor, prospect)
        if next_followup is not None:  # an authorization check: before the versions
            assignee = _followup_assignee(permissions, actor, prospect, target)
        done = _lock_followup(prospect, completes[0]) if completes else None
        if stage is not None or lost is not None:
            _check_version(version, prospect.version)
        if done is not None:
            _check_version(completes[1], done.version)
        _require_not_lost(prospect)
        now = timezone.now()
        values = _check_activity(data, now)
        if stage is not None:
            _require_open(prospect)
            moved_to = _open_stage(stage)
        if lost is not None:
            _require_open(prospect)
            lost_reason = _lost_reason(lost["reason"], lost.get("description") or "")
            ended = _lock_open_followups(Q(prospect_id=prospect.pk))
        if done is not None:
            _require_followup_open(done)
        if next_followup is not None:
            followup_values = _check_followup(next_followup, now)
        rbac.require_session(actor, request)
        going = moved_to.slug if stage is not None else LOST if lost is not None else prospect.stage_id
        if going != prospect.stage_id:  # the move is on the action too, so the feed shows them as one
            values |= {"from_stage": prospect.stage_id, "to_stage": going}
        activity = _append_activity(actor, prospect, values, request)
        if stage is not None:
            _move(actor, prospect, moved_to, request)
        if done is not None:
            _complete(actor, done, request, activity=activity)
        if lost is not None:
            left = [row for row in ended if done is None or row.pk != done.pk]
            _lose(actor, prospect, lost_reason, lost.get("description") or "", left, request)
        created = None
        if next_followup is not None:
            created = _create_followup(actor, prospect, assignee, followup_values, request)
    return {"activity": activity, "completed": done, "next_followup": created, "prospect": prospect}


def add_note(actor, prospect: Prospect, *, body: str, request=None) -> ProspectActivity:
    """A dated note on the prospect's timeline (an activity of kind ``note``)."""
    return log_activity(actor, prospect, data={"kind": "note", "body": body}, request=request)["activity"]


# --- follow-ups (§2.4) -----------------------------------------------------------------------------------------------


def _require_not_lost(prospect: Prospect) -> None:
    """A lost prospect allows only Reopen: every other write on it, and the reveal, is refused and recorded."""
    if prospect.stage_id == LOST:
        raise AuditedConflict("This prospect is lost: reopen it first.", "prospect_lost")


def _require_followup_open(followup: FollowUp) -> None:
    if not followup.is_open:
        raise Conflict("This follow-up is already done or cancelled.", "followup_closed")


def _check_due(due_on: date, due_time: time | None, now: datetime) -> None:
    """A follow-up is due today or later (Cairo), and a timed one not at a time already past."""
    local = timezone.localtime(now)
    if due_on < local.date():
        raise ValidationError({"due_on": ["Today or later."]})
    if due_time is not None and due_on == local.date() and due_time < local.time().replace(second=0, microsecond=0):
        raise ValidationError({"due_time": ["Not a time already past."]})


def _check_followup(data: dict, now: datetime) -> dict:
    title = (data.get("title") or "").strip()
    if not title:
        raise ValidationError({"title": ["A follow-up needs a title."]})
    _check_due(data["due_on"], data.get("due_time"), now)
    return {"kind": data["kind"], "title": title, "due_on": data["due_on"], "due_time": data.get("due_time")}


def _followup_assignee(permissions: dict[str, str], actor, prospect: Prospect, target: StaffUser | None) -> StaffUser:
    """The assignee of a new follow-up (§2.4, §4.1): by default the prospect's (no check: they see it), else the
    actor for an unassigned prospect. Anyone but the prospect's assignee passes the three checks of an assignment,
    check 2 at scope ``all``. ``target`` was locked at step 1."""
    if target is None:
        if prospect.assignee_id is not None:
            return prospect.assignee
        target = actor
    if target.pk == prospect.assignee_id:
        return target
    _require_assign(permissions)
    target = StaffUser.objects.get(pk=target.pk)  # guard: unscoped-ok: locked (step 1), or the actor
    if rbac.effective_permissions(target).get("crm.view") != ALL:
        raise Invalid(
            "This person cannot see this prospect: they hold crm.view only for their own prospects, or not at all.",
            "assignee_cannot_see",
        )
    _check_rule_3(permissions, actor, rbac.held_permissions(target), prospect)
    return target


def _create_followup(actor, prospect: Prospect, assignee: StaffUser, values: dict, request) -> FollowUp:
    followup = FollowUp.objects.create(prospect=prospect, assignee=assignee, created_by=actor, **values)
    _record(
        "crm.followup_set",
        request,
        actor,
        prospect.pk,
        {"followup_id": str(followup.pk), "assignee_id": str(assignee.pk), "kind": followup.kind},
    )
    return followup


def _complete(actor, followup: FollowUp, request, *, activity: ProspectActivity | None = None) -> None:
    followup.done_at = timezone.now()
    followup.done_by = actor
    followup.done_activity = activity
    followup.version += 1
    followup.save(update_fields=["done_at", "done_by", "done_activity", "version", "updated_at"])
    _record(
        "crm.followup_done",
        request,
        actor,
        followup.prospect_id,
        {"followup_id": str(followup.pk), "activity_id": str(activity.pk) if activity else None},
    )


def _cancel(actor, followup: FollowUp, request, *, automatic: bool = False) -> None:
    followup.cancelled_at = timezone.now()
    followup.cancelled_by = actor
    followup.version += 1
    followup.save(update_fields=["cancelled_at", "cancelled_by", "version", "updated_at"])
    _record(
        "crm.followup_cancelled",
        request,
        actor,
        followup.prospect_id,
        {"followup_id": str(followup.pk), "automatic": automatic},
    )


@audit.refusals("crm.followup_set", target_type="prospect", target_arg="prospect")
def set_followup(actor, prospect: Prospect, *, data: dict, request=None) -> FollowUp:
    """A new follow-up (``data``: ``kind``, ``title``, ``due_on``, optionally ``due_time`` and ``assignee``) on a
    prospect that is not lost. An append: it names no version."""
    target = _followup_target(data)
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor, others=[target.pk] if target else [])
        prospect = _lock([prospect.pk])[prospect.pk]
        _require_manage(permissions, actor, prospect)
        assignee = _followup_assignee(permissions, actor, prospect, target)
        _require_not_lost(prospect)
        values = _check_followup(data, timezone.now())
        rbac.require_session(actor, request)
        return _create_followup(actor, prospect, assignee, values, request)


def _followup_write(actor, prospect: Prospect, followup: FollowUp, version, request) -> tuple:
    actor, permissions = rbac.lock_actor(actor)
    prospect = _lock([prospect.pk])[prospect.pk]
    _require_manage(permissions, actor, prospect)
    followup = _lock_followup(prospect, followup.pk)
    _check_version(version, followup.version)
    _require_followup_open(followup)
    return actor, followup


def complete_followup(actor, followup: FollowUp, *, version: int | None, request=None) -> FollowUp:
    """Done, by the actor, now (§2.4). To log what was done with it, log an activity that ``completes`` it."""
    return _complete_followup(actor, followup.prospect, followup=followup, version=version, request=request)


@audit.refusals("crm.followup_done", target_type="prospect", target_arg="prospect")
def _complete_followup(actor, prospect: Prospect, *, followup: FollowUp, version, request) -> FollowUp:
    with transaction.atomic(), audit.batch():
        actor, followup = _followup_write(actor, prospect, followup, version, request)
        rbac.require_session(actor, request)
        _complete(actor, followup, request)
    return followup


def cancel_followup(actor, followup: FollowUp, *, version: int | None, request=None) -> FollowUp:
    return _cancel_followup(actor, followup.prospect, followup=followup, version=version, request=request)


@audit.refusals("crm.followup_cancelled", target_type="prospect", target_arg="prospect")
def _cancel_followup(actor, prospect: Prospect, *, followup: FollowUp, version, request) -> FollowUp:
    with transaction.atomic(), audit.batch():
        actor, followup = _followup_write(actor, prospect, followup, version, request)
        rbac.require_session(actor, request)
        _cancel(actor, followup, request)
    return followup


def reschedule_followup(
    actor, followup: FollowUp, *, due_on: date, due_time: time | None, version: int | None, request=None
) -> FollowUp:
    """A new due date (and time, or none) for an open follow-up."""
    return _reschedule_followup(
        actor, followup.prospect, followup=followup, due_on=due_on, due_time=due_time, version=version, request=request
    )


@audit.refusals("crm.followup_rescheduled", target_type="prospect", target_arg="prospect")
def _reschedule_followup(actor, prospect: Prospect, *, followup: FollowUp, due_on, due_time, version, request):
    with transaction.atomic(), audit.batch():
        actor, followup = _followup_write(actor, prospect, followup, version, request)
        _check_due(due_on, due_time, timezone.now())
        rbac.require_session(actor, request)
        if (followup.due_on, followup.due_time) != (due_on, due_time):
            followup.due_on, followup.due_time = due_on, due_time
            followup.reminded_at = None  # a new due moment: reminded again when it comes (PR C5)
            followup.version += 1
            followup.save(update_fields=["due_on", "due_time", "reminded_at", "version", "updated_at"])
            _record(
                "crm.followup_rescheduled",
                request,
                actor,
                prospect.pk,
                {"followup_id": str(followup.pk), "timed": due_time is not None},
            )
    return followup


# --- the one-time "due" reminder (PR C5, §5.2) ------------------------------------------------------------------------


def mark_reminded(actor, followup: FollowUp, now: datetime | None = None) -> bool:
    """Marks ``followup`` reminded for its assignee and answers whether THIS call did it: the caller shows the toast
    only then, so it shows once across tabs and devices. One conditional UPDATE of one row (``reminded_at IS NULL``,
    the follow-up still open and due or overdue, assigned to ``actor``): of two concurrent calls the second waits on
    the row and then finds it already set. It takes no other lock, raises no version (it is not a person's edit) and
    records no audit event: it is not a security event, and the follow-up is already one the view found through
    ``for_user`` as the caller's own."""
    now = now or timezone.now()
    # guard: unscoped-ok: one row the view found through for_user, assigned to the actor; re-read by the UPDATE itself
    rows = FollowUp.objects.filter(pk=followup.pk, assignee_id=actor.pk, reminded_at__isnull=True)
    marked = rows.filter(status_filter(DUE, now) | status_filter(OVERDUE, now)).update(reminded_at=now)
    return marked == 1


# --- the conversion to a client (PR C6, §3) ---------------------------------------------------------------------------

CONTACT_ROLE = "Teacher"  # the role label of the contact a conversion copies (§3 step 4)


def _contact_values(prospect: Prospect) -> dict:
    """The client contact a conversion copies (§3 step 4): the prospect's name, email and phone, or its WhatsApp
    number when it has no phone, with the role "Teacher". Read from the sealed fields under the prospect's lock."""
    phone = contacts.unseal(prospect, "phone") or contacts.unseal(prospect, "whatsapp") or ""
    return {
        "name": prospect.name,
        "email": contacts.unseal(prospect, "email") or "",
        "phone": phone,
        "role_label": CONTACT_ROLE,
    }


def _require_convertible(prospect: Prospect, permissions: dict[str, str]) -> None:
    """Refuses a prospect that is not open, on the locked row: converted (with the client's id when the actor may
    see clients), erased, or lost."""
    if prospect.stage_id == WON:
        refusal = Conflict("This prospect is already converted.", "already_converted")
        if any(key in permissions for key in CLIENT_READERS):
            refusal.extra = {"client_id": str(prospect.converted_client_id)}
        raise refusal
    if prospect.erased_at is not None:
        raise Conflict("This prospect's personal data was erased: it cannot be converted.", "prospect_erased")
    if prospect.stage_id == LOST:
        raise AuditedConflict("This prospect is lost: reopen it first.", "prospect_lost")


@audit.refusals("crm.prospect_converted", target_type="prospect", target_arg="prospect")
def convert(
    actor,
    prospect: Prospect,
    *,
    slug: str,
    name: str,
    copy_contact: bool = True,
    version: int | None,
    request=None,
) -> tuple[Prospect, Client]:
    """Converts an open prospect into a new customer client (§3), once. Needs ``crm.manage`` at a scope covering the
    prospect AND ``clients.manage``; no step-up (CQ6: the typed slug is the confirmation). No undo (CQ5).

    1. the actor (step 1) and both permissions; 2. the prospect (step 2a), its version, then its state; 3. the client
    through ``fleet.create_client`` (customer, UAT, active, support policy ``stop``; a taken slug is fleet's 409
    ``slug_taken`` and nothing is written); 4. with ``copy_contact``, one contact through ``fleet.add_contact`` on the
    new client's version; 5. the prospect to ``converted`` with its client, time and person, the ``converted``
    activity, and ``crm.prospect_converted`` (ids and a flag only). Its open follow-ups stay open (§2.4). Its estimate
    and package stay on the prospect, as history: no contract, charge or chosen package is made from them (§2.8)."""
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        prospect = _lock([prospect.pk])[prospect.pk]
        _require_manage(permissions, actor, prospect)
        if "clients.manage" not in permissions:
            raise Forbidden("You need the clients.manage permission to make a client.", "permission_denied")
        _check_version(version, prospect.version)
        _require_convertible(prospect, permissions)
        rbac.require_session(actor, request)
        client = fleet.create_client(
            actor,
            data={
                "name": name,
                "slug": slug,
                "kind": Client.Kind.CUSTOMER,
                "support_policy": Client.SupportPolicy.STOP,
            },
            request=request,
        )
        if copy_contact:
            fleet.add_contact(actor, client, data=_contact_values(prospect), version=client.version, request=request)
        previous = prospect.stage_id
        prospect.stage_id = WON
        prospect.converted_client = client
        prospect.converted_at = timezone.now()
        prospect.converted_by = actor
        prospect.version += 1
        prospect.save(
            update_fields=["stage", "converted_client", "converted_at", "converted_by", "version", "updated_at"]
        )
        _system(prospect, "converted", actor, from_stage=previous, to_stage=WON)
        _record(
            "crm.prospect_converted",
            request,
            actor,
            prospect.pk,
            {"client_id": str(client.pk), "contact_copied": bool(copy_contact), "from_stage": previous},
        )
    return prospect, client


# --- reading: who sees which follow-ups ------------------------------------------------------------------------------


def reader_key(user) -> str:
    """The CRM reader permission with the widest scope the user holds (``crm.view`` or ``crm.manage``): a prospect is
    visible to whoever may view or manage it."""
    held = rbac.effective_permissions(user)
    return max(PROSPECT_READERS, key=lambda key: {ALL: 2}.get(held.get(key), 1 if key in held else 0))


def visible_followups(user):
    """Follow-ups of the prospects the caller may see (``own``: assigned to them), whoever their own assignee is."""
    return FollowUp.objects.for_user(user, reader_key(user)).select_related("prospect", "assignee")


def today_follow_ups(user, held, limit: int) -> dict | None:
    """The "Today" page's CRM section (``GET /api/today/``): MY follow-ups that are overdue or due today, on the
    prospects the caller's scope sees, the earliest first; ``None`` for a caller who holds no CRM reader permission.
    The same scoped queryset as "My follow-ups"; one count and one page, whatever the number of rows."""
    if not any(key in held for key in PROSPECT_READERS):
        return None
    now = timezone.now()
    rows = visible_followups(user).filter(assignee=user)
    rows = rows.filter(tab_filter(OVERDUE_TAB, now) | tab_filter(TODAY_TAB, now)).order_by(*FollowUp._meta.ordering)
    return {
        "count": rows.count(),
        "results": [
            {
                "id": str(row.pk),
                "prospect": str(row.prospect_id),
                "prospect_name": row.prospect.name,
                "kind": row.kind,
                "title": row.title,
                "due_on": row.due_on,
                "due_time": row.due_time,
                "status": followup_status(row, now),
                "version": row.version,
            }
            for row in rows[:limit]
        ],
        "can_act": "crm.manage" in held,
    }


def leads_as_listed(user, params: dict[str, str], limit: int) -> list[dict] | None:
    """The leads list's rows for ``params`` (the list's own query, as strings), whole and in its order, for the exports
    (decision 56): the same scope, the same serializer, so the phone is masked and no contact is in a note. The other
    words people type (name, brand, subject, the next step's title) lose their contacts here too: the list shows them as
    written, but a file has every lead at once, outside the reveal (``contacts.hide_in_text``). Each row also has the
    ``stage_name``, ``source_name`` and ``lost_reason_name`` the list's screen shows. ``None`` when there are more than
    ``limit``. A bad filter is refused as the list refuses it. Never a contact in clear: that is ``reveal`` alone, one
    at a time, with its budget and its audit event."""
    from . import lead_list, serializers  # here: both are built on this module

    now = timezone.now()
    found = list(lead_list.listed(user, params, now)[: limit + 1])
    if len(found) > limit:
        return None
    context = lead_list.row_facts(found, now)
    rows = serializers.ProspectRowSerializer(found, many=True, context=context).data
    names = {}
    for field, model in (("stage", Stage), ("source", Source), ("lost_reason", LostReason)):
        # guard: unscoped-ok: reference data (the pipeline's names), the same for every CRM reader
        names[field] = dict(model.objects.values_list("slug", "name"))
    return [
        {**_without_contacts(row), **{f"{field}_name": known.get(row[field]) for field, known in names.items()}}
        for row in rows
    ]


def activity_as_listed(user, params: dict[str, str], limit: int) -> list[dict] | None:
    """The rows of the feed of every action (``feed.listed``) for ``params``, whole and in its order, for the exports,
    as ``leads_as_listed``: the same scope, filters and serializer. The feed hides a contact typed into an action's
    text; here the lead's name and brand lose theirs too. ``stage_names`` of each row are the names of its lead's
    stage now and of the stages it moved the lead from and to. ``None`` when there are more than ``limit``."""
    from . import feed, serializers  # here: both are built on this module

    found = list(feed.listed(user, params)[: limit + 1])
    if len(found) > limit:
        return None
    # guard: unscoped-ok: reference data (the pipeline's names), the same for every CRM reader
    names = dict(Stage.objects.values_list("slug", "name"))
    rows = []
    for row in serializers.FeedSerializer(found, many=True).data:
        lead = row["prospect"]
        stages = {"lead": lead["stage"], "from": row["from_stage"], "to": row["to_stage"]}
        rows.append(
            {
                **row,
                "prospect": {**lead, **{field: contacts.hide_in_text(lead[field]) for field in ("name", "brand_name")}},
                "stage_names": {which: names.get(slug) for which, slug in stages.items()},
            }
        )
    return rows


def _without_contacts(row: dict) -> dict:
    """A list's row for a file: no phone number or email address left in the words people typed."""
    step = row["next_follow_up"]
    return {
        **row,
        **{field: contacts.hide_in_text(row[field]) for field in ("name", "brand_name", "subject")},
        "next_follow_up": step and {**step, "title": contacts.hide_in_text(step["title"])},
    }


# --- for the Reports section (docs/design/reports.md §7) --------------------------------------------------------------


def hide_contacts(text: str) -> str:
    """Words that a person typed about a lead, for a file: no phone number or email address is left in them."""
    return contacts.hide_in_text(text)


def report_leads(user, key: str, stages: list[str]):
    """The leads the caller may see, for sums only: ``report_rows.Leads``."""
    from . import report_rows

    return report_rows.Leads(user, key, stages)


def report_within(name: str, first: date, last: date):
    from . import report_rows

    return report_rows.within(name, first, last)


def report_stages() -> list:
    """The open stages in their order, the switched off ones too."""
    from . import report_rows

    return report_rows.open_stages()


def report_names() -> dict[str, dict[str, str]]:
    from . import report_rows

    return {
        "stages": report_rows.names(Stage),
        "sources": report_rows.names(Source),
        "lost_reasons": report_rows.names(LostReason),
    }


def report_week(user, key: str, start: datetime, end: datetime) -> dict:
    from . import report_rows

    return {
        "demos_booked": report_rows.demos_booked(user, key, start, end),
        **report_rows.ended(user, key, start, end),
    }


def report_contacts(user, key: str):
    """What was logged and planned on those leads, for sums only: ``report_rows.Contacts``."""
    from . import report_rows

    return report_rows.Contacts(user, key)
