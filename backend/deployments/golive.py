"""A client's stage and the ``uat -> live`` transition (PHASES.md, "Gate: first live client";
SECURITY_AND_PERMISSIONS.md §4.4; DATA_MODEL.md, "uat -> live"; WORKFLOWS.md, the "live" row).

``live_gate`` is the ONE list of the live gate's checks: the client page shows it (``GET /api/clients/<id>/go-live/``)
and ``go_live`` runs it again under the client's lock, so the screen and the transition never disagree. Each check is
a stable key, a label, pass or fail, and a plain-words reason:

| key | passes when |
| --- | --- |
| ``stage_uat`` | the client is in UAT (going live is one way) |
| ``may_receive_updates`` | it may receive updates (``fleet.update_eligibility``: not archived or suspended, support) |
| ``server_running`` | a server of the client in service runs a recorded release (a verified deployment records it) |
| ``offsite_backup`` | every server of the client in service has an ok off-site backup in the last 48 hours |
| ``uat_signoff`` | the client's UAT sign-off is recorded: **the panel cannot record one yet**, so it fails |
| ``image_integrity`` | the image-integrity gate (P10) is met: **closed in code**, so it fails |

The two server checks read the servers through ``for_user`` with the person's server read permission: someone without
one sees them fail ("you need servers.view"), and cannot go live. Every fleet permission is scope ``all``, so for a
server reader they are the whole truth.

**The P10 gate stays closed.** ``image_integrity_gate_open`` returns False, like ``prechecks.check_person``'s
``live_gate_closed``, which refuses every deploy to a live client and is NOT changed here. So ``go_live`` is refused
for every client today (409 ``live_gate_not_met``), and nothing writes ``live``. Opening it is an owner decision, with
PR 3j (design/phase-3.md §8): the platform's P10 installed on the servers and tested on the staging server, the UAT
sign-off recorded by the panel, and the ``clients.go_live`` permission of the catalog v0.

``go_live`` (when the gate is met): ``clients.manage`` and a client reader, the client's version (428 / 409
``stale_version``), the client's slug typed, a fresh step-up (purpose ``clients.go_live``). In ONE transaction, under
the client's row lock: the gate again, ``Client.stage = live`` (the only writer of ``live``), the version bumped, the
audit event ``client.went_live`` with the checks it passed; at commit every Owner is told. A refusal for a security
reason or a gate not met is audited as a refused ``client.went_live``.

**Back to UAT is not offered**: "nothing sets it back from ``live``" (SECURITY_AND_PERMISSIONS.md §4.4; DATA_MODEL.md:
"no transition sets it back from ``live``"). A replacement server of a live client stays live (rule 11).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from accounts import services as accounts
from audit import services as audit
from fleet import services as fleet
from fleet.models import CLIENT_READERS, IN_SERVICE, SERVER_READERS, Client, Server
from monitoring.models import BackupRun
from rbac import services as rbac

from .exceptions import Conflict, Forbidden, Invalid, StaleVersion, VersionRequired

# the off-site copy's limit: the same 48 hours as monitoring's backup.offsite alert (a test keeps them equal)
OFFSITE_FRESH = timedelta(hours=48)
PERMISSION = "clients.manage"  # until the catalog v0's clients.go_live is registered (an owner decision, with PR 3j)
PURPOSE = "clients.go_live"  # the step-up purpose (accounts.services.STEP_UP_PURPOSES)

P10_REASON = (
    "Image-integrity gate (P10) not enabled yet: an owner decision. Until it is, every deploy to a live client is "
    "refused."
)
SIGNOFF_REASON = (
    "The panel cannot record a client's UAT sign-off yet: it comes with the go-live work (PR 3j), together with the "
    "image-integrity gate."
)
BACK_TO_UAT_REASON = (
    "Going live is one way: a live client never goes back to UAT (its platform then holds real students' data). To "
    "stop updates, suspend the client or change its support policy."
)
ELIGIBILITY_REASONS = {
    "client_archived": "The client is archived.",
    "client_suspended": "The client is suspended.",
    "support_ended_policy_stop": "Support has ended and the contract says to stop updates.",
}


@dataclass(frozen=True)
class Check:
    key: str
    label: str
    ok: bool
    reason: str  # why it passes or fails, in plain words

    def as_dict(self) -> dict:
        return {"key": self.key, "label": self.label, "ok": self.ok, "reason": self.reason}


def image_integrity_gate_open() -> bool:
    """The image-integrity gate (P10): closed. ``prechecks.check_person`` refuses every live deploy the same way
    (``live_gate_closed``); both open together, by an owner decision (PR 3j), never one without the other."""
    return False


def uat_signoff_recorded(client: Client) -> bool:
    """Whether the client's UAT sign-off is recorded: the panel has nowhere to record one yet (PR 3j)."""
    return False


def _server_reader(permissions) -> str | None:
    return next((key for key in SERVER_READERS if key in permissions), None)


def _servers_in_service(user, reader: str, client: Client) -> list[Server]:
    servers = Server.objects.for_user(user, reader).filter(
        client_id=client.pk, status__in=IN_SERVICE, archived_at__isnull=True
    )
    return list(servers.order_by("label"))


def _offsite_missing(user, reader: str, servers: list[Server]) -> list[str]:
    since = timezone.now() - OFFSITE_FRESH
    ok = BackupRun.objects.for_user(user, reader).filter(
        server_id__in=[server.pk for server in servers], kind=BackupRun.Kind.OFFSITE, ok=True, stamp__gte=since
    )
    backed = set(ok.values_list("server_id", flat=True))
    return [server.label for server in servers if server.pk not in backed]


