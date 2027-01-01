"""Clients and servers, as data (DATA_MODEL.md, "fleet"). No field holds a credential: no password, private key, API
token or provider key (DECISIONS.md, decision 17; a guard test checks the field names), with ONE written exception:
``ServerCredential``, the per-server SSH keys encrypted with SSH_KEK (decision 25, phase 3 PR 3e). The SSH host-key
*fingerprint* is public information and is allowed.

Rows are archived, never deleted through the application. Every edit names the ``version`` it was made on
(SECURITY_AND_PERMISSIONS.md §6.1a, "Concurrent whole-list writes").
"""

from __future__ import annotations

from datetime import date
from zoneinfo import ZoneInfo

from django.db import models
from django.db.models import Q
from django.db.models.functions import TruncDate
from django.utils import timezone

from core.models import BaseModel
from core.querysets import ScopedManager, ScopedQuerySet
from releases.models import Release

from .validators import (
    RESERVED_SLUGS,  # noqa: F401  (re-exported: the registry's reserved account names, remote)
    SUPPORT_WHATSAPP_MAX_LENGTH,
    validate_address,
    validate_domain,
    validate_fingerprint,
    validate_slug,
    validate_support_whatsapp_url,
)

CLIENT_READERS = ("clients.view", "clients.manage")
BUSINESS_READERS = ("clients.business_metrics",)  # a client's business numbers (decision 21; observability §7.3)
SERVER_READERS = ("servers.view", "servers.manage", "servers.set_host_key")


class ClientQuerySet(ScopedQuerySet):
    scope_permissions = frozenset(CLIENT_READERS)


class ServerQuerySet(ScopedQuerySet):
    scope_permissions = frozenset(SERVER_READERS)


class ClientChoiceQuerySet(ScopedQuerySet):
    """``Client.choices``: the minimal client list (``/api/clients/choices/``), open to server readers too, because the
    server pages need client names. Only ``Client`` rows: contacts keep ``ClientQuerySet`` (client readers only), and
    the view serializes five fields (id, name, kind, stage, status)."""

    scope_permissions = frozenset(CLIENT_READERS + SERVER_READERS)


class ClientBusinessQuerySet(ScopedQuerySet):
    """``Client.business``: the clients whose business page a holder of ``clients.business_metrics`` may open (only
    their id and name are shown there). Scope ``all`` only: a client has no account-manager field yet (PHASES.md)."""

    scope_permissions = frozenset(BUSINESS_READERS)


def attention(release: Release | None) -> str | None:
    """Why a linked release needs a look, as a fixed code: ``integrity_alert`` (its tag moved) before ``withdrawn``;
    None when there is no release or nothing is wrong. Read-only, computed on every read."""
    if release is None:
        return None
    if release.integrity_alert:
        return "integrity_alert"
    if release.withdrawn:
        return "withdrawn"
    return None


