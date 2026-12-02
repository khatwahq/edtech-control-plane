"""Roles, grants and the rules around them (SECURITY_AND_PERMISSIONS.md §6.1, decision 8).

Other apps use rbac only through this module and ``rbac.models``.

- **Effective permissions** of a user: the ``RolePermission`` rows of their one role whose ``effective_at`` has passed;
  a dangerous one also needs the assignment's ``effective_at`` to have passed and no suspension
  (``StaffUser.dangerous_suspended_until``). The Owner role holds every catalog permission at its widest scope.
- **No escalation** (rule 3): you put a permission into a role, or give a role to a user, only if you hold it at the
  same or a wider scope. Editing or deleting a role also needs every permission it holds now (you cannot strip what you
  could not grant).
- **Not your own role** (rule 4): nobody edits the role they hold or changes their own assignment.
- **Acting on users** (rule 9): you change a user's role only if their permissions, pending ones included, are a subset
  of your effective ones.
- **Owner** (rule 5): the system role; never edited, deleted, assigned or removed through the API. The host commands
  assign it (``create_owner``) and move an Owner to another role (``remove_owner``); at least one active Owner always
  remains (checked under row locks).
- **Dangerous grants** (rule 6): a fresh step-up; effective after ``GRANT_DELAY_HOURS`` (24 h), whether the permission
  reaches the user by an assignment or by being added to their existing role; all Owners are notified. An Owner can make
  it immediate with a written reason (audited, critical Telegram alert). Removing is immediate and revokes the sessions
  of every user who loses a dangerous permission (SECURITY §5.1).
- **Audit** (rule 7): every change goes through ``audit.record()``.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models.functions import Lower
from django.utils import timezone

from accounts import services as accounts
from accounts.models import StaffUser
from audit import services as audit
from core.querysets import ALL, OWN

from . import catalog
from .exceptions import Conflict, Forbidden, HostError, Invalid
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


def assignment_of(user) -> UserRole | None:
    if user is None or getattr(user, "pk", None) is None:
        return None
    # guard: unscoped-ok: the permission check itself reads the user's own assignment
    return UserRole.objects.select_related("role").filter(user_id=user.pk).first()


def _grants(assignment: UserRole | None) -> list[Grant]:
    if assignment is None:
        return []
    if assignment.role.is_system:
        return [Grant(p.key, p.widest, p.dangerous, assignment.effective_at) for p in catalog.permissions()]
    grants = []
    # guard: unscoped-ok: the permission check itself reads the rows of the user's own role
    for row in RolePermission.objects.filter(role_id=assignment.role_id):
        if not catalog.exists(row.permission):  # a key removed from the code grants nothing
            continue
        permission = catalog.get(row.permission)
        effective_at = row.effective_at
        if permission.dangerous:
            effective_at = max(effective_at, assignment.effective_at)
        grants.append(Grant(row.permission, row.scope, permission.dangerous, effective_at))
    return grants


def _is_suspended(user, now: datetime) -> bool:
    until = getattr(user, "dangerous_suspended_until", None)
    return until is not None and until > now


def _usable(user) -> bool:
    return bool(user is not None and getattr(user, "is_authenticated", False) and getattr(user, "is_active", False))


def effective_permissions(user, *, now: datetime | None = None) -> dict[str, str]:
    """``{key: scope}`` the user holds right now."""
    if not _usable(user):
        return {}
    now = now or timezone.now()
    suspended = _is_suspended(user, now)
    grants = _grants(assignment_of(user))
    return {g.key: g.scope for g in grants if g.effective_at <= now and not (g.dangerous and suspended)}


def pending_permissions(user, *, now: datetime | None = None) -> list[dict]:
    """Permissions of the user's role that are not effective yet (grant delay) or suspended, with when they start."""
    if not _usable(user):
        return []
    now = now or timezone.now()
    suspended_until = user.dangerous_suspended_until if _is_suspended(user, now) else None
    pending = []
    for g in _grants(assignment_of(user)):
        starts = g.effective_at
        if g.dangerous and suspended_until is not None:
            starts = max(starts, suspended_until)
        if starts > now:
            pending.append({"key": g.key, "scope": g.scope, "effective_at": starts})
    return sorted(pending, key=lambda item: item["key"])


def held_permissions(user) -> dict[str, str]:
    """Everything the user's role gives, pending and suspended included (rule 9: the target side)."""
    return {g.key: g.scope for g in _grants(assignment_of(user))}


def scope_of(user, key: str) -> str | None:
    """The scope (``all``/``own``) at which the user holds ``key`` now, or None. Unknown keys are a programming error.
    This is the resolver behind ``Model.objects.for_user(user, key)``."""
    catalog.get(key)
    return effective_permissions(user).get(key)


