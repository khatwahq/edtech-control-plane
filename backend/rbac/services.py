"""Roles, grants and the rules around them (SECURITY_AND_PERMISSIONS.md §6.1, decision 8).

Other apps use rbac only through this module and ``rbac.models``.

- **Effective permissions** of a user (``permissions_of``, the one function every check uses): the union over all their
  roles of the ``RolePermission`` rows whose ``effective_at`` has passed; for one key ``all`` beats ``own``. A dangerous
  one also needs its assignment's ``effective_at`` to have passed and no suspension
  (``StaffUser.dangerous_suspended_until``). The Owner role holds every catalog permission at its widest scope.
- **No escalation** (rule 3): you put a permission into a role, or give a role to a user, only if you hold it at the
  same or a wider scope. Editing or deleting a role also needs every permission it holds now (you cannot strip what you
  could not grant).
- **Not your own roles** (rule 4): nobody edits or deletes a role they hold, or changes their own roles.
- **Acting on users** (rule 9): you change a user's roles only if their permissions, pending ones included, are a subset
  of your effective ones, and you hold every permission (at its scope) of every role you add or remove.
- **Owner** (rule 5): the system role, exclusive (its holder holds no other role); never edited, deleted, given or taken
  through the API. Host commands give it (``create_owner``, ``make_owner``) and move an Owner off it
  (``remove_owner``); at least one active Owner always remains (checked under row locks).
- **Dangerous grants** (rule 6): when a user's *effective* set gains a dangerous permission it did not have (a key, or a
  wider scope), whether by a new role or by a permission added to a role they hold: that grant waits
  ``GRANT_DELAY_HOURS`` (24 h) and all Owners are notified; assignments need a fresh step-up then, and putting a
  dangerous permission into a role always does. An Owner can make it immediate with a written reason (audited, critical
  Telegram alert). Removing is immediate and revokes the sessions of every user whose effective set *loses* a dangerous
  permission; a user who still gets it through another role keeps their sessions (SECURITY §5.1).
- **Audit** (rule 7): every change goes through ``audit.record()``.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import F
from django.db.models.functions import Lower
from django.utils import timezone

from accounts import services as accounts
from accounts.models import StaffUser
from audit import services as audit
from core import mail_ar
from core.mail_ar import Ar
from core.querysets import ALL, OWN

from . import catalog
from .exceptions import Conflict, Forbidden, HostError, Invalid, StaleVersion, VersionRequired
from .models import Role, RolePermission, UserRole

DANGEROUS_GRANT_PURPOSE = "rbac.dangerous_grant"
REASON_MIN = 10
OWNER_ROLE_NAME = "Owner"


def grant_delay() -> timedelta:
    return timedelta(hours=settings.RBAC["GRANT_DELAY_HOURS"])


# --- reading: who holds what ------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Grant:
    key: str
    scope: str
    dangerous: bool
    effective_at: datetime


def assignments_of(user) -> list[UserRole]:
    """The user's role assignments (any number; none means no permissions)."""
    if user is None or getattr(user, "pk", None) is None:
        return []
    # guard: unscoped-ok: the permission check itself reads the user's own assignments
    return list(UserRole.objects.select_related("role").filter(user_id=user.pk).order_by("role__name", "pk"))


def _stored_scope(row: RolePermission) -> str | None:
    """Interpret a stored grant against today's catalog, including its write-time risk snapshot."""
    if not catalog.exists(row.permission):
        return None
    permission = catalog.get(row.permission)
    if permission.dangerous and not row.dangerous:
        return None
    if row.scope in permission.scopes:
        return row.scope
    if row.scope == ALL and OWN in permission.scopes:
        return OWN
    return None


def _grants(assignments: list[UserRole]) -> list[Grant]:
    """Every grant reaching the user through any of their roles, with when each starts."""
    grants: list[Grant] = []
    by_role = {}
    for assignment in assignments:
        if assignment.role.is_system:
            grants += [Grant(p.key, p.widest, p.dangerous, assignment.effective_at) for p in catalog.permissions()]
        else:
            by_role[assignment.role_id] = assignment
    if not by_role:
        return grants
    # guard: unscoped-ok: the permission check itself reads the rows of the user's own roles
    for row in RolePermission.objects.filter(role_id__in=list(by_role)):
        scope = _stored_scope(row)
        if scope is None:
            continue
        permission = catalog.get(row.permission)
        effective_at = row.effective_at
        if permission.dangerous:
            assignment = by_role[row.role_id]
            effective_at = max(effective_at, assignment.effective_at)
            retained = assignment.retained_scopes.get(str(row.pk)) or row.retained_holder_scopes.get(str(assignment.pk))
            retained_scope = scope if retained == ALL else retained
            if retained_scope in permission.scopes:
                grants.append(Grant(row.permission, retained_scope, True, max(assignment.assigned_at, row.added_at)))
        grants.append(Grant(row.permission, scope, permission.dangerous, effective_at))
    return grants


def _is_suspended(user, now: datetime) -> bool:
    until = getattr(user, "dangerous_suspended_until", None)
    return until is not None and until > now


def _usable(user) -> bool:
    """Active and activated: an invited account (``activated_at`` null) holds nothing usable, whatever its roles."""
    return bool(
        user is not None
        and getattr(user, "is_authenticated", False)
        and getattr(user, "is_active", False)
        and getattr(user, "activated_at", None) is not None
    )


def _union(grants: Iterable[Grant]) -> dict[str, str]:
    union: dict[str, str] = {}
    for g in grants:
        if not catalog.covers(union.get(g.key), g.scope):  # "all" beats "own"
            union[g.key] = g.scope
    return union


