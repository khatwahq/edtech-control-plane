"""The deploy engine's rows (design/phase-3.md §5, DATA_MODEL.md §2.3; PR 3f).

- ``DeployJob``: one request: a client, its target release, who asked and why. At most one active job per client.
- ``Deployment``: one server's run inside a job, with its state machine (``State``), the mapped result of deploy.sh's
  exit code (``deployments.exitmap``) and the approval rule. At most one active deployment per server (a reconcile
  re-run aside, which has its own index).
- ``DeploymentStep``: one JSON step line, parsed: the step name, its status, exit code and duration. **Never** its
  output text, and never a raw line. A run's steps are saved as they arrive (``remote.live_steps``), then replaced
  by those of its whole output when it ends; they stay when that output was lost.
- ``Deployment.first_gated_file`` (GAP 11b, docs/design/first-gated-deploy.md): the client's signed features file a
  first deploy of a fresh server ships, installed right after the deploy in the same ssh-worker job (an Owner, step-up
  ``deploy.first_gated``). Set only on a ``first`` deployment (a check constraint) and write-once (a database trigger).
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
from fleet.models import AccessKey, Client, Server
from releases.models import Release

# deploy.approve reads too: an approver sees what they approve
DEPLOY_READERS = ("deploy.uat", "deploy.live", "deploy.approve")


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
        SECOND_PERSON = "second_person"  # a live deploy another person approves (``approved_by``)
        SINGLE_HOLDER = "single_holder"  # a live deploy by an Owner while nobody else is eligible
        OWNER_BYPASS = "owner_bypass"  # a live deploy an Owner sends past an eligible approver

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
    # rule 11 (``deployments.approval``), live deploys only: the second person, when, and the session the ssh-worker's
    # claim needs still live; the Owner's written reason for deploying alone (never in the audit log)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    approver_session = models.ForeignKey(
        "accounts.UserSession", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    approval_reason = models.CharField(max_length=500, blank=True)
    # the dry-run's preflight said release_signature "verified": this server enforces the signed release.json (P10)
    server_verified = models.BooleanField(default=False)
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
    # the pre-checks' warning (GAP 9): a server without the monitoring agent, its backups unseen; set at the request,
    # refreshed when the ssh-worker claims the run (its ``deployment.started`` event records the same)
    backup_unverified_no_agent = models.BooleanField(default=False)
    # the requester's session that confirmed it, then the one that asked for the run: the ssh-worker's claim needs it
    # still live (not revoked, within its absolute and idle timeouts), else ``requester_session_ended``
    requester_session = models.ForeignKey(
        "accounts.UserSession", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    # GAP 11b: the features file a first gated deploy ships (installed right after ``deployed``); kind ``first`` only,
    # set when the row is created and never changed (the trigger of migration 0006)
    first_gated_file = models.ForeignKey(
        "features.FeatureFile", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    version = models.PositiveIntegerField(default=1)

    objects = ScopedManager.from_queryset(DeployQuerySet)()

    ACTIVE = (
        State.DRY_RUNNING, State.AWAITING_CONFIRMATION, State.APPROVED, State.QUEUED, State.RUNNING, State.VERIFYING,
        State.UNKNOWN, State.NEEDS_HUMAN,
    )  # fmt: skip
    # ended without the requested release running and verified (the list's ``failed``). Not here: ``cancelled``,
    # ``expired`` and ``closed`` (nobody ran it), ``reconciled``, and ``unknown`` and ``needs_human``, still active.
    FAILED = (
        State.DRY_RUN_FAILED, State.FAILED_NOTHING_CHANGED, State.BLOCKED_BY_MIGRATION_GATE,
        State.FAILED_AFTER_MIGRATE, State.VERIFIED_ROLLED_BACK, State.DEGRADED,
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
            models.CheckConstraint(
                condition=Q(approved_by__isnull=True) | Q(approval_rule="second_person"),
                name="deployments_approver_only_second_person",
            ),
            models.CheckConstraint(
                condition=Q(first_gated_file__isnull=True) | Q(kind="first"),
                name="deployments_first_gated_only_first",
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
        FIRST_GATED_FINISHED = "deployment.first_gated_finished"  # GAP 11b: the install after a first gated deploy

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


# --- features delivery (PR 3h; design/phase-3.md §3.6) ----------------------------------------------------------------

FEATURES_READERS = ("features.manage", "features.sign")


class DeliveryQuerySet(ScopedQuerySet):
    scope_permissions = frozenset(FEATURES_READERS)


CANNOT_RECEIVE = "server_cannot_receive_features"
CANNOT_ROTATE = "server_cannot_rotate"  # GAP 7: the dispatcher answers 126 to ``features rotate``
NOT_SENT = (CANNOT_RECEIVE, CANNOT_ROTATE)  # the dispatcher refused the command: the installer never saw the file
INSTALLER_REFUSED = "installer_refused"


class FeatureDelivery(BaseModel):
    """One delivery of one signed features file to one server: ``ssh edtech-ops@<server> features install`` with the
    file on stdin (``remote.install_features``), like a deployment's run. ``trigger`` says who asked: a person
    (``manual``, ``features.sign`` and a step-up), the renewal (``renewal``, and ``renewal_retry`` every hour until it
    is confirmed) or the end of a signing hold (``hold_release``; for a suspend or un-suspend file, then
    ``suspension_retry`` every hour until it is confirmed, PR 3i), or a first gated deploy (``first_deploy``, GAP 11b:
    the ssh-worker installs the deployment's ``first_gated_file`` right after ``deployed``, linked by ``deployment``).
    Only the installer's one result line is kept, parsed (``result``, ``reported_*``): never its raw output, never the
    file (``FeatureFile.content`` keeps it).

    ``queued`` → ``running`` → ``confirmed`` (installed or unchanged with the expected version and sha256, or the
    server's report of that version after a lost session), ``refused`` (nothing installed: a pre-check, the channel, the
    dispatcher's 126 or the installer's refusal), ``unknown`` (the session was lost: never retried, except by the
    renewal's hourly retry, a new delivery of the same bytes) or ``failed`` (a result that is not the expected one, or
    a delivery that never started).

    GAP 7: a delivery with ``mac_rotation`` sends that Mac-signed rotation and ``file`` (its paired file, signed by the
    active key) on one stdin with ``features rotate`` (``remote.rotate_features``), never ``features install``. It is
    confirmed only when the installer says ``rotated`` or ``unchanged`` for exactly those two byte strings and names the
    rotation's new key (``reported_fingerprint``)."""

    class Trigger(models.TextChoices):
        MANUAL = "manual"
        RENEWAL = "renewal"
        RENEWAL_RETRY = "renewal_retry"
        HOLD_RELEASE = "hold_release"
        SUSPENSION_RETRY = "suspension_retry"  # PR 3i: a suspend or un-suspend file, again every hour until confirmed
        FIRST_DEPLOY = "first_deploy"  # GAP 11b: right after a first gated deploy, in the same ssh-worker job

    class State(models.TextChoices):
        QUEUED = "queued"
        RUNNING = "running"
        CONFIRMED = "confirmed"
        REFUSED = "refused"
        UNKNOWN = "unknown"
        FAILED = "failed"

    file = models.ForeignKey("features.FeatureFile", on_delete=models.PROTECT, related_name="+")
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="+")
    server = models.ForeignKey(Server, on_delete=models.PROTECT, related_name="+")
    trigger = models.CharField(max_length=16, choices=Trigger.choices)
    # GAP 11b: the first gated deployment this delivery installs the file of (trigger ``first_deploy`` only)
    deployment = models.ForeignKey(Deployment, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    # GAP 7: the Mac rotation this delivery sends with ``file`` (its paired file) by ``features rotate``, one stdin
    mac_rotation = models.ForeignKey(
        "features.MacRotation", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    # the person's session the delivery was asked in: the ssh-worker's claim needs it still live
    requester_session = models.ForeignKey(
        "accounts.UserSession", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    state = models.CharField(max_length=10, choices=State.choices, default=State.QUEUED, db_index=True)
    result = models.CharField(max_length=48, blank=True)  # a stable code (deployments.delivery)
    installer_reason = models.CharField(max_length=40, blank=True)  # the installer's refusal reason, checked, as sent
    reported_status = models.CharField(max_length=10, blank=True)  # installed, unchanged or refused
    reported_version = models.BigIntegerField(null=True, blank=True)
    reported_sha256 = models.CharField(max_length=64, blank=True)
    reported_fingerprint = models.CharField(max_length=71, blank=True)  # GAP 7: the new key the installer now trusts
    exit_status = models.IntegerField(null=True, blank=True)
    lost = models.BooleanField(default=False)
    confirmed_via = models.CharField(max_length=10, blank=True)  # "installer" or "report"
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    objects = ScopedManager.from_queryset(DeliveryQuerySet)()

    ACTIVE = (State.QUEUED, State.RUNNING)

    class Meta:
        ordering = ["-created_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["server"],
                condition=Q(state__in=["queued", "running"]),
                name="deployments_one_active_delivery_per_server",
            ),
            models.CheckConstraint(
                condition=(Q(trigger="first_deploy") & Q(deployment__isnull=False))
                | (~Q(trigger="first_deploy") & Q(deployment__isnull=True)),
                name="deployments_first_deploy_names_its_deployment",
            ),
            models.UniqueConstraint(
                fields=["deployment"],
                condition=Q(deployment__isnull=False),
                name="deployments_one_first_deploy_delivery",
            ),
            models.CheckConstraint(
                condition=Q(mac_rotation__isnull=True) | Q(trigger__in=["manual", "hold_release"]),
                name="deployments_mac_rotation_manual_or_hold_release",
            ),
        ]

    def __str__(self) -> str:
        return f"delivery {self.pk}: {self.state}"

    @classmethod
    def may_hold(cls, file_id, server_id) -> bool | None:
        """Whether ``server_id`` holds the file or may hold it: its newest delivery of the file that reached a verdict
        decides. Confirmed, queued, running, unknown or mismatched: it holds it or may. An installer refusal or the
        126 (no installer at all): it does not. A delivery where nothing ran (a pre-check or channel refusal, never
        started) says nothing, and the one before it decides; when every one was such, the file never reached the
        server. None: no delivery of the file to it at all."""
        # guard: unscoped-ok: the deliveries of this file to this server (a system read, under the client's lock)
        rows = cls.objects.filter(file_id=file_id, server_id=server_id).order_by("-created_at")
        rows = list(rows.values_list("state", "result"))
        if not rows:
            return None
        for state, result in rows:
            if state in (cls.State.CONFIRMED, cls.State.UNKNOWN, *cls.ACTIVE) or result in ("mismatch",):
                return True
            if result in (INSTALLER_REFUSED, *NOT_SENT):
                return False
        return False


class DeliveryEvent(BaseModel):
    """What the ssh-worker did with a delivery, waiting for the default worker (``delivery.chain_events``), like
    ``DeployEvent``: one audit event per row and, when ``alert_kind`` is set, the alert. Never stdin or output."""

    class Action(models.TextChoices):
        DELIVERED = "features.file_delivered"
        CONFIRMED = "features.file_confirmed"
        MISMATCH = "features.file_mismatch"
        RENEWED = "features.file_renewed"
        RENEWAL_FAILED = "features.renewal_failed"
        MAC_ROTATION_CONFIRMED = "features.mac_rotation_confirmed"  # GAP 7: every server of the client confirmed

    action = models.CharField(max_length=40, choices=Action.choices)
    delivery = models.ForeignKey(FeatureDelivery, on_delete=models.PROTECT, related_name="+")
    outcome = models.CharField(max_length=8, default="success")
    details = models.JSONField(default=dict, blank=True)
    alert_kind = models.CharField(max_length=64, blank=True)
    alert_severity = models.CharField(max_length=8, blank=True)
    alert_text = models.CharField(max_length=500, blank=True)
    alert_dedupe = models.CharField(max_length=200, blank=True)
    chained_at = models.DateTimeField(null=True, blank=True)

    objects = ScopedManager.from_queryset(DeliveryQuerySet)()

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [
            models.Index(fields=["created_at"], condition=Q(chained_at__isnull=True), name="deployments_dlvevt_pending")
        ]

    def __str__(self) -> str:
        return self.action


# --- GAP 4: prepare a new server (docs/design/prepare-server.md) ------------------------------------------------------


class ServerKeyRequest(BaseModel):
    """An Owner asked for a server's missing SSH keys; the ssh-worker makes them (deployments.ssh_keys). It holds no
    key: those are ``fleet.ServerCredential`` rows. One waiting request per server."""

    class State(models.TextChoices):
        REQUESTED = "requested"
        OK = "ok"
        FAILED = "failed"

    server = models.ForeignKey(Server, on_delete=models.PROTECT, related_name="+")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    replace_root = models.BooleanField(default=False)  # make a new provisioning key even if the old one still works
    state = models.CharField(max_length=16, choices=State.choices, default=State.REQUESTED)
    failure_code = models.CharField(max_length=48, blank=True)
    deadline = models.DateTimeField()
    finished_at = models.DateTimeField(null=True, blank=True)

    objects = ScopedManager.from_queryset(DeployQuerySet)()

    class Meta:
        ordering = ["-created_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["server"], condition=Q(state="requested"), name="deployments_one_waiting_key_request"
            )
        ]

    def __str__(self) -> str:
        return f"ssh keys {self.pk}: {self.state}"


class ServerPrepare(BaseModel):
    """One attempt to prepare a server: the platform's ``edtech-ops-setup.sh`` from a verified release, run as root
    with the server's one-time provisioning key (``ssh_bootstrap``), then that key's line removed (Owner only;
    step-up ``deploy.provision``; docs/design/prepare-server.md §3).

    ``requested`` → ``host_key_shown`` → ``confirmed`` → ``fetching`` → ``baseline`` (GAP 4b) → ``running`` → ``app``
    → ``env`` → ``sites`` → ``harden`` (a release with ``server_files``) → ``closing`` → ``ok``, or ``key_left``
    (setup ok, the key still accepted by root), or ``failed`` (``failure_code``: a fixed code). At most one active row
    per server. Kept: the setup's parsed result line (``result_*``; ``result_reason`` is display text only, never
    decided on) and ``log``, the session's output scrubbed and bounded (no key blob or PEM block); the baseline's the
    same way (``baseline``: its typed summary, ``baseline_log``), and each later step's (``ServerPrepareStage``).
    Shown to Owners only. Never stdin, a private key or a password."""

    class State(models.TextChoices):
        REQUESTED = "requested"  # the host-key scan is queued
        HOST_KEY_SHOWN = "host_key_shown"  # the Owner compares the presented fingerprint with the provider's console
        CONFIRMED = "confirmed"  # pinned (and its 1-hour hold, if the pin was new); the Owner runs it
        FETCHING = "fetching"  # the default worker fetches and checks the scripts
        BASELINE = "baseline"  # the ssh-worker runs the platform's server-baseline.sh as root (GAP 4b)
        RUNNING = "running"  # the ssh-worker runs the setup as root
        APP = "app"  # setup ok; the ssh-worker installs the deploy user, the app folder and the release's files
        ENV = "env"  # the ssh-worker writes the production env files, their secrets made on the server
        SITES = "sites"  # the ssh-worker sets up the web server's sites and the certificate
        HARDEN = "harden"  # the ssh-worker turns the firewall on and root and password logins off
        CLOSING = "closing"  # every root step ok; the panel removes its root key line and checks root refuses it
        KEY_LEFT = "key_left"  # setup ok, but root still accepts the panel's key: no first deploy offered
        OK = "ok"
        FAILED = "failed"

    server = models.ForeignKey(Server, on_delete=models.PROTECT, related_name="+")
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="+")
    release = models.ForeignKey(Release, on_delete=models.PROTECT, related_name="+")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    state = models.CharField(max_length=16, choices=State.choices, default=State.REQUESTED, db_index=True)
    failure_code = models.CharField(max_length=48, blank=True)
    presented_fingerprint = models.CharField(max_length=50, blank=True)  # public: what the server presented
    confirmed_fingerprint = models.CharField(max_length=50, blank=True)  # the pin the Owner confirmed
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    confirmed_at = models.DateTimeField(null=True, blank=True)
    started_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    started_at = models.DateTimeField(null=True, blank=True)
    deadline = models.DateTimeField(null=True, blank=True)  # the tick fails a step still in progress after it
    claimed_at = models.DateTimeField(null=True, blank=True)  # a worker took the current step: a repeat does nothing
    finished_at = models.DateTimeField(null=True, blank=True)
    exit_status = models.IntegerField(null=True, blank=True)
    lost = models.BooleanField(default=False)
    result_status = models.CharField(max_length=8, blank=True)  # "ok" or "failed", from the result line
    result_exit_code = models.IntegerField(null=True, blank=True)
    result_changed = models.IntegerField(null=True, blank=True)
    result_floor = models.CharField(max_length=10, blank=True)
    result_release_pin = models.CharField(max_length=12, blank=True)
    result_reason = models.CharField(max_length=300, blank=True)  # free text from the server: shown, never parsed
    # GAP 4c: the server's report-signing key's public fingerprint as the setup's result line named it ("sha256:<64
    # hex>"; the field names say fingerprint: nothing secret is kept here), kept
    # only when the setup ended ok; and what the line said about it: "recorded", "empty" (setup stopped before the key
    # step), "absent" (an older setup) or "invalid" (anything else: ignored as absent). A prepare that ends ``ok``
    # pins it for the monthly ingest (finance.report_keys.pin_from_prepare).
    result_report_fingerprint = models.CharField(max_length=71, blank=True)
    result_report_fingerprint_code = models.CharField(max_length=8, blank=True)
    log = models.TextField(blank=True)  # scrubbed, bounded (deployments.provisioning.scrub); Owners only
    root_line_removed = models.BooleanField(default=False)
    # GAP 4b: the baseline's session exit status, its result line's typed summary (deployments.provisioning.
    # parse_baseline: status, exit_code, changed, the installed packages' count, docker, compose, swap, ssh_include,
    # timezone, and reason as scrubbed display text) and its scrubbed, bounded output. Owners only.
    baseline_exit_status = models.IntegerField(null=True, blank=True)
    baseline = models.JSONField(default=dict, blank=True)
    baseline_log = models.TextField(blank=True)
    version = models.PositiveIntegerField(default=1)

    objects = ScopedManager.from_queryset(DeployQuerySet)()

    ACTIVE = (
        State.REQUESTED, State.HOST_KEY_SHOWN, State.CONFIRMED, State.FETCHING, State.BASELINE, State.RUNNING,
        State.APP, State.ENV, State.SITES, State.HARDEN, State.CLOSING, State.KEY_LEFT,
    )  # fmt: skip

    class Meta:
        ordering = ["-created_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["server"],
                condition=Q(
                    state__in=[
                        "requested",
                        "host_key_shown",
                        "confirmed",
                        "fetching",
                        "baseline",
                        "running",
                        "app",
                        "env",
                        "sites",
                        "harden",
                        "closing",
                        "key_left",
                    ]
                ),
                name="deployments_one_active_prepare_per_server",
            ),
            models.CheckConstraint(
                condition=Q(state="failed") | Q(failure_code=""), name="deployments_prepare_code_only_failed"
            ),
        ]

    def __str__(self) -> str:
        return f"prepare {self.pk}: {self.state}"