class Client(BaseModel):
    class Kind(models.TextChoices):
        CUSTOMER = "customer"
        INTERNAL = "internal"  # our own staging server is an internal client (decision 3)

    class Stage(models.TextChoices):
        UAT = "uat"
        LIVE = "live"

    class Status(models.TextChoices):
        ACTIVE = "active"
        SUSPENDED = "suspended"
        ARCHIVED = "archived"

    class SupportPolicy(models.TextChoices):
        STOP = "stop"  # after support ends, stop updates (the default, decision 17)
        CONTINUE = "continue"

    name = models.CharField(max_length=200)
    slug = models.CharField(max_length=63, unique=True, validators=[validate_slug])
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.CUSTOMER)
    # Read-only in the API: only the uat -> live transition writes `live` (``fleet.services.mark_live``).
    stage = models.CharField(max_length=4, choices=Stage.choices, default=Stage.UAT)
    # When the audited uat -> live transition ran (decision 55): only that transition writes it
    # (``fleet.services.mark_live``). Without it no deploy to a live client passes the pre-checks
    # (``live_gate_closed``).
    went_live_at = models.DateTimeField(null=True, blank=True, editable=False)
    # set by the archive action, cleared by a restore; null for a client archived before the panel kept it
    archived_at = models.DateTimeField(null=True, blank=True, editable=False)
    # the Owner let the client go live without a recent off-site backup (the reason: ``deployments.GoLive``): shown as
    # a warning on the client
    offsite_backup_waived = models.BooleanField(default=False, editable=False)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE, db_index=True)
    support_policy = models.CharField(max_length=10, choices=SupportPolicy.choices, default=SupportPolicy.STOP)
    support_until = models.DateField(null=True, blank=True)
    contract_start = models.DateField(null=True, blank=True)
    contract_end = models.DateField(null=True, blank=True)
    notes = models.CharField(max_length=1000, blank=True, default="")
    # The platform's domain on this client's server ("" = not recorded): the probe's TLS name and Host header
    # (design/observability.md §2.1). Unique when set.
    domain = models.CharField(max_length=253, blank=True, default="", validators=[validate_domain])
    # The client's support WhatsApp group link (null = not set): delivered to the client's platform with the lock epic
    # (3h, design/phase-3.md §3.6) so its staff dashboard can show "contact Khatwa Support". Stored only today. A join
    # credential for the group: never in the audit log, a log line or an error message.
    support_whatsapp_url = models.CharField(  # noqa: DJ001  (null, not "": not set is null, as the API answers)
        max_length=SUPPORT_WHATSAPP_MAX_LENGTH, null=True, blank=True, validators=[validate_support_whatsapp_url]
    )
    # Whether the client's platform shows the "Powered by Khatwa" signature. Delivered in the signed features file
    # (only when False: features.signer.build_file); written by ``features.services.set_powered_by`` alone.
    powered_by_khatwa = models.BooleanField(default=True, db_default=True)
    # The release this client is held at (decision 7). Display only until Phase 3: nothing deploys or enforces it yet.
    pinned_release = models.ForeignKey(
        Release, on_delete=models.PROTECT, null=True, blank=True, related_name="pinned_clients"
    )
    # The one server whose reported business numbers count for this client (design/observability.md §7.3): set by the
    # system when the client has exactly one server in service and no source, changed with servers.manage on the
    # client's version, cleared when that server leaves the client or is decommissioned or archived (then the rule
    # runs again). Reports of any other server keep their business values out.
    business_source = models.ForeignKey("Server", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    version = models.PositiveIntegerField(default=1)

    objects = ScopedManager.from_queryset(ClientQuerySet)()
    choices = ScopedManager.from_queryset(ClientChoiceQuerySet)()
    business = ScopedManager.from_queryset(ClientBusinessQuerySet)()

    class Meta:
        ordering = ["name", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(support_until__isnull=True)
                | Q(contract_start__isnull=True)
                | Q(support_until__gte=models.F("contract_start")),
                name="fleet_client_support_after_contract_start",
            ),
            models.CheckConstraint(
                condition=Q(contract_end__isnull=True)
                | Q(contract_start__isnull=True)
                | Q(contract_end__gte=models.F("contract_start")),
                name="fleet_client_contract_end_after_start",
            ),
            models.UniqueConstraint(fields=["domain"], condition=~Q(domain=""), name="fleet_client_domain_unique"),
            # not set is null, never "": one way to say "none"
            models.CheckConstraint(
                condition=~Q(support_whatsapp_url=""), name="fleet_client_support_whatsapp_not_empty"
            ),
        ]

    def __str__(self) -> str:
        return self.slug


# --- the clients that count in the company's totals (docs/design/reports.md §1) ---------------------------------------
# Trials, our own clients and one marked live without the audited transition stay stored and are in no total.
COUNTED = Q(kind=Client.Kind.CUSTOMER, stage=Client.Stage.LIVE, went_live_at__isnull=False)


def counted_from(client: Client) -> date | None:
    """The Cairo day from which the client's days count; ``None``: it is not counted at all. ``COUNTED`` for one row."""
    counted = client.kind == Client.Kind.CUSTOMER and client.stage == Client.Stage.LIVE
    return timezone.localdate(client.went_live_at) if counted and client.went_live_at else None


