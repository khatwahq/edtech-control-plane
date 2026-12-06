"""Health of each server from the outside probe (design/observability.md §2.1, §4; PR O1). Written by the system only
(the probe cycle in ``worker``); read by server readers. No field holds a credential, a response body or an error's
text: outcomes are fixed codes."""

from __future__ import annotations

from django.db import models
from django.db.models import Q

from core.models import BaseModel
from core.querysets import ScopedManager, ScopedQuerySet
from fleet.models import SERVER_READERS, Server


class _ServerScoped(ScopedQuerySet):
    scope_permissions = frozenset(SERVER_READERS)


class State(models.TextChoices):
    """One list everywhere (design/observability.md §4). O1 sets ``unknown``, ``ok``, ``down`` and ``maintenance``;
    ``degraded`` and ``silent`` come with the agent's reports (O2, O3)."""

    UNKNOWN = "unknown"
    OK = "ok"
    DEGRADED = "degraded"
    DOWN = "down"
    SILENT = "silent"
    MAINTENANCE = "maintenance"


class ServerHealth(BaseModel):
    """The current health of one server. ``*_fail`` / ``*_ok`` are the current streaks of each probe; ``*_since`` when
    the current failure streak began. ``target_error`` says why a server has no probe target (``no_ip``,
    ``no_domain``, ``not_public``, ``no_client``); "" when it has one."""

    server = models.OneToOneField(Server, on_delete=models.CASCADE, related_name="health")
    state = models.CharField(max_length=12, choices=State.choices, default=State.UNKNOWN)
    since = models.DateTimeField(null=True, blank=True)
    down = models.BooleanField(default=False)  # the down rule's own state (kept through maintenance)
    target_error = models.CharField(max_length=20, blank=True, default="")
    last_probe_at = models.DateTimeField(null=True, blank=True)
    api_fail = models.PositiveIntegerField(default=0)
    api_ok = models.PositiveIntegerField(default=0)
    api_since = models.DateTimeField(null=True, blank=True)
    api_error = models.CharField(max_length=20, blank=True, default="")
    site_fail = models.PositiveIntegerField(default=0)
    site_ok = models.PositiveIntegerField(default=0)
    site_since = models.DateTimeField(null=True, blank=True)
    site_error = models.CharField(max_length=20, blank=True, default="")
    dashboard_fail = models.PositiveIntegerField(default=0)
    dashboard_ok = models.PositiveIntegerField(default=0)
    dashboard_since = models.DateTimeField(null=True, blank=True)
    dashboard_error = models.CharField(max_length=20, blank=True, default="")
    tls_checked_at = models.DateTimeField(null=True, blank=True)
    tls_not_after = models.DateTimeField(null=True, blank=True)
    tls_missing = models.JSONField(default=list, blank=True)  # names the certificate does not cover
    tls_error = models.CharField(max_length=20, blank=True, default="")

    objects = ScopedManager.from_queryset(_ServerScoped)()

    def __str__(self) -> str:
        return f"{self.server_id}: {self.state}"


class ProbeSample(models.Model):
    """One probe cycle of one server: the three results. Kept 30 days (design/observability.md §4)."""

    id = models.BigAutoField(primary_key=True)
    server = models.ForeignKey(Server, on_delete=models.CASCADE, related_name="+")
    at = models.DateTimeField(db_index=True)
    api_ok = models.BooleanField()
    api_status = models.PositiveSmallIntegerField(null=True, blank=True)
    api_ms = models.PositiveIntegerField(default=0)
    api_error = models.CharField(max_length=20, blank=True, default="")
    site_ok = models.BooleanField()
    site_status = models.PositiveSmallIntegerField(null=True, blank=True)
    site_ms = models.PositiveIntegerField(default=0)
    site_error = models.CharField(max_length=20, blank=True, default="")
    dashboard_ok = models.BooleanField()
    dashboard_status = models.PositiveSmallIntegerField(null=True, blank=True)
    dashboard_ms = models.PositiveIntegerField(default=0)
    dashboard_error = models.CharField(max_length=20, blank=True, default="")

    objects = ScopedManager.from_queryset(_ServerScoped)()

    class Meta:
        indexes = [models.Index(fields=["server", "-at"], name="monitoring_sample_server_at")]

    def __str__(self) -> str:
        return f"{self.server_id} at {self.at:%Y-%m-%d %H:%M}"


class Outage(BaseModel):
    """A time a server was down: from the first failure of the streak that made it down to the probe cycle that saw it
    recover. ``probe`` names the probe that failed first. Kept for the life of the client."""

    class Cause(models.TextChoices):
        DOWN = "down"
        SILENT = "silent"  # O2
        DEPLOY = "deploy"  # 3f

    server = models.ForeignKey(Server, on_delete=models.PROTECT, related_name="outages")
    started_at = models.DateTimeField()
    ended_at = models.DateTimeField(null=True, blank=True)
    probe = models.CharField(max_length=10)
    cause = models.CharField(max_length=10, choices=Cause.choices, default=Cause.DOWN)

    objects = ScopedManager.from_queryset(_ServerScoped)()

    class Meta:
        ordering = ["-started_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["server"], condition=Q(ended_at__isnull=True), name="monitoring_outage_one_open"
            ),
        ]


class UptimeDay(models.Model):
    """Per server per UTC day: probe cycles run, and cycles where all three probes answered."""

    id = models.BigAutoField(primary_key=True)
    server = models.ForeignKey(Server, on_delete=models.PROTECT, related_name="+")
    day = models.DateField()
    probed = models.PositiveIntegerField(default=0)
    up = models.PositiveIntegerField(default=0)

    objects = ScopedManager.from_queryset(_ServerScoped)()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["server", "day"], name="monitoring_uptime_day_unique")]

    def __str__(self) -> str:
        return f"{self.server_id} on {self.day}: {self.up}/{self.probed}"
