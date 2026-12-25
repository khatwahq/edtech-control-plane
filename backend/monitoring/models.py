"""Health of each server: the outside probe (design/observability.md §2.1, §4; PR O1) and the agent's reports (§2.2,
§5; PR O2). Written by the system only (the probe cycle in ``worker``, the ingest endpoint); read by server readers.
No field holds a credential, a response body or an error's text: outcomes are fixed codes. The one credential-like
pair, a report token's ``key_id`` and ``secret_sha256``, is a public id and a SHA-256 of a random 32-byte secret: the
token cannot be rebuilt from it (decision 33; a reviewed exception of the credential-field guard)."""

from __future__ import annotations

from django.db import models
from django.db.models import Q

from accounts.models import StaffUser
from core.models import BaseModel
from core.querysets import ScopedManager, ScopedQuerySet
from fleet.models import BUSINESS_READERS, SERVER_READERS, Client, Server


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
    # --- the agent's reports (O2): only live reports write these; a late report never does (§5.5) ---
    last_report_at = models.DateTimeField(null=True, blank=True)  # the last accepted live report
    current = models.JSONField(default=dict, blank=True)  # the last live report's values for the pages (no business)
    late_minute = models.DateTimeField(null=True, blank=True)  # the minute ``late_count`` counts in
    late_count = models.PositiveIntegerField(default=0)
    refused_in_row = models.PositiveIntegerField(default=0)  # reports with a valid token refused by the schema
    ignored_in_row = models.PositiveIntegerField(default=0)  # reports with a seq not above the stream's last
    skew_in_row = models.PositiveIntegerField(default=0)  # live reports with a clock more than 2 min off
    skew_seconds = models.IntegerField(default=0)  # the last measured skew (agent minus panel)
    wrong_source_at = models.DateTimeField(null=True, blank=True)  # the last report refused for its source address
    # O3: the rules on report data (monitoring.rules): per rule key, the level of the last live report and since when
    first_report_at = models.DateTimeField(null=True, blank=True)  # the first live report ever (backup grace periods)
    rules = models.JSONField(default=dict, blank=True)
    drift = models.JSONField(default=dict, blank=True)  # entered vs reported inventory differing by more than 10 %

    objects = ScopedManager.from_queryset(_ServerScoped)()

    def __str__(self) -> str:
        return f"{self.server_id}: {self.state}"


class ProbeSample(models.Model):
    """One probe cycle of one server: the three results. Kept (design/observability.md §4)."""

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
        SILENT = "silent"  # later: an outage of the agent, not the server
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


# --- the agent's reports (O2) ----------------------------------------------------------------------------------------


class ReportToken(BaseModel):
    """A server's report token (design/observability.md §5.1). The bearer string is ``<key_id>.<secret>``; the panel
    keeps only ``key_id`` (public, 12 characters) and the SHA-256 of the secret. At most two live per server: the
    current one and, during a rotation, its replacement (``replaces`` names the token it will retire on its first
    report). No row is deleted: a year after a token is revoked, its secret hash is blanked (``services.prune``)."""

    class End(models.TextChoices):
        ROTATED = "rotated"  # its replacement reported
        REVOKED = "revoked"  # by a person (suspected compromise)
        UNCONFIRMED = "unconfirmed"  # a replacement that never reported within 7 days
        RETIRED = "retired"  # the server left service (decommissioned or archived)

    server = models.ForeignKey(Server, on_delete=models.PROTECT, related_name="report_tokens")
    key_id = models.CharField(max_length=12, unique=True)
    secret_sha256 = models.CharField(max_length=64)
    created_by = models.ForeignKey(StaffUser, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    replaces = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    first_used_at = models.DateTimeField(null=True, blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    ended = models.CharField(max_length=12, choices=End.choices, blank=True, default="")

    objects = ScopedManager.from_queryset(_ServerScoped)()

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(revoked_at__isnull=True, ended="") | Q(revoked_at__isnull=False) & ~Q(ended=""),
                name="monitoring_token_ended_with_revoke",
            ),
            models.CheckConstraint(condition=Q(key_id__regex=r"^[A-Za-z0-9]{12}$"), name="monitoring_token_key_id"),
            models.CheckConstraint(
                condition=Q(secret_sha256__regex=r"^[0-9a-f]{64}$"),  # noqa: S106 (a hex pattern, not a password)
                name="monitoring_token_sha256",
            ),
        ]

    def __str__(self) -> str:
        return f"report token {self.key_id}"


