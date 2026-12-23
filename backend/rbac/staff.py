"""Staff lifecycle: invitations, resend, cancel, deactivation and re-invitation (SECURITY_AND_PERMISSIONS.md §6.1a).

There is no Invitation model. An invited person is a ``StaffUser`` that is active, not activated (``activated_at``
null), with no usable password and no TOTP. They hold their roles but nothing usable (``permissions_of``) until the
one-time enrolment link (emailed after the commit, never returned or logged) has been redeemed with their address and
a new password, and a TOTP enrolment has been confirmed; that activates the account and starts the 24 h wait of every
dangerous permission (``start_waits_on_activation``), with the Owners' notice.

Rules, the same as role assignment (``set_roles``):

- ``users.manage``, effective now, checked under the target's row lock;
- the actor holds every permission, at its scope, of every role they invite with (rule 3), and never invites with the
  Owner role (host only);
- a role with a dangerous permission needs a fresh step-up with the action's own purpose (``users.invite``,
  ``users.reinvite``); deactivation always needs ``users.deactivate``. The proof is spent last, inside the write's
  transaction, so a refused request does not spend it;
- acting on an existing account (resend, cancel, deactivate, reinvite) needs rule 9: its permissions, pending and
  suspended included, are a subset of the actor's; never one's own account; never an Owner (host commands only).

Every operation decides inside its transaction, following the global lock order (DEVELOPMENT.md, "Lock order"): the
actor's and the target's account rows by ascending id, with the actor read again there (active, its permissions
recomputed: ``services.lock_actor``) and the target's status checked there (``accounts.locked_account``); then the
target's UserRole and Role rows; then both accounts' session rows, with the request's session confirmed live
(``services.require_session``); then links, recovery codes and address locks.
"""

from __future__ import annotations

from collections.abc import Iterable

from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts import services as accounts
from accounts.models import AccountLink, StaffUser, StaffUserManager
from audit import services as audit
from core.mail_ar import Ar

from . import catalog, services
from .exceptions import Conflict, Forbidden, Invalid
from .models import Role, UserRole

INVITE_PURPOSE = "users.invite"
REINVITE_PURPOSE = "users.reinvite"
DEACTIVATE_PURPOSE = "users.deactivate"


def _record(action: str, request, actor, target: StaffUser, details: dict | None = None) -> None:
    services._record(action, request, actor, target_type="staff_user", target_id=target.pk, details=details)


def _lock_roles(role_ids: Iterable) -> dict:
    """Lock order step 3: the Role rows by pk. Refuses a role deleted meanwhile and the Owner role."""
    ids = set(role_ids)
    # guard: unscoped-ok: the roles being given or taken, found through for_user by the caller
    locked = {role.pk: role for role in Role.objects.select_for_update().filter(pk__in=ids).order_by("pk")}
    if set(locked) != ids:
        raise Invalid("A role was deleted or changed meanwhile; reload and try again.", "role_changed")
    if any(role.is_system for role in locked.values()):
        raise Forbidden("The Owner role is given only on the host.", "owner_role_locked")
    return locked


def _check_roles(actor_permissions: dict[str, str], roles: dict) -> list[str]:
    """Rule 3 for every role (under its lock); returns the dangerous permissions they bring."""
    dangerous: set[str] = set()
    for pk in sorted(roles):
        services._check_grantable(actor_permissions, services.role_permissions(roles[pk]))
        dangerous.update(services.role_dangerous(roles[pk]))
    return sorted(dangerous)


def _assign(actor, target: StaffUser, roles: dict, now) -> None:
    """The invitation's assignments. Nothing is usable before activation, which restarts every dangerous wait."""
    for pk in sorted(roles):
        dangerous = services.role_dangerous(roles[pk])
        effective_at = now + services.grant_delay() if dangerous else now
        UserRole.objects.create(  # guard: unscoped-ok: an assignment of the account row this transaction holds
            user=target,
            role=roles[pk],
            assigned_by=actor,
            assigned_at=now,
            effective_at=effective_at,
            effective_recorded_at=None if dangerous else now,
        )


def _closed(closed: dict) -> dict:
    """What ``accounts.close_account`` ended, as audit details (counts only)."""
    return {"revoked_count": closed.get("sessions_revoked", 0), "invitations_closed": closed.get("links_burnt", 0)}


def _send_after_commit(target: StaffUser, url: str, *, again: bool = False) -> None:
    """The link exists only in this closure: it is emailed after the commit and never returned, logged or audited."""
    transaction.on_commit(lambda: accounts.send_invitation(target, url, again=again))


def _actor_permissions(actor) -> dict[str, str]:
    permissions = services.effective_permissions(actor)
    services._require(permissions, "users.manage")
    return permissions


