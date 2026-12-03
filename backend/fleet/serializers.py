"""Explicit serializers for the fleet API. Inputs are closed (an unknown field answers 400): ``id``, ``slug`` after
creation, ``stage``, ``version`` bumps, ``archived_at`` and the server's client as an object are never written through
them. A server's client is taken as an id and checked by the service."""

from __future__ import annotations

from rest_framework import serializers

from core.serializers import StrictModelSerializer

from .models import Client, ClientContact, Server
from .validators import validate_address, validate_fingerprint, validate_slug


class ClosedSerializer(serializers.Serializer):
    def validate(self, attrs):
        unknown = sorted(set(getattr(self, "initial_data", {}) or {}) - set(self.fields))
        if unknown:
            raise serializers.ValidationError({key: ["Unknown field."] for key in unknown})
        return attrs


def _django(validator):
    """A Django field validator as a DRF one (the same message, a 400 with the field)."""

    def run(value):
        from django.core.exceptions import ValidationError as DjangoValidationError

        try:
            validator(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from None

    return run


def _version():
    return serializers.IntegerField(min_value=1, required=False)  # missing: 428 version_required (the service)


# --- outputs -------------------------------------------------------------------------------------------------------


class ContactSerializer(StrictModelSerializer):
    class Meta:
        model = ClientContact
        fields = ["id", "name", "email", "phone", "role_label"]
        read_only_fields = fields


class ClientSerializer(StrictModelSerializer):
    class Meta:
        model = Client
        fields = [
            "id",
            "name",
            "slug",
            "kind",
            "stage",
            "status",
            "support_policy",
            "support_until",
            "contract_start",
            "contract_end",
            "notes",
            "version",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class ClientDetailSerializer(ClientSerializer):
    """One client with its contacts. The view passes the contacts it read through ``for_user`` (context
    ``contacts``): this serializer never follows the relation itself."""

    contacts = serializers.SerializerMethodField()

    class Meta(ClientSerializer.Meta):
        fields = [*ClientSerializer.Meta.fields, "contacts"]
        read_only_fields = fields

    def get_contacts(self, obj) -> list[dict]:
        return ContactSerializer(self.context.get("contacts", []), many=True).data


class ServerSerializer(StrictModelSerializer):
    client = serializers.UUIDField(source="client_id", read_only=True, allow_null=True)

    class Meta:
        model = Server
        fields = [
            "id",
            "label",
            "provider",
            "region",
            "address",
            "os",
            "vcpu",
            "ram_mb",
            "disk_gb",
            "status",
            "renewal_date",
            "ssh_host_key_fingerprint",
            "notes",
            "client",
            "archived_at",
            "version",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


# --- inputs --------------------------------------------------------------------------------------------------------


class VersionSerializer(ClosedSerializer):
    version = _version()


class _ClientFields(ClosedSerializer):
    name = serializers.CharField(max_length=200)
    kind = serializers.ChoiceField(choices=Client.Kind.choices, required=False)
    support_policy = serializers.ChoiceField(choices=Client.SupportPolicy.choices, required=False)
    support_until = serializers.DateField(required=False, allow_null=True)
    contract_start = serializers.DateField(required=False, allow_null=True)
    contract_end = serializers.DateField(required=False, allow_null=True)
    notes = serializers.CharField(max_length=1000, required=False, allow_blank=True)


class ClientCreateSerializer(_ClientFields):
    slug = serializers.CharField(max_length=63, validators=[_django(validate_slug)])


class ClientUpdateSerializer(_ClientFields):
    # 'archived' only through the archive action; the stage only through the uat -> live transition (not built yet)
    status = serializers.ChoiceField(choices=[Client.Status.ACTIVE, Client.Status.SUSPENDED], required=False)
    version = _version()


class ContactInputSerializer(ClosedSerializer):
    name = serializers.CharField(max_length=200)
    email = serializers.EmailField(required=False, allow_blank=True)
    phone = serializers.CharField(max_length=40, required=False, allow_blank=True)
    role_label = serializers.CharField(max_length=100, required=False, allow_blank=True)
    version = _version()  # the client's version


class _ServerFields(ClosedSerializer):
    label = serializers.CharField(max_length=100, validators=[_django(validate_slug)])
    provider = serializers.CharField(max_length=100, required=False, allow_blank=True)
    region = serializers.CharField(max_length=100, required=False, allow_blank=True)
    address = serializers.CharField(max_length=253, required=False, allow_blank=True)
    os = serializers.CharField(max_length=100, required=False, allow_blank=True)
    vcpu = serializers.IntegerField(min_value=1, max_value=1024, required=False, allow_null=True)
    ram_mb = serializers.IntegerField(min_value=1, max_value=2_147_483_647, required=False, allow_null=True)
    disk_gb = serializers.IntegerField(min_value=1, max_value=2_147_483_647, required=False, allow_null=True)
    renewal_date = serializers.DateField(required=False, allow_null=True)
    ssh_host_key_fingerprint = serializers.CharField(max_length=50, required=False, allow_blank=True)
    notes = serializers.CharField(max_length=1000, required=False, allow_blank=True)
    client = serializers.UUIDField(required=False, allow_null=True)

    def validate_address(self, value):
        if value:
            _django(validate_address)(value)
        return value

    def validate_ssh_host_key_fingerprint(self, value):
        if value:
            _django(validate_fingerprint)(value)
        return value


class ServerCreateSerializer(_ServerFields):
    pass  # a new server is always 'planned'


class ServerUpdateSerializer(_ServerFields):
    status = serializers.ChoiceField(choices=Server.Status.choices, required=False)
    version = _version()


class HostKeySerializer(ClosedSerializer):
    address = serializers.CharField(max_length=253, required=False)
    ssh_host_key_fingerprint = serializers.CharField(max_length=50, required=False, allow_blank=True)
    version = _version()

    def validate_address(self, value):
        _django(validate_address)(value)
        return value

    def validate_ssh_host_key_fingerprint(self, value):
        if value:
            _django(validate_fingerprint)(value)
        return value