def in_totals(clients, day: date | None = None):
    """``clients`` narrowed to those that count, on ``day`` when one is given. Archived ones are the caller's matter."""
    clients = clients.filter(COUNTED)
    return clients if day is None else clients.filter(went_live_at__date__lte=day)


def counted_days(rows):
    """``rows`` with a ``client`` and a ``day``, without the days of a counted client before it went live. The rows of a
    client that is not counted are left as they are: who adds clients up leaves those out first (``in_totals``)."""
    counted = Q(**{f"client__{name}": value for name, value in COUNTED.children})
    return rows.exclude(counted & Q(day__lt=TruncDate("client__went_live_at")))


class ClientContact(BaseModel):
    """A person at the client: personal data. Shown only with the client's permissions, never in the audit log."""

    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="contacts")
    name = models.CharField(max_length=200)
    email = models.EmailField(blank=True, default="")
    phone = models.CharField(max_length=40, blank=True, default="")
    role_label = models.CharField(max_length=100, blank=True, default="")

    objects = ScopedManager.from_queryset(ClientQuerySet)()

    class Meta:
        ordering = ["name", "id"]


class Server(BaseModel):
    class Status(models.TextChoices):
        PLANNED = "planned"
        PROVISIONED = "provisioned"
        READY = "ready"
        # Only through the maintenance actions (``ready ⇄ maintenance``, at most 24 h, design/observability.md §6.2).
        MAINTENANCE = "maintenance"
        DECOMMISSIONED = "decommissioned"  # terminal

    class CostPeriod(models.TextChoices):
        MONTH = "month"
        YEAR = "year"

    label = models.CharField(max_length=100, unique=True, validators=[validate_slug])
    provider = models.CharField(max_length=100, blank=True, default="", db_index=True)
    region = models.CharField(max_length=100, blank=True, default="")
    # The provider's own name of the VPS and its plan (for support tickets).
    provider_ref = models.CharField(max_length=100, blank=True, default="")
    plan = models.CharField(max_length=100, blank=True, default="")
    # An IP address (the probe target, no DNS); after 'planned' only servers.set_host_key changes it (with the
    # fingerprint). Rows recorded before phase 3 O1 may still hold a host name: they have no probe target.
    address = models.CharField(max_length=253, blank=True, default="", validators=[validate_address])
    os = models.CharField(max_length=100, blank=True, default="")
    vcpu = models.PositiveSmallIntegerField(null=True, blank=True)
    ram_mb = models.PositiveIntegerField(null=True, blank=True)
    disk_gb = models.PositiveIntegerField(null=True, blank=True)
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.PLANNED, db_index=True)
    renewal_date = models.DateField(null=True, blank=True)
    # What the server costs us: seen and changed only with servers.costs (design/observability.md §7.3).
    cost_amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    cost_currency = models.CharField(max_length=3, blank=True, default="")  # ISO 4217, upper case
    cost_period = models.CharField(max_length=5, choices=CostPeriod.choices, blank=True, default="")
    # Public information (what `ssh-keygen -lf` prints), not a key: the panel never stores a private key.
    ssh_host_key_fingerprint = models.CharField(
        max_length=50, blank=True, default="", validators=[validate_fingerprint]
    )  # "" = not recorded yet
    notes = models.CharField(max_length=1000, blank=True, default="")
    # The 1-hour hold after a change of the address or host-key pin (design/phase-3.md §2.1): SSH jobs for this server
    # wait until ``host_hold_until``. ``host_prior_*`` are the address and pin in force before the current hold began
    # (the last values whose hold completed, or the first values): the only values an Owner's revert restores at once.
    host_hold_until = models.DateTimeField(null=True, blank=True)
    host_prior_address = models.CharField(max_length=253, blank=True, default="")
    host_prior_fingerprint = models.CharField(max_length=50, blank=True, default="")
    client = models.ForeignKey(Client, on_delete=models.PROTECT, null=True, blank=True, related_name="servers")
    # What staff recorded as running there (a manual record of reality, any recorded release, even a withdrawn one),
    # and when the panel recorded it (server time). The panel does not check it on the server.
    installed_release = models.ForeignKey(
        Release, on_delete=models.PROTECT, null=True, blank=True, related_name="installed_servers"
    )
    installed_recorded_at = models.DateTimeField(null=True, blank=True)
    archived_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)

    objects = ScopedManager.from_queryset(ServerQuerySet)()

    class Meta:
        ordering = ["label", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(installed_release__isnull=True, installed_recorded_at__isnull=True)
                | Q(installed_release__isnull=False, installed_recorded_at__isnull=False),
                name="fleet_server_installed_recorded_together",
            ),
            models.CheckConstraint(
                condition=Q(cost_amount__isnull=True, cost_currency="", cost_period="")
                | (Q(cost_amount__isnull=False, cost_amount__gte=0) & ~Q(cost_currency="") & ~Q(cost_period="")),
                name="fleet_server_cost_complete",
            ),
        ]

    def __str__(self) -> str:
        return self.label


