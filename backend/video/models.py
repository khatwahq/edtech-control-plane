from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.db.models import Q
from django.utils import timezone

from core.models import BaseModel
from core.querysets import ScopedManager, ScopedQuerySet

VIEW, MANAGE, COSTS = "video.view", "video.manage", "video.costs"


# what the cost list and the selling price list both hold, one price each: compared item by item
PRICED_ITEMS = (
    "storage_gb_month_micro",
    "delivery_gb_basic_micro",
    "delivery_gb_enterprise_micro",
    "gpu_hour_micro",
)
NOTE_MAX = 200


class NoMarginReason(models.TextChoices):
    """Why an Owner chose to sell with no margin."""

    TEST_CLIENT = "test_client"
    OWN_CLIENT = "own_client"
    AGREEMENT = "agreement"
    OTHER = "other"


GIVEN = Q(reason__in=["test_client", "own_client", "agreement", "other"])
NOT_GIVEN = Q(reason="", note="")


class AppendOnlyError(Exception):
    """An attempt to change or delete a row that is history."""


class _KeptQuerySet(ScopedQuerySet):
    """Rows are history: no bulk change and no removal. The database triggers (migrations 0002, 0007
    and 0009) say the same."""

    def update(self, **kwargs):
        raise AppendOnlyError("this record is never updated: a change is a new row")

    def delete(self):
        raise AppendOnlyError("this record is never deleted")

    def bulk_update(self, objs, fields, batch_size=None):
        raise AppendOnlyError("this record is never updated: a change is a new row")

    def update_or_create(self, *args, **kwargs):
        raise AppendOnlyError("this record is never updated: a change is a new row")

    def _raw_delete(self, using):
        raise AppendOnlyError("this record is never deleted")


class VideoLibraryQuerySet(_KeptQuerySet):
    scope_permissions = frozenset({VIEW, MANAGE})


class VideoPlanQuerySet(_KeptQuerySet):
    scope_permissions = frozenset({VIEW, MANAGE})


class VideoRateQuerySet(_KeptQuerySet):
    scope_permissions = frozenset({COSTS})


class VideoPriceQuerySet(_KeptQuerySet):
    scope_permissions = frozenset({COSTS})


class VideoUsageReadingQuerySet(_KeptQuerySet):
    scope_permissions = frozenset({VIEW, MANAGE})


class VideoExtraUsageQuerySet(_KeptQuerySet):
    scope_permissions = frozenset({VIEW, MANAGE})


class VideoLibraryJobQuerySet(ScopedQuerySet):
    scope_permissions = frozenset({VIEW, MANAGE})


class VideoLibrary(BaseModel):
    """Which library of the video service is which client's, from ``created_at`` until ``unlinked_at``.

    A row is never deleted: unlinking dates it, once, and linking again is a new row. So a client has at most one
    library now and a library at most one client now (two conditional unique constraints), while every earlier link can
    still be read. A library linked to the wrong client by mistake can be unlinked and given to the right one."""

    client = models.ForeignKey("fleet.Client", on_delete=models.PROTECT, related_name="video_libraries")
    version = models.PositiveIntegerField()  # 1, 2, ... per client: the number of the link
    library_uuid = models.UUIDField()  # the service's own id
    linked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    unlinked_at = models.DateTimeField(null=True, blank=True)
    unlinked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    objects = ScopedManager.from_queryset(VideoLibraryQuerySet)()

    UNLINKING = frozenset({"unlinked_at", "unlinked_by", "updated_at"})

    class Meta:
        ordering = ["client_id", "version"]
        constraints = [
            models.UniqueConstraint(fields=["client", "version"], name="video_library_version_once"),
            models.UniqueConstraint(
                fields=["client"], condition=Q(unlinked_at__isnull=True), name="video_library_one_per_client"
            ),
            models.UniqueConstraint(
                fields=["library_uuid"], condition=Q(unlinked_at__isnull=True), name="video_library_one_client"
            ),
            models.CheckConstraint(condition=Q(version__gte=1), name="video_library_version_from_one"),
            models.CheckConstraint(
                condition=Q(unlinked_at__isnull=True, unlinked_by__isnull=True)
                | Q(unlinked_at__isnull=False, unlinked_by__isnull=False),
                name="video_library_unlinked_whole",
            ),
        ]

    def save(self, *args, **kwargs):
        if self._state.adding:
            kwargs["force_insert"] = True
        elif set(kwargs.get("update_fields") or ()) != self.UNLINKING:
            raise AppendOnlyError("a library's link is never changed, only unlinked: another link is a new row")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("this record is never deleted")


