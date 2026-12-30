"""The state of one client domain's Cloudflare setup (decision 50). No credential is stored here: the API token is in
the worker's environment only."""

from __future__ import annotations

from django.conf import settings
from django.db import models

from core.models import BaseModel
from core.querysets import ScopedManager, ScopedQuerySet
from fleet.models import Client, Server

READERS = ("clients.view", "clients.domain.manage")


class DomainSetupQuerySet(ScopedQuerySet):
    scope_permissions = frozenset(READERS)


class DomainSetup(BaseModel):
    """One (client, domain) pair: the client's domain, or the own domain of one of its servers
    (``services.own_server``). When either changes, a new row starts; the old zone is left as it is."""

    class Action(models.TextChoices):
        NONE = ""
        ZONE = "zone"
        CHECK = "check"
        RECORDS = "records"
        PROXY = "proxy"
        UNPROXY = "unproxy"

    class ActionState(models.TextChoices):
        IDLE = ""
        QUEUED = "queued"
        RUNNING = "running"
        DONE = "done"
        FAILED = "failed"

    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="+")
    domain = models.CharField(max_length=253)
    zone_id = models.CharField(max_length=32, blank=True, default="")
    zone_status = models.CharField(max_length=20, blank=True, default="")
    name_servers = models.JSONField(default=list, blank=True)
    zone_created_by_panel = models.BooleanField(default=False)
    zone_checked_at = models.DateTimeField(null=True, blank=True)  # when Cloudflare last answered about the zone
    zone_tried_at = models.DateTimeField(null=True, blank=True)  # the sweep's last try while it waits, answered or not
    ssl_strict = models.BooleanField(default=False)
    has_cache_rule = models.BooleanField(default=False)

    action = models.CharField(max_length=10, choices=Action.choices, blank=True, default="")
    action_state = models.CharField(max_length=10, choices=ActionState.choices, blank=True, default="")
    action_at = models.DateTimeField(null=True, blank=True)
    # what the person asked for: {"server": id, "confirm": [refs], "confirm_zone_settings": bool, "proxy_api": bool}
    params = models.JSONField(default=dict, blank=True)
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    error = models.CharField(max_length=40, blank=True, default="")  # a fixed code, never a response body
    error_numbers = models.JSONField(default=list, blank=True)  # Cloudflare's numeric error codes only
    plan = models.JSONField(default=list, blank=True)  # the last DNS plan, for the person to read and confirm
    # what Cloudflare last answered for the four names: {name: [{"type", "content", "proxied"}]}, address records only
    observed = models.JSONField(default=dict, blank=True)
    records_checked_at = models.DateTimeField(null=True, blank=True)  # when ``observed`` was read; null: not current
    records_tried_at = models.DateTimeField(null=True, blank=True)  # the daily refresh's last attempt

    # the Owner's statement that this server's host nginx has the Cloudflare real-IP file (see gate.py)
    real_ip_server = models.ForeignKey(Server, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    real_ip_address = models.CharField(max_length=253, blank=True, default="")
    real_ip_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    real_ip_at = models.DateTimeField(null=True, blank=True)

    objects = ScopedManager.from_queryset(DomainSetupQuerySet)()

    class Meta:
        ordering = ["-created_at", "id"]
        constraints = [models.UniqueConstraint(fields=["client", "domain"], name="cloudflare_setup_client_domain")]


class DomainRecord(BaseModel):
    """What the panel itself wrote to one DNS record. A record with no row here (and without the panel's comment on it)
    is not the panel's."""

    setup = models.ForeignKey(DomainSetup, on_delete=models.PROTECT, related_name="records")
    record_id = models.CharField(max_length=32)
    name = models.CharField(max_length=253)
    type = models.CharField(max_length=5)
    content = models.CharField(max_length=253)
    proxied = models.BooleanField(default=False)
    created_by_panel = models.BooleanField(default=False)
    proxied_by_panel = models.BooleanField(default=False)

    objects = ScopedManager.from_queryset(DomainSetupQuerySet)()

    class Meta:
        ordering = ["name", "id"]
        constraints = [models.UniqueConstraint(fields=["setup", "record_id"], name="cloudflare_record_once")]


class ConnectionTest(models.Model):
    """The single row (pk 1) of "Test connection": the request in progress and the last finished result. ``result`` is a
    fixed code (``connection.RESULTS``), never Cloudflare's words, and never the token."""

    class State(models.TextChoices):
        IDLE = ""
        QUEUED = "queued"
        RUNNING = "running"

    state = models.CharField(max_length=10, choices=State.choices, blank=True, default="")
    run = models.UUIDField(null=True, blank=True)  # the request in progress: a late or repeated message matches nothing
    requested_at = models.DateTimeField(null=True, blank=True)
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    result = models.CharField(max_length=20, blank=True, default="")
    made_with = models.CharField(max_length=64, blank=True, default="")  # ``api.setup_mark`` of what was tested
    tested_at = models.DateTimeField(null=True, blank=True)

    objects = ScopedManager()  # no scope permission: nobody lists it, the Owners' page reads the one row

    def __str__(self) -> str:
        return self.result or "never"