def _begin(actor, target: StaffUser, allowed: tuple[str, ...], refusals: dict) -> tuple:
    """Step 1 of an operation on an existing account: both account rows locked by ascending id, the actor read again
    (``users.manage`` effective now), the target read again with a status in ``allowed`` (otherwise the Conflict of
    ``refusals`` for its status), then the rules for acting on it with the permissions computed under the lock."""
    actor, actor_permissions = services.lock_actor(actor, others=[target.pk])
    services._require(actor_permissions, "users.manage")
    try:
        target = accounts.locked_account(target.pk, *allowed)
    except accounts.AccountStateError as exc:
        message, code = refusals[exc.status]
        raise Conflict(message, code) from exc
    _check_target(actor, target, actor_permissions)
    return actor, target, actor_permissions


_NOT_INVITED = ("This user has no open invitation.", "not_invited")


def _check_target(actor, target: StaffUser, actor_permissions: dict[str, str]) -> None:
    """Rules for acting on an existing account, read under its row lock."""
    if target.pk == actor.pk:
        raise Forbidden("You cannot do this to your own account.", "own_account")
    if services.holds_owner_role(target):
        raise Forbidden("Owners are managed only with the host commands.", "owner_host_only")
    services.check_can_act_on(actor, target, actor_permissions=actor_permissions)


# --- invite ---------------------------------------------------------------------------------------------------------


@audit.refusals("users.invited", target_type="staff_user")
def invite(actor, *, email: str, name: str, roles: Iterable[Role], request=None) -> StaffUser:
    """A new invited account holding ``roles``, and its one-time enrolment link by email after the commit. An address
    that already belongs to a staff user (whatever its state) is a 409 for the inviter, who may list every user."""
    email = StaffUserManager.normalize(email)
    role_ids = [role.pk for role in roles]
    if any(role.is_system for role in roles):
        raise Forbidden("The Owner role is given only on the host.", "owner_role_locked")
    _actor_permissions(actor)  # an early answer (no address is checked for a non-manager); decided again under the lock
    if accounts.email_taken(email):
        raise Conflict("A staff user with this email already exists.", "email_taken")
    now = timezone.now()
    with transaction.atomic(), audit.batch():
        actor, actor_permissions = services.lock_actor(actor)  # step 1: deactivated meanwhile? refused here
        services._require(actor_permissions, "users.manage")
        target = StaffUser(
            email=email,
            name=name,
            is_active=True,
            activated_at=None,
            enrolment_link_required=True,
            invited_by=actor,
            invited_at=now,
        )
        target.set_unusable_password()
        try:
            with transaction.atomic():  # a concurrent invitation of the same address waits here, then fails
                target.save(force_insert=True)
        except IntegrityError as exc:
            raise Conflict("A staff user with this email already exists.", "email_taken") from exc
        locked = _lock_roles(role_ids)  # step 2
        dangerous = _check_roles(actor_permissions, locked)
        services.require_session(actor, request)  # step 3
        if dangerous:  # checked last: a refused request does not spend the proof
            accounts.require_step_up(services._session(request), INVITE_PURPOSE)
        _assign(actor, target, locked, now)
        url = accounts.create_link(target, AccountLink.Purpose.ENROLMENT, created_by=actor)
        _record(
            "users.invited", request, actor, target, {"roles": sorted(str(pk) for pk in locked), "dangerous": dangerous}
        )
        _send_after_commit(target, url)
    return target


# --- resend and cancel (an invitation not yet activated) --------------------------------------------------------------


def _begin_invited(actor, target: StaffUser) -> tuple:
    return _begin(actor, target, (accounts.INVITED,), {accounts.ACTIVE: _NOT_INVITED, accounts.INACTIVE: _NOT_INVITED})


@audit.refusals("users.invitation_resent", target_type="staff_user", target_arg="target")
def resend(actor, target: StaffUser, *, request=None) -> None:
    """Burns the previous link (and anything made with it) and emails a new one."""
    with transaction.atomic(), audit.batch():
        actor, target, _ = _begin_invited(actor, target)  # step 1
        services.require_session(actor, request, target.pk)  # step 3
        burnt = accounts.reset_invitation(target, request)
        url = accounts.create_link(target, AccountLink.Purpose.ENROLMENT, created_by=actor)
        _record("users.invitation_resent", request, actor, target, {"invitations_closed": burnt["links_burnt"]})
        _send_after_commit(target, url, again=True)


@audit.refusals("users.invitation_cancelled", target_type="staff_user", target_arg="target")
def cancel(actor, target: StaffUser, *, request=None) -> None:
    """Burns the link and deactivates the never-activated account (as complete as a deactivation)."""
    with transaction.atomic(), audit.batch():
        actor, target, _ = _begin_invited(actor, target)  # step 1
        services.require_session(actor, request, target.pk)  # step 3
        closed = accounts.close_account(target, "invitation_cancelled", request)
        _record("users.invitation_cancelled", request, actor, target, _closed(closed))


