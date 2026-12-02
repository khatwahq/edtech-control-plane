"""Querysets that must be scoped to a user.

Rule (SECURITY_AND_PERMISSIONS.md §2): every queryset a view uses comes from ``Model.objects.for_user(user)``.
A model says how it is scoped by overriding ``scope_for``; until it does, ``for_user`` raises, so a new model can
never be listed unscoped by accident.
"""

from __future__ import annotations

from typing import Any

from django.db import models


class ScopedQuerySet(models.QuerySet):
    def for_user(self, user: Any) -> ScopedQuerySet:
        if user is None:
            raise TypeError("for_user() needs a user; pass request.user")
        if not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False):
            return self.none()
        return self.scope_for(user)

    def scope_for(self, user: Any) -> ScopedQuerySet:
        raise NotImplementedError(
            f"{self.model.__name__} must define scope_for(user) on its queryset before views can list it"
        )


class ScopedManager(models.Manager.from_queryset(ScopedQuerySet)):  # type: ignore[misc]
    pass
