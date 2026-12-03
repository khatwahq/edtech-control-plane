"""Clients and servers, as data (DATA_MODEL.md, "fleet"). No field holds a credential: no password, private key, API
token or provider key (DECISIONS.md, decision 17; a guard test checks the field names). The SSH host-key
*fingerprint* is public information and is allowed.

Rows are archived, never deleted through the application. Every edit names the ``version`` it was made on
(SECURITY_AND_PERMISSIONS.md §6.1a, "Concurrent whole-list writes").
"""

from __future__ import annotations

from django.db import models
from django.db.models import Q

from core.models import BaseModel
from core.querysets import ScopedManager, ScopedQuerySet

from .validators import validate_address, validate_fingerprint, validate_slug

CLIENT_READERS = ("clients.view", "clients.manage")
SERVER_READERS = ("servers.view", "servers.manage", "servers.set_host_key")


class ClientQuerySet(ScopedQuerySet):
    scope_permissions = frozenset(CLIENT_READERS)


class ServerQuerySet(ScopedQuerySet):
    scope_permissions = frozenset(SERVER_READERS)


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
    # Read-only in the API: only the uat -> live transition writes `live`, and it is not built yet (PHASES.md).
    stage = models.CharField(max_length=4, choices=Stage.choices, default=Stage.UAT)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE, db_index=True)
    support_policy = models.CharField(max_length=10, choices=SupportPolicy.choices, default=SupportPolicy.STOP)
    support_until = models.DateField(null=True, blank=True)
    contract_start = models.DateField(null=True, blank=True)
    contract_end = models.DateField(null=True, blank=True)
    notes = models.CharField(max_length=1000, blank=True, default="")
    version = models.PositiveIntegerField(default=1)

    objects = ScopedManager.from_queryset(ClientQuerySet)()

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
        ]

    def __str__(self) -> str:
        return self.slug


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
        DECOMMISSIONED = "decommissioned"  # terminal

    label = models.CharField(max_length=100, unique=True, validators=[validate_slug])
    provider = models.CharField(max_length=100, blank=True, default="", db_index=True)
    region = models.CharField(max_length=100, blank=True, default="")
    # An IP address or a host name; after 'planned' only servers.set_host_key changes it (with the fingerprint).
    address = models.CharField(max_length=253, blank=True, default="", validators=[validate_address])
    os = models.CharField(max_length=100, blank=True, default="")
    vcpu = models.PositiveSmallIntegerField(null=True, blank=True)
    ram_mb = models.PositiveIntegerField(null=True, blank=True)
    disk_gb = models.PositiveIntegerField(null=True, blank=True)
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.PLANNED, db_index=True)
    renewal_date = models.DateField(null=True, blank=True)
    # Public information (what `ssh-keygen -lf` prints), not a key: the panel never stores a private key.
    ssh_host_key_fingerprint = models.CharField(
        max_length=50, blank=True, default="", validators=[validate_fingerprint]
    )  # "" = not recorded yet
    notes = models.CharField(max_length=1000, blank=True, default="")
    client = models.ForeignKey(Client, on_delete=models.PROTECT, null=True, blank=True, related_name="servers")
    archived_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)

    objects = ScopedManager.from_queryset(ServerQuerySet)()

    class Meta:
        ordering = ["label", "id"]

    def __str__(self) -> str:
        return self.label