class ServerPrepareStage(BaseModel):
    """One root step of a prepare after the setup (docs/design/prepare-server.md §9): what the step's script answered.
    Written when the ssh-worker takes the step (``started_at``) and when it ended (``finished_at``). ``summary``: the
    typed fields of its result line; ``log``: its output, scrubbed and bounded as the setup's. Owners only."""

    class Name(models.TextChoices):
        APP = "app"  # server-app.sh: the deploy user, the app folder, the release's files
        ENV = "env"  # server-env.sh: .env and backend/.env.prod, and their copy sealed to the recovery key
        SITES = "sites"  # server-sites.sh: the nginx sites and the Let's Encrypt certificate, after a DNS check
        HARDEN = "harden"  # server-harden.sh: the firewall, no root and no password login

    prepare = models.ForeignKey(ServerPrepare, on_delete=models.PROTECT, related_name="stages")
    name = models.CharField(max_length=8, choices=Name.choices)
    started_at = models.DateTimeField()
    finished_at = models.DateTimeField(null=True, blank=True)
    exit_status = models.IntegerField(null=True, blank=True)
    lost = models.BooleanField(default=False)
    summary = models.JSONField(default=dict, blank=True)
    log = models.TextField(blank=True)

    objects = ScopedManager.from_queryset(DeployQuerySet)()

    class Meta:
        ordering = ["prepare", "started_at"]
        constraints = [models.UniqueConstraint(fields=["prepare", "name"], name="deployments_prepare_stage_unique")]

    def __str__(self) -> str:
        return self.name