IN_SERVICE = ("ready", "maintenance")  # Server.Status values of a server in service: one in maintenance still reports
# the statuses a features file is delivered to and a deploy may target (``deployments.prechecks.IN_SERVICE``), shared
# with the signer (GAP 7: which servers of a partly moved client are still on the Mac key)
DELIVERY_STATUSES = ("provisioned", "ready", "maintenance")


def in_service_server_ids(client_id, limit: int = 2) -> list:
    """Up to ``limit`` ids of the client's servers in service (``ready`` or ``maintenance``) that are not archived: the
    candidates for its business source (design/observability.md §7.3). Two are enough to tell "exactly one" from
    "several"."""
    # guard: unscoped-ok: a system read of one client's server ids, for the business-source rule and its warning flag
    rows = Server.objects.filter(client_id=client_id, status__in=IN_SERVICE, archived_at__isnull=True)
    return list(rows.order_by("pk").values_list("pk", flat=True)[:limit])


IN_SERVICE_SERVERS = models.Count(
    "servers", filter=Q(servers__status__in=IN_SERVICE, servers__archived_at__isnull=True), distinct=True
)  # a list's annotation (``in_service_servers``), so the warning flag costs no query per row


def business_source_missing(client: Client) -> bool:
    """The "no business source" warning: the client (not archived) has no source and two or more servers in service
    (``ready`` or ``maintenance``), so the panel does not guess and a person with ``servers.manage`` must choose. With
    one the panel sets it itself; with none there is nothing to choose. Every path that retires a source clears it in
    the same transaction, so "no source" is "no usable source". A flag only: never a business value. Reads the
    ``in_service_servers`` annotation (``IN_SERVICE_SERVERS``) when the queryset has it."""
    if client.business_source_id is not None or client.status == Client.Status.ARCHIVED:
        return False
    count = getattr(client, "in_service_servers", None)
    return (count if count is not None else len(in_service_server_ids(client.pk))) >= 2


class MaintenanceWindowQuerySet(ScopedQuerySet):
    scope_permissions = frozenset(SERVER_READERS)


class MaintenanceWindow(BaseModel):
    """One maintenance window of a server (design/observability.md §6.2). Opened by ``servers.manage`` with a reason and
    a planned end at most 24 h later; closed by hand or, at its planned end, by the system (``ended_by`` null). While
    one is open the server's status is ``maintenance``; at most one is open per server."""

    server = models.ForeignKey(Server, on_delete=models.PROTECT, related_name="maintenance_windows")
    started_at = models.DateTimeField()
    planned_end = models.DateTimeField()
    ended_at = models.DateTimeField(null=True, blank=True)
    reason = models.CharField(max_length=200)
    started_by = models.ForeignKey(
        "accounts.StaffUser", on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    ended_by = models.ForeignKey(
        "accounts.StaffUser", on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )

    objects = ScopedManager.from_queryset(MaintenanceWindowQuerySet)()

    class Meta:
        ordering = ["-started_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["server"], condition=Q(ended_at__isnull=True), name="fleet_maintenance_one_open"
            ),
            models.CheckConstraint(condition=Q(planned_end__gt=models.F("started_at")), name="fleet_maintenance_ends"),
        ]


