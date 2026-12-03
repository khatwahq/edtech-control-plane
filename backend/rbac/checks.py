"""Startup validation of scoped models against the catalog (run by RbacConfig.ready())."""

from __future__ import annotations

from django.conf import settings
from django.core.checks import Error, Tags, register
from django.core.exceptions import FieldDoesNotExist
from django.db import connections

from core.querysets import OWN, ScopedQuerySet, owner_fields

from . import catalog
from .models import RolePermission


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


@register(Tags.database)
def stored_grant_errors(app_configs, databases=None, **kwargs):
    errors = []
    table = RolePermission._meta.db_table
    for alias in databases or ():
        connection = connections[alias]
        # guard: unscoped-ok: schema inspection before migrations may have created the grant table
        with connection.cursor() as cursor:
            if table not in connection.introspection.table_names(cursor):
                continue
            columns = {c.name for c in connection.introspection.get_table_description(cursor, table)}
        # guard: unscoped-ok: database system check must identify obsolete grants across every role
        rows = RolePermission.objects.using(alias).order_by("role__name", "permission")
        fields = ["role__name", "permission"]
        if "dangerous" in columns:
            fields.append("dangerous")
        for role, key, *snapshot in rows.values_list(*fields).iterator():
            label = f"{alias}: role {role!r}, permission {key!r}"
            if not catalog.exists(key):
                errors.append(
                    Error(
                        f"{label} is unknown.",
                        hint="Delete these rows in a data migration or restore the catalog key.",
                        id="rbac.E002",
                    )
                )
            elif snapshot == [False] and catalog.get(key).dangerous:
                errors.append(
                    Error(
                        f"{label} became dangerous.",
                        hint=(
                            "Write a data migration setting dangerous=True and effective_at = now + GRANT_DELAY_HOURS, "
                            "clear retained scopes, reset effective_recorded_at and record grant events."
                        ),
                        id="rbac.E003",
                    )
                )
    return errors