class ServerPrepareFile(BaseModel):
    """One server script of a prepare, as the default worker fetched it from the release's commit and checked it
    against the signed ``server_scripts`` (``releases.server_scripts``), or one file the app step installs
    (``files/<role>``, ``releases.server_files``). The ssh-worker checks it again before sending it. Public files of the
    platform: no secret."""

    FILES = "files/"

    prepare = models.ForeignKey(ServerPrepare, on_delete=models.PROTECT, related_name="files")
    name = models.CharField(max_length=64)
    sha256 = models.CharField(max_length=64)
    content = models.BinaryField(editable=False)

    objects = ScopedManager.from_queryset(DeployQuerySet)()

    class Meta:
        ordering = ["prepare", "name"]
        constraints = [models.UniqueConstraint(fields=["prepare", "name"], name="deployments_prepare_file_unique")]

    def __str__(self) -> str:
        return self.name


# --- GAP 15: the panel endpoints a server holds (deployments.endpoints) -----------------------------------------------


class EndpointsJob(BaseModel):
    """One look at (``show``) or one update of (``set``) the values a client server holds that point at the panel:
    ``REGISTRY_HOST`` and the agent's report and monthly URLs, over the edtech-ops forced command
    (``panel-endpoints show|set``, platform v1.3.0). Owner only; ``set`` with step-up ``servers.endpoints`` and always
    the panel's OWN configured values (``registry_host``, ``hooks_base_url``: what was confirmed, and what the
    ssh-worker checks again before sending), never typed text. A batch ("all servers of this client", "all servers")
    is one row per server, sharing ``batch``.

    ``queued`` → ``running`` → ``done`` or ``failed`` (``failure_code``: a fixed code, deployments.endpoints
    FAILURE_CODES). At most one active row per server. ``result_*``: the server's result line, kept only when it parsed
    as a clean ok / unchanged / updated (``result_known``; never on a mismatch, an unexpected result or a failure); its
    values are the ones in force on the server after the run, "" for its ``null``. ``result_backup`` is informational,
    never decided on."""

    class Action(models.TextChoices):
        SHOW = "show"
        SET = "set"

    class State(models.TextChoices):
        QUEUED = "queued"
        RUNNING = "running"  # the ssh-worker claimed it
        DONE = "done"
        FAILED = "failed"

    server = models.ForeignKey(Server, on_delete=models.PROTECT, related_name="+")
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="+")
    action = models.CharField(max_length=4, choices=Action.choices)
    batch = models.UUIDField(null=True, blank=True)  # the rows of one batch request share it
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    registry_host = models.CharField(max_length=200, blank=True)  # set: the panel's own value, as confirmed
    hooks_base_url = models.CharField(max_length=200, blank=True)  # set: the panel's own value, as confirmed
    state = models.CharField(max_length=8, choices=State.choices, default=State.QUEUED, db_index=True)
    failure_code = models.CharField(max_length=48, blank=True)
    deadline = models.DateTimeField(null=True, blank=True)  # the tick fails a job still active after it
    claimed_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    exit_status = models.IntegerField(null=True, blank=True)
    lost = models.BooleanField(default=False)
    result_known = models.BooleanField(default=False)
    result_status = models.CharField(max_length=10, blank=True)
    result_exit_code = models.IntegerField(null=True, blank=True)
    result_registry_host = models.CharField(max_length=200, blank=True)
    result_hooks_base_url = models.CharField(max_length=200, blank=True)
    result_report_url = models.CharField(max_length=220, blank=True)
    result_monthly_url = models.CharField(max_length=220, blank=True)
    result_retagged = models.IntegerField(null=True, blank=True)
    result_untagged = models.IntegerField(null=True, blank=True)
    result_agent = models.CharField(max_length=16, blank=True)
    result_backup = models.CharField(max_length=200, blank=True)  # informational only
    version = models.PositiveIntegerField(default=1)

    objects = ScopedManager.from_queryset(DeployQuerySet)()

    ACTIVE = (State.QUEUED, State.RUNNING)

    class Meta:
        ordering = ["-created_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["server"],
                condition=Q(state__in=["queued", "running"]),
                name="deployments_one_active_endpoints_job_per_server",
            ),
            models.CheckConstraint(
                condition=Q(state="failed") | Q(failure_code=""), name="deployments_endpoints_code_only_failed"
            ),
            models.CheckConstraint(
                condition=Q(action="set") | Q(registry_host="", hooks_base_url=""),
                name="deployments_endpoints_values_only_set",
            ),
        ]

    def __str__(self) -> str:
        return f"panel endpoints {self.action} {self.pk}: {self.state}"


