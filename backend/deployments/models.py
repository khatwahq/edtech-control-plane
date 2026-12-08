"""The deploy engine's rows (design/phase-3.md §5, DATA_MODEL.md §2.3; PR 3f).

- ``DeployJob``: one request: a client, its target release, who asked and why. At most one active job per client.
- ``Deployment``: one server's run inside a job, with its state machine (``State``), the mapped result of deploy.sh's
  exit code (``deployments.exitmap``) and the approval rule. At most one active deployment per server (a reconcile
  re-run aside, which has its own index).
- ``DeploymentStep``: one JSON step line, parsed: the step name, its status, exit code and duration. **Never** its
  output text, and never a raw line.
- ``DeployEvent``: the ssh-worker's outbox (like ``fleet.SshEvent``): it has no ``DATA_KEK``, SMTP or Telegram, so it
  writes a row here and the default worker turns it into the audit event and the alert.

No field holds a password, a token, stdin or deploy.sh's output (tests/deployments check the field names, and the
registry password's absence from every table).
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q

from core.models import BaseModel
from core.querysets import ScopedManager, ScopedQuerySet
from fleet.models import Client, Server
from releases.models import Release

DEPLOY_READERS = ("deploy.uat", "deploy.live")


class DeployQuerySet(ScopedQuerySet):
    scope_permissions = frozenset(DEPLOY_READERS)


class DeployJob(BaseModel):
    class State(models.TextChoices):
        ACTIVE = "active"  # some deployment of it is not finished
        DONE = "done"

    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="+")
    release = models.ForeignKey(Release, on_delete=models.PROTECT, related_name="+")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    reason = models.CharField(max_length=500)  # shown to deploy readers; never in the audit log (reason_given only)
    state = models.CharField(max_length=8, choices=State.choices, default=State.ACTIVE)

    objects = ScopedManager.from_queryset(DeployQuerySet)()

    class Meta:
        ordering = ["-created_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["client"], condition=Q(state="active"), name="deployments_one_active_job_per_client"
            )
        ]

    def __str__(self) -> str:
        return f"job {self.pk}"


class Deployment(BaseModel):
    class Kind(models.TextChoices):
        FIRST = "first"  # the server has no recorded version yet
        UPDATE = "update"
        RECONCILE = "reconcile"  # a re-run of a lost or unclear deployment (WORKFLOWS.md §2.4)

    class State(models.TextChoices):
        DRY_RUNNING = "dry_running"
        AWAITING_CONFIRMATION = "awaiting_confirmation"
        APPROVED = "approved"
        QUEUED = "queued"
        RUNNING = "running"
        VERIFYING = "verifying"
        UNKNOWN = "unknown"
        NEEDS_HUMAN = "needs_human"
        # terminal
        DRY_RUN_FAILED = "dry_run_failed"
        CANCELLED = "cancelled"
        EXPIRED = "expired"
        FAILED_NOTHING_CHANGED = "failed_nothing_changed"
        BLOCKED_BY_MIGRATION_GATE = "blocked_by_migration_gate"
        FAILED_AFTER_MIGRATE = "failed_after_migrate"
        VERIFIED = "verified"
        VERIFIED_ROLLED_BACK = "verified_rolled_back"
        DEGRADED = "degraded"
        RECONCILED = "reconciled"
        CLOSED = "closed"  # a reconcile whose dry-run found nothing to re-run

    class ApprovalRule(models.TextChoices):
        NONE = ""  # not decided yet
        NOT_REQUIRED = "not_required"  # uat and internal clients, reconcile re-runs (SECURITY §6.1 rule 11)

    job = models.ForeignKey(DeployJob, on_delete=models.PROTECT, related_name="deployments")
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="+")
    server = models.ForeignKey(Server, on_delete=models.PROTECT, related_name="+")
    release = models.ForeignKey(Release, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    reconciles = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    stage = models.CharField(max_length=4)  # the client's stage when it was requested
    state = models.CharField(max_length=26, choices=State.choices, default=State.DRY_RUNNING, db_index=True)
    approval_rule = models.CharField(max_length=16, choices=ApprovalRule.choices, blank=True, default="")
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    confirmed_at = models.DateTimeField(null=True, blank=True)
    from_version = models.CharField(max_length=32, blank=True)  # what the panel knew ran there when requested
    expected_version = models.CharField(max_length=32, blank=True)  # what verify waits for
    dry_run_at = models.DateTimeField(null=True, blank=True)
    dry_run_digest = models.CharField(max_length=64, blank=True)  # sha256 of the dry-run's lines (a hash only)
    dry_run_result = models.CharField(max_length=32, blank=True)
    exit_status = models.IntegerField(null=True, blank=True)
    lost = models.BooleanField(default=False)
    result = models.CharField(max_length=32, blank=True)  # the exit map's code (deployments.exitmap)
    running_version = models.CharField(max_length=32, blank=True)  # from the result line; "" = unknown
    refusal = models.CharField(max_length=48, blank=True)  # why it stopped before anything ran
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    mute_until = models.DateTimeField(null=True, blank=True)  # the server's probe down alert is muted until then
    verify_until = models.DateTimeField(null=True, blank=True)
    settled_at = models.DateTimeField(null=True, blank=True)
    # null: no pull password was made; true: revoked and confirmed; false: not confirmed (a critical alert). A run
    # with no result (hard-killed: ``finally`` skipped) is false too: whether a password was made is not known.
    pull_access_revoked = models.BooleanField(null=True, blank=True)
    # the requester's session that confirmed it, then the one that asked for the run: the ssh-worker's claim needs it
    # still live (not revoked, within its absolute and idle timeouts), else ``requester_session_ended``
    requester_session = models.ForeignKey(
        "accounts.UserSession", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    version = models.PositiveIntegerField(default=1)

    objects = ScopedManager.from_queryset(DeployQuerySet)()

    ACTIVE = (
        State.DRY_RUNNING, State.AWAITING_CONFIRMATION, State.APPROVED, State.QUEUED, State.RUNNING, State.VERIFYING,
        State.UNKNOWN, State.NEEDS_HUMAN,
    )  # fmt: skip

    class Meta:
        ordering = ["-created_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["server"],
                condition=Q(
                    state__in=[
                        "dry_running",
                        "awaiting_confirmation",
                        "approved",
                        "queued",
                        "running",
                        "verifying",
                        "unknown",
                        "needs_human",
                    ]
                )
                & ~Q(kind="reconcile"),
                name="deployments_one_active_per_server",
            ),
            models.UniqueConstraint(
                fields=["reconciles"],
                condition=Q(
                    state__in=["dry_running", "awaiting_confirmation", "approved", "queued", "running", "verifying"]
                ),
                name="deployments_one_active_reconcile",
            ),
            models.CheckConstraint(
                condition=Q(kind="reconcile", reconciles__isnull=False) | (~Q(kind="reconcile") & Q(reconciles=None)),
                name="deployments_reconcile_names_its_original",
            ),
        ]

    def __str__(self) -> str:
        return f"deployment {self.pk}: {self.state}"


class DeploymentStep(models.Model):
    class Phase(models.TextChoices):
        DRY_RUN = "dry_run"
        RUN = "run"

    id = models.BigAutoField(primary_key=True)
    deployment = models.ForeignKey(Deployment, on_delete=models.PROTECT, related_name="steps")
    phase = models.CharField(max_length=8, choices=Phase.choices)
    seq = models.PositiveSmallIntegerField()
    step = models.CharField(max_length=24)
    status = models.CharField(max_length=12)
    exit_status = models.IntegerField(null=True, blank=True)
    duration_ms = models.IntegerField(null=True, blank=True)

    objects = ScopedManager.from_queryset(DeployQuerySet)()

    class Meta:
        ordering = ["deployment", "phase", "seq"]
        constraints = [
            models.UniqueConstraint(fields=["deployment", "phase", "seq"], name="deployments_step_unique"),
        ]

    def __str__(self) -> str:
        return f"{self.phase} {self.seq} {self.step}"


class DeployEvent(BaseModel):
    """What the ssh-worker did, waiting for the default worker to record it (``services.chain_events``): one audit
    event per row and, when ``alert_kind`` is set, the alert. ``details`` are checked against the audit catalog when
    the row is written. Never a password, stdin or output."""

    class Action(models.TextChoices):
        DRY_RUN_FINISHED = "deployment.dry_run_finished"
        STARTED = "deployment.started"
        FINISHED = "deployment.finished"
        PULL_REVOKED = "deployment.pull_password_revoked"

    action = models.CharField(max_length=40, choices=Action.choices)
    deployment = models.ForeignKey(Deployment, on_delete=models.PROTECT, related_name="+")
    outcome = models.CharField(max_length=8, default="success")
    details = models.JSONField(default=dict, blank=True)
    alert_kind = models.CharField(max_length=40, blank=True)
    alert_severity = models.CharField(max_length=8, blank=True)
    alert_text = models.CharField(max_length=500, blank=True)
    chained_at = models.DateTimeField(null=True, blank=True)

    objects = ScopedManager.from_queryset(DeployQuerySet)()

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [
            models.Index(fields=["created_at"], condition=Q(chained_at__isnull=True), name="deployments_event_pending")
        ]

    def __str__(self) -> str:
        return self.action
