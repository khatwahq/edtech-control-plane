"""Rule 11, the live approval (SECURITY_AND_PERMISSIONS.md §6.1; decision 15), as built by decision 55. Every client
behaves as ``auto``, and two choices are stricter than the design:

- ``single_holder`` is for an **Owner** only. So no non-Owner ever deploys to a live client alone, and the
  approver-removal bar is not needed to stop one.
- there is no ``single`` mode.

An eligible approver is another active, enrolled person with an effective ``deploy.approve`` and no recent link with
the requester. Everything here is read at call time: the services ask at confirm and approve, the ssh-worker again
before the run."""

from __future__ import annotations

from datetime import timedelta

from django.utils import timezone

from accounts import services as accounts
from accounts.models import StaffUser
from fleet.models import Client
from rbac import services as rbac
from rbac.models import RolePermission, UserRole

from .models import Deployment

APPROVE = "deploy.approve"
INDEPENDENCE = timedelta(days=30)  # APPROVAL_INDEPENDENCE_DAYS' default; not configurable yet
Rule = Deployment.ApprovalRule


def recent_link(approver: StaffUser, requester: StaffUser, now=None) -> bool:
    """One of them invited the other, or the requester gave the approver ``deploy.approve`` (a role assignment, or the
    permission added to a role they hold), and the latest of those times is inside the window. An invitation with no
    time at all counts as recent (fail closed)."""
    now = now or timezone.now()
    # guard: unscoped-ok: a system read of the approver's assignments, for the independence rule
    assigned = UserRole.objects.filter(user=approver)
    # guard: unscoped-ok: the deploy.approve rows of the approver's roles (the Owner role has none)
    grants = RolePermission.objects.filter(role_id__in=assigned.values("role_id"), permission=APPROVE)
    giving = assigned.filter(role_id__in=grants.values("role_id")) | assigned.filter(role__is_system=True)
    times = [row.effective_at for row in giving.filter(assigned_by=requester)]
    times += [row.effective_at for row in grants.filter(added_by=requester)]
    linked = bool(times)
    for invited, inviter in ((approver, requester), (requester, approver)):
        if invited.invited_by_id == inviter.pk:
            linked = True
            # guard: unscoped-ok: the invited person's assignments: the window starts at the later of both times
            theirs = UserRole.objects.filter(user=invited).values_list("effective_at", flat=True)
            times += [t for t in (invited.invited_at, *theirs) if t is not None]
    if not linked:
        return False
    return not times or max(times) > now - INDEPENDENCE


def eligible(approver: StaffUser | None, requester: StaffUser) -> bool:
    return (
        approver is not None
        and approver.pk != requester.pk
        and approver.is_active
        and approver.activated_at is not None
        and approver.has_totp
        and APPROVE in rbac.effective_permissions(approver)
        and not recent_link(approver, requester)
    )


def anyone_eligible(requester: StaffUser) -> bool:
    # guard: unscoped-ok: a system read of the active staff, for rule 11
    staff = StaffUser.objects.filter(is_active=True, activated_at__isnull=False).exclude(pk=requester.pk)
    return any(eligible(user, requester) for user in staff)


def needs_approval(row: Deployment) -> bool:
    """A live deploy: any deploy to a live client except a reconcile re-run (rule 11)."""
    return row.client.stage == Client.Stage.LIVE and row.kind != Deployment.Kind.RECONCILE


def refusal(row: Deployment, requester: StaffUser) -> str:
    """Why this deployment's approval does not let it run now, or "". For a live client the server's own proof
    (``server_verified``) is needed too, a reconcile re-run included."""
    if row.client.stage == Client.Stage.LIVE and not row.server_verified:
        return "server_release_unverified"
    if not needs_approval(row):
        return "" if row.approval_rule == Rule.NOT_REQUIRED else "approval_missing"
    if row.approval_rule == Rule.SECOND_PERSON:
        if row.approved_by_id is None:
            return "approval_missing"
        # guard: unscoped-ok: re-reads the approver
        approver = StaffUser.objects.filter(pk=row.approved_by_id).first()
        if not eligible(approver, requester) or not accounts.session_is_live(row.approver_session_id, approver.pk):
            return "approver_not_eligible"
        return ""
    if row.approval_rule in (Rule.SINGLE_HOLDER, Rule.OWNER_BYPASS):
        if not rbac.is_owner(requester) or not row.approval_reason:
            return "approver_required"
        if row.approval_rule == Rule.SINGLE_HOLDER and anyone_eligible(requester):
            return "approver_required"  # someone became eligible since: ask for the deployment again
        return ""
    return "approval_missing"