class ReportStream(models.Model):
    """One agent state (``stream``) seen with a token, and the last ``seq`` accepted on it. A token has one current
    stream; a new stream retires the old one, and a retired stream is never accepted again (§5.4)."""

    id = models.BigAutoField(primary_key=True)
    reporter = models.ForeignKey(ReportToken, on_delete=models.CASCADE, related_name="streams")  # the token
    stream = models.CharField(max_length=64)
    last_seq = models.BigIntegerField(default=0)
    started_at = models.DateTimeField()
    retired_at = models.DateTimeField(null=True, blank=True)

    objects = ScopedManager.from_queryset(_ServerScoped)()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["reporter", "stream"], name="monitoring_stream_unique"),
            models.UniqueConstraint(
                fields=["reporter"], condition=Q(retired_at__isnull=True), name="monitoring_stream_one_current"
            ),
        ]

    def __str__(self) -> str:
        return f"stream {self.stream} at {self.last_seq}"


# Typed columns of a report sample (§4): numbers as floats (null: not measured), and yes/no values. The rollups
# (MetricHour, MetricDay) keep min/mean/max of every number column.
NUMBER_COLUMNS = (
    # host
    "cpu_pct", "cores", "load1", "load5", "load15", "mem_used", "mem_total", "swap_used", "swap_total",
    "disk_pct_max", "inode_pct_max", "disk_busy_pct", "disk_read_bps", "disk_write_bps", "net_rx_bps", "net_tx_bps",
    "net_errors", "net_drops", "uptime_s",
    # database
    "db_ms", "db_conn_used", "db_conn_max", "db_active", "db_idle", "db_idle_in_tx", "db_long_queries",
    "db_cache_hit_pct", "db_deadlocks_24h", "db_size", "db_oldest_tx_s", "db_locks_waiting", "db_unapplied",
    # app
    "app_rpm", "app_p50_ms", "app_p95_ms", "app_p99_ms", "app_mean_ms", "app_4xx", "app_5xx", "app_exceptions",
    "app_timeouts", "app_cancelled", "app_sessions",
    # jobs and services
    "jobs_queued", "jobs_failed_1h", "redis_mem",
    # security
    "sec_ssh_failures_1h", "sec_banned", "sec_updates", "sec_failed_signins_1h", "sec_locked_1h",
)  # fmt: skip
FLAG_COLUMNS = ("reboot_required", "db_connected", "redis_connected", "nginx_up", "acme_timer", "ufw_active")


class ReportSample(models.Model):
    """One accepted report of one server (§4): kept. ``sampled_at`` is the panel's receive time minus the agent's
    ``age_s`` (§5.4), so a wrong server clock cannot move it. ``detail`` holds the schema-checked lists (mounts,
    containers, queues, ports, errors, the release); business values are never stored here (O5 takes them)."""

    id = models.BigAutoField(primary_key=True)
    server = models.ForeignKey(Server, on_delete=models.CASCADE, related_name="+")
    sampled_at = models.DateTimeField()
    received_at = models.DateTimeField()
    stream = models.CharField(max_length=64)
    seq = models.BigIntegerField()
    late = models.BooleanField(default=False)
    detail = models.JSONField(default=dict, blank=True)
    for _column in NUMBER_COLUMNS:
        locals()[_column] = models.FloatField(null=True, blank=True)
    for _column in FLAG_COLUMNS:
        locals()[_column] = models.BooleanField(null=True, blank=True)
    del _column

    objects = ScopedManager.from_queryset(_ServerScoped)()

    class Meta:
        indexes = [models.Index(fields=["server", "-sampled_at"], name="monitoring_report_server_at")]

    def __str__(self) -> str:
        return f"{self.server_id} report at {self.sampled_at:%Y-%m-%d %H:%M}"


