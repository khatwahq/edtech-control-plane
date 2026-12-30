"""A client's editable content (docs/design/client-content.md §4). ``ContentDelivery`` comes with the publishing PR."""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q

from core.models import BaseModel
from core.querysets import ScopedManager, ScopedQuerySet

VIEW, EDIT, PUBLISH = "content.view", "content.edit", "content.publish"
SHA256 = r"^[0-9a-f]{64}$"
MAX_PICTURE_BYTES = 1_500_000  # one picture as stored, written by the panel: the platform's own cap
# As uploaded: the proxies stop a body at 1 MB, and the form around the file is a part of it. Both are raised together.
MAX_UPLOAD_BYTES = 990_000


class AppendOnlyError(Exception):
    """An attempt to change or delete a picture or a published version."""


class ContentQuerySet(ScopedQuerySet):
    scope_permissions = frozenset({VIEW, EDIT, PUBLISH})


class KeptQuerySet(ContentQuerySet):
    """No bulk change and no removal. The database triggers (migration 0002) say the same."""

    def update(self, **kwargs):
        raise AppendOnlyError("this record is never updated")

    def delete(self):
        raise AppendOnlyError("this record is never deleted")

    def bulk_update(self, objs, fields, batch_size=None):
        raise AppendOnlyError("this record is never updated")

    def update_or_create(self, *args, **kwargs):
        raise AppendOnlyError("this record is never updated")

    def _raw_delete(self, using):
        raise AppendOnlyError("this record is never deleted")


class _Kept(BaseModel):
    objects = ScopedManager.from_queryset(KeptQuerySet)()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError("this record is never updated")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("this record is never deleted")


class ContentAsset(_Kept):
    """A client's picture, once per hash: the bytes the panel wrote itself (``content.pictures``), never the uploaded
    file. A version names its pictures by hash, so a row stays as it is. The uploaded file's name is not kept."""

    class FileType(models.TextChoices):
        PNG = "png"
        JPEG = "jpeg"
        WEBP = "webp"

    client = models.ForeignKey("fleet.Client", on_delete=models.PROTECT, related_name="content_assets")
    sha256 = models.CharField(max_length=64)
    file_type = models.CharField(max_length=4, choices=FileType.choices)
    content = models.BinaryField(editable=False)
    size = models.PositiveIntegerField()
    width = models.PositiveIntegerField()
    height = models.PositiveIntegerField()
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["client_id", "created_at", "id"]
        constraints = [
            models.UniqueConstraint(fields=["client", "sha256"], name="content_asset_once_per_client"),
            models.CheckConstraint(condition=Q(sha256__regex=SHA256), name="content_asset_sha256_hex64"),
            models.CheckConstraint(condition=Q(file_type__in=["png", "jpeg", "webp"]), name="content_asset_type_known"),
            models.CheckConstraint(
                condition=Q(size__gte=1, size__lte=MAX_PICTURE_BYTES, width__gte=1, height__gte=1),
                name="content_asset_size_bounded",
            ),
        ]


class ContentDraft(BaseModel):
    """What is being edited: one per client. ``document`` is the working form of ``content.documents``."""

    client = models.OneToOneField("fleet.Client", on_delete=models.PROTECT, related_name="content_draft")
    document = models.JSONField()
    version = models.PositiveIntegerField(default=1)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    objects = ScopedManager.from_queryset(ContentQuerySet)()

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(version__gte=1), name="content_draft_version_from_one")]


class ContentVersion(_Kept):
    """A frozen document, written by ``content.services.freeze`` alone. ``document`` is the content part of the signed
    payload, its pictures with their sizes; ``sha256`` is of its canonical bytes (``content.payload.canonical``)."""

    client = models.ForeignKey("fleet.Client", on_delete=models.PROTECT, related_name="content_versions")
    number = models.PositiveIntegerField()  # 1, 2, ... per client
    document = models.JSONField()
    sha256 = models.CharField(max_length=64)
    min_platform = models.CharField(max_length=32)
    draft_version = models.PositiveIntegerField()  # the draft it was made from
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["client_id", "number"]
        constraints = [
            models.UniqueConstraint(fields=["client", "number"], name="content_version_number_once"),
            models.CheckConstraint(condition=Q(number__gte=1), name="content_version_number_from_one"),
            models.CheckConstraint(condition=Q(sha256__regex=SHA256), name="content_version_sha256_hex64"),
        ]
