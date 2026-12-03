"""Roles and grants (DATA_MODEL.md §1, SECURITY_AND_PERMISSIONS.md §6).

- ``Role``: data, edited at any time by ``roles.manage``. The Owner role (``is_system``) is created by a migration,
  holds every catalog permission implicitly (it has no ``RolePermission`` rows), and cannot be deleted, renamed,
  edited, assigned or removed through the API.
- ``RolePermission``: a catalog key and a scope on a role. A dangerous permission added to an existing role takes effect
  24 h after ``added_at`` (``effective_at``) for every holder (rule 6).
- ``UserRole``: a role held by a staff user; a user holds **any number of roles** (zero: no permissions), and their
  effective permissions are the union (DECISIONS.md). Its ``effective_at`` delays the role's dangerous permissions 24 h
  when the assignment made the user gain one (rule 6). The Owner role is exclusive: its holder holds no other role.

Writes go through ``rbac.services`` only.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone

from core.models import BaseModel
from core.querysets import ScopedManager, ScopedQuerySet

from .catalog import SCOPES

# Who may read roles: whoever edits them, and whoever sees or manages staff users (they choose roles to assign).
ROLE_READERS = frozenset({"roles.manage", "users.view", "users.manage"})


class RoleQuerySet(ScopedQuerySet):
    scope_permissions = ROLE_READERS


class Role(BaseModel):
    name = models.CharField(max_length=80)
    description = models.CharField(max_length=500, blank=True, default="")
    # The Owner role. Set only by the migration that creates it; never by a serializer (a guard test checks this).
    is_system = models.BooleanField(default=False)
    # Optimistic concurrency: raised by one in the same transaction as every change of the name, description or
    # permission map (rbac.services.update_role); an edit must name the version it was made on (409 otherwise).
    version = models.PositiveIntegerField(default=1)

    objects = ScopedManager.from_queryset(RoleQuerySet)()

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower("name"), name="rbac_role_name_ci_unique"),
            models.UniqueConstraint(fields=["is_system"], condition=Q(is_system=True), name="rbac_one_system_role"),
        ]

    def __str__(self) -> str:
        return self.name


class RolePermissionQuerySet(ScopedQuerySet):
    scope_permissions = ROLE_READERS


class RolePermission(BaseModel):
    role = models.ForeignKey(Role, on_delete=models.CASCADE, related_name="grants")
    permission = models.CharField(max_length=64)  # a catalog key, validated by rbac.services
    dangerous = models.BooleanField(default=False)
    scope = models.CharField(max_length=8, choices=[(s, s) for s in SCOPES])
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    # Scopes already effective for specific assignments when this shared grant was added.
    retained_holder_scopes = models.JSONField(default=dict, blank=True)
    added_at = models.DateTimeField(default=timezone.now)
    effective_at = models.DateTimeField(default=timezone.now)
    # When beat recorded grant.became_effective for a delayed grant (null: not delayed, or not yet recorded).
    effective_recorded_at = models.DateTimeField(null=True, blank=True)

    objects = ScopedManager.from_queryset(RolePermissionQuerySet)()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["role", "permission"], name="rbac_role_permission_unique")]


class UserRoleQuerySet(ScopedQuerySet):
    scope_permissions = frozenset({"users.view", "users.manage"})
    owner_field = "user"  # for SELF: a user's own assignment (/api/me/)


class UserRole(BaseModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="rbac_roles")
    role = models.ForeignKey(Role, on_delete=models.PROTECT, related_name="assignments")
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    assigned_at = models.DateTimeField(default=timezone.now)
    # Scopes already effective when assigned, keyed by RolePermission id so a re-grant gets a fresh delay.
    retained_scopes = models.JSONField(default=dict, blank=True)
    # The role's dangerous permissions reach the user only from here (rule 6); the others at once.
    effective_at = models.DateTimeField(default=timezone.now)
    effective_recorded_at = models.DateTimeField(null=True, blank=True)

    objects = ScopedManager.from_queryset(UserRoleQuerySet)()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "role"], name="rbac_user_role_unique")]