# --- deactivate -------------------------------------------------------------------------------------------------------


@audit.refusals("users.deactivated", target_type="staff_user", target_arg="target")
def deactivate(actor, target: StaffUser, *, request=None) -> None:
    """ONE transaction: the account inactive, every session revoked, every unspent link burnt, every step-up proof
    and pending seed cleared, the recovery codes burnt (``accounts.close_account``). Every check is made under the
    account row lock, so a role change that commits first is part of the subset check, and one that comes later sees
    the account inactive and is refused. All Owners are told when the account held a dangerous permission (pending
    and suspended included)."""
    with transaction.atomic(), audit.batch():
        # step 1: the actor's and the target's rows by ascending id, so two managers deactivating each other wait on
        # the first row instead of each holding its own step-up session while revoking the other's
        actor, target, _ = _begin(
            actor,
            target,
            (accounts.ACTIVE,),
            {
                accounts.INACTIVE: ("This user is already inactive.", "user_inactive"),
                accounts.INVITED: ("This user is invited, not active: cancel the invitation instead.", "not_activated"),
            },
        )
        held = services.held_permissions(target)
        dangerous = sorted(key for key in held if catalog.get(key).dangerous)
        services.require_session(actor, request, target.pk)  # step 3: both accounts' sessions, ascending id
        accounts.require_step_up(services._session(request), DEACTIVATE_PURPOSE)  # last
        closed = accounts.close_account(target, "user_deactivated", request)
        _record("users.deactivated", request, actor, target, {**_closed(closed), "dangerous_held": dangerous})
        if dangerous:
            email, actor_email = target.email, actor.email
            transaction.on_commit(
                lambda: accounts.notify_owners(
                    "Staff account with dangerous permissions deactivated",
                    f"Account: {email}\nDeactivated by: {actor_email}\nDangerous permissions held: "
                    f"{', '.join(dangerous)}",
                    ar=Ar(
                        "حساب بصلاحيات خطيرة اتوقف",
                        f"الحساب: {email}\nأوقفه: {actor_email}\nالصلاحيات الخطيرة: {', '.join(dangerous)}",
                    ),
                )
            )


# --- reinvite (reactivation) ------------------------------------------------------------------------------------------


@audit.refusals("users.reinvited", target_type="staff_user", target_arg="target")
def reinvite(actor, target: StaffUser, *, roles: Iterable[Role], request=None) -> StaffUser:
    """A deactivated account returns to the invited state with every credential wiped (``accounts.reopen_account``),
    exactly ``roles`` (chosen under the invitation rules; the old ones are taken away, which needs rule 9 and their
    permissions) and a new link by email after the commit."""
    role_ids = [role.pk for role in roles]
    if any(role.is_system for role in roles):
        raise Forbidden("The Owner role is given only on the host.", "owner_role_locked")
    with transaction.atomic(), audit.batch():
        not_deactivated = ("This user is not deactivated.", "user_active")
        actor, target, actor_permissions = _begin(  # step 1
            actor, target, (accounts.INACTIVE,), {accounts.ACTIVE: not_deactivated, accounts.INVITED: not_deactivated}
        )
        # guard: unscoped-ok: assignments of the locked target (lock order step 2)
        current_rows = UserRole.objects.select_for_update(of=("self",)).select_related("role")
        current = {row.role_id: row for row in current_rows.filter(user=target).order_by("pk")}
        locked = _lock_roles(set(current) | set(role_ids))  # step 3
        for pk in sorted(current):  # taking a role away needs its permissions too (as set_roles)
            services._check_grantable(actor_permissions, services.role_permissions(locked[pk]))
        wanted = {pk: locked[pk] for pk in role_ids}
        dangerous = _check_roles(actor_permissions, wanted)
        services.require_session(actor, request, target.pk)  # step 3
        if dangerous:
            accounts.require_step_up(services._session(request), REINVITE_PURPOSE)  # last
        if not accounts.reopen_account(target, actor, request):
            raise Conflict("This user is not deactivated.", "user_active")
        for pk in sorted(current):
            current[pk].delete()
        now = timezone.now()
        _record(
            "users.reinvited",
            request,
            actor,
            target,
            {"roles": sorted(str(pk) for pk in wanted), "dangerous": dangerous},
        )
        _assign(actor, target, wanted, now)
        services._bump_roles_version(target)  # the role set was replaced (any open PUT of the old set is stale)
        url = accounts.create_link(target, AccountLink.Purpose.ENROLMENT, created_by=actor)
        _send_after_commit(target, url)
    return target