class GoLive(BaseModel):
    """The record of a client's ``uat -> live`` transition (``deployments.golive``), written once: the UAT sign-off, the
    off-site backup check (or the Owner's written reason to go without it) and the server proof the gate passed on."""

    class OffsiteBackup(models.TextChoices):
        OK = "ok"
        WAIVED = "waived"

    client = models.OneToOneField(Client, on_delete=models.PROTECT, related_name="+")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    signed_off_on = models.DateField()
    signoff_note = models.CharField(max_length=500)  # who signed and how; never in the audit log
    offsite_backup = models.CharField(max_length=6, choices=OffsiteBackup.choices)
    override_reason = models.CharField(max_length=500, blank=True)  # never in the audit log
    # one entry per server in service: {"server": id, "deployment": id, "tag": "vX.Y.Z"}; of a go-live by hand:
    # {"server": id, "check": id, "tag": "vX.Y.Z" or ""}, the server's own answer that it is Live
    proof = models.JSONField()
    # done on the servers by hand and recorded afterwards (``golive.record_by_hand``): the panel removed no demo data.
    # ``db_default``: after a rollback the older code writes its rows without it
    by_hand = models.BooleanField(default=False, db_default=False)

    objects = ScopedManager.from_queryset(DeployQuerySet)()

    class Meta:
        ordering = ["-created_at", "id"]


