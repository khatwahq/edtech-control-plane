"""Explicit serializers for the rbac API. Inputs are plain serializers that refuse unknown fields (no mass assignment:
``is_system``, ``id``, ``assigned_by``, ``effective_at`` … are never accepted); related objects are taken as ids and
resolved by the view through ``for_user``, never through a writable related field."""

from __future__ import annotations

from rest_framework import serializers

from accounts.models import StaffUser
from core.serializers import StrictModelSerializer

from . import catalog, services
from .models import Role


class ClosedSerializer(serializers.Serializer):
    """An input serializer that answers 400 on any field it does not declare."""

    def validate(self, attrs):
        unknown = sorted(set(getattr(self, "initial_data", {}) or {}) - set(self.fields))
        if unknown:
            raise serializers.ValidationError({key: ["Unknown field."] for key in unknown})
        return attrs


# --- outputs -------------------------------------------------------------------------------------------------------


class PermissionSerializer(serializers.Serializer):
    key = serializers.CharField(read_only=True)
    label = serializers.CharField(read_only=True)
    scopes = serializers.ListField(child=serializers.CharField(), read_only=True)
    dangerous = serializers.BooleanField(read_only=True)


class GrantSerializer(serializers.Serializer):
    key = serializers.CharField(read_only=True)
    scope = serializers.CharField(read_only=True)
    added_at = serializers.DateTimeField(read_only=True, allow_null=True)
    effective_at = serializers.DateTimeField(read_only=True, allow_null=True)


class RoleSerializer(StrictModelSerializer):
    permissions = serializers.SerializerMethodField()
    holders = serializers.SerializerMethodField()

    class Meta:
        model = Role
        fields = [
            "id",
            "name",
            "description",
            "is_system",
            "permissions",
            "holders",
            "version",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_permissions(self, obj) -> list[dict]:
        return GrantSerializer(services.role_grants(obj), many=True).data

    def get_holders(self, obj) -> int:
        return services.holders_count(obj)


class StaffUserSerializer(StrictModelSerializer):
    """A staff user for the Staff page: ``status`` is ``invited`` (not activated yet), ``active`` or ``inactive``."""

    roles = serializers.SerializerMethodField()
    status = serializers.CharField(read_only=True)

    class Meta:
        model = StaffUser
        fields = [
            "id",
            "email",
            "name",
            "is_active",
            "status",
            "invited_at",
            "activated_at",
            "roles",
            "roles_version",
            "dangerous_suspended_until",
        ]
        read_only_fields = fields

    def get_fields(self):
        fields = super().get_fields()
        viewer = self.context.get("viewer")
        if not (services.has_permission(viewer, "users.manage") or services.is_owner(viewer)):
            fields.pop("dangerous_suspended_until")
        return fields

    def get_roles(self, obj) -> list[dict]:
        return [
            {
                "id": str(row.role_id),
                "name": row.role.name,
                "is_system": row.role.is_system,
                "assigned_at": serializers.DateTimeField().to_representation(row.assigned_at),
                "effective_at": serializers.DateTimeField().to_representation(row.effective_at),
            }
            for row in services.assignments_of(obj)
        ]


# --- inputs --------------------------------------------------------------------------------------------------------


def _scope_map():
    return serializers.DictField(child=serializers.ChoiceField(choices=catalog.SCOPES), allow_empty=True)


def _version():
    # Optional here so that a missing version is answered by the service after its authorization checks (428
    # version_required), the same order as a stale one (409 stale_version).
    return serializers.IntegerField(min_value=1, required=False)


class RoleCreateSerializer(ClosedSerializer):
    name = serializers.CharField(max_length=80)
    description = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")
    permissions = _scope_map()


class RoleUpdateSerializer(ClosedSerializer):
    name = serializers.CharField(max_length=80, required=False)
    description = serializers.CharField(max_length=500, required=False, allow_blank=True)
    permissions = serializers.DictField(
        child=serializers.ChoiceField(choices=catalog.SCOPES), allow_empty=True, required=False
    )
    immediate = serializers.BooleanField(required=False, default=False)
    reason = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")
    version = _version()  # Role.version as last read


class _RoleIds(serializers.ListField):
    def __init__(self, **kwargs):
        super().__init__(child=serializers.UUIDField(), allow_empty=True, max_length=50, **kwargs)

    def to_internal_value(self, data):
        roles = super().to_internal_value(data)
        if len(set(roles)) != len(roles):
            raise serializers.ValidationError("Duplicate role ids.")
        return roles


class InviteSerializer(ClosedSerializer):
    """POST /api/users/: only these fields; nothing else about the account can be set (no mass assignment)."""

    email = serializers.EmailField(max_length=254)
    name = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    roles = _RoleIds()


class ReinviteSerializer(ClosedSerializer):
    roles = _RoleIds()


class EmptySerializer(ClosedSerializer):
    """An action that takes no input: any field is refused."""


class RolesSetSerializer(ClosedSerializer):
    roles = serializers.ListField(child=serializers.UUIDField(), allow_empty=True)
    immediate = serializers.BooleanField(required=False, default=False)
    reason = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")
    version = _version()  # StaffUser.roles_version as last read

    def validate_roles(self, roles):
        if len(set(roles)) != len(roles):
            raise serializers.ValidationError("Duplicate role ids.")
        return roles