def permissions_of(user, *, now: datetime | None = None, include_pending: bool = False) -> dict[str, str]:
    """THE permission computation; everything else calls it (for_user, escalation, rule 9, suspension, /api/me/).

    ``{key: scope}``: the union over all the user's roles; for one key ``all`` beats ``own``; a dangerous permission is
    held if any role grants it. By default only what is effective at ``now``: a grant whose delay has not ended gives
    nothing, and while the user is suspended (``dangerous_suspended_until > now``) no dangerous permission counts.
    Both are compared with the clock here, at request time: no background job has to run for them to start or end.
    ``include_pending``: also grants still in their delay or suspended (rule 9 looks at what a target *will* hold)."""
    if user is None or getattr(user, "pk", None) is None:
        return {}
    if not include_pending and not _usable(user):
        return {}
    now = now or timezone.now()
    grants = _grants(assignments_of(user))
    if not include_pending:
        suspended = _is_suspended(user, now)
        grants = [g for g in grants if g.effective_at <= now and not (g.dangerous and suspended)]
    return _union(grants)


def effective_permissions(user, *, now: datetime | None = None) -> dict[str, str]:
    """``{key: scope}`` the user holds right now (``permissions_of``)."""
    return permissions_of(user, now=now)


def held_permissions(user) -> dict[str, str]:
    """Everything the user's roles give, pending and suspended included (rule 9: the target side)."""
    return permissions_of(user, include_pending=True)


def pending_permissions(user, *, now: datetime | None = None) -> list[dict]:
    """Grants not effective yet (grant delay) or suspended, that the user does not already hold effective at that
    scope through another role, with when each starts."""
    if not _usable(user):
        return []
    now = now or timezone.now()
    effective = permissions_of(user, now=now)
    suspended_until = user.dangerous_suspended_until if _is_suspended(user, now) else None
    pending: dict[tuple[str, str], datetime] = {}
    for g in _grants(assignments_of(user)):
        starts = g.effective_at
        if g.dangerous and suspended_until is not None:
            starts = max(starts, suspended_until)
        if starts > now and not catalog.covers(effective.get(g.key), g.scope):
            pending[(g.key, g.scope)] = min(starts, pending.get((g.key, g.scope), starts))
    return [{"key": k, "scope": s, "effective_at": at} for (k, s), at in sorted(pending.items())]


def scope_of(user, key: str) -> str | None:
    """The scope (``all``/``own``) at which the user holds ``key`` now, or None. Unknown keys are a programming error.
    This is the resolver behind ``Model.objects.for_user(user, key)``."""
    catalog.get(key)
    return permissions_of(user).get(key)


def has_permission(user, key: str, scope: str = OWN) -> bool:
    catalog.get(key)
    return catalog.covers(permissions_of(user).get(key), scope)


def roles_of(user) -> list[Role]:
    return [assignment.role for assignment in assignments_of(user)]


def _role_ids(user) -> set:
    return {assignment.role_id for assignment in assignments_of(user)}


def holds_owner_role(user) -> bool:
    return any(assignment.role.is_system for assignment in assignments_of(user))


def is_owner(user) -> bool:
    return _usable(user) and not _is_suspended(user, timezone.now()) and holds_owner_role(user)


def owner_role() -> Role:
    return Role.objects.get(is_system=True)  # guard: unscoped-ok: the one system role, created by a migration


def active_owners():
    # guard: unscoped-ok: system check over the Owner role (host commands, the last-Owner rule)
    return StaffUser.objects.filter(is_active=True, rbac_roles__role__is_system=True).distinct()


def active_owner_exists() -> bool:
    return active_owners().exists()


def role_permissions(role: Role) -> dict[str, str]:
    if role.is_system:
        return {p.key: p.widest for p in catalog.permissions()}
    # guard: unscoped-ok: rows of a role the caller already found through for_user
    rows = RolePermission.objects.filter(role=role)
    return {row.permission: scope for row in rows if (scope := _stored_scope(row)) is not None}


def role_grants(role: Role) -> list[dict]:
    """The role's permissions with their state, for the API (Owner: the whole catalog, effective)."""
    if role.is_system:
        return [
            {"key": p.key, "scope": p.widest, "effective_at": None, "added_at": None} for p in catalog.permissions()
        ]
    # guard: unscoped-ok: rows of a role the caller already found through for_user
    rows = RolePermission.objects.filter(role=role).order_by("permission")
    return [
        {"key": r.permission, "scope": scope, "effective_at": r.effective_at, "added_at": r.added_at}
        for r in rows
        if (scope := _stored_scope(r)) is not None
    ]


def holders_count(role: Role) -> int:
    return UserRole.objects.filter(role=role).count()  # guard: unscoped-ok: a count, no rows are shown


# --- checks -----------------------------------------------------------------------------------------------------------


def _missing(actor_permissions: dict[str, str], wanted: dict[str, str]) -> list[str]:
    return sorted(key for key, scope in wanted.items() if not catalog.covers(actor_permissions.get(key), scope))


def _require(actor_permissions: dict[str, str], key: str) -> None:
    if key not in actor_permissions:
        raise Forbidden(f"You need the {key} permission.", "permission_denied")


def _check_grantable(actor_permissions: dict[str, str], wanted: dict[str, str]) -> None:
    missing = _missing(actor_permissions, wanted)
    if missing:
        raise Forbidden(
            f"You cannot grant a permission you do not hold at that scope: {', '.join(missing)}.", "escalation"
        )


