"""Editing the pipeline: stages, lost reasons and sources (docs/design/crm.md §2.2, §4.2, §4.3; PR C7, CQ1 option 1).

Holders of ``pipeline.configure`` (scope ``all``) add, rename, reorder, recolour, deactivate and reactivate the rows of
the three lists. Nothing is ever deleted: a deactivated row keeps its prospects and its history and is no longer
offered as a choice; a prospect still on it shows it (the board keeps a deactivated stage's column while it holds
prospects, §2.2, and it is no longer a drop target).

**The rules.**

- A new row's ``slug`` is made here from its name (lowercase ASCII, ``_`` between words; ``stage``, ``reason`` or
  ``source`` when the name has no ASCII letter), with ``_2``, ``_3``, ... when taken. Rows are never deleted, so a
  slug is never reused. No request names a slug; it never changes.
- A stage's colour is one of ``Color`` (the panel's badge tones), never a free value.
- The system stages, ``converted`` (won) and ``lost`` (lost), may be renamed and recoloured only: never deactivated
  (409 ``system_stage``), never reordered (they stay last, at ``SYSTEM_ORDER``), never given another kind or slug (no
  request can say either). A new stage is always ``open``.
- At least one active open stage remains (409 ``last_open_stage``): a new prospect and a reopened one go to the first.
  Likewise one active lost reason (409 ``last_lost_reason``), or nobody could mark a prospect lost.
- A reorder names the FULL order of the list (the open stages, active or not; every lost reason; every source) with
  each row's version, in one request: a missing, extra or repeated id answers 400 ``order_mismatch``, a stale version
  409 ``stale_version``, and nothing moves. Rows are numbered 10, 20, ...; a row whose place changed gets a new version.
- Names: 1 to 60 (stages) or 80 characters, unique in their list whatever the case (400 ``name_taken``). At most
  ``LIST_MAX`` rows per list (400 ``list_full``).

**Order of checks.** The view checks ``pipeline.configure`` before reading the body (403 before any 400 or 404). Here,
in one transaction, in the global lock order (DEVELOPMENT.md, "Lock order"): 1. the actor's account row
(``rbac.services.lock_actor``) and ``pipeline.configure`` at ``all`` on it (403 ``permission_denied``); 2a. every row
of the one list being edited, by ascending id (``FOR NO KEY UPDATE``; a pipeline write takes no prospect row, and the
prospect services read these rows without a lock, so no cycle); the version (428 ``version_required``, 409
``stale_version``); the rules above; 3. the session confirmed live; 5. the audit events, last.

**Audit** (§4.3): ``crm.stage_saved``, ``crm.lost_reason_saved``, ``crm.source_saved``, one per row changed, with the
row's ``slug``, the NAMES of the fields changed and whether it was ``created``. (§4.3 calls the slug ``key``; the audit
catalog refuses a detail field named ``key``, so it is ``slug``.) Never a name. A refusal that is a security event (403,
401, ``stale_version``) is recorded as refused.
"""

from __future__ import annotations

import functools
import re
from dataclasses import dataclass

from django.db import transaction
from django.utils.text import slugify

from audit import services as audit
from core.querysets import ALL
from rbac import services as rbac

from .exceptions import Conflict, Forbidden, Invalid, NotFound, StaleVersion, VersionRequired
from .models import LostReason, Source, Stage

LIST_MAX = 50  # rows per list; open stages are numbered 10..500, before the system stages (1000, 1010)
SLUG_MAX = 40


@dataclass(frozen=True)
class Kind:
    name: str  # stage, lost_reason, source: the audit target type
    model: type
    action: str
    fallback: str  # the slug's stem when the name has no ASCII letter
    name_max: int
    fields: tuple[str, ...]  # what an edit may change besides the name and the active flag


STAGES = Kind("stage", Stage, "crm.stage_saved", "stage", 60, ("color",))
LOST_REASONS = Kind("lost_reason", LostReason, "crm.lost_reason_saved", "reason", 80, ("requires_description",))
SOURCES = Kind("source", Source, "crm.source_saved", "source", 80, ())
KINDS = {kind.name: kind for kind in (STAGES, LOST_REASONS, SOURCES)}


def _record(kind: Kind, request, actor, row, fields: list[str], created: bool = False) -> None:
    """One event per row changed: its slug and the NAMES of the fields changed (never a name)."""
    details = {"slug": row.slug, "fields": sorted(fields), "created": created}
    if kind is STAGES:
        audit.record("crm.stage_saved", actor=actor, target_type="stage", target_id=row.pk, request=request,
                     details=details)  # fmt: skip
    elif kind is LOST_REASONS:
        audit.record("crm.lost_reason_saved", actor=actor, target_type="lost_reason", target_id=row.pk,
                     request=request, details=details)  # fmt: skip
    else:
        audit.record("crm.source_saved", actor=actor, target_type="source", target_id=row.pk, request=request,
                     details=details)  # fmt: skip


def _refusals(function):
    """``audit.refusals`` with the action of the list the call edits (``kind``, the second argument)."""

    @functools.wraps(function)
    def wrapper(actor, kind: Kind, *args, **kwargs):
        decorated = audit.refusals(kind.action, target_type=kind.name, target_arg="row")(function)
        return decorated(actor, kind, *args, **kwargs)

    return wrapper


