from django.conf import settings
from django.db import models
from django.db.models import Q

from core.models import BaseModel
from core.querysets import ScopedManager, ScopedQuerySet

VIEW, MANAGE, COSTS = "video.view", "video.manage", "video.costs"


class AppendOnlyError(Exception):
    """An attempt to change or delete a row that is history."""


class _KeptQuerySet(ScopedQuerySet):
    """Rows are history: no bulk change and no removal. The database triggers (migration 0002) say the same."""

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


class _Record(BaseModel):
    """A value from ``starts_on`` until the next row's day. Of two rows with the same day the higher ``version``
    counts (a correction). A change is a new row, so an earlier month keeps the value of its day."""

    starts_on = models.DateField()
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError("this record is never updated: a change is a new row")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("this record is never deleted")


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


class VideoPlan(_Record):
    """What a client pays for its videos. ``pass_through``: our cost. ``markup``: our cost and ``markup_bp`` basis
    points of it (100 is 1%). ``package``: ``package_price_micro`` (millionths of a US dollar) a month, up to the two
    limits. The fields of the other modes are null, by a check constraint."""

    class Mode(models.TextChoices):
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

    objects = ScopedManager.from_queryset(VideoPlanQuerySet)()

    class Meta:
        ordering = ["client_id", "version"]
        constraints = [
            models.UniqueConstraint(fields=["client", "version"], name="video_plan_version_once"),
            models.CheckConstraint(condition=Q(version__gte=1), name="video_plan_version_from_one"),
            models.CheckConstraint(condition=Q(drm_tier__in=["basic", "enterprise"]), name="video_plan_drm_known"),
            models.CheckConstraint(
                condition=Q(
                    mode="pass_through",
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
        ]
