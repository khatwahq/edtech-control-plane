"""The permission catalog (decision 8, SECURITY_AND_PERMISSIONS.md §6.2). Code, not a table.

Each permission has a key (``<area>.<action>``), a label, the scopes it allows (``all``, ``own`` or both; not holding a
permission is "none", which is never stored) and a ``dangerous`` flag (step-up, the 24 h grant delay, Owner notices,
SECURITY §6.1 rule 6).

Phase 1 registers only what phase 1 uses: staff users, roles, sessions and the audit view. Later apps register their
own permissions **without importing rbac**: a module ``<app>/permission_catalog.py`` with a ``PERMISSIONS`` sequence of
dicts (the arguments of ``register``), discovered when rbac starts. For example, the phase-2 app that owns clients
will declare::

    PERMISSIONS = [
        {"key": "clients.live_approval", "label": "Set a client's live-approval mode", "dangerous": True},
    ]

After discovery the catalog is frozen; registering later fails. A key that is registered but not yet used by any code
must say why (``reserved``); a guard test fails on a key that is neither used nor reserved, and on any key used in code
that is not registered (tests/guards).
"""

from __future__ import annotations

import importlib
import re
from collections.abc import Iterable
from dataclasses import dataclass

from django.core.exceptions import ImproperlyConfigured

from core.querysets import ALL, OWN

SCOPES = (ALL, OWN)
_RANK = {OWN: 1, ALL: 2}
_KEY = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")
DISCOVERY_MODULE = "permission_catalog"


@dataclass(frozen=True)
class Permission:
    key: str
    label: str
    scopes: tuple[str, ...]
    dangerous: bool
    app: str
    reserved: str = ""  # registered but not used by code yet: the reason (10+ characters)

    @property
    def widest(self) -> str:
        return ALL if ALL in self.scopes else OWN


class UnknownPermission(KeyError):
    pass


_registry: dict[str, Permission] = {}
_frozen = False


def register(
    key: str,
    label: str,
    *,
    app: str,
    scopes: Iterable[str] = (ALL,),
    dangerous: bool = False,
    reserved: str = "",
) -> Permission:
    if _frozen:
        raise ImproperlyConfigured(f"the permission catalog is frozen; declare {key!r} in {app}.{DISCOVERY_MODULE}")
    requested = set(scopes)
    if not _KEY.match(key or ""):
        raise ImproperlyConfigured(f"permission key {key!r} must look like 'area.action'")
    if not requested or requested - set(SCOPES):
        raise ImproperlyConfigured(f"permission {key!r} needs scopes from {SCOPES}")
    scopes = tuple(scope for scope in SCOPES if scope in requested)
    if not label.strip():
        raise ImproperlyConfigured(f"permission {key!r} needs a label")
    if reserved and len(reserved.strip()) < 10:
        raise ImproperlyConfigured(f"permission {key!r}: the reserved reason needs 10+ characters")
    permission = Permission(key, label.strip(), scopes, bool(dangerous), app, reserved.strip())
    if key in _registry:
        raise ImproperlyConfigured(f"permission {key!r} is registered twice ({_registry[key].app} and {app})")
    _registry[key] = permission
    return permission


def discover(app_configs) -> None:
    """Imports ``<app>.permission_catalog`` for every installed app that has one, then freezes the catalog."""
    global _frozen
    if _frozen:
        return
    for config in app_configs:
        module_name = f"{config.name}.{DISCOVERY_MODULE}"
        try:
            module = importlib.import_module(module_name)
        except ModuleNotFoundError as exc:
            if exc.name == module_name:
                continue
            raise
        for entry in getattr(module, "PERMISSIONS", ()):
            register(app=config.label, **entry)
    _frozen = True


def get(key: str) -> Permission:
    try:
        return _registry[key]
    except KeyError:
        raise UnknownPermission(key) from None


def exists(key: str) -> bool:
    return key in _registry


def permissions() -> list[Permission]:
    return sorted(_registry.values(), key=lambda p: p.key)


def keys() -> set[str]:
    return set(_registry)


def is_frozen() -> bool:
    return _frozen


def covers(held: str | None, wanted: str) -> bool:
    """True if a permission held at scope ``held`` covers ``wanted`` (``all`` covers ``own``)."""
    return held is not None and _RANK.get(held, 0) >= _RANK[wanted]


# --- phase 1 (SECURITY §6.2: staff users, roles, sessions, audit view) ------------------------------------------------

register("users.view", "View staff users and their roles", app="rbac")
register(
    "users.manage",
    "Manage staff users: invite, assign roles, deactivate, re-invite",
    app="rbac",
    dangerous=True,
)
register("roles.manage", "Create, edit and delete roles", app="rbac", dangerous=True)
register(
    "sessions.revoke_any",
    "Revoke another staff user's sessions",
    app="rbac",
    dangerous=True,
    reserved="the endpoint that revokes another user's sessions is not built yet (PR 3b or later)",
)
register(
    "audit.view",
    "View the audit log",
    app="rbac",
    reserved="the AuditEvent table and its API arrive in PR 4; until then audit.record() only logs",
)