def has_permission(user, key: str, scope: str = OWN) -> bool:
    catalog.get(key)
    return catalog.covers(effective_permissions(user).get(key), scope)


def role_of(user) -> Role | None:
    assignment = assignment_of(user)
    return assignment.role if assignment is not None else None


def is_owner(user) -> bool:
    if user is None or not getattr(user, "is_active", False):
        return False
    assignment = assignment_of(user)
    return assignment is not None and assignment.role.is_system


def owner_role() -> Role:
    return Role.objects.get(is_system=True)  # guard: unscoped-ok: the one system role, created by a migration


def active_owners():
    # guard: unscoped-ok: system check over the Owner role (host commands, the last-Owner rule)
    return StaffUser.objects.filter(is_active=True, rbac_role__role__is_system=True)


def active_owner_exists() -> bool:
    return active_owners().exists()


def role_permissions(role: Role) -> dict[str, str]:
    if role.is_system:
        return {p.key: p.widest for p in catalog.permissions()}
    # guard: unscoped-ok: rows of a role the caller already found through for_user
    return {row.permission: row.scope for row in RolePermission.objects.filter(role=role)}


def role_grants(role: Role) -> list[dict]:
    """The role's permissions with their state, for the API (Owner: the whole catalog, effective)."""
    if role.is_system:
        return [
            {"key": p.key, "scope": p.widest, "effective_at": None, "added_at": None} for p in catalog.permissions()
        ]
    # guard: unscoped-ok: rows of a role the caller already found through for_user
    rows = RolePermission.objects.filter(role=role).order_by("permission")
    return [
        {"key": r.permission, "scope": r.scope, "effective_at": r.effective_at, "added_at": r.added_at} for r in rows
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
    if is_owner(target) and not is_owner(actor):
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


def _record(action: str, request, actor, **fields) -> None:
    context = accounts.audit_context(request)
    context.update(fields)
    if actor is None:
        context.setdefault("actor_type", "host")
    else:
        context.setdefault("actor_id", actor.pk)
    audit.record(action, **context)


def _revoke_if_lost(users: Iterable[StaffUser], before: dict, request) -> list[StaffUser]:
    """Revokes every session of each user who held a dangerous permission (at a scope) before and no longer holds it
    effective now (SECURITY §5.1: removal of a dangerous permission)."""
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
            revoked.append(user)
    return revoked


def _holders(role: Role) -> list[StaffUser]:
    # guard: unscoped-ok: holders of a role being changed, to revoke sessions and notify; nothing is shown
    return list(StaffUser.objects.filter(rbac_role__role=role))


def _announce_dangerous(
    actor, what: str, keys: list[str], effective_at: datetime, *, immediate: bool, reason: str
) -> None:
    when = "now (made immediate by an Owner)" if immediate else effective_at.isoformat()
    body = f"{actor.email} {what}: {', '.join(keys)}. Effective: {when}."
    if immediate:
        body += f" Reason: {reason}"
    accounts.notify_owners(f"Dangerous permission granted: {', '.join(keys)}", body)
    if immediate:
        accounts.alert_telegram("critical", f"Dangerous grant made immediate by {actor.email}: {', '.join(keys)}")


# --- roles ------------------------------------------------------------------------------------------------------------


def create_role(actor, *, name: str, description: str = "", permissions: dict[str, str], request=None) -> Role:
    actor_permissions = effective_permissions(actor)
    _require(actor_permissions, "roles.manage")
    name = _clean_name(name)
    wanted = _clean_permissions(permissions)
    _check_grantable(actor_permissions, wanted)
    dangerous = sorted(key for key in wanted if catalog.get(key).dangerous)
    if _name_taken(name):
        raise Conflict("A role with this name exists.", "name_taken")
    now = timezone.now()
    try:
        with transaction.atomic():
            if dangerous:  # putting a dangerous permission into a role is a grant (rule 3): fresh step-up
                accounts.require_step_up(_session(request), DANGEROUS_GRANT_PURPOSE)
            role = Role.objects.create(name=name, description=description or "")
            # A new role has no holders: its permissions are effective at once; the delay applies when it is assigned.
            RolePermission.objects.bulk_create(
                RolePermission(
                    role=role,
                    permission=key,
                    scope=scope,
                    added_by=actor,
                    added_at=now,
                    effective_at=now,
                    effective_recorded_at=now,
                )
                for key, scope in sorted(wanted.items())
            )
            _record(
                "role.created",
                request,
                actor,
                target_type="role",
                target_id=role.pk,
                changes={"name": name, "description": role.description, "permissions": wanted},
            )
            for key, scope in sorted(wanted.items()):
                _record(
                    "role.permission_added",
                    request,
                    actor,
                    target_type="role",
                    target_id=role.pk,
                    changes={
                        "permission": key,
                        "scope": scope,
                        "added_by": str(actor.pk),
                        "effective_at": now.isoformat(),
                    },
                )
    except IntegrityError as exc:
        raise Conflict("A role with this name exists.", "name_taken") from exc
    return role


def update_role(
    actor,
    role: Role,
    *,
    name: str | None = None,
    description: str | None = None,
    permissions: dict[str, str] | None = None,
    immediate: bool = False,
    reason: str = "",
    request=None,
) -> Role:
    if role.is_system:
        raise Forbidden("The Owner role cannot be edited.", "owner_role_locked")
    actor_permissions = effective_permissions(actor)
    _require(actor_permissions, "roles.manage")
    if role_of(actor) is not None and role_of(actor).pk == role.pk:
        raise Forbidden("You cannot edit a role you hold.", "own_role")
    new_name = _clean_name(name) if name is not None else None
    if new_name is not None and _name_taken(new_name, exclude=role):
        raise Conflict("A role with this name exists.", "name_taken")
    wanted = _clean_permissions(permissions) if permissions is not None else None
    now = timezone.now()
    try:
        with transaction.atomic():
            role = Role.objects.select_for_update().get(pk=role.pk)  # guard: unscoped-ok: found through for_user
            # guard: unscoped-ok: rows of the role being edited, under its lock
            rows = {row.permission: row for row in RolePermission.objects.select_for_update().filter(role=role)}
            current = {key: row.scope for key, row in rows.items() if catalog.exists(key)}
            _check_grantable(actor_permissions, current)  # you cannot strip what you could not grant
            wanted = current if wanted is None else wanted
            _check_grantable(actor_permissions, wanted)
            added = {k: s for k, s in wanted.items() if k not in rows}
            removed = {k: row.scope for k, row in rows.items() if k not in wanted}
            changed = {k: s for k, s in wanted.items() if k in rows and rows[k].scope != s}
            widened_dangerous = sorted(k for k, s in changed.items() if s == ALL and catalog.get(k).dangerous)
            if widened_dangerous:
                raise Invalid(
                    "To widen a dangerous permission, remove it and add it again: the new grant waits 24 h. "
                    f"({', '.join(widened_dangerous)})",
                    "remove_then_add",
                )
            dangerous_added = sorted(k for k in added if catalog.get(k).dangerous)
            _check_immediate(actor, immediate, reason, dangerous_added)
            holders = _holders(role)
            before = {user.pk: effective_permissions(user, now=now) for user in holders}
            if dangerous_added:
                accounts.require_step_up(_session(request), DANGEROUS_GRANT_PURPOSE)
            delayed_until = now if immediate else now + grant_delay()

            name_before, description_before = role.name, role.description
            if new_name is not None:
                role.name = new_name
            if description is not None:
                role.description = description
            if (role.name, role.description) != (name_before, description_before):
                role.save(update_fields=["name", "description", "updated_at"])
                _record(
                    "role.updated",
                    request,
                    actor,
                    target_type="role",
                    target_id=role.pk,
                    changes={
                        "name": [name_before, role.name],
                        "description": [description_before, role.description],
                    },
                )
            for key, scope in sorted(added.items()):
                dangerous = catalog.get(key).dangerous
                effective_at = delayed_until if dangerous else now
                RolePermission.objects.create(
                    role=role,
                    permission=key,
                    scope=scope,
                    added_by=actor,
                    added_at=now,
                    effective_at=effective_at,
                    effective_recorded_at=None if effective_at > now else now,
                )
                _record(
                    "role.permission_added",
                    request,
                    actor,
                    target_type="role",
                    target_id=role.pk,
                    changes={
                        "permission": key,
                        "scope": scope,
                        "added_by": str(actor.pk),
                        "effective_at": effective_at.isoformat(),
                    },
                )
            for key, scope in sorted(changed.items()):
                RolePermission.objects.filter(pk=rows[key].pk).update(scope=scope)  # guard: unscoped-ok: locked row
                _record(
                    "role.permission_scope_changed",
                    request,
                    actor,
                    target_type="role",
                    target_id=role.pk,
                    changes={"permission": key, "scope": [rows[key].scope, scope]},
                )
            for key, scope in sorted(removed.items()):
                rows[key].delete()
                _record(
                    "role.permission_removed",
                    request,
                    actor,
                    target_type="role",
                    target_id=role.pk,
                    changes={"permission": key, "scope": scope},
                )
            if immediate:
                _record(
                    "grant.made_immediate",
                    request,
                    actor,
                    target_type="role",
                    target_id=role.pk,
                    reason=reason,
                    changes={"permissions": dangerous_added},
                )
            _revoke_if_lost(holders, before, request)
            if dangerous_added:  # rule 6: all Owners are told whenever a dangerous permission is added to a role
                keys, what = list(dangerous_added), f"added to the role {role.name} (held by {len(holders)})"
                transaction.on_commit(
                    lambda: _announce_dangerous(actor, what, keys, delayed_until, immediate=immediate, reason=reason)
                )
    except IntegrityError as exc:
        raise Conflict("A role with this name exists.", "name_taken") from exc
    return role


def delete_role(actor, role: Role, *, request=None) -> None:
    if role.is_system:
        raise Forbidden("The Owner role cannot be deleted.", "owner_role_locked")
    actor_permissions = effective_permissions(actor)
    _require(actor_permissions, "roles.manage")
    if role_of(actor) is not None and role_of(actor).pk == role.pk:
        raise Forbidden("You cannot delete a role you hold.", "own_role")
    with transaction.atomic():
        role = Role.objects.select_for_update().get(pk=role.pk)  # guard: unscoped-ok: found through for_user
        current = role_permissions(role)
        _check_grantable(actor_permissions, {k: s for k, s in current.items() if catalog.exists(k)})
        count = holders_count(role)
        if count:
            raise Conflict(f"{count} user(s) hold this role: give them another role first.", "role_in_use")
        _record(
            "role.deleted",
            request,
            actor,
            target_type="role",
            target_id=role.pk,
            changes={"name": role.name, "permissions": current},
        )
        role.delete()


# --- assignments ------------------------------------------------------------------------------------------------------


def assign_role(
    actor,
    target: StaffUser,
    role: Role | None,
    *,
    immediate: bool = False,
    reason: str = "",
    request=None,
) -> UserRole | None:
    """Gives ``target`` the role ``role`` (or no role, for None), replacing their current one."""
    actor_permissions = effective_permissions(actor)
    _require(actor_permissions, "users.manage")
    if target.pk == actor.pk:
        raise Forbidden("You cannot change your own role.", "own_role")
    if role is not None and role.is_system:
        raise Forbidden("The Owner role is assigned only on the host.", "owner_role_locked")
    now = timezone.now()
    with transaction.atomic():
        # Locks the user's row: two concurrent assignments for one user are serialised.
        target = StaffUser.objects.select_for_update().get(pk=target.pk)  # guard: unscoped-ok: found through for_user
        current = UserRole.objects.select_related("role").filter(user=target).first()  # guard: unscoped-ok: locked
        if current is not None and current.role.is_system:
            raise Forbidden("An Owner's role is changed only on the host.", "owner_role_locked")
        check_can_act_on(actor, target, actor_permissions=actor_permissions)
        if (current.role_id if current else None) == (role.pk if role else None):
            return current
        wanted = {k: s for k, s in role_permissions(role).items() if catalog.exists(k)} if role else {}
        _check_grantable(actor_permissions, wanted)
        dangerous = sorted(key for key in wanted if catalog.get(key).dangerous)
        _check_immediate(actor, immediate, reason, dangerous)
        before = {target.pk: effective_permissions(target, now=now)}
        if dangerous:
            accounts.require_step_up(_session(request), DANGEROUS_GRANT_PURPOSE)
        effective_at = now + grant_delay() if dangerous and not immediate else now
        if current is not None:
            _record(
                "user.role_revoked",
                request,
                actor,
                target_type="staff_user",
                target_id=target.pk,
                changes={"role": str(current.role_id), "role_name": current.role.name},
            )
        assignment = None
        if role is None:
            if current is not None:
                current.delete()
        else:
            assignment, _ = UserRole.objects.update_or_create(  # guard: unscoped-ok: the locked user's assignment
                user=target,
                defaults={
                    "role": role,
                    "granted_by": actor,
                    "granted_at": now,
                    "effective_at": effective_at,
                    "effective_recorded_at": None if effective_at > now else now,
                },
            )
            _record(
                "user.role_granted",
                request,
                actor,
                target_type="staff_user",
                target_id=target.pk,
                changes={
                    "role": str(role.pk),
                    "role_name": role.name,
                    "granted_by": str(actor.pk),
                    "effective_at": effective_at.isoformat(),
                    "dangerous": dangerous,
                },
            )
            if immediate:
                _record(
                    "grant.made_immediate",
                    request,
                    actor,
                    target_type="staff_user",
                    target_id=target.pk,
                    reason=reason,
                    changes={"role": str(role.pk), "permissions": dangerous},
                )
        _revoke_if_lost([target], before, request)
        if dangerous:
            role_name, email = role.name, target.email
            transaction.on_commit(
                lambda: _announce_dangerous(
                    actor,
                    f"gave the role {role_name} to {email}",
                    dangerous,
                    effective_at,
                    immediate=immediate,
                    reason=reason,
                )
            )
    return assignment


# --- the Owner role, host side only -----------------------------------------------------------------------------------


def make_owner_on_host(user: StaffUser) -> None:
    """``create_owner``: the new user holds the Owner role, effective at once."""
    now = timezone.now()
    UserRole.objects.update_or_create(  # guard: unscoped-ok: host-side command, no request user
        user=user,
        defaults={
            "role": owner_role(),
            "granted_by": None,
            "granted_at": now,
            "effective_at": now,
            "effective_recorded_at": now,
        },
    )
    audit.record("owner.role_granted_on_host", actor_type="host", target_type="staff_user", target_id=user.pk)


def _after_owner_lock() -> None:
    """No-op. The concurrency test replaces it to hold two transactions inside the locked section."""


def remove_owner_on_host(user: StaffUser, new_role: Role | None) -> None:
    """``remove_owner``: moves an Owner to ``new_role`` (or to no role). The Owner rows are locked first, so two
    concurrent removals cannot both see "another Owner remains" and leave none (rule 5)."""
    if new_role is not None and new_role.is_system:
        raise HostError("the new role must not be the Owner role")
    with transaction.atomic():
        owner = owner_role()
        locked = list(
            UserRole.objects.select_for_update()  # guard: unscoped-ok: host-side command, locks every Owner row
            .filter(role_id=owner.pk)
            .order_by("pk")
        )
        _after_owner_lock()
        active_ids = set(
            StaffUser.objects.filter(  # guard: unscoped-ok: host-side command
                pk__in=[row.user_id for row in locked], is_active=True
            ).values_list("pk", flat=True)
        )
        mine = next((row for row in locked if row.user_id == user.pk), None)
        if mine is None or user.pk not in active_ids:
            raise HostError("this user is not an active Owner")
        if not active_ids - {user.pk}:
            raise HostError("the last active Owner cannot be removed")
        before = {user.pk: effective_permissions(user)}
        now = timezone.now()
        if new_role is None:
            mine.delete()
        else:
            UserRole.objects.filter(pk=mine.pk).update(  # guard: unscoped-ok: the locked row
                role=new_role, granted_by=None, granted_at=now, effective_at=now, effective_recorded_at=now
            )
        audit.record(
            "owner.removed_on_host",
            actor_type="host",
            target_type="staff_user",
            target_id=user.pk,
            changes={"role": [str(owner.pk), str(new_role.pk) if new_role else None]},
        )
        _revoke_if_lost([user], before, None)
    accounts.alert_telegram("critical", f"Owner {user.email} was moved to another role on the host")
    accounts.notify_owners(f"{user.email} is no longer an Owner", "Changed on the host with remove_owner.")


# --- beat -------------------------------------------------------------------------------------------------------------


def record_effective_grants(now: datetime | None = None) -> int:
    """``grant.became_effective`` once for every delayed grant whose delay has ended (rule 7)."""
    now = now or timezone.now()
    count = 0
    # guard: unscoped-ok: system task, nothing is shown to a user
    for row in RolePermission.objects.filter(effective_recorded_at__isnull=True, effective_at__lte=now):
        # guard: unscoped-ok: claims the row once, even if two beat runs overlap
        if RolePermission.objects.filter(pk=row.pk, effective_recorded_at__isnull=True).update(
            effective_recorded_at=now
        ):
            count += 1
            audit.record(
                "grant.became_effective",
                actor_type="system",
                target_type="role",
                target_id=row.role_id,
                changes={"permission": row.permission, "scope": row.scope, "effective_at": row.effective_at},
            )
    # guard: unscoped-ok: system task, nothing is shown to a user
    for row in UserRole.objects.filter(effective_recorded_at__isnull=True, effective_at__lte=now):
        # guard: unscoped-ok: claims the row once, even if two beat runs overlap
        if UserRole.objects.filter(pk=row.pk, effective_recorded_at__isnull=True).update(effective_recorded_at=now):
            count += 1
            audit.record(
                "grant.became_effective",
                actor_type="system",
                target_type="staff_user",
                target_id=row.user_id,
                changes={"role": str(row.role_id), "effective_at": row.effective_at},
            )
    return count
