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
