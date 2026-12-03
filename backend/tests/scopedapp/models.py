from django.conf import settings
from django.db import models

from core.models import BaseModel
from core.querysets import ScopedManager, ScopedQuerySet


class NoteQuerySet(ScopedQuerySet):
    scope_permissions = frozenset({"scopedapp.notes_view"})
    owner_field = "owner"


class Note(BaseModel):
    """A test model with an 'own' scope: the owner field is ``owner``."""

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    title = models.CharField(max_length=100)

    objects = ScopedManager.from_queryset(NoteQuerySet)()


class Unscoped(BaseModel):
    """Inherits ScopedManager but declares neither permissions nor an owner field: for_user must refuse to list it."""

    title = models.CharField(max_length=100)