def check_can_act_on(actor, target, *, actor_permissions: dict[str, str] | None = None) -> None:
    """Rule 9: ``target``'s permissions (pending ones included) are a subset of ``actor``'s effective ones; only an
    Owner acts on an Owner."""
    if holds_owner_role(target) and not is_owner(actor):
        raise Forbidden("Only an Owner can act on an Owner.", "owner_only")
    actor_permissions = effective_permissions(actor) if actor_permissions is None else actor_permissions
    missing = _missing(actor_permissions, held_permissions(target))
    if missing:
        raise Forbidden(
            f"This user holds permissions you do not: {', '.join(missing)}.",
            "not_a_subset",
        )


def _clean_permissions(permissions: dict[str, str]) -> dict[str, str]:
    cleaned = {}
    for key, scope in (permissions or {}).items():
        if not catalog.exists(key):
            raise Invalid(f"Unknown permission {key!r}.", "unknown_permission")
        if scope not in catalog.get(key).scopes:
            raise Invalid(f"{key} allows the scopes {', '.join(catalog.get(key).scopes)}.", "invalid_scope")
        cleaned[key] = scope
    return cleaned


def _clean_name(name: str) -> str:
    name = (name or "").strip()
    if not name:
        raise Invalid("A role needs a name.", "invalid_name")
    if name.casefold() == OWNER_ROLE_NAME.casefold():
        raise Conflict("This name is reserved for the Owner role.", "name_taken")
    return name


def _name_taken(name: str, *, exclude: Role | None = None) -> bool:
    # guard: unscoped-ok: a uniqueness check, no rows are shown
    roles = Role.objects.annotate(lname=Lower("name")).filter(lname=name.casefold())
    if exclude is not None:
        roles = roles.exclude(pk=exclude.pk)
    return roles.exists()


def _check_immediate(actor, immediate: bool, reason: str, dangerous: list[str]) -> None:
    if not immediate:
        return
    if not is_owner(actor):
        raise Forbidden("Only an Owner can make a dangerous grant immediate.", "owner_only")
    if not dangerous:
        raise Invalid("Only a dangerous grant has a delay to skip.", "nothing_to_skip")
    if len((reason or "").strip()) < REASON_MIN:
        raise Invalid(f"A written reason ({REASON_MIN}+ characters) is required.", "reason_required")


def _session(request):
    return getattr(request, "staff_session", None)


# --- optimistic concurrency -------------------------------------------------------------------------------------------
#
# A role edit and a role assignment replace a whole list, so each names the version it was made on (``Role.version``,
# ``StaffUser.roles_version``). The service compares it inside its transaction, on the row it already holds locked,
# after every authorization check (so an actor who may not act gets the same refusal whatever the version) and before
# any other check or write. A refused or no-op write changes nothing and leaves the version as it was; a step-up retry
# replays the original version and meets the same comparison.


def _check_version(seen: int | None, current: int) -> None:
    if seen is None:
        raise VersionRequired("Name the version this change was made on.", "version_required")
    if seen != current:
        raise StaleVersion()


def _bump_roles_version(user: StaffUser) -> None:
    """Raises the user's role-set version by one; the caller holds the user's account row lock."""
    # guard: unscoped-ok: the account row this transaction holds locked
    StaffUser.objects.filter(pk=user.pk).update(roles_version=F("roles_version") + 1)


# --- the actor, read again under the lock ----------------------------------------------------------------------------
#
# Every role and lifecycle operation (create_role, update_role, delete_role, set_roles; rbac.staff: invite, resend,
# cancel, deactivate, reinvite; accounts: reset_totp, cancel_dangerous_wait) decides inside its transaction, on the
# actor as it is after its account row is locked, never on the request's copy: a deactivation or a lost role that
# committed first refuses the operation, and one that comes later waits for it. The request's session is confirmed
# live by a conditional update at lock order step 3, just before the first write.


def lock_actor(actor, *, others: Iterable = ()) -> tuple[StaffUser, dict[str, str]]:
    """Lock order step 1: the actor's account row and those of ``others`` (the accounts the operation changes), by
    ascending id (``accounts.locked_account``); then the actor re-read (active and activated) and its effective
    permissions computed after the lock. These, never a snapshot from before the transaction, feed every check."""
    try:
        fresh = accounts.locked_account(actor.pk, accounts.ACTIVE, others=others)
    except accounts.AccountStateError as exc:
        raise Forbidden("Your account is no longer active.", "actor_inactive") from exc
    return fresh, effective_permissions(fresh)


def require_session(actor: StaffUser, request, *also) -> None:
    """Lock order step 3, after the account and rbac rows: the session rows of the actor and of ``also`` (accounts
    whose sessions this transaction may revoke) by ascending id, then the request's own session confirmed live by one
    conditional update (``accounts.require_live_session``: 401 when it was revoked meanwhile)."""
    accounts.lock_sessions(actor.pk, *also)
    accounts.require_live_session(_session(request), actor)


def lock_owner_action(actor, target: StaffUser, session) -> tuple[StaffUser, StaffUser]:
    """An Owner's action on another account (accounts.reset_totp, cancel_dangerous_wait), inside its transaction: both
    account rows by ascending id, the actor still an Owner, the target still active or invited, not the actor, and one
    the actor may act on (rule 9); then both accounts' sessions (step 3) and the actor's own confirmed live."""
    fresh, permissions = lock_actor(actor, others=[target.pk])
    if not is_owner(fresh):
        raise Forbidden("Only an Owner can do this.", "owner_only")
    try:
        target = accounts.locked_account(target.pk, accounts.ACTIVE, accounts.INVITED)
    except accounts.AccountStateError as exc:
        raise Conflict("This user is deactivated.", "user_inactive") from exc
    if target.pk == fresh.pk:
        raise Forbidden("You cannot do this to your own account.", "own_account")
    check_can_act_on(fresh, target, actor_permissions=permissions)
    accounts.lock_sessions(fresh.pk, target.pk)
    accounts.require_live_session(session, fresh)
    return fresh, target