# --- a server's cost history (design/finance.md §1.6, PR F3) ----------------------------------------------------------

CAIRO = ZoneInfo("Africa/Cairo")  # the business calendar: a change takes effect on a Cairo day
COST_HISTORY_READERS = ("servers.costs", "finance.view")  # who may read it (the views narrow servers.costs further)


def cairo_day(moment) -> date:
    """The Cairo calendar day of an aware ``moment``."""
    return timezone.localdate(moment, CAIRO)


class CostHistoryAppendOnly(Exception):
    """An attempt to change or delete a row of a server's cost history."""


class ServerCostChangeQuerySet(ScopedQuerySet):
    """Append-only: no update and no delete through any queryset (the database refuses them too, migration 0008)."""

    scope_permissions = frozenset(COST_HISTORY_READERS)

    def update(self, **kwargs):
        raise CostHistoryAppendOnly("a server's cost history is never updated: record a new change")

    def delete(self):
        raise CostHistoryAppendOnly("a server's cost history is never deleted")

    def bulk_update(self, objs, fields, batch_size=None):
        raise CostHistoryAppendOnly("a server's cost history is never updated: record a new change")

    def update_or_create(self, *args, **kwargs):
        raise CostHistoryAppendOnly("a server's cost history is never updated: record a new change")

    def _raw_delete(self, using):
        raise CostHistoryAppendOnly("a server's cost history is never deleted")