class _Kept(BaseModel):
    """A row that is written once."""

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError("this record is never updated: a change is a new row")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("this record is never deleted")


class _Record(_Kept):
    """A value from ``starts_on`` until the next row's day. Of two rows with the same day the higher ``version``
    counts (a correction). A change is a new row, so an earlier month keeps the value of its day."""

    starts_on = models.DateField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        abstract = True


class VideoRate(_Record):
    """What the video service charges us, as an Owner typed it: whole millionths of a US dollar. The minimum charge
    and the free GPU minutes are of the whole account, not of one client."""

    version = models.PositiveIntegerField(unique=True)  # 1, 2, ... over the whole table
    storage_gb_month_micro = models.PositiveBigIntegerField()
    delivery_gb_basic_micro = models.PositiveBigIntegerField()  # per GB viewed, Basic DRM included
    delivery_gb_enterprise_micro = models.PositiveBigIntegerField()  # per GB viewed, Enterprise DRM included
    gpu_hour_micro = models.PositiveBigIntegerField()
    account_minimum_month_micro = models.PositiveBigIntegerField()
    free_gpu_minutes_month = models.PositiveIntegerField()

    objects = ScopedManager.from_queryset(VideoRateQuerySet)()

    class Meta:
        ordering = ["version"]
        constraints = [models.CheckConstraint(condition=Q(version__gte=1), name="video_rate_version_from_one")]


class VideoPrice(_Record):
    """What a client on the ``price_list`` plan pays per unit, as an Owner typed it: whole millionths of a US dollar.
    Each item has its own price, so storage and delivery carry margins of their own. ``reason`` says why an item was
    allowed at or below our cost (the comparison is the service's: a constraint cannot read the cost list), and
    ``no_margin_items`` names the items it is said for, and no other. Migration 0008 adds the constraint of the two as
    NOT VALID, so a list recorded before it excuses no item."""

    version = models.PositiveIntegerField(unique=True)  # 1, 2, ... over the whole table
    storage_gb_month_micro = models.PositiveBigIntegerField()
    delivery_gb_basic_micro = models.PositiveBigIntegerField()
    delivery_gb_enterprise_micro = models.PositiveBigIntegerField()
    gpu_hour_micro = models.PositiveBigIntegerField()
    no_margin_items = ArrayField(models.CharField(max_length=40), default=list, blank=True)
    reason = models.CharField(max_length=12, choices=NoMarginReason.choices, blank=True, default="")
    note = models.CharField(max_length=NOTE_MAX, blank=True, default="")  # free text: never in the audit log

    objects = ScopedManager.from_queryset(VideoPriceQuerySet)()

    class Meta:
        ordering = ["version"]
        constraints = [
            models.CheckConstraint(condition=Q(version__gte=1), name="video_price_version_from_one"),
            models.CheckConstraint(condition=GIVEN | NOT_GIVEN, name="video_price_reason_known"),
            models.CheckConstraint(
                condition=Q(reason="", no_margin_items=[]) | (~Q(reason="") & ~Q(no_margin_items=[])),
                name="video_price_reason_has_items",
            ),
        ]


