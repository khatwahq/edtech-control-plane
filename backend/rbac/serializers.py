"""Explicit serializers for the rbac API. Inputs are plain serializers that refuse unknown fields (no mass assignment:
``is_system``, ``id``, ``granted_by``, ``effective_at`` … are never accepted); related objects are taken as ids and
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
        fields = ["id", "name", "description", "is_system", "permissions", "holders", "created_at", "updated_at"]
        read_only_fields = fields

    def get_permissions(self, obj) -> list[dict]:
        return GrantSerializer(services.role_grants(obj), many=True).data

    def get_holders(self, obj) -> int:
        return services.holders_count(obj)


class StaffUserSerializer(StrictModelSerializer):
    role = serializers.SerializerMethodField()

    class Meta:
        model = StaffUser
        fields = ["id", "email", "name", "is_active", "role", "dangerous_suspended_until"]
        read_only_fields = fields

    def get_role(self, obj) -> dict | None:
        assignment = services.assignment_of(obj)
        if assignment is None:
            return None
        return {
            "id": str(assignment.role_id),
            "name": assignment.role.name,
            "is_system": assignment.role.is_system,
            "granted_at": serializers.DateTimeField().to_representation(assignment.granted_at),
            "effective_at": serializers.DateTimeField().to_representation(assignment.effective_at),
        }


# --- inputs --------------------------------------------------------------------------------------------------------


def _scope_map():
    return serializers.DictField(child=serializers.ChoiceField(choices=catalog.SCOPES), allow_empty=True)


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


class RoleAssignSerializer(ClosedSerializer):
    role = serializers.UUIDField(allow_null=True)
    immediate = serializers.BooleanField(required=False, default=False)
    reason = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")