class RouteStatHour(models.Model):
    """Per server per hour per route template (the agent's top 50 by p95 over its last hour): the latest report of
    that hour wins. No age-based deletion."""

    id = models.BigAutoField(primary_key=True)
    server = models.ForeignKey(Server, on_delete=models.CASCADE, related_name="+")
    hour = models.DateTimeField()
    route = models.CharField(max_length=130)
    requests = models.PositiveIntegerField()
    p95_ms = models.FloatField()
    mean_ms = models.FloatField()
    max_ms = models.FloatField()
    http_4xx = models.PositiveIntegerField()
    http_5xx = models.PositiveIntegerField()

    objects = ScopedManager.from_queryset(_ServerScoped)()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["server", "hour", "route"], name="monitoring_route_hour_unique"),
        ]

    def __str__(self) -> str:
        return f"{self.route} at {self.hour:%Y-%m-%d %H}:00"


class MetricHour(models.Model):
    """Per server per hour: ``stats`` maps each number column to ``[min, mean, max]`` over the hour's samples. Kept.
    Rebuilt for the last hours on every run, so a late report still counts."""

    id = models.BigAutoField(primary_key=True)
    server = models.ForeignKey(Server, on_delete=models.CASCADE, related_name="+")
    hour = models.DateTimeField()
    samples = models.PositiveIntegerField()
    stats = models.JSONField(default=dict)

    objects = ScopedManager.from_queryset(_ServerScoped)()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["server", "hour"], name="monitoring_metric_hour_unique")]

    def __str__(self) -> str:
        return f"{self.server_id} at {self.hour:%Y-%m-%d %H}:00"


class MetricDay(models.Model):
    """Per server per UTC day, from the day's hours: min of mins, sample-weighted mean, max of maxes. Kept for the
    life of the client."""

    id = models.BigAutoField(primary_key=True)
    server = models.ForeignKey(Server, on_delete=models.PROTECT, related_name="+")
    day = models.DateField()
    samples = models.PositiveIntegerField()
    stats = models.JSONField(default=dict)

    objects = ScopedManager.from_queryset(_ServerScoped)()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["server", "day"], name="monitoring_metric_day_unique")]

    def __str__(self) -> str:
        return f"{self.server_id} on {self.day}"


class BackupRun(models.Model):
    """A backup run the agent reported (WORKFLOWS.md §9; decision 33): one row per server, kind and stamp, kept.
    The backup rules on these rows come with O3."""

    class Kind(models.TextChoices):
        NIGHTLY = "nightly"
        PREDEPLOY = "predeploy"
        OFFSITE = "offsite"

    id = models.BigAutoField(primary_key=True)
    server = models.ForeignKey(Server, on_delete=models.CASCADE, related_name="+")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    stamp = models.DateTimeField()
    ok = models.BooleanField()
    size_bytes = models.BigIntegerField(null=True, blank=True)
    dump_entries = models.PositiveIntegerField(null=True, blank=True)
    reported_at = models.DateTimeField()

    objects = ScopedManager.from_queryset(_ServerScoped)()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["server", "kind", "stamp"], name="monitoring_backup_unique")]

    def __str__(self) -> str:
        return f"{self.kind} backup at {self.stamp:%Y-%m-%d %H:%M}: {'ok' if self.ok else 'failed'}"


# --- business numbers (O5) ------------------------------------------------------------------------------------------


class _BusinessScoped(ScopedQuerySet):
    """Business numbers are read with ``clients.business_metrics`` only: never with a server permission (decision 21;
    design/observability.md §7.3). Scope ``all`` only until a client has an account-manager field (PHASES.md)."""

    scope_permissions = frozenset(BUSINESS_READERS)