class VideoPlan(_Record):
    """What a client pays for its videos. ``price_list`` (the default): the selling price list of the day.
    ``pass_through``: our cost. ``markup``: our cost and ``markup_bp`` basis points of it (100 is 1%). ``package``:
    ``package_price_micro`` (millionths of a US dollar) a month, up to the two limits. The fields of the other modes
    are null, by a check constraint.

    ``pass_through`` and a package price of 0 carry no margin: they need a ``reason``. So does a package priced at or
    below what its two limits cost us, which only the service can tell: here a package may have a reason or not.
    Migration 0006 adds that constraint as NOT VALID: Postgres holds every new row to it and leaves the rows made
    before it alone. So a plan with no margin and no reason was recorded before the rule."""

    class Mode(models.TextChoices):
        PRICE_LIST = "price_list"
        PASS_THROUGH = "pass_through"  # noqa: S105  (a billing mode, not a password)
        MARKUP = "markup"
        PACKAGE = "package"

    class DrmTier(models.TextChoices):
        BASIC = "basic"
        ENTERPRISE = "enterprise"

    client = models.ForeignKey("fleet.Client", on_delete=models.PROTECT, related_name="video_plans")
    version = models.PositiveIntegerField()  # 1, 2, ... per client
    mode = models.CharField(max_length=12, choices=Mode.choices)
    markup_bp = models.PositiveIntegerField(null=True, blank=True)
    package_price_micro = models.PositiveBigIntegerField(null=True, blank=True)
    storage_limit_bytes = models.PositiveBigIntegerField(null=True, blank=True)
    delivery_limit_bytes = models.PositiveBigIntegerField(null=True, blank=True)
    drm_tier = models.CharField(max_length=10, choices=DrmTier.choices)
    gpu_allowed = models.BooleanField()
    reason = models.CharField(max_length=12, choices=NoMarginReason.choices, blank=True, default="")
    note = models.CharField(max_length=NOTE_MAX, blank=True, default="")  # free text: never in the audit log

    objects = ScopedManager.from_queryset(VideoPlanQuerySet)()

    class Meta:
        ordering = ["client_id", "version"]
        constraints = [
            models.UniqueConstraint(fields=["client", "version"], name="video_plan_version_once"),
            models.CheckConstraint(condition=Q(version__gte=1), name="video_plan_version_from_one"),
            models.CheckConstraint(condition=Q(drm_tier__in=["basic", "enterprise"]), name="video_plan_drm_known"),
            models.CheckConstraint(
                condition=Q(
                    mode__in=["price_list", "pass_through"],
                    markup_bp__isnull=True,
                    package_price_micro__isnull=True,
                    storage_limit_bytes__isnull=True,
                    delivery_limit_bytes__isnull=True,
                )
                # "is not null" is said beside "> 0": a check passes when its condition is null
                | Q(
                    mode="markup",
                    markup_bp__isnull=False,
                    markup_bp__gt=0,
                    package_price_micro__isnull=True,
                    storage_limit_bytes__isnull=True,
                    delivery_limit_bytes__isnull=True,
                )
                | Q(
                    mode="package",
                    markup_bp__isnull=True,
                    package_price_micro__isnull=False,
                    storage_limit_bytes__isnull=False,
                    storage_limit_bytes__gt=0,
                    delivery_limit_bytes__isnull=False,
                    delivery_limit_bytes__gt=0,
                ),
                name="video_plan_shape",
            ),
            models.CheckConstraint(
                condition=((Q(mode="pass_through") | Q(mode="package", package_price_micro=0)) & GIVEN)
                | (Q(mode__in=["price_list", "markup"]) & NOT_GIVEN)
                | (Q(mode="package", package_price_micro__gt=0) & (GIVEN | NOT_GIVEN)),
                name="video_plan_no_margin_says_why",
            ),
        ]


class VideoUsageReading(_Kept):
    """What the video service said about one library and one day, at ``read_at``. A later reading is a new row, and of
    each value the newest one that is **not null** counts: null means that this reading's answer did not hold it, never
    0 (``video.usage``).

    ``day``: for storage and the settings, the Cairo date of ``read_at``, because the service gives only the value of
    now. For ``bandwidth_bytes`` and ``views``, the date the service wrote beside them; its time zone is not known. So
    a past day's row holds only those two, and today's row can hold all."""

    client = models.ForeignKey("fleet.Client", on_delete=models.PROTECT, related_name="+")
    library_uuid = models.UUIDField()
    day = models.DateField()
    storage_bytes = models.PositiveBigIntegerField(null=True)
    bandwidth_bytes = models.PositiveBigIntegerField(null=True)
    views = models.PositiveBigIntegerField(null=True)
    # the library's own total as answered: the service gives it for no day, and does not say since when it counts
    play_seconds_total = models.PositiveBigIntegerField(null=True)
    # the service's words; null: the settings could not be read
    drm_policy = models.CharField(max_length=64, null=True)  # noqa: DJ001  (null: not given)
    drm_billing_mode = models.CharField(max_length=64, null=True)  # noqa: DJ001  (null: not given)
    read_at = models.DateTimeField()

    objects = ScopedManager.from_queryset(VideoUsageReadingQuerySet)()

    class Meta:
        ordering = ["client_id", "library_uuid", "day", "read_at"]
        constraints = [
            models.UniqueConstraint(fields=["client", "library_uuid", "day", "read_at"], name="video_reading_once"),
        ]


