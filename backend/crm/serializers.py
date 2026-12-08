"""Explicit serializers for the crm API. Inputs are closed (an unknown field answers 400). Outputs never carry a
contact: the list has none at all, the detail has each one masked (``contacts``), and only the reveal returns one."""

from __future__ import annotations

from rest_framework import serializers

from core.serializers import StrictModelSerializer

from . import contacts
from .models import CONTACT_FIELDS, LostReason, Prospect, Source, Stage
from .services import BULK_MAX


class ClosedSerializer(serializers.Serializer):
    def validate(self, attrs):
        unknown = sorted(set(getattr(self, "initial_data", {}) or {}) - set(self.fields))
        if unknown:
            raise serializers.ValidationError({key: ["Unknown field."] for key in unknown})
        return attrs


def _version():
    return serializers.IntegerField(min_value=1, required=False)  # missing: 428 version_required (the service)


# --- outputs ----------------------------------------------------------------------------------------------------------


class StageSerializer(StrictModelSerializer):
    class Meta:
        model = Stage
        fields = ["slug", "name", "order", "color", "kind", "is_active", "is_system"]
        read_only_fields = fields


class LostReasonSerializer(StrictModelSerializer):
    class Meta:
        model = LostReason
        fields = ["slug", "name", "order", "requires_description", "is_active"]
        read_only_fields = fields


class SourceSerializer(StrictModelSerializer):
    class Meta:
        model = Source
        fields = ["slug", "name", "order", "is_active"]
        read_only_fields = fields


class ProspectSerializer(StrictModelSerializer):
    """A prospect in a list: no contact data at all (§2.6). The queryset must ``select_related("assignee")``."""

    stage = serializers.CharField(source="stage_id", read_only=True)
    source = serializers.CharField(source="source_id", read_only=True, allow_null=True)
    lost_reason = serializers.CharField(source="lost_reason_id", read_only=True, allow_null=True)
    assignee = serializers.UUIDField(source="assignee_id", read_only=True, allow_null=True)
    assignee_name = serializers.SerializerMethodField()

    def get_assignee_name(self, obj) -> str | None:
        return obj.assignee.name if obj.assignee_id else None

    class Meta:
        model = Prospect
        fields = [
            "id",
            "name",
            "brand_name",
            "subject",
            "stage",
            "source",
            "assignee",
            "assignee_name",
            "lost_reason",
            "version",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class ProspectDetailSerializer(ProspectSerializer):
    """The sheet: the list's fields, the standing notes, the lost and conversion facts, and each contact MASKED
    (``contacts``: ``{phone, whatsapp, email}``, null when not set). Revealing one is its own audited action."""

    created_by = serializers.UUIDField(source="created_by_id", read_only=True)
    converted_client = serializers.UUIDField(source="converted_client_id", read_only=True, allow_null=True)
    contacts = serializers.SerializerMethodField()

    def get_contacts(self, obj) -> dict:
        return {field: contacts.mask(field, contacts.unseal(obj, field)) for field in CONTACT_FIELDS}

    class Meta(ProspectSerializer.Meta):
        fields = [
            *ProspectSerializer.Meta.fields,
            "notes",
            "lost_description",
            "lost_at",
            "created_by",
            "converted_client",
            "converted_at",
            "contacts",
        ]
        read_only_fields = fields


# --- inputs -----------------------------------------------------------------------------------------------------------


class ContactField(serializers.CharField):
    """A phone number or an email address, normalised (crm.contacts); the error never repeats the value."""

    def __init__(self, kind: str, **kwargs):
        self.kind = kind
        super().__init__(max_length=254 if kind == "email" else 40, required=False, allow_blank=True, **kwargs)

    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        try:
            return contacts.normalize(self.kind, value)
        except contacts.InvalidContact as exc:
            raise serializers.ValidationError(str(exc)) from None


class _ProspectFields(ClosedSerializer):
    name = serializers.CharField(max_length=200)
    brand_name = serializers.CharField(max_length=200, required=False, allow_blank=True)
    subject = serializers.CharField(max_length=100, required=False, allow_blank=True)
    notes = serializers.CharField(max_length=1000, required=False, allow_blank=True)
    source = serializers.SlugField(max_length=40, required=False, allow_null=True, allow_blank=True)
    phone = ContactField("phone")
    whatsapp = ContactField("whatsapp")
    email = ContactField("email")


class ProspectCreateSerializer(_ProspectFields):
    stage = serializers.SlugField(max_length=40, required=False)
    assignee = serializers.UUIDField(required=False, allow_null=True)  # left out: the creator


class ProspectUpdateSerializer(_ProspectFields):
    version = _version()


class VersionSerializer(ClosedSerializer):
    version = _version()


class StageChangeSerializer(ClosedSerializer):
    stage = serializers.SlugField(max_length=40)
    version = _version()


class LostSerializer(ClosedSerializer):
    reason = serializers.SlugField(max_length=40)
    description = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")
    version = _version()


class AssignSerializer(ClosedSerializer):
    assignee = serializers.UUIDField(allow_null=True)
    version = _version()


class BulkItemSerializer(ClosedSerializer):
    id = serializers.UUIDField()
    version = _version()


class BulkAssignSerializer(ClosedSerializer):
    assignee = serializers.UUIDField(allow_null=True)
    items = BulkItemSerializer(many=True, allow_empty=False, max_length=BULK_MAX)


class LookupSerializer(ClosedSerializer):
    """Exactly one of ``phone`` (matched against phone and WhatsApp) or ``email``. A POST body, never a query string:
    URLs reach access logs and browser history (decision 20)."""

    phone = ContactField("phone")
    email = ContactField("email")

    def validate(self, attrs):
        attrs = super().validate(attrs)
        given = [name for name in ("phone", "email") if attrs.get(name)]
        if len(given) != 1:
            raise serializers.ValidationError({"non_field_errors": ["Give exactly one of phone or email."]})
        return attrs


class RevealSerializer(ClosedSerializer):
    field = serializers.ChoiceField(choices=CONTACT_FIELDS)