class ServerCostChange(BaseModel):
    """One change of what a server costs, from ``effective_on`` (a Cairo day) until the next change (design/finance.md
    §1.6). **Append-only**: the model, its queryset and database triggers (migration 0008) refuse every update and
    delete. Written only by ``services.set_cost`` (the existing ``POST /api/servers/<id>/cost/``), in the same
    transaction as the server's three cost fields; migration 0008 recorded one row per server that existed then, from
    its cost at that time, dated the server's creation (Cairo).

    The three cost fields are copied exactly as the server holds them (``amount``: decimal, 2 places; null: no cost
    from that day). The conversion to minor units of the currency happens once, in finance's ``ServerCostMonth``,
    where the one rounding of a row happens (design/finance.md §9.5). ``provider`` and ``plan`` are copied from the
    server at the time. ``sequence`` is 1, 2, ... per server (the database checks it, and that ``effective_on`` never
    goes back), so two changes on one day keep their order: the later one is in force from that day."""

    server = models.ForeignKey(Server, on_delete=models.PROTECT, related_name="cost_changes")
    sequence = models.PositiveIntegerField()
    effective_on = models.DateField()
    amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=3, blank=True, default="")
    period = models.CharField(max_length=5, choices=Server.CostPeriod.choices, blank=True, default="")
    provider = models.CharField(max_length=100, blank=True, default="")
    plan = models.CharField(max_length=100, blank=True, default="")
    # null: recorded by the migration's backfill, not by a person
    changed_by = models.ForeignKey(
        "accounts.StaffUser", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    objects = ScopedManager.from_queryset(ServerCostChangeQuerySet)()

    class Meta:
        ordering = ["server_id", "sequence"]
        constraints = [
            models.UniqueConstraint(fields=["server", "sequence"], name="fleet_cost_change_sequence"),
            models.CheckConstraint(condition=Q(sequence__gte=1), name="fleet_cost_change_sequence_positive"),
            models.CheckConstraint(
                condition=Q(amount__isnull=True, currency="", period="")
                | (Q(amount__isnull=False, amount__gte=0) & ~Q(currency="") & ~Q(period="")),
                name="fleet_cost_change_complete",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.server_id} #{self.sequence}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise CostHistoryAppendOnly("a server's cost history is never updated: record a new change")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise CostHistoryAppendOnly("a server's cost history is never deleted")


class ServerCredentialQuerySet(ScopedQuerySet):
    scope_permissions = frozenset(SERVER_READERS)


class ServerCredential(BaseModel):
    """A per-server SSH key of the panel (decision 25, design/phase-3.md §2.1; DATA_MODEL.md): the written exception to
    decisions 17 and 20, and the ONE model outside ``accounts`` the credential guard allows (by name).

    The private key is generated in the ssh-worker and stored only encrypted with ``SSH_KEK`` (``vault.encrypt_ssh``,
    AAD bound to this row and field): ``private_nonce`` and ``private_ciphertext``. It is never logged, never in an API
    answer, an audit event or an alert; only ``public_key`` and ``fingerprint`` are ever shown. Rows are written only by
    ``fleet.services`` (generation through the Owner's host command ``ssh_key``, in the ssh-worker).

    - ``ssh_edtech_ops``: the key the server's dispatcher accepts (``deploy vX.Y.Z [--dry-run]`` only).
    - ``ssh_bootstrap``: the one-time root key of the bootstrap; ``expires_at`` = issue + 24 h. It is destroyed at the
      end of the bootstrap or at ``expires_at``, whatever happened (``fleet.tasks.destroy_expired_bootstrap_keys``).

    One active row (not rotated, not destroyed) per (server, kind). A rotation marks the old row ``rotated_at`` and
    keeps its ciphertext until the new key has passed a dry-run (SECURITY_AND_PERMISSIONS.md §4.1); destroying
    overwrites the ciphertext and nonce with empty bytes and sets ``destroyed_at``."""

    class Kind(models.TextChoices):
        SSH_EDTECH_OPS = "ssh_edtech_ops"
        SSH_BOOTSTRAP = "ssh_bootstrap"

    server = models.ForeignKey(Server, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    public_key = models.CharField(max_length=200)  # the OpenSSH line, "ssh-ed25519 AAAA... <comment>": public
    fingerprint = models.CharField(max_length=50, validators=[validate_fingerprint])  # SHA256 of public_key
    private_key_version = models.PositiveSmallIntegerField()  # which SSH_KEK encrypted it (vault.SSH_KEY_VERSION)
    private_nonce = models.BinaryField(max_length=12)
    private_ciphertext = models.BinaryField(max_length=1024)
    expires_at = models.DateTimeField(null=True, blank=True)  # ssh_bootstrap only: issue + 24 h
    rotated_at = models.DateTimeField(null=True, blank=True)
    destroyed_at = models.DateTimeField(null=True, blank=True)

    objects = ScopedManager.from_queryset(ServerCredentialQuerySet)()

    class Meta:
        ordering = ["-created_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["server", "kind"],
                condition=Q(rotated_at__isnull=True, destroyed_at__isnull=True),
                name="fleet_credential_one_active",
            ),
            models.CheckConstraint(
                condition=Q(kind="ssh_edtech_ops", expires_at__isnull=True)
                | Q(kind="ssh_bootstrap", expires_at__isnull=False),
                name="fleet_credential_bootstrap_expires",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.fingerprint}"


ACCESS_READERS = ("servers.access.manage",)


class AccessKeyQuerySet(ScopedQuerySet):
    scope_permissions = frozenset(ACCESS_READERS)


class AccessKey(BaseModel):
    """A person's PUBLIC SSH key for the ``deploy`` login of client servers (owner decision O4; ``fleet.access_keys``).
    Never a private key. Removed keys are kept (``removed_at``): the servers they were put on still accept them."""

    name = models.CharField(max_length=80)  # the person
    public_line = models.CharField(max_length=1500)  # "<type> <base64>", without a comment: public
    fingerprint = models.CharField(max_length=50, validators=[validate_fingerprint])
    added_by = models.ForeignKey("accounts.StaffUser", on_delete=models.PROTECT, related_name="+")
    removed_at = models.DateTimeField(null=True, blank=True)
    removed_by = models.ForeignKey(
        "accounts.StaffUser", on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )

    objects = ScopedManager.from_queryset(AccessKeyQuerySet)()

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["fingerprint"], condition=Q(removed_at__isnull=True), name="fleet_access_key_listed_once"
            ),
        ]

    def __str__(self) -> str:
        return self.fingerprint


class AccessKeyPlacement(BaseModel):
    """A key that the panel sent to a server ("Prepare server", ``deployments.server_logins``). Written before it is
    sent, so it can also name a server that never took it; what the server says later puts it right."""

    entry = models.ForeignKey(AccessKey, on_delete=models.PROTECT, related_name="+")
    server = models.ForeignKey(Server, on_delete=models.PROTECT, related_name="+")

    objects = ScopedManager.from_queryset(AccessKeyQuerySet)()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["entry", "server"], name="fleet_access_key_once_per_server")]