def live_gate(user, client: Client, permissions=None) -> list[Check]:
    """The live gate's checks for ``client``, in order (the table above), as ``user`` can check them.
    ``permissions``: the user's effective permissions when the caller has them (under its lock), else read here."""
    held = rbac.effective_permissions(user) if permissions is None else permissions
    checks = [
        Check("stage_uat", "The client is in UAT", client.stage == Client.Stage.UAT,
              "In UAT." if client.stage == Client.Stage.UAT else "This client is already live."),
    ]  # fmt: skip
    eligibility = fleet.update_eligibility(client)
    checks.append(
        Check(
            "may_receive_updates",
            "The client may receive updates",
            eligibility.allowed,
            "It may receive updates."
            if eligibility.allowed
            else ELIGIBILITY_REASONS.get(eligibility.reason, "It may not receive updates."),
        )
    )
    reader = _server_reader(held)
    running_label = "A server in service runs a recorded release (its first deployment verified)"
    offsite_label = "Every server in service has an off-site backup from the last 48 hours"
    if reader is None:
        why = "You need the servers.view permission to check the client's servers."
        checks += [
            Check("server_running", running_label, False, why),
            Check("offsite_backup", offsite_label, False, why),
        ]
    else:
        servers = _servers_in_service(user, reader, client)
        running = [server for server in servers if server.installed_release_id is not None]
        if running:
            reason = f"{', '.join(server.label for server in running)} runs a recorded release."
        elif servers:
            reason = "No server in service runs a recorded release yet: deploy the client first."
        else:
            reason = "The client has no server in service."
        checks.append(Check("server_running", running_label, bool(running), reason))
        missing = _offsite_missing(user, reader, servers) if servers else []
        if not servers:
            reason = "The client has no server in service."
        elif missing:
            reason = f"No ok off-site backup in the last 48 hours on {', '.join(missing)}."
        else:
            reason = "Every server in service has one."
        checks.append(Check("offsite_backup", offsite_label, bool(servers) and not missing, reason))
    signed = uat_signoff_recorded(client)
    checks.append(Check("uat_signoff", "The client's UAT sign-off is recorded", signed,
                        "Recorded." if signed else SIGNOFF_REASON))  # fmt: skip
    gate = image_integrity_gate_open()
    checks.append(Check("image_integrity", "Image-integrity gate (P10)", gate, "Met." if gate else P10_REASON))
    return checks


def gate_met(checks: list[Check]) -> bool:
    return all(check.ok for check in checks)


def state(user, client: Client) -> dict:
    """What the client page shows: the stage, the client's version, the gate's checks and whether it is met, and
    whether Back to UAT is allowed (never: ``BACK_TO_UAT_REASON``). Read only."""
    checks = live_gate(user, client)
    return {
        "client": str(client.pk),
        "stage": client.stage,
        "version": client.version,
        "checks": [check.as_dict() for check in checks],
        "met": gate_met(checks),
        "back_to_uat": {"allowed": False, "reason": BACK_TO_UAT_REASON},
    }


class GateNotMet(Conflict):
    """The live gate is not met: nothing changed. Audited (``audited``) as a refused ``client.went_live``."""

    audited = True

    def __init__(self, failing: list[Check]):
        super().__init__(
            "The client cannot go live: " + " ".join(f"{check.label}: {check.reason}" for check in failing),
            "live_gate_not_met",
        )
        self.extra = {"failing": [check.key for check in failing]}


def _lock_client(actor, client_id) -> Client:
    client = Client.objects.for_user(actor, PERMISSION).select_for_update(no_key=True).filter(pk=client_id).first()
    if client is None:
        raise Conflict("The client no longer exists.", "not_found")
    return client


@audit.refusals("client.went_live", target_type="client", target_arg="client")
def go_live(actor, client: Client, *, version: int | None, confirm_slug: str, request=None) -> Client:
    """``uat -> live`` for ``client`` (the module's docstring): the only writer of ``Client.stage = live``."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        if PERMISSION not in permissions:
            raise Forbidden(f"You need the {PERMISSION} permission.", "permission_denied")
        if not any(key in permissions for key in CLIENT_READERS):
            raise Forbidden("You need to be able to see clients to take one live.", "client_reader_required")
        client = _lock_client(actor, client.pk)
        if version is None:
            raise VersionRequired("Name the version this change was made on.", "version_required")
        if version != client.version:
            raise StaleVersion()
        if client.stage != Client.Stage.UAT:
            raise Conflict("This client is already live.", "already_live")
        if (confirm_slug or "").strip() not in (client.slug,):
            raise Invalid("Type the client's slug exactly to confirm.", "confirmation_mismatch")
        checks = live_gate(actor, client, permissions)
        failing = [check for check in checks if not check.ok]
        if failing:
            raise GateNotMet(failing)
        rbac.require_session(actor, request)
        accounts.require_step_up(getattr(request, "staff_session", None), PURPOSE)
        client.stage = Client.Stage.LIVE
        client.version += 1
        client.save(update_fields=["stage", "version", "updated_at"])
        audit.record(
            "client.went_live",
            actor=actor,
            target_type="client",
            target_id=client.pk,
            request=request,
            details={"previous_stage": Client.Stage.UAT, "checks": [check.key for check in checks]},
        )
        subject = f"{client.name} is live"[:200]
        body = (
            f"{client.name} ({client.slug}) went from UAT to live. Done by {actor.email}. Every check of the live "
            "gate passed. Deploys to this client now need deploy.live."
        )
        transaction.on_commit(lambda: accounts.notify_owners(subject, body))
    return client
