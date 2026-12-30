"""Explicit serializers for the fleet API. Inputs are closed (an unknown field answers 400): ``id``, ``slug`` after
creation, ``stage``, ``version`` bumps, ``archived_at`` and the server's client as an object are never written through
them. A server's client is taken as an id and checked by the service."""

from __future__ import annotations

from rest_framework import serializers

from core.serializers import StrictModelSerializer

from .eligibility import update_eligibility
from .models import Client, ClientContact, MaintenanceWindow, Server, attention, business_source_missing
from .validators import (
    SUPPORT_WHATSAPP_MAX_LENGTH,
    validate_address,
    validate_client_slug,
    validate_domain,
    validate_fingerprint,
    validate_server_domain,
    validate_slug,
    validate_support_whatsapp_url,
)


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
    """A client. The pinned release appears as its id and tag only; ``pin_attention`` and ``update_eligibility`` are
    computed on every read (the queryset must ``select_related("pinned_release")``)."""

    pinned_release = serializers.UUIDField(source="pinned_release_id", read_only=True, allow_null=True)
    business_source = serializers.UUIDField(source="business_source_id", read_only=True, allow_null=True)
    # The "no business source" warning (design/observability.md §7.3): a flag, never a business value.
    business_source_missing = serializers.SerializerMethodField()
    pinned_release_tag = serializers.SerializerMethodField()
    pin_attention = serializers.SerializerMethodField()
    update_eligibility = serializers.SerializerMethodField()

    def get_business_source_missing(self, obj) -> bool:
        return business_source_missing(obj)

    def get_pinned_release_tag(self, obj) -> str | None:
        return obj.pinned_release.tag if obj.pinned_release_id else None

    def get_pin_attention(self, obj) -> str | None:
        return attention(obj.pinned_release) if obj.pinned_release_id else None

    def get_update_eligibility(self, obj) -> dict:
        return update_eligibility(obj).as_dict()

    class Meta:
        model = Client
        fields = [
            "id",
            "name",
            "slug",
            "kind",
            "stage",
            "went_live_at",
            "offsite_backup_waived",
            "status",
            "support_policy",
            "support_until",
            "contract_start",
            "contract_end",
            "notes",
            "domain",
            "pinned_release",
            "pinned_release_tag",
            "pin_attention",
            "update_eligibility",
            "business_source",
            "business_source_missing",
            "version",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class ClientChoiceSerializer(StrictModelSerializer):
    """The minimal client list (``/api/clients/choices/``): five fields, nothing else from the client."""

    class Meta:
        model = Client
        fields = ["id", "name", "kind", "stage", "status"]
        read_only_fields = fields


class ClientDetailSerializer(ClientSerializer):
    """One client with its contacts and its support WhatsApp group link (null when not set; only here, not in the
    list). The view passes the contacts it read through ``for_user`` (context ``contacts``): this serializer never
    follows the relation itself."""

    contacts = serializers.SerializerMethodField()

    class Meta(ClientSerializer.Meta):
        fields = [*ClientSerializer.Meta.fields, "support_whatsapp_url", "contacts"]
        read_only_fields = fields

    def get_contacts(self, obj) -> list[dict]:
        return ContactSerializer(self.context.get("contacts", []), many=True).data


class MaintenanceWindowSerializer(StrictModelSerializer):
    class Meta:
        model = MaintenanceWindow
        fields = ["id", "started_at", "planned_end", "ended_at", "reason"]
        read_only_fields = fields


COST_FIELDS = ("cost_amount", "cost_currency", "cost_period")


class ServerSerializer(StrictModelSerializer):
    """A server. Of its client, only the id and the name (``client_name``); of the installed release, its id and tag,
    with ``installed_attention`` computed on every read (the queryset must ``select_related("client",
    "installed_release")``). ``maintenance`` is the open window, from the prefetch ``open_windows`` the views make.
    The cost fields are left out unless the context says the reader holds ``servers.costs`` (``costs``)."""

    maintenance = serializers.SerializerMethodField()

    def get_maintenance(self, obj) -> dict | None:
        windows = getattr(obj, "open_windows", None)
        return MaintenanceWindowSerializer(windows[0]).data if windows else None

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not self.context.get("costs"):
            for name in COST_FIELDS:
                data.pop(name, None)
        return data

    client = serializers.UUIDField(source="client_id", read_only=True, allow_null=True)
    client_name = serializers.SerializerMethodField()
    installed_release = serializers.UUIDField(source="installed_release_id", read_only=True, allow_null=True)
    installed_release_tag = serializers.SerializerMethodField()
    installed_attention = serializers.SerializerMethodField()

    def get_client_name(self, obj) -> str | None:
        return obj.client.name if obj.client_id else None

    # Whether this server is its client's business source, and the client's version (a change of the source names
    # it). Never a business value: those are read with clients.business_metrics only (decision 21).
    business_source = serializers.SerializerMethodField()
    client_version = serializers.SerializerMethodField()

    def get_business_source(self, obj) -> bool:
        return bool(obj.client_id) and obj.client.business_source_id == obj.pk

    def get_client_version(self, obj) -> int | None:
        return obj.client.version if obj.client_id else None

    def get_installed_release_tag(self, obj) -> str | None:
        return obj.installed_release.tag if obj.installed_release_id else None

    def get_installed_attention(self, obj) -> str | None:
        return attention(obj.installed_release) if obj.installed_release_id else None

    class Meta:
        model = Server
        fields = [
            "id",
            "label",
            "provider",
            "provider_ref",
            "plan",
            "region",
            "address",
            "domain",
            "os",
            "vcpu",
            "ram_mb",
            "disk_gb",
            "status",
            "renewal_date",
            "cost_amount",
            "cost_currency",
            "cost_period",
            "maintenance",
            "ssh_host_key_fingerprint",
            "host_hold_until",
            "host_prior_address",
            "host_prior_fingerprint",
            "host_prior_domain",
            "notes",
            "client",
            "client_name",
            "business_source",
            "client_version",
            "installed_release",
            "installed_release_tag",
            "installed_recorded_at",
            "installed_attention",
            "archived_at",
            "version",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


# --- inputs --------------------------------------------------------------------------------------------------------


class VersionSerializer(ClosedSerializer):
    version = _version()


class BusinessSourceSerializer(ClosedSerializer):
    """The client's business source: one of its servers, and the client's version."""

    server = serializers.UUIDField()
    version = _version()


class ReleaseLinkSerializer(ClosedSerializer):
    """A pin or an installed-release record: a release id, or null to clear it, and the row's version."""

    release = serializers.UUIDField(allow_null=True)
    version = _version()


class _ClientFields(ClosedSerializer):
    name = serializers.CharField(max_length=200)
    kind = serializers.ChoiceField(choices=Client.Kind.choices, required=False)
    support_policy = serializers.ChoiceField(choices=Client.SupportPolicy.choices, required=False)
    support_until = serializers.DateField(required=False, allow_null=True)
    contract_start = serializers.DateField(required=False, allow_null=True)
    contract_end = serializers.DateField(required=False, allow_null=True)
    notes = serializers.CharField(max_length=1000, required=False, allow_blank=True)
    domain = serializers.CharField(max_length=253, required=False, allow_blank=True)

    # Trimmed (DRF's default); empty or null means none and is stored as null. The error never repeats the value.
    support_whatsapp_url = serializers.CharField(
        max_length=SUPPORT_WHATSAPP_MAX_LENGTH, required=False, allow_blank=True, allow_null=True
    )

    def validate_domain(self, value):
        if value:
            _django(validate_domain)(value)
        return value

    def validate_support_whatsapp_url(self, value):
        if not value:
            return None
        _django(validate_support_whatsapp_url)(value)
        return value


class ClientCreateSerializer(_ClientFields):
    slug = serializers.CharField(max_length=63, validators=[_django(validate_client_slug)])


class ClientUpdateSerializer(_ClientFields):
    # 'archived' only through the archive action; 'suspended' and back only through the suspend actions (409
    # use_suspend_action: design/phase-3.md §4.1); the stage only through the uat -> live transition
    # (deployments.golive).
    # Kept so that the current status sent back unchanged is accepted.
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
    provider_ref = serializers.CharField(max_length=100, required=False, allow_blank=True)
    plan = serializers.CharField(max_length=100, required=False, allow_blank=True)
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
    # 'maintenance' only through the maintenance actions
    status = serializers.ChoiceField(
        choices=[value for value in Server.Status.values if value != Server.Status.MAINTENANCE], required=False
    )
    version = _version()


class HostKeySerializer(ClosedSerializer):
    address = serializers.CharField(max_length=253, required=False)
    ssh_host_key_fingerprint = serializers.CharField(max_length=50, required=False, allow_blank=True)
    # the server's own domain; "" = it uses its client's
    domain = serializers.CharField(max_length=253, required=False, allow_blank=True)
    version = _version()

    def validate_domain(self, value):
        if value:
            _django(validate_server_domain)(value)
        return value

    def validate_address(self, value):
        _django(validate_address)(value)
        return value

    def validate_ssh_host_key_fingerprint(self, value):
        if value:
            _django(validate_fingerprint)(value)
        return value


class CostSerializer(ClosedSerializer):
    """All three cost fields, or all three cleared (null, "", "")."""

    cost_amount = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=0, allow_null=True)
    cost_currency = serializers.RegexField(r"^[A-Z]{3}$", allow_blank=True)
    cost_period = serializers.ChoiceField(choices=Server.CostPeriod.choices, allow_blank=True)
    version = _version()

    def validate(self, attrs):
        attrs = super().validate(attrs)
        given = [attrs["cost_amount"] is not None, bool(attrs["cost_currency"]), bool(attrs["cost_period"])]
        if any(given) and not all(given):
            raise serializers.ValidationError({"non_field_errors": ["Give the amount, currency and period, or none."]})
        return attrs


class MaintenanceStartSerializer(ClosedSerializer):
    reason = serializers.CharField(max_length=200)
    until = serializers.DateTimeField()
    version = _version()
