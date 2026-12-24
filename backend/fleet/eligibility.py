"""Whether a client may receive platform updates now (DATA_MODEL.md, "Update eligibility"). Computed on every read
from the client's status, support policy and ``support_until`` against today's date in the panel's time zone: no
background job writes it (the owner's decision, DECISIONS.md decision 23). Display only in Phase 2: nothing enforces it
before Phase 3 (PHASES.md).

The rules, in order:

1. an archived client: not allowed (``client_archived``);
2. a suspended client: not allowed (``client_suspended``);
3. no ``support_until``, or today on or before it: allowed (``support_active``);
4. support ended (today after ``support_until``) and policy ``continue``: allowed (``policy_continue``);
5. support ended and policy ``stop``: not allowed (``support_ended_policy_stop``).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from django.db.models import Q
from django.utils import timezone

REASONS = ("support_active", "policy_continue", "support_ended_policy_stop", "client_suspended", "client_archived")


@dataclass(frozen=True)
class Eligibility:
    allowed: bool
    reason: str

    def as_dict(self) -> dict:
        return {"allowed": self.allowed, "reason": self.reason}


def update_eligibility(client, today: date | None = None) -> Eligibility:
    today = today or timezone.localdate()
    if client.status == "archived":
        return Eligibility(False, "client_archived")
    if client.status == "suspended":
        return Eligibility(False, "client_suspended")
    if client.support_until is None or today <= client.support_until:
        return Eligibility(True, "support_active")
    if client.support_policy == "continue":
        return Eligibility(True, "policy_continue")
    return Eligibility(False, "support_ended_policy_stop")


def updates_blocked(today: date | None = None) -> Q:
    """The rules above as a filter on ``Client``: the clients ``update_eligibility`` does not allow (a test compares
    the two over every case)."""
    today = today or timezone.localdate()
    ended = Q(support_until__isnull=False, support_until__lt=today) & ~Q(support_policy="continue")
    return Q(status__in=("archived", "suspended")) | ended
