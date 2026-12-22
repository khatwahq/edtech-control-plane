"""The lead rotation (docs/design/crm.md §12; PR C-A): the Deal CRM's rule, adapted to the panel.

**The rule.** OFF by default (``CrmSettings.rotation_enabled``). When on, a FRESH lead that is open (not lost,
converted,
archived, deleted or in a duplicate case), assigned for longer than ``rotation_minutes`` with no action logged by a
person
since it was assigned, moves to the next seller, round robin by account id: the team is every active, activated staff
user
holding ``crm.view`` and ``crm.manage`` (the sales permissions: a lead can only go to someone who may see it). The
seller
who just had it is skipped, and so is everyone it already went to since its last manual assignment; when all have had
it, the order simply goes on round the team. The history is kept (``RotationEntry``: from, to, when) and the lead is
marked ``is_rotated`` (the Rotated list); a MANUAL assignment clears the mark. A lead with no assignee or no
``assigned_at`` (assigned before this feature) is never rotated. Its open follow-ups of the previous seller move with
it.

**Who runs it.** The panel's own scheduler (beat, every minute: ``crm.tasks.rotate_untouched``), no new infrastructure.
The sweep has no user; it reads the leads and the team through the Owner's scope (``for_user``, the first active Owner),
so no query here is unscoped. Each lead is moved in its own transaction (the lead's row, then its follow-ups, then the
audit event as actor ``system``), after being checked again on the locked row, so two sweeps cannot move one lead twice.

**The settings** (``crm.rotation_settings``, ``all``): the switch and the minutes (5 to 10080), compared with the row's
``version``.
"""

from __future__ import annotations

from datetime import timedelta

from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from accounts.models import StaffUser
from audit import services as audit
from rbac import services as rbac

from . import services
from .exceptions import Forbidden
from .models import LOST, PEOPLE_KINDS, WON, CrmSettings, Kind, Prospect, ProspectActivity, RotationEntry

SWEEP_MAX = 200  # leads moved per run: the next minute's run takes the rest


def read_settings(actor) -> CrmSettings:
    return CrmSettings.objects.for_user(actor, "crm.rotation_settings").get()


@audit.refusals("crm.rotation_settings_changed", target_type="crm_settings")
def update_settings(actor, *, enabled: bool, minutes: int, version: int | None, request=None) -> CrmSettings:
    if not CrmSettings.ROTATION_MIN <= minutes <= CrmSettings.ROTATION_MAX:
        raise ValidationError({"minutes": [f"Between {CrmSettings.ROTATION_MIN} and {CrmSettings.ROTATION_MAX}."]})
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        if "crm.rotation_settings" not in permissions:
            raise Forbidden("You need the crm.rotation_settings permission.", "permission_denied")
        row = CrmSettings.objects.for_user(actor, "crm.rotation_settings").select_for_update(no_key=True).get()
        services._check_version(version, row.version)
        rbac.require_session(actor, request)
        if (row.rotation_enabled, row.rotation_minutes) != (enabled, minutes):
            row.rotation_enabled, row.rotation_minutes = enabled, minutes
            row.version += 1
            row.save(update_fields=["rotation_enabled", "rotation_minutes", "version", "updated_at"])
            audit.record(
                "crm.rotation_settings_changed",
                actor=actor,
                target_type="crm_settings",
                target_id=row.pk,
                request=request,
                details={"enabled": enabled, "minutes": minutes},
            )
    return row


def _scope_user():
    """The user the sweep reads through: the first active, activated Owner (always one: the last-Owner rule)."""
    return next((owner for owner in rbac.active_owners().order_by("pk") if owner.activated_at is not None), None)


def team(reader) -> list[StaffUser]:
    """Every active staff user holding the sales permissions, by account id."""
    people = StaffUser.objects.for_user(reader, "users.view").filter(is_active=True, activated_at__isnull=False)
    wanted = {"crm.view", "crm.manage"}
    return [person for person in people.order_by("pk") if wanted <= set(rbac.effective_permissions(person))]


