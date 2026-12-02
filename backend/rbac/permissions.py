"""DRF permission classes backed by the catalog. Each one only narrows the default ``IsAuthenticated`` (the endpoint
guard requires ``IsAuthenticated`` itself among a view's permissions)."""

from __future__ import annotations

from rest_framework.permissions import BasePermission

from . import catalog, services


def require_any(*keys: str) -> type[BasePermission]:
    """Allows a request when the user holds at least one of ``keys`` now (any scope). Which rows they then see is
    ``Model.objects.for_user(user, key)``'s job."""
    if not keys:
        raise ValueError("require_any() needs at least one permission key")
    if catalog.is_frozen():
        for key in keys:
            catalog.get(key)  # unknown keys fail at import time once the catalog is loaded

    class HasPermission(BasePermission):
        permission_keys = keys

        def has_permission(self, request, view):
            held = services.effective_permissions(request.user)
            return any(catalog.get(key) and key in held for key in keys)

    HasPermission.__name__ = HasPermission.__qualname__ = f"HasPermission[{'|'.join(keys)}]"
    return HasPermission


def require(key: str) -> type[BasePermission]:
    return require_any(key)