class StageCheck(BaseModel):
    """One question to one server, asked by a person before go-live: ``set-stage check``. The newest one of a server is
    its answer, for ``deployments.purge.CHECK_FRESH``."""

    class State(models.TextChoices):
        QUEUED = "queued"
        RUNNING = "running"
        OK = "ok"
        FAILED = "failed"

    server = models.ForeignKey(Server, on_delete=models.PROTECT, related_name="+")
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="+")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    state = models.CharField(max_length=7, choices=State.choices, default=State.QUEUED)
    failure_code = models.CharField(max_length=48, blank=True)
    checked_at = models.DateTimeField(null=True, blank=True)
    # the stage the server said, and when it was asked: ``purge.marked_live`` learns from it too
    stage = models.CharField(max_length=4, blank=True, db_default="", choices=[(s, s) for s in ("uat", "live")])
    asked_at = models.DateTimeField(null=True, blank=True)

    objects = ScopedManager.from_queryset(DeployQuerySet)()

    class Meta:
        ordering = ["-created_at", "id"]


class EnvCopyFetch(BaseModel):
    """The panel's newest try to fetch one server's sealed env files (``deployments.env_copies``); the files themselves
    are versions in the vault (``envbackup.SealedCopy``). ``request``: this try's own id, new each time, so that a late
    answer of an earlier try is never taken for this one's."""

    class State(models.TextChoices):
        QUEUED = "queued"
        RUNNING = "running"
        OK = "ok"  # the vault has what the server has
        FAILED = "failed"

    ACTIVE = (State.QUEUED, State.RUNNING)

    server = models.OneToOneField(Server, on_delete=models.PROTECT, related_name="+")
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="+")
    request = models.UUIDField()
    state = models.CharField(max_length=7, choices=State.choices)
    reason = models.CharField(max_length=24, blank=True)  # of the last try that failed: ``env_copies.REASONS``
    asked_at = models.DateTimeField()
    deadline = models.DateTimeField(null=True)  # the tick ends a try still active after it
    ok_at = models.DateTimeField(null=True)
    failing_since = models.DateTimeField(null=True)  # the first failure since the last copy
    alerted = models.BooleanField(default=False)  # the warning is open

    objects = ScopedManager.from_queryset(DeployQuerySet)()

    class Meta:
        ordering = ["server_id"]