def _begin(actor, kind: Kind) -> tuple:
    """Steps 1 and 2a: the actor locked and allowed, then every row of the list, by ascending id."""
    actor, permissions = rbac.lock_actor(actor)
    if permissions.get("pipeline.configure") != ALL:
        raise Forbidden("You need the pipeline.configure permission.", "permission_denied")
    # guard: unscoped-ok: reference data (the pipeline), edited by pipeline.configure holders only (checked above)
    rows = list(kind.model.objects.select_for_update(no_key=True).order_by("pk"))
    return actor, rows


def _check_version(seen: int | None, current: int) -> None:
    if seen is None:
        raise VersionRequired("Name the version this change was made on.", "version_required")
    if seen != current:
        raise StaleVersion()


def _check_name(kind: Kind, rows: list, name: str, row=None) -> str:
    name = " ".join(name.split())
    if not name or len(name) > kind.name_max:
        raise Invalid(f"A name of 1 to {kind.name_max} characters.", "invalid_name")
    if any(other.name.casefold() == name.casefold() for other in rows if other is not row):
        raise Invalid("Another one in this list already has this name.", "name_taken")
    return name


def make_slug(kind: Kind, name: str, taken: set[str]) -> str:
    """A slug from ``name``: ASCII lowercase words joined by ``_``, starting with a letter; the kind's stem when the
    name has none. ``_2``, ``_3``, ... while taken (every slug ever made: rows are never deleted)."""
    base = re.sub(r"_+", "_", slugify(name).replace("-", "_")).strip("_")
    if not re.match(r"[a-z]", base):
        base = f"{kind.fallback}_{base}".strip("_")
    base = base[: SLUG_MAX - 4].rstrip("_")
    slug, n = base, 2
    while slug in taken:
        slug, n = f"{base}_{n}", n + 1
    return slug


def _open(rows: list) -> list:
    return [row for row in rows if row.kind == Stage.Kind.OPEN]


@_refusals
def create(actor, kind: Kind, *, data: dict, request=None):
    """A new row at the end of its list (for a stage: the end of the open stages, always ``open``)."""
    with transaction.atomic():
        actor, rows = _begin(actor, kind)
        if len(rows) >= LIST_MAX:
            raise Invalid(f"A list holds at most {LIST_MAX} rows; deactivate one instead.", "list_full")
        name = _check_name(kind, rows, data["name"])
        rbac.require_session(actor, request)
        placed = _open(rows) if kind is STAGES else rows
        values = {field: data[field] for field in kind.fields if field in data}
        row = kind.model.objects.create(
            slug=make_slug(kind, name, {other.slug for other in rows}),
            name=name,
            order=max((other.order for other in placed), default=0) + 10,
            **values,
        )
        _record(kind, request, actor, row, ["name", *values], created=True)
    return row


@_refusals
def update(actor, kind: Kind, row, *, changes: dict, version: int | None, request=None):
    """Renames, recolours (a stage), sets ``requires_description`` (a lost reason), deactivates or reactivates ``row``.
    Nothing changed: no new version, no event."""
    with transaction.atomic():
        actor, rows = _begin(actor, kind)
        row = next((other for other in rows if other.pk == row.pk), None)
        if row is None:
            raise NotFound("This row no longer exists.", "not_found")
        _check_version(version, row.version)
        fields = []
        if "name" in changes:
            name = _check_name(kind, rows, changes["name"], row)
            if name != row.name:
                row.name = name
                fields.append("name")
        for field in kind.fields:
            if field in changes and changes[field] != getattr(row, field):
                setattr(row, field, changes[field])
                fields.append(field)
        if "is_active" in changes and changes["is_active"] != row.is_active:
            if not changes["is_active"]:
                _check_deactivation(kind, rows, row)
            row.is_active = changes["is_active"]
            fields.append("is_active")
        rbac.require_session(actor, request)
        if fields:
            row.version += 1
            row.save(update_fields=[*fields, "version", "updated_at"])
            _record(kind, request, actor, row, fields)
    return row


def _check_deactivation(kind: Kind, rows: list, row) -> None:
    if kind is STAGES and row.is_system:
        raise Conflict("Converted and Lost are system stages: rename or recolour them, never deactivate them.",
                       "system_stage")  # fmt: skip
    if kind is STAGES and not any(other.is_active for other in _open(rows) if other is not row):
        raise Conflict("The pipeline needs at least one active open stage.", "last_open_stage")
    if kind is LOST_REASONS and not any(other.is_active for other in rows if other is not row):
        raise Conflict("At least one lost reason must stay active.", "last_lost_reason")


@_refusals
def reorder(actor, kind: Kind, *, items: list[tuple], request=None) -> list:
    """``items``: ``(id, version)`` for EVERY row of the list (for stages: every open stage, active or not), in the
    new order. All or nothing."""
    with transaction.atomic(), audit.batch():
        actor, rows = _begin(actor, kind)
        placed = _open(rows) if kind is STAGES else rows
        by_id = {row.pk: row for row in placed}
        ids = [pk for pk, _ in items]
        if len(set(ids)) != len(ids) or set(ids) != set(by_id):
            raise Invalid("Name every row of the list once, in the new order.", "order_mismatch")
        for pk, version in items:
            _check_version(version, by_id[pk].version)
        rbac.require_session(actor, request)
        for place, pk in enumerate(ids, start=1):
            row = by_id[pk]
            if row.order != place * 10:
                row.order = place * 10
                row.version += 1
                row.save(update_fields=["order", "version", "updated_at"])
                _record(kind, request, actor, row, ["order"])
    return [by_id[pk] for pk in ids]