def _record(action: str, request, actor, *, target_type: str, target_id, details: dict | None = None) -> None:
    """A success event, inside the transaction of the change (``actor`` None: a host command)."""
    audit.record(
        action,
        actor=audit.HOST if actor is None else actor,
        target_type=target_type,
        target_id=target_id,
        request=request,
        details=details,
    )


def _keys(permissions: dict[str, str]) -> list[str]:
    """A permission set as a sorted ``key:scope`` list, as the audit log stores it (before/after lists)."""
    return [f"{key}:{scope}" for key, scope in sorted(permissions.items())]


def _revoke_if_lost(users: Iterable[StaffUser], before: dict, request) -> list[StaffUser]:
    """Revokes every session and every trusted device of each user who held a dangerous permission (at a scope) before
    and no longer holds it effective now (SECURITY §5.1: removal of a dangerous permission). The caller holds each
    user's account row (lock order step 1), so the device revocation takes no new account lock."""
    revoked = []
    for user in users:
        now_held = effective_permissions(user)
        lost = [
            key
            for key, scope in before.get(user.pk, {}).items()
            if catalog.exists(key) and catalog.get(key).dangerous and not catalog.covers(now_held.get(key), scope)
        ]
        if lost:
            accounts.revoke_all(user, "dangerous_permission_removed", request)
            accounts.revoke_devices(user, "dangerous_permission_removed", request)
            revoked.append(user)
    return revoked


def _holders(role: Role) -> list[StaffUser]:
    # guard: unscoped-ok: holders of a role being changed, to revoke sessions and notify; nothing is shown
    return list(StaffUser.objects.filter(rbac_roles__role=role).distinct())


def _announce_dangerous(
    actor, what: str, keys: list[str], effective_at: datetime, *, immediate: bool, reason: str
) -> None:
    when = "now (made immediate by an Owner)" if immediate else effective_at.isoformat()
    body = f"{actor.email} {what}: {', '.join(keys)}. Effective: {when}."
    if immediate:
        body += f" Reason: {reason}"
    when_ar = "دلوقتي (مالك النظام خلاها فورية)" if immediate else mail_ar.ltr(effective_at.isoformat())
    body_ar = f"{actor.email} ادّى صلاحيات خطيرة: {', '.join(keys)}\nالتفاصيل: {what}\nتبدأ: {when_ar}"
    if immediate:
        body_ar += f"\nالسبب: {reason}"
    accounts.notify_owners(
        f"Dangerous permission granted: {', '.join(keys)}",
        body,
        ar=Ar(f"اتمنحت صلاحيات خطيرة: {', '.join(keys)}", body_ar),
    )
    if immediate:
        accounts.alert_telegram("critical", f"Dangerous grant made immediate by {actor.email}: {', '.join(keys)}")


# --- roles ------------------------------------------------------------------------------------------------------------


@audit.refusals("roles.created", target_type="role")
def create_role(actor, *, name: str, description: str = "", permissions: dict[str, str], request=None) -> Role:
    _require(effective_permissions(actor), "roles.manage")  # an early answer; decided again under the lock
    name = _clean_name(name)
    wanted = _clean_permissions(permissions)
    dangerous = sorted(key for key in wanted if catalog.get(key).dangerous)
    if _name_taken(name):
        raise Conflict("A role with this name exists.", "name_taken")
    now = timezone.now()
    try:
        with transaction.atomic():
            actor, actor_permissions = lock_actor(actor)  # step 1
            _require(actor_permissions, "roles.manage")
            _check_grantable(actor_permissions, wanted)
            require_session(actor, request)  # step 3
            if dangerous:  # putting a dangerous permission into a role is a grant (rule 3): fresh step-up
                accounts.require_step_up(_session(request), DANGEROUS_GRANT_PURPOSE)
            role = Role.objects.create(name=name, description=description or "")
            # A new role has no holders: its permissions are effective at once; the delay applies when it is assigned.
            RolePermission.objects.bulk_create(
                RolePermission(
                    role=role,
                    permission=key,
                    dangerous=catalog.get(key).dangerous,
                    scope=scope,
                    added_by=actor,
                    added_at=now,
                    effective_at=now,
                    effective_recorded_at=now,
                )
                for key, scope in sorted(wanted.items())
            )
            _record(
                "roles.created",
                request,
                actor,
                target_type="role",
                target_id=role.pk,
                details={"permissions_after": _keys(wanted)},  # no free text: the role is the target
            )
    except IntegrityError as exc:
        raise Conflict("A role with this name exists.", "name_taken") from exc
    return role


