"""Querysets that must be scoped to a user **and** a permission.

Rule (SECURITY_AND_PERMISSIONS.md §2, ARCHITECTURE.md §2): every queryset a view, serializer, mixin or service shows to
a user comes from ``Model.objects.for_user(user, permission)``. The permission's scope for that user decides the rows:

- ``all``: every row (``scope_all``);
- ``own``: the rows whose **owner field** is the user (``scope_own``). The owner field is declared on the queryset
  (``owner_field``); a model without one cannot be listed with an ``own``-scoped permission, and rbac refuses to start
  if a permission that allows ``own`` can list such a model;
- not held (or not yet effective, or suspended): no rows.

A queryset says which permissions may list it (``scope_permissions``); any other key is a programming error. ``SELF``
instead of a permission lists the user's own rows (their sessions, their recovery codes) through the owner field; no
catalog permission is involved.

``core`` must not import ``rbac`` (import-linter), so rbac installs the function that answers "which scope does this
user hold for this permission" at startup (``set_scope_resolver``). Until it does, ``for_user`` refuses to work.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, ClassVar

from django.core.exceptions import ImproperlyConfigured
from django.db import models
from django.db.models import Q

ALL = "all"
OWN = "own"


class _Self:
    def __repr__(self) -> str:
        return "SELF"


SELF: Any = _Self()  # for_user(user, SELF): the user's own rows, through the owner field

_resolver: Callable[[Any, str], str | None] | None = None


def set_scope_resolver(resolver: Callable[[Any, str], str | None]) -> None:
    """rbac installs ``resolver(user, permission) -> "all" | "own" | None`` in its AppConfig.ready()."""
    global _resolver
    _resolver = resolver


def owner_fields(queryset_class: type) -> tuple[str, ...]:
    value = getattr(queryset_class, "owner_field", None)
    if not value:
        return ()
    return (value,) if isinstance(value, str) else tuple(value)


class ScopedQuerySet(models.QuerySet):
    # Permissions (catalog keys) that may list this model. Empty: only SELF (if an owner field exists).
    scope_permissions: ClassVar[frozenset[str]] = frozenset()
    # The field (or fields, any of which matches) that points at the owning staff user; "pk" for the user model itself.
    owner_field: ClassVar[str | tuple[str, ...] | None] = None

    def for_user(self, user: Any, permission: Any) -> ScopedQuerySet:
        if user is None:
            raise TypeError("for_user() needs a user; pass request.user")
        if permission is not SELF and (not isinstance(permission, str) or not permission):
            raise TypeError("for_user() needs a permission key (or SELF)")
        if not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False):
            return self.none()
        if permission is SELF:
            return self.scope_own(user)
        if not self.scope_permissions:
            raise NotImplementedError(
                f"{self.model.__name__} declares no scope_permissions on its queryset, so it cannot be listed"
            )
        if permission not in self.scope_permissions:
            raise ImproperlyConfigured(
                f"{self.model.__name__} cannot be listed with {permission!r}; "
                f"its queryset allows {sorted(self.scope_permissions)}"
            )
        if _resolver is None:
            raise ImproperlyConfigured("no scope resolver installed (rbac is not ready)")
        scope = _resolver(user, permission)
        if scope == ALL:
            return self.scope_all(user)
        if scope == OWN:
            return self.scope_own(user)
        return self.none()

    def scope_all(self, user: Any) -> ScopedQuerySet:
        return self.all()

    def scope_own(self, user: Any) -> ScopedQuerySet:
        fields = owner_fields(type(self))
        if not fields:
            raise NotImplementedError(f"{self.model.__name__} declares no owner_field, so it has no 'own' rows")
        condition = Q()
        for field in fields:
            condition |= Q(**{field: user.pk if field == "pk" else user})
        return self.filter(condition).distinct() if len(fields) > 1 else self.filter(condition)


class ScopedManager(models.Manager.from_queryset(ScopedQuerySet)):  # type: ignore[misc]
    pass
