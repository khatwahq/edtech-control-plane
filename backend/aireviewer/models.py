from django.conf import settings
from django.db import models

from core.models import BaseModel
from core.querysets import ScopedManager, ScopedQuerySet

VIEW, MANAGE, KEYS, COSTS = "aireviewer.view", "aireviewer.manage", "aireviewer.keys", "aireviewer.costs"


class AiTenantQuerySet(ScopedQuerySet):
    scope_permissions = frozenset({VIEW, MANAGE, KEYS})


class AiTenant(BaseModel):
    """Which tenant of the service is which client of the panel: one each way. Never removed (the service has no way
    to delete a tenant)."""

    client = models.OneToOneField("fleet.Client", on_delete=models.PROTECT, related_name="ai_tenant")
    remote_id = models.UUIDField(unique=True)
    linked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    objects = ScopedManager.from_queryset(AiTenantQuerySet)()


class AppendOnlyError(Exception):
    """An attempt to change or delete recorded usage."""


class AiUsageQuerySet(ScopedQuerySet):
    scope_permissions = frozenset({VIEW})

    def update(self, **kwargs):
        raise AppendOnlyError("recorded usage is never updated: a new reading is a new row")

    def delete(self):
        raise AppendOnlyError("recorded usage is never deleted")

    def bulk_update(self, objs, fields, batch_size=None):
        raise AppendOnlyError("recorded usage is never updated: a new reading is a new row")

    def update_or_create(self, *args, **kwargs):
        raise AppendOnlyError("recorded usage is never updated: a new reading is a new row")

    def _raw_delete(self, using):
        raise AppendOnlyError("recorded usage is never deleted")

    def latest_per_cycle(self):
        """What each client used in each cycle: its newest reading."""
        return self.order_by("client_id", "period_start", "-read_at").distinct("client_id", "period_start")


class AiUsageMonth(BaseModel):
    """A client's usage in one of the service's monthly cycles, as read at ``read_at``. The service answers for the
    current cycle only, so this is the panel's history of it: the newest row of a cycle is its value, and after the
    cycle resets it is the last value read before the reset.

    **Never updated, never deleted** (owner's rule: no purge of usage data), through the model, its queryset or any
    database client (triggers, migration 0003). A reading that differs from the newest one adds a row.

    Whole units as the service gives them; ``cost_micro_usd`` is millionths of a US dollar, never converted. The cycle
    starts on ``period_start`` (the tenant's cycle day, not the calendar month); the service gives no end."""

    client = models.ForeignKey("fleet.Client", on_delete=models.PROTECT, related_name="ai_usage_months")
    period_start = models.DateField()
    attempts = models.PositiveBigIntegerField()
    billed_ms = models.PositiveBigIntegerField()
    cost_micro_usd = models.PositiveBigIntegerField()
    storage_bytes = models.PositiveBigIntegerField()
    read_at = models.DateTimeField()  # when the panel asked

    objects = ScopedManager.from_queryset(AiUsageQuerySet)()

    class Meta:
        ordering = ["client_id", "period_start", "read_at"]
        indexes = [models.Index(fields=["client", "period_start", "read_at"], name="aireviewer_usage_cycle")]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError("recorded usage is never updated: a new reading is a new row")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("recorded usage is never deleted")
