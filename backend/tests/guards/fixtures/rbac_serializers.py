"""Known-bad: serializers that read or write related rows unscoped, or let the Owner marker be written. The runtime
serializer guard must flag every one of these and nothing in ``Fine``. Imported only by the guard's proof test."""

from rest_framework import serializers

from accounts.models import StaffUser, UserSession
from core.serializers import StrictModelSerializer
from rbac.models import Role, UserRole


class WritableRelated(serializers.Serializer):
    user = serializers.PrimaryKeyRelatedField(queryset=StaffUser.objects.all())


class ImplicitForeignKey(StrictModelSerializer):
    class Meta:
        model = UserRole
        fields = ["id", "user", "role"]  # DRF builds writable PrimaryKeyRelatedFields with .objects.all()


class SessionSerializer(StrictModelSerializer):
    class Meta:
        model = UserSession
        fields = ["id"]
        read_only_fields = fields


class NestedMany(StrictModelSerializer):
    sessions = SessionSerializer(many=True, read_only=True)

    class Meta:
        model = StaffUser
        fields = ["id", "sessions"]
        read_only_fields = fields


class WritableSystemFlag(StrictModelSerializer):
    class Meta:
        model = Role
        fields = ["id", "name", "is_system"]


class DeclaredOwnerFlag(serializers.Serializer):
    is_owner = serializers.BooleanField()
    is_system = serializers.BooleanField()


class Fine(StrictModelSerializer):
    role = serializers.PrimaryKeyRelatedField(read_only=True)

    class Meta:
        model = UserRole
        fields = ["id", "role"]
        read_only_fields = fields


class Aliases(serializers.Serializer):
    direct = serializers.BooleanField(source="is_system")
    nested = serializers.BooleanField(source="role.is_system")


class Collections(serializers.Serializer):
    names = serializers.StringRelatedField(many=True)
    ids = serializers.PrimaryKeyRelatedField(many=True, read_only=True)
    slugs = serializers.SlugRelatedField(many=True, read_only=True, slug_field="name")
    writable = serializers.PrimaryKeyRelatedField(many=True, queryset=Role.objects.all())