class SiteSettings(BaseModel):
    """The contact and payment values the panel last read from one server's site (``deployments.site_settings``). Shown
    on the client's own public site, yet kept out of logs, audit entries and alerts. ``client``: whose site it was when
    it was read; after the server moved to another client the row counts for nobody until it is read again."""

    server = models.OneToOneField(Server, on_delete=models.PROTECT, related_name="+")
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="+")
    contact = models.JSONField(null=True)  # every key, each a text, "" (nothing shown) or null (what was built in)
    payment = models.JSONField(null=True)
    sha256 = models.CharField(max_length=64, blank=True)  # of the server's whole file, sent back with a change
    unfinished = models.BooleanField(null=True)  # a change was cut off: the site may run with the values before it
    open_timed_exams = models.PositiveIntegerField(null=True)
    read_at = models.DateTimeField(null=True)  # when the values above were read
    last_read = models.CharField(max_length=16, blank=True)  # "" or why the newest read failed
    changed_at = models.DateTimeField(null=True)  # the last change made from the panel
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+")

    objects = ScopedManager.from_queryset(DeployQuerySet)()

    class Meta:
        ordering = ["server_id"]


class SiteSettingsJob(BaseModel):
    """One read (``show``) or one change (``set``, ``deployments.site_changes``) of a server's contact and payment
    values, run by the ssh-worker. A change holds the values it is about until it is settled, then none."""

    class Action(models.TextChoices):
        SHOW = "show"
        SET = "set"

    class State(models.TextChoices):
        QUEUED = "queued"
        RUNNING = "running"
        DONE = "done"
        FAILED = "failed"
        UNCLEAR = "unclear"  # a change that was sent, and no clear answer: the next read decides

    server = models.ForeignKey(Server, on_delete=models.PROTECT, related_name="+")
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="+")
    action = models.CharField(max_length=4, choices=Action.choices)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+")
    state = models.CharField(max_length=8, choices=State.choices, default=State.QUEUED, db_index=True)
    result = models.CharField(max_length=10, blank=True)
    reason = models.CharField(max_length=24, blank=True)  # a fixed code: ``site_settings.REASONS``
    field = models.CharField(max_length=32, blank=True)  # the name of the field that was refused, never its value
    deadline = models.DateTimeField(null=True)  # the tick ends a job still active after it
    # a change only. ``changes``: the changed keys by block; ``seen``: the values the person saw, then those the fresh
    # read found; ``request``: the whole of both blocks as sent
    changes = models.JSONField(null=True)
    seen = models.JSONField(null=True)
    request = models.JSONField(null=True)
    expect_sha256 = models.CharField(max_length=64, blank=True, db_default="")
    fields = models.JSONField(default=list, db_default=[])  # the names of the changed fields, for the record
    accept_open_exams = models.BooleanField(default=False, db_default=False)
    on_unfinished = models.BooleanField(default=False, db_default=False)  # finishes or corrects a cut-off change
    sent = models.BooleanField(default=False, db_default=False)  # the request may have reached the server
    finished_at = models.DateTimeField(null=True)

    objects = ScopedManager.from_queryset(DeployQuerySet)()

    ACTIVE = (State.QUEUED, State.RUNNING)

    class Meta:
        ordering = ["-created_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["server", "action"],
                condition=Q(state__in=["queued", "running"]),
                name="deployments_one_active_site_settings_job",
            ),
        ]