@audit.refusals("roles.updated", target_type="role", target_arg="role")
def update_role(
    actor,
    role: Role,
    *,
    name: str | None = None,
    description: str | None = None,
    permissions: dict[str, str] | None = None,
    immediate: bool = False,
    reason: str = "",
    version: int | None,
    request=None,
) -> Role:
    if role.is_system:
        raise Forbidden("The Owner role cannot be edited.", "owner_role_locked")
    new_name = _clean_name(name) if name is not None else None
    if new_name is not None and _name_taken(new_name, exclude=role):
        raise Conflict("A role with this name exists.", "name_taken")
    wanted = _clean_permissions(permissions) if permissions is not None else None
    try:
        with transaction.atomic(), audit.batch():  # the events are appended last (the head lock is the last lock)
            # Step 1: the actor's row AND every holder's (a removal may revoke their sessions and trusted devices, which
            # takes their account rows: taken here, before the Role rows, never after them).
            holder_ids = {user.pk for user in _holders(role)}
            actor, _ = lock_actor(actor, others=holder_ids)
            # Different roles can supply the same key to the same holder. Serialize role edits so two removals
            # cannot each see the other's uncommitted grant and both skip revocation (step 2).
            # guard: unscoped-ok: the permanent system role coordinates edits across overlapping roles
            Role.objects.select_for_update(no_key=True).get(is_system=True)
            role = Role.objects.select_for_update().get(pk=role.pk)  # guard: unscoped-ok: found through for_user
            # Only now, after the role-edit lock: an edit that committed while this one waited (a grant removed
            # from a role the actor holds) is part of the permissions every check below uses.
            actor_permissions = effective_permissions(actor)
            _require(actor_permissions, "roles.manage")
            if role.pk in _role_ids(actor):
                raise Forbidden("You cannot edit a role you hold.", "own_role")
            now = timezone.now()
            # guard: unscoped-ok: rows of the role being edited, under its lock
            rows = {row.permission: row for row in RolePermission.objects.select_for_update().filter(role=role)}
            current = {key: scope for key, row in rows.items() if (scope := _stored_scope(row)) is not None}
            _check_grantable(actor_permissions, current)  # you cannot strip what you could not grant
            wanted = current if wanted is None else wanted
            _check_grantable(actor_permissions, wanted)
            _check_version(version, role.version)  # after every authorization check, before any other
            if wanted.keys() & (rows.keys() - current.keys()):
                raise Invalid("Remove an obsolete grant before granting it again.", "remove_then_add")
            added = {k: s for k, s in wanted.items() if k not in rows}
            removed = {k: row.scope for k, row in rows.items() if permissions is not None and k not in wanted}
            changed = {
                k: s for k, s in wanted.items() if permissions is not None and k in current and rows[k].scope != s
            }
            widened_dangerous = sorted(k for k, s in changed.items() if s == ALL and catalog.get(k).dangerous)
            if widened_dangerous:
                raise Invalid(
                    "To widen a dangerous permission, remove it and add it again: the new grant waits 24 h. "
                    f"({', '.join(widened_dangerous)})",
                    "remove_then_add",
                )
            dangerous_added = sorted(k for k in added if catalog.get(k).dangerous)
            holders = _holders(role)
            if {user.pk for user in holders} - holder_ids:  # assigned while this edit waited: its row is not locked
                raise Conflict("Someone was given this role meanwhile. Reload and try again.", "holders_changed")
            before = {user.pk: permissions_of(user, now=now) for user in holders}
            # A holder gains a key only if no other role of theirs already gives it at that scope (rule 6, net gain):
            # only those keys wait 24 h and are announced.
            gained_keys = sorted(
                {k for user in holders for k in dangerous_added if not catalog.covers(before[user.pk].get(k), added[k])}
            )
            gainers = sum(
                1 for user in holders if any(not catalog.covers(before[user.pk].get(k), added[k]) for k in gained_keys)
            )
            _check_immediate(actor, immediate, reason, gained_keys)
            require_session(actor, request, *(user.pk for user in holders))  # step 3: holders' sessions may go
            if dangerous_added:  # putting a dangerous permission into a role is a grant: fresh step-up (as built)
                accounts.require_step_up(_session(request), DANGEROUS_GRANT_PURPOSE)
            delayed_until = now if immediate else now + grant_delay()

            name_before, description_before = role.name, role.description
            if new_name is not None:
                role.name = new_name
            if description is not None:
                role.description = description
            renamed = (role.name, role.description) != (name_before, description_before)
            if renamed:
                role.save(update_fields=["name", "description", "updated_at"])
            # guard: unscoped-ok: assignments of the locked role for a per-holder delay
            holder_rows = dict(UserRole.objects.filter(role=role).values_list("user_id", "pk")) if gained_keys else {}
            for key, scope in sorted(added.items()):
                effective_at = delayed_until if key in gained_keys else now
                RolePermission.objects.create(
                    role=role,
                    permission=key,
                    dangerous=catalog.get(key).dangerous,
                    scope=scope,
                    added_by=actor,
                    added_at=now,
                    effective_at=effective_at,
                    retained_holder_scopes={
                        str(assignment_id): before[user_id][key]
                        for user_id, assignment_id in holder_rows.items()
                        if effective_at > now and key in before[user_id]
                    },
                    effective_recorded_at=None if effective_at > now else now,
                )
            for key, scope in sorted(changed.items()):
                # guard: unscoped-ok: update the locked grant after validating its new scope
                RolePermission.objects.filter(pk=rows[key].pk).update(scope=scope, dangerous=catalog.get(key).dangerous)
            for key in sorted(removed):
                rows[key].delete()
            if renamed or added or changed or removed:  # a no-op edit keeps its version, and records nothing
                role.version += 1
                role.save(update_fields=["version", "updated_at"])
                _record(
                    "roles.updated",
                    request,
                    actor,
                    target_type="role",
                    target_id=role.pk,
                    details={
                        "renamed": name_before != role.name,
                        "description_changed": description_before != role.description,
                        "permissions_before": _keys(current),
                        "permissions_after": _keys(wanted),
                    },
                )
            if gained_keys:  # rule 6: a dangerous grant and its wait (or an Owner's immediate grant)
                _record(
                    "grants.dangerous_wait_started",
                    request,
                    actor,
                    target_type="role",
                    target_id=role.pk,
                    details={
                        "permissions": gained_keys,
                        "effective_at": delayed_until,
                        "immediate": immediate,
                        "reason_given": bool(immediate and reason),  # the text goes to the Owners' notice, not the log
                        "via_role": str(role.pk),
                    },
                )
            _revoke_if_lost(holders, before, request)
            if gained_keys:  # rule 6: all Owners are told when a holder's effective set will gain a dangerous key
                keys, what = list(gained_keys), f"added to the role {role.name} ({gainers} holder(s) gain it)"
                transaction.on_commit(
                    lambda: _announce_dangerous(actor, what, keys, delayed_until, immediate=immediate, reason=reason)
                )
    except IntegrityError as exc:
        raise Conflict("A role with this name exists.", "name_taken") from exc
    return role


