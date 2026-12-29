"""The learning documents as signed, and which clients they are collected for. Documents are append-only, in the
database too (migration 0001), and nothing purges them (DATA_LAYER.md §13.5)."""

from __future__ import annotations

from django.db import models
from django.db.models import Q

from core.models import BaseModel
from core.querysets import ScopedManager, ScopedQuerySet

VIEW = "clients.business_metrics"


class AppendOnlyError(Exception):
    pass


class LearningQuerySet(ScopedQuerySet):
    scope_permissions = frozenset({VIEW})


class DocumentQuerySet(LearningQuerySet):
    def update(self, **kwargs):
        raise AppendOnlyError("a learning document is never updated")

    def delete(self):
        raise AppendOnlyError("a learning document is never deleted")

    def bulk_update(self, objs, fields, batch_size=None):
        raise AppendOnlyError("a learning document is never updated")


class LearningDocument(BaseModel):
    """One accepted ``edtech-learning/1`` document. The highest ``revision`` of a client's day is the one that counts
    (§13.8); the older ones are kept and shown nowhere."""

    client = models.ForeignKey("fleet.Client", on_delete=models.PROTECT, related_name="+")
    server = models.ForeignKey("fleet.Server", on_delete=models.PROTECT, related_name="+")  # the sender
    signer = models.ForeignKey("finance.ReportSigningKey", on_delete=models.PROTECT, related_name="+")
    day = models.DateField()  # the Cairo day it is about
    revision = models.PositiveIntegerField()
    generated_at = models.DateTimeField()  # the server's clock: shown, never compared
    has_state = models.BooleanField()  # the state is sent once, with a day's first document (§13.7)
    content_sha256 = models.CharField(max_length=64)
    payload = models.BinaryField(max_length=512 * 1024)
    payload_sha256 = models.CharField(max_length=64)
    signature = models.BinaryField(max_length=64)
    received_at = models.DateTimeField()

    objects = ScopedManager.from_queryset(DocumentQuerySet)()

    class Meta:
        ordering = ["client_id", "day", "revision"]
        constraints = [
            models.UniqueConstraint(fields=["client", "day", "revision"], name="learning_document_revision"),
            models.CheckConstraint(condition=Q(revision__gte=1), name="learning_document_from_one"),
        ]
        indexes = [
            models.Index(fields=["client", "-day"], condition=Q(has_state=True), name="learning_document_state"),
        ]

    def __str__(self) -> str:
        return f"{self.client_id} {self.day} r{self.revision}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError("a learning document is never updated")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("a learning document is never deleted")


class LearningCollection(BaseModel):
    """Whether a client's documents are taken. No row: off, as for every client until a person turns it on."""

    client = models.OneToOneField("fleet.Client", on_delete=models.PROTECT, related_name="+")
    enabled = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=1)

    objects = ScopedManager.from_queryset(LearningQuerySet)()

    def __str__(self) -> str:
        return f"{self.client_id} {'on' if self.enabled else 'off'}"
