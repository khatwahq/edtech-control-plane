from rest_framework import serializers

from core.serializers import StrictModelSerializer
from rbac import services as rbac

from .models import StaffUser, TrustedDevice, UserSession

# Inputs. Lengths are capped so a huge password cannot make argon2 burn CPU.


class LoginSerializer(serializers.Serializer):
    email = serializers.CharField(max_length=254, trim_whitespace=True)
    password = serializers.CharField(max_length=256, trim_whitespace=False)


class MfaSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=16, required=False, allow_blank=True)
    recovery_code = serializers.CharField(max_length=32, required=False, allow_blank=True)
    trust_device = serializers.BooleanField(required=False, default=False)

    def validate(self, attrs):
        if bool(attrs.get("code")) == bool(attrs.get("recovery_code")):
            raise serializers.ValidationError("Give either a code or a recovery code.")
        return attrs


class CodeSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=16)


class StepUpSerializer(serializers.Serializer):
    purpose = serializers.CharField(max_length=64)
    code = serializers.CharField(max_length=16)


class PreferencesSerializer(serializers.Serializer):
    """The display preferences; null means "follow the browser / the system" (the sidebar: open). Only the fields
    sent change."""

    language = serializers.ChoiceField(choices=StaffUser.LANGUAGES, allow_null=True, required=False)
    theme = serializers.ChoiceField(choices=StaffUser.THEMES, allow_null=True, required=False)
    sidebar = serializers.ChoiceField(choices=StaffUser.SIDEBARS, allow_null=True, required=False)

    def validate(self, attrs):
        # closed, like rbac's ClosedSerializer: a field not declared here (id, email, roles ...) is a 400, never ignored
        unknown = sorted(set(getattr(self, "initial_data", {}) or {}) - set(self.fields))
        if unknown:
            raise serializers.ValidationError({key: ["Unknown field."] for key in unknown})
        if not attrs:
            raise serializers.ValidationError("Give a language, a theme or a sidebar.")
        return attrs


class EmailSerializer(serializers.Serializer):
    email = serializers.CharField(max_length=254)


class PasswordResetSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=200)
    new_password = serializers.CharField(max_length=256, trim_whitespace=False)
    code = serializers.CharField(max_length=16, required=False, allow_blank=True, default="")


class EnrolmentLinkSerializer(serializers.Serializer):
    """An enrolment link after a TOTP reset takes the account's ``password``; an invitation link takes the invited
    address and a ``new_password`` (the invited account has none). Exactly one of the two."""

    token = serializers.CharField(max_length=200)
    email = serializers.CharField(max_length=254)
    password = serializers.CharField(max_length=256, trim_whitespace=False, required=False)
    new_password = serializers.CharField(max_length=256, trim_whitespace=False, required=False)

    def validate(self, attrs):
        if ("password" in attrs) == ("new_password" in attrs):
            raise serializers.ValidationError("Give either password or new_password.")
        return attrs


class ReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(min_length=10, max_length=1000)


# Outputs. Explicit fields; no secret, no hash, no TOTP field.


class MeSerializer(StrictModelSerializer):
    """The signed-in user. ``permissions`` is ``{key: scope}`` effective now (it only shapes the SPA; the server checks
    every request); ``pending_permissions`` are those still in a grant delay or suspended, with when they start."""

    permissions = serializers.SerializerMethodField()
    pending_permissions = serializers.SerializerMethodField()
    roles = serializers.SerializerMethodField()
    language = serializers.SerializerMethodField()
    theme = serializers.SerializerMethodField()
    sidebar = serializers.SerializerMethodField()

    class Meta:
        model = StaffUser
        fields = [
            "id",
            "email",
            "name",
            "roles",
            "permissions",
            "pending_permissions",
            "dangerous_suspended_until",
            "language",
            "theme",
            "sidebar",
        ]
        read_only_fields = fields

    def get_language(self, obj) -> str | None:
        return obj.language or None  # null: follow the browser

    def get_theme(self, obj) -> str | None:
        return obj.theme or None  # null: follow the system

    def get_sidebar(self, obj) -> str | None:
        return obj.sidebar or None  # null: never chosen, so open

    def get_permissions(self, obj) -> dict:
        return rbac.effective_permissions(obj)

    def get_pending_permissions(self, obj) -> list[dict]:
        field = serializers.DateTimeField()
        return [
            {**item, "effective_at": field.to_representation(item["effective_at"])}
            for item in rbac.pending_permissions(obj)
        ]

    def get_roles(self, obj) -> list[dict]:
        # is_system marks the Owner role: it only shapes the SPA (an Owner's revert button); the server decides again.
        return [{"id": str(role.pk), "name": role.name, "is_system": role.is_system} for role in rbac.roles_of(obj)]


class TrustedDeviceSerializer(StrictModelSerializer):
    current = serializers.SerializerMethodField()

    class Meta:
        model = TrustedDevice
        fields = ["id", "label", "created_at", "last_used_at", "expires_at", "current"]
        read_only_fields = fields

    def get_current(self, obj) -> bool:
        current = self.context.get("current_device")
        return current is not None and current.pk == obj.pk


class SessionSerializer(StrictModelSerializer):
    current = serializers.SerializerMethodField()
    trusted_device = serializers.SerializerMethodField()

    class Meta:
        model = UserSession
        fields = ["id", "created_at", "last_seen_at", "ip", "current", "trusted_device"]
        read_only_fields = fields

    def get_trusted_device(self, obj) -> bool:
        """Signed in on a trusted device: signing this session out forgets that device too."""
        return obj.device_id is not None

    def get_current(self, obj) -> bool:
        current = self.context.get("current_session")
        return current is not None and current.pk == obj.pk