class ServerLogins(BaseModel):
    """Whose SSH key a server said may log in as ``deploy`` (``deployments.server_logins``): the newest answer that was
    understood. Public keys' fingerprints and labels only. It is the server's file, whichever client it belongs to;
    ``client`` is the one whose name it answered to."""

    server = models.OneToOneField(Server, on_delete=models.PROTECT, related_name="+")
    client = models.ForeignKey(Client, on_delete=models.PROTECT, null=True, related_name="+")
    found = models.JSONField(
        default=list
    )  # the lines of the file: fingerprint, type, label, added_by, added_on, managed
    more = models.PositiveIntegerField(default=0)  # further lines that are not from the panel and were not kept
    read_at = models.DateTimeField(null=True)
    last_read = models.CharField(max_length=16, blank=True)  # "" or why the newest read failed

    objects = ScopedManager.from_queryset(DeployQuerySet)()


class ServerLoginJob(BaseModel):
    """One read, or one key put on or taken off one server, run by the ssh-worker (``deployments.server_logins``).

    ``approved_by``: who let an added key through; the ssh-worker sends none without it. Today that is the Owner who
    asked, with a fresh code. Should a second Owner be needed one day, the job starts in ``waiting``, the approval fills
    the two fields and sends it; nothing else changes."""

    class Action(models.TextChoices):
        SHOW = "show"
        ADD = "add"
        REMOVE = "remove"

    class State(models.TextChoices):
        WAITING = "waiting"  # for a second Owner: not used yet
        QUEUED = "queued"
        RUNNING = "running"
        DONE = "done"
        FAILED = "failed"
        UNCLEAR = "unclear"  # a change that was sent, and no clear answer: the next read decides

    server = models.ForeignKey(Server, on_delete=models.PROTECT, related_name="+")
    # The name the server is asked by. For a read or a removal it may be a former client; None: no name is known.
    client = models.ForeignKey(Client, on_delete=models.PROTECT, null=True, related_name="+")
    action = models.CharField(max_length=6, choices=Action.choices)
    entry = models.ForeignKey(AccessKey, on_delete=models.PROTECT, null=True, related_name="+")  # None: not on the list
    fingerprint = models.CharField(max_length=64, blank=True)  # a change only
    label = models.CharField(max_length=40, blank=True)  # an added key only: as it stands on the server
    asked_by = models.CharField(max_length=40, blank=True)  # the same
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+")
    state = models.CharField(max_length=8, choices=State.choices, default=State.QUEUED, db_index=True)
    reason = models.CharField(max_length=24, blank=True)  # a fixed code
    deadline = models.DateTimeField(null=True)  # the tick ends a job still active after it
    finished_at = models.DateTimeField(null=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+")
    approved_at = models.DateTimeField(null=True)
    told_at = models.DateTimeField(null=True)  # the end of a change is in the audit log

    objects = ScopedManager.from_queryset(DeployQuerySet)()

    ACTIVE = (State.QUEUED, State.RUNNING)

    class Meta:
        ordering = ["-created_at", "id"]
        indexes = [models.Index(fields=["server", "fingerprint"], name="deployments_login_job_server")]
        constraints = [
            models.UniqueConstraint(
                fields=["server"],
                condition=Q(state__in=["queued", "running"], action="show"),
                name="deployments_one_active_login_read",
            ),
        ]


class DemoPurge(BaseModel):
    """One go-live attempt that passed every gate and now removes the demo data from the client's servers
    (``deployments.purge``). The client goes live only when every server's row is done and the gates pass again."""

    class State(models.TextChoices):
        RUNNING = "running"
        DONE = "done"
        FAILED = "failed"

    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="+")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    state = models.CharField(max_length=7, choices=State.choices, default=State.RUNNING)
    failure_code = models.CharField(max_length=48, blank=True)
    signed_off_on = models.DateField()
    signoff_note = models.CharField(max_length=500)  # never in the audit log
    override_reason = models.CharField(max_length=500, blank=True)  # never in the audit log
    finished_at = models.DateTimeField(null=True, blank=True)

    objects = ScopedManager.from_queryset(DeployQuerySet)()

    class Meta:
        ordering = ["-created_at", "id"]
        constraints = [
            models.UniqueConstraint(fields=["client"], condition=Q(state="running"), name="deployments_one_purge")
        ]