class VideoExtraUsage(_Kept):
    """What the service gives by no API, typed by a person for a client and a month: GPU minutes. Of a month's rows the
    highest ``version`` counts; a correction is a new row. No row: not typed, which is not 0."""

    client = models.ForeignKey("fleet.Client", on_delete=models.PROTECT, related_name="+")
    month = models.DateField()  # its first day
    version = models.PositiveIntegerField()  # 1, 2, ... per client and month
    gpu_minutes = models.PositiveIntegerField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    objects = ScopedManager.from_queryset(VideoExtraUsageQuerySet)()

    class Meta:
        ordering = ["client_id", "month", "version"]
        constraints = [
            models.UniqueConstraint(fields=["client", "month", "version"], name="video_extra_version_once"),
            models.CheckConstraint(condition=Q(version__gte=1), name="video_extra_version_from_one"),
            models.CheckConstraint(condition=Q(month__day=1), name="video_extra_month_first_day"),
        ]


class VideoLibraryJob(BaseModel):
    """One request about a client's library at the video service, carried out by the ssh-worker, the only process with
    the account's credential (``remote.video_jobs``; the rules: ``video.library_jobs``).

    ``create`` makes the library, links it and sets its player; ``check`` reads its settings; ``apply`` reads them and
    puts the protection, the domains and the player right; ``connect`` does the same, points the library's webhook at
    the client's server and asks for a test message. ``setup`` does all of it by itself, the client's servers included,
    and ``rotate`` is a setup with a new key of the library (``video.library_setup``); only these two have ``steps``.

    ``queued`` -> ``running`` -> ``done``, ``failed`` or ``unknown`` (it was sent, and whether the service did it is not
    known). A job never runs twice. The row is its own outbox: ``chained_at`` is when the default worker recorded its
    end in the audit log, which the ssh-worker cannot write."""

    class Action(models.TextChoices):
        CREATE = "create"
        CHECK = "check"
        APPLY = "apply"
        CONNECT = "connect"
        SETUP = "setup"
        ROTATE = "rotate"

    class State(models.TextChoices):
        QUEUED = "queued"
        RUNNING = "running"
        DONE = "done"
        FAILED = "failed"
        UNKNOWN = "unknown"

    ACTIVE = (State.QUEUED, State.RUNNING)

    client = models.ForeignKey("fleet.Client", on_delete=models.PROTECT, related_name="+")
    action = models.CharField(max_length=7, choices=Action.choices)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    name = models.CharField(max_length=63)  # the client's slug and domains as they were asked for
    domains = models.JSONField()
    colour = models.CharField(max_length=7, default="#64748B")  # the player's, from the brand as it was then
    # check, apply, connect: the client's library. create: the one made, or the one already there under that name
    library_uuid = models.UUIDField(null=True, blank=True)
    link_version = models.PositiveIntegerField(null=True, blank=True)  # create: the ``VideoLibrary`` it wrote
    state = models.CharField(max_length=7, choices=State.choices, default=State.QUEUED)
    failure_code = models.CharField(max_length=32, blank=True, default="")
    settings_before = models.JSONField(default=list, blank=True)  # apply, connect: as read before the change
    settings_found = models.JSONField(default=list, blank=True)  # as last read (``library_jobs.compare``)
    test_sent = models.BooleanField(null=True, blank=True)  # connect: did the service take the test's request
    deadline = models.DateTimeField(null=True, blank=True)  # while active: the tick ends a job past it
    finished_at = models.DateTimeField(null=True, blank=True)
    chained_at = models.DateTimeField(null=True, blank=True)
    # setup, rotate (``video.library_setup``). ``db_default``: after a rollback the older code writes rows without them
    steps = models.JSONField(default=list, db_default=[], blank=True)  # the four steps: words, ids and times only
    needs = models.CharField(max_length=32, blank=True, default="", db_default="")  # what only a person can give
    servers_ready = models.BooleanField(default=False, db_default=False)  # all servers have the values
    # the library's key as a person pasted it, sealed to the ssh-worker: gone when the job takes it, ends or is late
    sealed_key = models.TextField(blank=True, default="", db_default="")
    sealed_until = models.DateTimeField(null=True, blank=True)
    waited_too_long = models.BooleanField(
        default=False, db_default=False
    )  # a key was pasted, and erased before its use

    objects = ScopedManager.from_queryset(VideoLibraryJobQuerySet)()

    class Meta:
        ordering = ["-created_at", "id"]
        indexes = [
            models.Index(
                fields=["finished_at"],
                condition=Q(finished_at__isnull=False, chained_at__isnull=True),
                name="video_library_job_pending",
            )
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["client"], condition=Q(state__in=["queued", "running"]), name="video_library_job_one_active"
            ),
            models.CheckConstraint(
                condition=Q(state__in=["queued", "running"], finished_at__isnull=True, deadline__isnull=False)
                | Q(state__in=["done", "failed", "unknown"], finished_at__isnull=False),
                name="video_library_job_ends_once",
            ),
            models.CheckConstraint(
                condition=Q(state__in=["queued", "running", "done"], failure_code="")
                | (Q(state__in=["failed", "unknown"]) & ~Q(failure_code="")),
                name="video_library_job_says_why",
            ),
        ]


