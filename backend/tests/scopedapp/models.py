from django.conf import settings
from django.db import models

from core.models import BaseModel
from core.querysets import ScopedManager, ScopedQuerySet


class NoteQuerySet(ScopedQuerySet):
    def scope_for(self, user):
        return self.filter(owner=user)


class Note(BaseModel):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    title = models.CharField(max_length=100)

    objects = ScopedManager.from_queryset(NoteQuerySet)()


class Unscoped(BaseModel):
    """Inherits ScopedManager but never defines scope_for: for_user must refuse to list it."""

    title = models.CharField(max_length=100)