class SshEventQuerySet(ScopedQuerySet):
    scope_permissions = frozenset(SERVER_READERS)


class SshEvent(BaseModel):
    """What the ssh-worker did or refused, waiting for the default ``worker`` to record it (ARCHITECTURE.md §9).

    The ssh-worker holds ``SSH_KEK`` and the database only: no ``DATA_KEK`` (which keys the audit chain), no SMTP, no
    Telegram. So it never writes an audit event, opens an alert or sends a notice itself. It writes one row here, in
    the transaction of what it did, and ``chain_ssh_events`` (beat every minute, and a task sent at commit) turns each
    row into exactly one audit event and, where the row says so, the critical alert and the notice to every Owner. A
    row is marked ``chained_at`` in the same transaction as its audit event, so nothing is lost or chained twice: a
    failed chaining leaves the row for the next run.

    ``details`` holds the audit details already checked against the catalog (``audit.clean_details``): public values
    only (fingerprints, command names, exit statuses), never a key, stdin, output or an address."""

    class Action(models.TextChoices):
        HOST_KEY_MISMATCH = "server.host_key_mismatch"
        SSH_KEY_GENERATED = "server.ssh_key_generated"
        SSH_KEY_ROTATED = "server.ssh_key_rotated"
        SSH_KEY_DESTROYED = "server.ssh_key_destroyed"
        COMMAND_RUN = "remote.command_run"
        BOOTSTRAP_RUN = "remote.bootstrap_run"
        # GAP 4, "prepare a new server" (docs/design/prepare-server.md): each SSH session, the job's end (the warning
        # alert ``server.prepare_failed`` when it failed) and the root key left on the server (a critical alert)
        PREPARE_RUN = "remote.prepare_run"
        PREPARE_FINISHED = "server.prepare_finished"
        PREPARE_KEY_LEFT = "server.prepare_key_left"
        # GAP 15, panel endpoints (deployments.endpoints): a show or set job's end (a failed set: the warning alert
        # ``server.endpoints_failed``; a later set that ends done resolves it). Each session: ``remote.command_run``.
        ENDPOINTS_FINISHED = "server.endpoints_finished"
        # a change of a site's contact or payment values ended (deployments.site_changes): the alert
        # ``server.site_settings_unsure`` when the site may be down or the end is not known; the next good end closes it
        SITE_SETTINGS_FINISHED = "server.site_settings_finished"
        ENV_COPY_FETCHED = "server.env_copy_fetched"  # a new version in the vault (deployments.env_copies)

    class Actor(models.TextChoices):
        HOST = "host"  # the Owner's host command (ssh_key)
        SYSTEM = "system"

    class Outcome(models.TextChoices):
        SUCCESS = "success"
        REFUSED = "refused"

    action = models.CharField(max_length=32, choices=Action.choices)
    actor = models.CharField(max_length=8, choices=Actor.choices)
    server_ref = models.UUIDField()  # the server's id (no foreign key: an event about an unknown id is kept too)
    outcome = models.CharField(max_length=8, choices=Outcome.choices, default=Outcome.SUCCESS)
    details = models.JSONField(default=dict, blank=True)
    alert_text = models.TextField(blank=True)  # non-empty: open the critical host-key alert with this text
    owners_subject = models.CharField(max_length=200, blank=True)  # non-empty: tell every Owner (in-app and email)
    owners_body = models.TextField(blank=True)
    chained_at = models.DateTimeField(null=True, blank=True)

    objects = ScopedManager.from_queryset(SshEventQuerySet)()

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [
            models.Index(fields=["created_at"], condition=Q(chained_at__isnull=True), name="fleet_sshevent_pending")
        ]

    def __str__(self) -> str:
        return f"{self.action} {self.server_ref}"
