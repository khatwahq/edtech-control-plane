import uuid

from django.db import models

from .querysets import ScopedManager


class BaseModel(models.Model):
    """UUID primary key, timestamps and a user-scoped default manager (ARCHITECTURE.md §2, ``core``)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = ScopedManager()

    class Meta:
        abstract = True