def _eligible(reader, now, minutes: int):
    """Leads that are due: fresh, open, live, assigned long enough ago, with no person's action since."""
    acted = (
        ProspectActivity.objects.for_user(reader, "crm.manage")
        .filter(prospect=OuterRef("pk"), kind__in=PEOPLE_KINDS, created_at__gte=OuterRef("assigned_at"))
        .order_by()
    )
    return (
        Prospect.objects.for_user(reader, "crm.manage")
        .live()
        .filter(kind=Kind.FRESH, assignee__isnull=False, assigned_at__lte=now - timedelta(minutes=minutes))
        .exclude(stage_id__in=[WON, LOST])
        .exclude(Exists(acted))
        .order_by("assigned_at", "id")
    )


def _next_seller(reader, prospect: Prospect, people: list[StaffUser]) -> StaffUser | None:
    """Round robin by id after the current seller, skipping those the lead already went to since its last manual
    assignment (when all have had it, plain round robin)."""
    others = [person for person in people if person.pk != prospect.assignee_id]
    if not others:
        return None
    manual = (
        ProspectActivity.objects.for_user(reader, "crm.manage")
        .filter(prospect_id=prospect.pk, kind="assigned", author__isnull=False)
        .order_by("-created_at")
        .values_list("created_at", flat=True)
        .first()
    )
    entries = RotationEntry.objects.for_user(reader, "crm.rotation_settings").filter(prospect_id=prospect.pk)
    if manual is not None:
        entries = entries.filter(created_at__gt=manual)
    seen = set(entries.values_list("to_assignee_id", flat=True))
    fresh = [person for person in others if person.pk not in seen] or others
    after = [person for person in fresh if str(person.pk) > str(prospect.assignee_id)]
    return (after or fresh)[0]


def _move(prospect_id, target: StaffUser, now, reader, minutes: int) -> bool:
    """One lead, in its own transaction; False when the locked row is no longer due."""
    with transaction.atomic(), audit.batch():
        prospect = services._lock([prospect_id])[prospect_id]
        if not _eligible(reader, now, minutes).filter(pk=prospect_id).exists() or prospect.assignee_id == target.pk:
            return False
        previous = prospect.assignee_id
        moving = services._lock_open_followups(Q(prospect_id=prospect_id, assignee_id=previous))
        prospect.assignee = target
        prospect.assigned_at = now
        prospect.is_rotated = True
        prospect.version += 1
        prospect.save(update_fields=["assignee", "assigned_at", "is_rotated", "version", "updated_at"])
        for followup in moving:
            followup.assignee = target
            followup.reminded_at = None
            followup.version += 1
            followup.save(update_fields=["assignee", "reminded_at", "version", "updated_at"])
        RotationEntry.objects.create(prospect=prospect, from_assignee_id=previous, to_assignee=target)
        services._system(prospect, "assigned", None, assignee_id=target.pk, previous_assignee_id=previous)
        services._record(
            "crm.prospects_rotated",
            None,
            "system",
            prospect.pk,
            {"from_assignee_id": str(previous), "to_assignee_id": str(target.pk)},
        )
    return True


def sweep(now=None) -> int:
    """One run of the rule: returns how many leads moved. Does nothing while the switch is off."""
    reader = _scope_user()
    if reader is None:
        return 0
    row = read_settings(reader)
    if not row.rotation_enabled:
        return 0
    now = now or timezone.now()
    people = team(reader)
    if len(people) < 2:
        return 0
    moved = 0
    for prospect in list(_eligible(reader, now, row.rotation_minutes)[:SWEEP_MAX]):
        target = _next_seller(reader, prospect, people)
        if target is not None and _move(prospect.pk, target, now, reader, row.rotation_minutes):
            moved += 1
    return moved