# The numbers of a ``BusinessDay``. Totals: a month's is its last day's. Counters: of the day, added over days.
ACTIVITY_TOTALS = (
    "students_total",
    "active_7d",
    "active_30d",
    "paying_students",
    "courses_published",
    "enrollments_total",
    "speaking_students_30d",
    "speaking_students_month",
    "speaking_students_total",
)
ACTIVITY_COUNTERS = (
    "registrations",
    "watch_hours",
    "exam_attempts",
    "interactive_answers",
    "daily_actions",
    "enrollments",
    "lectures_watched",
    "lecture_completions",
    "exam_submissions",
    "speaking_attempts",
    "speaking_minutes",
    "speaking_refused_no_minutes",
    "speaking_refused_service",
)
# Of one day only: distinct students of two days, or two averages, cannot be added. In no month.
ACTIVITY_DAILY = ("active_1d", "speaking_students", "speaking_score_avg")
ACTIVITY_FIELDS = (*ACTIVITY_TOTALS, *ACTIVITY_COUNTERS, *ACTIVITY_DAILY)


class BusinessDay(models.Model):
    """One client's business numbers on one day (design/observability.md §2.2, §4, §7.3): counts and sums only, never
    a per-person row, a name, a phone or an email. Written by the ingest from the client's business source server
    only (``Client.business_source``), so nothing is counted twice.

    ``day`` is the Africa/Cairo date (the panel's ``TIME_ZONE``) of the report's sample time; the platform resets its
    per-day counters at Cairo midnight. The row is a rollup of the day's reports: a report replaces the values (totals
    and per-day counters alike) only if its sample time is not older than the stored one, so a late report (at most 1
    hour old, §5.5) can fill a day without a row but never overwrite a newer one. A value it did not measure leaves the
    one measured earlier that day. A ``null`` is "not measured" by any report of the day.
    Kept for the life of the client."""

    id = models.BigAutoField(primary_key=True)
    client = models.ForeignKey(Client, on_delete=models.PROTECT, related_name="+")
    day = models.DateField()
    server = models.ForeignKey(Server, on_delete=models.PROTECT, related_name="+")  # the source that reported it
    sampled_at = models.DateTimeField()  # the sample time of the report the row holds
    students_total = models.BigIntegerField(null=True, blank=True)
    active_7d = models.BigIntegerField(null=True, blank=True)
    active_30d = models.BigIntegerField(null=True, blank=True)
    registrations = models.BigIntegerField(null=True, blank=True)
    # [{"currency": "EUR", "count": 3, "amount": 147.0}], at most 10 currencies (the schema's cap)
    orders = models.JSONField(default=list, null=True, blank=True)  # null: no report of the day could read them
    watch_hours = models.FloatField(null=True, blank=True)
    exam_attempts = models.BigIntegerField(null=True, blank=True)
    interactive_answers = models.BigIntegerField(null=True, blank=True)
    daily_actions = models.BigIntegerField(null=True, blank=True)
    # from edtech-report/4 (null: an older report, or not measured)
    active_1d = models.BigIntegerField(null=True, blank=True)
    paying_students = models.BigIntegerField(null=True, blank=True)
    courses_published = models.BigIntegerField(null=True, blank=True)
    enrollments_total = models.BigIntegerField(null=True, blank=True)
    enrollments = models.BigIntegerField(null=True, blank=True)
    lectures_watched = models.BigIntegerField(null=True, blank=True)
    lecture_completions = models.BigIntegerField(null=True, blank=True)
    exam_submissions = models.BigIntegerField(null=True, blank=True)
    speaking_students = models.BigIntegerField(null=True, blank=True)
    speaking_students_30d = models.BigIntegerField(null=True, blank=True)
    speaking_students_month = models.BigIntegerField(null=True, blank=True)
    speaking_students_total = models.BigIntegerField(null=True, blank=True)
    speaking_attempts = models.BigIntegerField(null=True, blank=True)
    speaking_refused_no_minutes = models.BigIntegerField(null=True, blank=True)
    speaking_refused_service = models.BigIntegerField(null=True, blank=True)
    speaking_minutes = models.FloatField(null=True, blank=True)
    speaking_score_avg = models.FloatField(null=True, blank=True)  # 0 to 100
    courses = models.JSONField(null=True, blank=True)  # [{"id", "title", "enrolled"}], at most 20
    # [{"gateway", "status", "currency", "count", "amount"}], at most 60
    orders_by = models.JSONField(null=True, blank=True)

    objects = ScopedManager.from_queryset(_BusinessScoped)()

    class Meta:
        ordering = ["day", "id"]
        constraints = [models.UniqueConstraint(fields=["client", "day"], name="monitoring_business_day_unique")]

    def __str__(self) -> str:
        return f"{self.client_id} on {self.day}"


