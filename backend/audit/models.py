"""The audit log: one append-only, hash-chained table (SECURITY_AND_PERMISSIONS.md §7, DATA_MODEL.md).

Rows are written ONLY by ``audit.services.record`` (and ``batch``). Nobody edits or deletes them through the
application, not even an Owner: the model and its queryset refuse every update and delete, ``save`` refuses outside
``record``, and database triggers (migration 0002) refuse UPDATE, DELETE and TRUNCATE whatever the client.
"""

from __future__ import annotations

from contextvars import ContextVar

from django.conf import settings
from django.db import models

from core.querysets import ScopedManager, ScopedQuerySet

# The fixed ``prev_hash`` of the first event (seq 1): 64 zeros (documented in DATA_MODEL.md).
GENESIS_HASH = "0" * 64
HEAD_ID = 1

_writer: ContextVar[bool] = ContextVar("audit_writer", default=False)


class AppendOnlyError(Exception):
    """An attempt to change or delete an audit row, or to write one without ``audit.services.record``."""


class AuditEventQuerySet(ScopedQuerySet):
    scope_permissions = frozenset({"audit.view"})
    owner_field = "actor"  # "own": the events the user did

    def update(self, **kwargs):
        raise AppendOnlyError("audit events are never updated")

    def delete(self):
        raise AppendOnlyError("audit events are never deleted")

    def bulk_update(self, objs, fields, batch_size=None):
        raise AppendOnlyError("audit events are never updated")

    def bulk_create(self, objs, *args, **kwargs):
        raise AppendOnlyError("audit events are written one by one by audit.services.record")

    def update_or_create(self, *args, **kwargs):
        raise AppendOnlyError("audit events are never updated")

    def _raw_delete(self, using):
        raise AppendOnlyError("audit events are never deleted")


class AuditEvent(models.Model):
    """One event. ``hash`` = HMAC-SHA256 (key ``key_id`` of the DATA_KEK ring, HKDF purpose ``audit-chain-v1``) over the
    canonical JSON of every other field and ``prev_hash`` (``audit.services.canonical``)."""

    seq = models.BigIntegerField(unique=True)
    created_at = models.DateTimeField(db_index=True)  # server UTC time, set by record() and covered by the hash
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+", db_index=True
    )
    actor_label = models.CharField(max_length=254)  # a snapshot: the staff email, or "host" / "system" / "anonymous"
    action = models.CharField(max_length=64, db_index=True)
    target_type = models.CharField(max_length=32, blank=True, default="")
    target_id = models.CharField(max_length=64, blank=True, default="")
    outcome = models.CharField(max_length=8, db_index=True)
    request_id = models.CharField(max_length=64, blank=True, default="")
    ip = models.CharField(max_length=45, blank=True, default="")  # the exact address the lockout logic reads
    details = models.JSONField(default=dict)
    prev_hash = models.CharField(max_length=64)
    hash = models.CharField(max_length=64)
    key_id = models.PositiveSmallIntegerField()

    objects = ScopedManager.from_queryset(AuditEventQuerySet)()

    class Meta:
        indexes = [models.Index(fields=["target_type", "target_id"], name="audit_event_target")]

    def __str__(self) -> str:
        return f"#{self.seq} {self.action} {self.outcome}"

    def save(self, *args, **kwargs):
        if not self._state.adding or self.pk is not None:
            raise AppendOnlyError("audit events are never updated")
        if not _writer.get():
            raise AppendOnlyError("audit events are written only by audit.services.record")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("audit events are never deleted")


class AuditChainHead(models.Model):
    """The single row (id 1) that holds the last ``seq`` and ``hash``. ``record`` locks it (FOR NO KEY UPDATE) to
    append: the LAST lock of any transaction (DEVELOPMENT.md, "Lock order"). A trigger lets ``seq`` only grow, to the
    seq of an existing event with that hash; the row cannot be deleted."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=HEAD_ID)
    seq = models.BigIntegerField(default=0)
    hash = models.CharField(max_length=64, default=GENESIS_HASH)
    updated_at = models.DateTimeField(null=True, blank=True)

    objects = models.Manager()

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(id=HEAD_ID), name="audit_head_singleton")]

    def __str__(self) -> str:
        return f"head #{self.seq}"

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("the chain head is never deleted")