@audit.refusals("roles.deleted", target_type="role", target_arg="role")
def delete_role(actor, role: Role, *, request=None) -> None:
    if role.is_system:
        raise Forbidden("The Owner role cannot be deleted.", "owner_role_locked")
    _require(effective_permissions(actor), "roles.manage")  # an early answer; decided again under the lock
    with transaction.atomic():
        actor, actor_permissions = lock_actor(actor)  # step 1
        _require(actor_permissions, "roles.manage")
        if role.pk in _role_ids(actor):
            raise Forbidden("You cannot delete a role you hold.", "own_role")
        role = Role.objects.select_for_update().get(pk=role.pk)  # guard: unscoped-ok: found through for_user
        current = role_permissions(role)
        _check_grantable(actor_permissions, {k: s for k, s in current.items() if catalog.exists(k)})
        count = holders_count(role)
        if count:
            raise Conflict(f"{count} user(s) hold this role: take it from them first.", "role_in_use")
        require_session(actor, request)  # step 3
        role_id = role.pk
        role.delete()
        _record(
            "roles.deleted",
            request,
            actor,
            target_type="role",
            target_id=role_id,
            details={"permissions_before": _keys(current)},
        )


# --- assignments ------------------------------------------------------------------------------------------------------
#
# The global lock order (DEVELOPMENT.md, "Lock order"; accounts.services), the same in every path that takes more
# than one lock, so two of them never wait on each other in a cycle:
#   1. StaffUser rows: the actor's and every target's, by ascending id (lock_actor / accounts.locked_account); a new
#      invitation inserts its own row;
#   2. rbac rows: UserRole rows (the Owner role's rows on host paths, then the target's own, by pk), then Role rows
#      (by pk). update_role locks the permanent Owner Role first to serialize shared-role edits, then the edited Role;
#   3. UserSession rows by ascending id: the actor's and the targets' (require_session), before any session write;
#   4. credential rows: AccountLink, then RecoveryCode, then LoginLock, each by ascending id.
# The statements that touch a link or a session without the account lock are single autocommit updates (an attempt
# reservation, a session's last-seen time, a step-up proof) and hold their row lock only for that statement.


def _gained_dangerous(before: dict[str, str], roles: Iterable[Role]) -> dict[str, list[str]]:
    """For each role (by pk): the dangerous permissions it would add to an effective set ``before`` (a key not held,
    or held only at a narrower scope). Only these trigger the step-up, the delay and the notices (rule 6)."""
    gained = {}
    for role in roles:
        keys = sorted(
            key
            for key, scope in role_permissions(role).items()
            if catalog.exists(key) and catalog.get(key).dangerous and not catalog.covers(before.get(key), scope)
        )
        if keys:
            gained[role.pk] = keys
    return gained