# --- alert limits (O3) -----------------------------------------------------------------------------------------------


class _LimitScoped(ScopedQuerySet):
    scope_permissions = frozenset([*SERVER_READERS, "monitoring.limits"])


class AlertRule(BaseModel):
    """A changed limit of one rule of ``monitoring.rules``: for the whole fleet (``server`` empty) or one server (an
    override). A rule without a row uses its code default. Versioned: a change names the version it was made on
    (design/observability.md §6.2); kept inside the rule's hard bounds by ``monitoring.limits_service``."""

    rule = models.CharField(max_length=40)  # a key of monitoring.rules.RULES
    server = models.ForeignKey(Server, on_delete=models.CASCADE, null=True, blank=True, related_name="alert_rules")
    warning = models.FloatField(null=True, blank=True)
    critical = models.FloatField(null=True, blank=True)
    sustained = models.PositiveIntegerField(default=0)  # seconds
    version = models.PositiveIntegerField(default=1)
    # A removed override keeps its row (active False) so its version only ever grows: a writer holding an old version
    # can never pass the check against a later override of the same rule and server.
    active = models.BooleanField(default=True)
    updated_by = models.ForeignKey(StaffUser, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    objects = ScopedManager.from_queryset(_LimitScoped)()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["rule"], condition=Q(server__isnull=True), name="monitoring_rule_fleet_unique"
            ),
            models.UniqueConstraint(
                fields=["rule", "server"], condition=Q(server__isnull=False), name="monitoring_rule_server_unique"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.rule} ({self.server_id or 'fleet'})"


# --- the provider's snapshot (decision 49): what Contabo says of the tagged instances. Written by the worker only.


class _ProviderScoped(ScopedQuerySet):
    scope_permissions = frozenset({"servers.provider"})


class ProviderInstance(models.Model):
    """One instance carrying the configured tag, as the last successful read saw it. Its link to a panel server is
    worked out on every read (monitoring.provider), never stored."""

    instance_id = models.PositiveBigIntegerField(unique=True)
    name = models.CharField(max_length=100, blank=True, default="")
    display_name = models.CharField(max_length=255, blank=True, default="")
    status = models.CharField(max_length=30)
    region = models.CharField(max_length=100, blank=True, default="")
    region_name = models.CharField(max_length=100, blank=True, default="")
    data_center = models.CharField(max_length=100, blank=True, default="")
    product_id = models.CharField(max_length=100, blank=True, default="")
    product_name = models.CharField(max_length=100, blank=True, default="")
    os_type = models.CharField(max_length=100, blank=True, default="")
    vcpu = models.PositiveIntegerField(null=True, blank=True)
    ram_mb = models.PositiveIntegerField(null=True, blank=True)
    disk_mb = models.PositiveIntegerField(null=True, blank=True)
    ipv4 = models.CharField(max_length=45, blank=True, default="")
    ipv6 = models.CharField(max_length=45, blank=True, default="")
    additional_ips = models.JSONField(default=list, blank=True)
    created_date = models.CharField(max_length=40, blank=True, default="")  # as Contabo writes it
    cancel_date = models.CharField(max_length=40, blank=True, default="")
    fetched_at = models.DateTimeField()

    objects = ScopedManager.from_queryset(_ProviderScoped)()

    def __str__(self) -> str:
        return str(self.instance_id)


class ProviderSync(models.Model):
    """The single row (pk 1) of the provider read's state. ``outcome`` is a fixed word, never an error's text."""

    attempted_at = models.DateTimeField(null=True, blank=True)
    succeeded_at = models.DateTimeField(null=True, blank=True)
    requested_at = models.DateTimeField(null=True, blank=True)  # the last time a person asked for a refresh
    not_before = models.DateTimeField(null=True, blank=True)  # the pause after a 429
    outcome = models.CharField(max_length=20, blank=True, default="")

    objects = ScopedManager.from_queryset(_ProviderScoped)()

    def __str__(self) -> str:
        return self.outcome or "never"
