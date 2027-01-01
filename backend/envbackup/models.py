"""Sealed env recovery copies and their restore drills. Both are append-only, in the database too (migration 0002):
a copy is replaced by uploading a newer version, never edited. ``armored`` is age ciphertext; nothing here holds a key
or a plaintext."""

from __future__ import annotations

from django.db import models

from core.models import BaseModel
from core.querysets import ScopedManager, ScopedQuerySet

READERS = ("env_backups.view", "env_backups.upload", "env_backups.download", "env_backups.drill")


class SealedCopyQuerySet(ScopedQuerySet):
    scope_permissions = frozenset(READERS)


class RestoreDrillQuerySet(ScopedQuerySet):
    scope_permissions = frozenset(READERS)


class SealedCopy(BaseModel):
    client = models.ForeignKey("fleet.Client", on_delete=models.PROTECT, related_name="+")
    # None: the client's copy that belongs to no single server
    server = models.ForeignKey("fleet.Server", on_delete=models.PROTECT, related_name="+", null=True, blank=True)
    number = models.PositiveIntegerField()  # 1, 2, ... per (client, server)
    armored = models.TextField()
    sha256 = models.CharField(max_length=64)
    size = models.PositiveIntegerField()
    recipient_tag = models.CharField(max_length=6)  # public: which recovery key it says it is sealed to
    # None: the panel fetched it from the server itself (``deployments.env_copies``)
    uploaded_by = models.ForeignKey("accounts.StaffUser", on_delete=models.PROTECT, related_name="+", null=True)

    objects = ScopedManager.from_queryset(SealedCopyQuerySet)()

    class Meta:
        ordering = ["client_id", "server_id", "-number"]
        constraints = [
            models.UniqueConstraint(
                fields=["client", "server", "number"], nulls_distinct=False, name="envbackup_copy_number"
            ),
        ]


class RestoreDrill(BaseModel):
    """A person decrypted a copy off the panel and says how it went. No free text: it could carry a secret."""

    class Result(models.TextChoices):
        PASSED = "passed"
        FAILED = "failed"

    copy = models.ForeignKey(SealedCopy, on_delete=models.PROTECT, related_name="+")
    result = models.CharField(max_length=6, choices=Result.choices)
    performed_on = models.DateField()
    recorded_by = models.ForeignKey("accounts.StaffUser", on_delete=models.PROTECT, related_name="+")

    objects = ScopedManager.from_queryset(RestoreDrillQuerySet)()

    class Meta:
        ordering = ["-performed_on", "-created_at"]


class PanelBackup(BaseModel):
    """When the panel's own database was last backed up (one row; ``envbackup.panel_backup``)."""

    only = models.PositiveSmallIntegerField(default=1, unique=True)
    watched_since = models.DateTimeField()
    newest_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(only=1), name="envbackup_panel_backup_one")]