@audit.refusals("users.roles_set", target_type="staff_user", target_arg="target")
def set_roles(
    actor,
    target: StaffUser,
    roles: Iterable[Role],
    *,
    immediate: bool = False,
    reason: str = "",
    version: int | None,
    request=None,
) -> list[UserRole]:
    """Gives ``target`` exactly ``roles`` (any number; an empty list removes them all). The difference with what they
    hold now is applied in one transaction, with one audit event (the role ids and permissions before and after)."""
    if target.pk == actor.pk:
        raise Forbidden("You cannot change your own roles.", "own_role")
    wanted = {role.pk: role for role in roles}
    if any(role.is_system for role in wanted.values()):
        raise Forbidden("The Owner role is given only on the host.", "owner_role_locked")
    with transaction.atomic(), audit.batch():  # the events are appended last (the head lock is the last lock)
        actor, actor_permissions = lock_actor(actor, others=[target.pk])  # step 1: both rows, ascending id
        try:  # read under the lock: a deactivation that committed first is seen here
            target = accounts.locked_account(target.pk, accounts.ACTIVE, accounts.INVITED)
        except accounts.AccountStateError as exc:
            raise Conflict("This user is deactivated: re-invite them to give them roles.", "user_inactive") from exc
        if immediate and target.activated_at is None:
            raise Invalid("An invited user's dangerous permissions wait from activation.", "not_activated")
        # guard: unscoped-ok: assignments of the locked target
        target_rows = UserRole.objects.select_for_update(of=("self",)).select_related("role")
        current = {row.role_id: row for row in target_rows.filter(user=target).order_by("pk")}
        if any(row.role.is_system for row in current.values()):
            raise Forbidden("An Owner's roles are changed only on the host.", "owner_role_locked")
        added_ids, removed_ids = set(wanted) - set(current), set(current) - set(wanted)
        # guard: unscoped-ok: the roles being given or taken, found through for_user by the caller
        changed_roles = Role.objects.select_for_update().filter(pk__in=set(current) | set(wanted)).order_by("pk")
        locked = {role.pk: role for role in changed_roles}
        if set(locked) != set(current) | set(wanted):
            raise Invalid("A role was deleted or changed meanwhile; reload and try again.", "role_changed")
        _require(actor_permissions, "users.manage")
        check_can_act_on(actor, target, actor_permissions=actor_permissions)
        for role_id in sorted(added_ids | removed_ids):  # you give or take only roles you could have built yourself
            _check_grantable(actor_permissions, role_permissions(locked[role_id]))
        _check_version(version, target.roles_version)  # after every authorization check, before any other
        if not added_ids and not removed_ids:  # a no-op keeps its version
            return list(current.values())
        now = timezone.now()
        before = permissions_of(target, now=now)
        gained = _gained_dangerous(before, (locked[pk] for pk in sorted(added_ids)))
        gained_keys = sorted({key for keys in gained.values() for key in keys})
        _check_immediate(actor, immediate, reason, gained_keys)
        require_session(actor, request, target.pk)  # step 3: the target's sessions may be revoked below
        if gained_keys:  # checked last: a refused request does not spend the proof
            accounts.require_step_up(_session(request), DANGEROUS_GRANT_PURPOSE)
        delayed_until = now if immediate else now + grant_delay()

        for role_id in sorted(removed_ids):
            current[role_id].delete()
        created = []
        for role_id in sorted(added_ids):
            effective_at = delayed_until if role_id in gained else now
            retained = {}
            # guard: unscoped-ok: permission rows of a locked role being assigned
            for row in RolePermission.objects.filter(role_id=role_id, permission__in=before):
                if max(effective_at, row.effective_at) > now and catalog.get(row.permission).dangerous:
                    retained[str(row.pk)] = before[row.permission]
            created.append(
                UserRole.objects.create(  # guard: unscoped-ok: an assignment of the locked target
                    user=target,
                    role=locked[role_id],
                    retained_scopes=retained,
                    assigned_by=actor,
                    assigned_at=now,
                    effective_at=effective_at,
                    effective_recorded_at=None if effective_at > now else now,
                )
            )
        _record(
            "users.roles_set",
            request,
            actor,
            target_type="staff_user",
            target_id=target.pk,
            details={
                "roles_before": sorted(str(pk) for pk in current),
                "roles_after": sorted(str(pk) for pk in wanted),
                "permissions_before": _keys(before),
                "permissions_after": _keys(permissions_of(target, now=now)),
                "dangerous_gained": gained_keys,
            },
        )
        if gained_keys:
            _record(
                "grants.dangerous_wait_started",
                request,
                actor,
                target_type="staff_user",
                target_id=target.pk,
                details={
                    "permissions": gained_keys,
                    "effective_at": delayed_until,
                    "immediate": immediate,
                    "reason_given": bool(immediate and reason),  # the text goes to the Owners' notice, not the log
                },
            )
        _bump_roles_version(target)
        _revoke_if_lost([target], {target.pk: before}, request)  # only if the effective set lost a dangerous key
        if gained_keys:
            names = ", ".join(locked[pk].name for pk in sorted(gained))
            what = f"gave {target.email} the role(s) {names}"
            transaction.on_commit(
                lambda: _announce_dangerous(actor, what, gained_keys, delayed_until, immediate=immediate, reason=reason)
            )
    return [*(row for pk, row in current.items() if pk not in removed_ids), *created]


def role_dangerous(role: Role) -> list[str]:
    """The dangerous permissions a role holds (stored and still valid against the catalog)."""
    return sorted(key for key in role_permissions(role) if catalog.get(key).dangerous)


def start_waits_on_activation(user: StaffUser, now: datetime) -> dict:
    """Called by accounts.confirm_enrolment when an invited account is activated, under its account row lock (lock
    order step 1): every assignment's dangerous permissions start their GRANT_DELAY_HOURS wait now, whatever was set
    at invitation time (rule 6: the wait runs from activation). Nothing is retained: before activation the account
    held nothing. Locks the account's UserRole rows (step 2)."""
    # guard: unscoped-ok: assignments of the account row locked by the caller
    rows = UserRole.objects.select_for_update(of=("self",)).select_related("role").filter(user=user).order_by("pk")
    dangerous: set[str] = set()
    delayed_until = now + grant_delay()
    for row in rows:
        keys = role_dangerous(row.role) if not row.role.is_system else []
        dangerous.update(keys)
        effective_at = delayed_until if keys else now
        # guard: unscoped-ok: a write on a locked assignment of the account being activated
        UserRole.objects.filter(pk=row.pk).update(
            effective_at=effective_at,
            retained_scopes={},
            effective_recorded_at=None if keys else now,
        )
    return {
        "dangerous": sorted(dangerous),
        "dangerous_effective_at": delayed_until.isoformat() if dangerous else None,
    }


# --- the Owner role, host side only -----------------------------------------------------------------------------------
#
# The Owner role is exclusive: whoever holds it holds no other role. Only these functions (create_owner, make_owner,
# remove_owner, all host commands) add or remove it; set_roles and every API route refuse it in both directions.


def _lock_owner_rows(owner: Role) -> list[UserRole]:
    # guard: unscoped-ok: host-side command, locks every Owner row (lock order step 2)
    return list(UserRole.objects.select_for_update().filter(role_id=owner.pk).order_by("pk"))


def _active_user_ids(user_ids: Iterable) -> set:
    # guard: unscoped-ok: host-side command, which of these users are active
    return set(StaffUser.objects.filter(pk__in=list(user_ids), is_active=True).values_list("pk", flat=True))


def _give_owner_role(user: StaffUser, owner: Role, now: datetime) -> None:
    UserRole.objects.create(  # guard: unscoped-ok: host-side command, no request user
        user=user, role=owner, assigned_by=None, assigned_at=now, effective_at=now, effective_recorded_at=now
    )


def make_owner_on_host(user: StaffUser) -> None:
    """``create_owner``: the new user (no roles yet) holds the Owner role, effective at once."""
    with transaction.atomic():
        user = StaffUser.objects.select_for_update().get(pk=user.pk)  # guard: unscoped-ok: host-side command
        owner = owner_role()
        _lock_owner_rows(owner)
        if UserRole.objects.filter(user=user).exists():  # guard: unscoped-ok: host-side command
            raise HostError("a new Owner must not hold another role")
        _give_owner_role(user, owner, timezone.now())
        _bump_roles_version(user)  # recorded by the caller (accounts.create_owner: host.create_owner)