class DemoPurgeServer(BaseModel):
    """The purge on one server. First ``set-stage check``: ``ready``, waiting until EVERY server of the purge said
    it can be marked Live. Then a dry run and the apply with the dry run's digest; and once EVERY server of the
    purge has removed its demo data (``purged``, waiting in that state), ``set-stage live`` (``queued`` and ``running``
    again). ``done`` with ``stage_live``: the server confirmed it. Counts and digests only: the server's result lines
    carry no personal data, and only their checked fields are kept."""

    class State(models.TextChoices):
        QUEUED = "queued"
        RUNNING = "running"
        READY = "ready"  # waiting for the other servers' check; nothing was deleted anywhere
        PURGED = "purged"  # waiting for the other servers' purge
        DONE = "done"
        FAILED = "failed"

    ACTIVE = (State.QUEUED, State.RUNNING, State.READY, State.PURGED)

    purge = models.ForeignKey(DemoPurge, on_delete=models.PROTECT, related_name="servers")
    server = models.ForeignKey(Server, on_delete=models.PROTECT, related_name="+")
    state = models.CharField(max_length=7, choices=State.choices, default=State.QUEUED)
    failure_code = models.CharField(max_length=48, blank=True)
    plan_sha256 = models.CharField(max_length=64, blank=True)
    planned = models.JSONField(default=dict)  # model label -> count, from the dry run
    deleted = models.JSONField(default=dict)  # the same, from the apply
    kept = models.PositiveIntegerField(default=0)  # demo courses left because real users use them
    backup_id = models.CharField(max_length=120, blank=True)
    # ``db_default``: after a rollback the older code writes its rows without these columns
    # the server said, in this run, that it can be marked Live
    ready = models.BooleanField(default=False, db_default=False)
    # the apply was sent and its answer does not say what happened: the demo data may be gone
    may_have_removed = models.BooleanField(default=False, db_default=False)
    applied = models.BooleanField(default=False)  # False and purged: the server had nothing to remove
    # the server said, in this run, that no demo data is left
    none_left = models.BooleanField(default=False, db_default=False)
    # the server's demo data is gone (kept after the run: the retry rule, deployments.purge.record_dry_run)
    purged = models.BooleanField(default=False)
    stage_live = models.BooleanField(default=False)  # the server confirmed it is marked Live
    # what this run last learned of the server's own stage; "" while it said nothing (``purge.marked_live``)
    stage_known = models.CharField(
        max_length=5, blank=True, db_default="", choices=[(s, s) for s in ("uat", "maybe", "live")]
    )
    stage_known_at = models.DateTimeField(null=True, blank=True)
    deadline = models.DateTimeField(null=True, blank=True)

    objects = ScopedManager.from_queryset(DeployQuerySet)()

    class Meta:
        ordering = ["created_at", "id"]