class VideoSealingLock(models.Model):
    """One row: the public half of the key that a pasted library key is sealed to. The ssh-worker writes it, and only
    the ssh-worker can open what is sealed to it (``vault.services.open_sealed``)."""

    ONLY = 1

    id = models.PositiveSmallIntegerField(primary_key=True, default=ONLY, editable=False)
    public = models.CharField(max_length=64)
    written_at = models.DateTimeField()

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(id=1), name="video_sealing_lock_one_row")]

    def __str__(self) -> str:
        return f"sealing lock of {self.written_at:%Y-%m-%d}"


class VideoLibraryKey(BaseModel):
    """That a library has a key, never the key: a fingerprint the client's server can be asked for too, and the last
    four characters, by which a person finds it in the service's dashboard. The key given last (``current_at``) is
    the one its servers must have. No API of the service deletes a key, so an older one is listed until a person says it
    is deleted."""

    client = models.ForeignKey("fleet.Client", on_delete=models.PROTECT, related_name="+")
    library_uuid = models.UUIDField()
    fingerprint = models.CharField(max_length=16)
    last4 = models.CharField(max_length=4, blank=True)  # empty: it was typed on the server, the panel never saw it
    given_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    current_at = models.DateTimeField(default=timezone.now)  # when it was given last: one can come back after another
    deleted_at = models.DateTimeField(null=True, blank=True)  # a person says: deleted at the service
    deleted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        ordering = ["-current_at", "id"]
        constraints = [
            models.UniqueConstraint(fields=["client", "library_uuid", "fingerprint"], name="video_library_key_once"),
            models.CheckConstraint(
                condition=Q(deleted_at__isnull=True, deleted_by__isnull=True)
                | Q(deleted_at__isnull=False, deleted_by__isnull=False),
                name="video_library_key_deleted_by",
            ),
        ]


class VideoServerKey(BaseModel):
    """Which library key a client's server has. ``unsure``: its last change gave no clear end, so what it says it has
    may not be in force yet, and only a new change settles that."""

    server = models.OneToOneField("fleet.Server", on_delete=models.PROTECT, related_name="+")
    client = models.ForeignKey("fleet.Client", on_delete=models.PROTECT, related_name="+")
    held = models.ForeignKey(VideoLibraryKey, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    set_at = models.DateTimeField(null=True, blank=True)
    unsure = models.BooleanField(default=False)