def promote_owner_on_host(user: StaffUser) -> list[str]:
    """``make_owner``: an existing, active staff user with an enrolled authenticator becomes an Owner. Their roles are
    replaced by the Owner role (exclusive), effective at once: the host is the trust anchor (SECURITY §5.3). Returns
    the names of the roles replaced. All Owners are told after the commit."""
    with transaction.atomic():
        user = StaffUser.objects.select_for_update().get(pk=user.pk)  # guard: unscoped-ok: host-side command
        owner = owner_role()
        owner_rows = _lock_owner_rows(owner)  # lock 2
        if not user.is_active:
            raise HostError("this user is not active")
        if not user.has_totp:
            raise HostError("this user has not enrolled an authenticator (TOTP) yet")
        if any(row.user_id == user.pk for row in owner_rows):
            raise HostError("this user is already an Owner")
        rows = list(
            # guard: unscoped-ok: the host command locks the promoted user's assignments
            UserRole.objects.select_for_update(of=("self",)).select_related("role").filter(user=user).order_by("pk")
        )
        replaced = [row.role.name for row in rows]
        replaced_ids = sorted(str(row.role_id) for row in rows)
        now = timezone.now()
        for row in rows:
            row.delete()
        _give_owner_role(user, owner, now)
        _bump_roles_version(user)
        _record(
            "host.make_owner",
            None,
            None,
            target_type="staff_user",
            target_id=user.pk,
            details={"roles_before": replaced_ids},
        )
        email = user.email

        def tell():
            accounts.alert_telegram("critical", f"{email} was made an Owner on the host")
            accounts.notify_owners(
                f"{email} is now an Owner",
                "Changed on the host with make_owner.",
                ar=Ar(f"مالك نظام جديد: {email}", "اتغير من على السيرفر بأمر make_owner."),
            )

        transaction.on_commit(tell)
    return replaced


def remove_owner_on_host(user: StaffUser, new_role: Role | None) -> None:
    """``remove_owner``: moves an Owner to ``new_role`` (or to no role). The Owner rows are locked first, so two
    concurrent removals cannot both see "another Owner remains" and leave none (rule 5)."""
    if new_role is not None and new_role.is_system:
        raise HostError("the new role must not be the Owner role")
    with transaction.atomic(), audit.batch():
        user = StaffUser.objects.select_for_update().get(pk=user.pk)  # guard: unscoped-ok: host-side command
        owner = owner_role()
        locked = _lock_owner_rows(owner)  # lock 2
        active_ids = _active_user_ids(row.user_id for row in locked)
        mine = next((row for row in locked if row.user_id == user.pk), None)
        if mine is None or user.pk not in active_ids:
            raise HostError("this user is not an active Owner")
        if not active_ids - {user.pk}:
            raise HostError("the last active Owner cannot be removed")
        before = {user.pk: effective_permissions(user)}
        now = timezone.now()
        mine.delete()
        if new_role is not None:
            UserRole.objects.create(  # guard: unscoped-ok: host-side command
                user=user, role=new_role, assigned_by=None, assigned_at=now, effective_at=now, effective_recorded_at=now
            )
        _bump_roles_version(user)
        _revoke_if_lost([user], before, None)
        _record(
            "host.remove_owner",
            None,
            None,
            target_type="staff_user",
            target_id=user.pk,
            details={"role_after": str(new_role.pk) if new_role else None},
        )
    accounts.alert_telegram("critical", f"Owner {user.email} was moved to another role on the host")
    accounts.notify_owners(
        f"{user.email} is no longer an Owner",
        "Changed on the host with remove_owner.",
        ar=Ar(f"مبقاش مالك نظام: {user.email}", "اتغير من على السيرفر بأمر remove_owner."),
    )


# --- beat -------------------------------------------------------------------------------------------------------------


def record_effective_grants(now: datetime | None = None) -> int:
    """``grant.became_effective`` once for every delayed grant whose delay has ended (rule 7)."""
    now = now or timezone.now()
    count = 0
    # guard: unscoped-ok: system task, nothing is shown to a user
    for row in RolePermission.objects.filter(effective_recorded_at__isnull=True, effective_at__lte=now):
        with transaction.atomic():  # the claim and its event commit together
            # guard: unscoped-ok: claims the row once, even if two beat runs overlap
            claimed = RolePermission.objects.filter(pk=row.pk, effective_recorded_at__isnull=True).update(
                effective_recorded_at=now
            )
            if claimed:
                audit.record(
                    "grants.became_effective",
                    actor=audit.SYSTEM,
                    target_type="role",
                    target_id=row.role_id,
                    details={"permission": f"{row.permission}:{row.scope}", "effective_at": row.effective_at},
                )
        count += claimed
    # An invited account's waits have not started (start_waits_on_activation sets them at activation).
    # guard: unscoped-ok: system task, nothing is shown to a user
    for row in UserRole.objects.filter(
        effective_recorded_at__isnull=True, effective_at__lte=now, user__activated_at__isnull=False
    ):
        with transaction.atomic():  # the claim and its event commit together
            # guard: unscoped-ok: claims the row once, even if two beat runs overlap
            claimed = UserRole.objects.filter(pk=row.pk, effective_recorded_at__isnull=True).update(
                effective_recorded_at=now
            )
            if claimed:
                audit.record(
                    "grants.became_effective",
                    actor=audit.SYSTEM,
                    target_type="staff_user",
                    target_id=row.user_id,
                    details={"role": str(row.role_id), "effective_at": row.effective_at},
                )
        count += claimed
    return count
