"""Startup validation of scoped models against the catalog (run by RbacConfig.ready())."""

from __future__ import annotations

from django.conf import settings
from django.core.exceptions import FieldDoesNotExist

from core.querysets import OWN, ScopedQuerySet, owner_fields

from . import catalog


def _points_at_user(model, path: str) -> bool:
    if path == "pk":
        return model._meta.label == settings.AUTH_USER_MODEL  # guard: not-a-secret: compares model labels
    current = model
    parts = path.split("__")
    for index, part in enumerate(parts):
        try:
            field = current._meta.get_field(part)
        except FieldDoesNotExist:
            return False
        if not field.is_relation or field.related_model is None:
            return False
        current = field.related_model
        if index == len(parts) - 1:
            return current._meta.label == settings.AUTH_USER_MODEL  # guard: not-a-secret: compares model labels
    return False


def scoped_model_errors(models) -> list[str]:
    errors = []
    for model in models:
        # guard: unscoped-ok: introspects the manager's class; builds no query
        queryset_class = type(model._default_manager.get_queryset())
        if not issubclass(queryset_class, ScopedQuerySet):
            continue  # core.E001 reports this for BaseModel subclasses
        label = model._meta.label
        fields = owner_fields(queryset_class)
        for path in fields:
            if not _points_at_user(model, path):
                errors.append(f"{label}: owner_field {path!r} does not point at the staff user model")
        for key in sorted(queryset_class.scope_permissions):
            if not catalog.exists(key):
                errors.append(f"{label}: scope permission {key!r} is not in the catalog")
            elif OWN in catalog.get(key).scopes and not fields:
                errors.append(f"{label}: {key!r} allows the 'own' scope but the model declares no owner_field")
    return errors
