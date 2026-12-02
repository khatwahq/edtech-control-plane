from rest_framework import serializers

from core.serializers import StrictModelSerializer

from .models import StaffUser, UserSession

# Inputs. Lengths are capped so a huge password cannot make argon2 burn CPU.


class LoginSerializer(serializers.Serializer):
    email = serializers.CharField(max_length=254, trim_whitespace=True)
    password = serializers.CharField(max_length=256, trim_whitespace=False)


class MfaSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=16, required=False, allow_blank=True)
    recovery_code = serializers.CharField(max_length=32, required=False, allow_blank=True)

    def validate(self, attrs):
        if bool(attrs.get("code")) == bool(attrs.get("recovery_code")):
            raise serializers.ValidationError("Give either a code or a recovery code.")
        return attrs


class CodeSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=16)


class StepUpSerializer(serializers.Serializer):
    purpose = serializers.CharField(max_length=64)
    code = serializers.CharField(max_length=16)


class EmailSerializer(serializers.Serializer):
    email = serializers.CharField(max_length=254)


class PasswordResetSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=200)
    new_password = serializers.CharField(max_length=256, trim_whitespace=False)
    code = serializers.CharField(max_length=16, required=False, allow_blank=True, default="")


class EnrolmentLinkSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=200)
    email = serializers.CharField(max_length=254)
    password = serializers.CharField(max_length=256, trim_whitespace=False)


class ReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(min_length=10, max_length=1000)


# Outputs. Explicit fields; no secret, no hash, no TOTP field and never ``is_owner``.


class MeSerializer(StrictModelSerializer):
    permissions = serializers.SerializerMethodField()

    class Meta:
        model = StaffUser
        fields = ["id", "email", "name", "permissions", "dangerous_suspended_until"]
        read_only_fields = fields

    def get_permissions(self, obj) -> dict:
        return {}  # rbac (PR 3) fills this from the user's effective roles


class SessionSerializer(StrictModelSerializer):
    current = serializers.SerializerMethodField()

    class Meta:
        model = UserSession
        fields = ["id", "created_at", "last_seen_at", "ip", "current"]
        read_only_fields = fields

    def get_current(self, obj) -> bool:
        current = self.context.get("current_session")
        return current is not None and current.pk == obj.pk
