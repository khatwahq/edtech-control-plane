"""Explicit serializers for the crm API. Inputs are closed (an unknown field answers 400). Outputs never carry a
contact in clear: the leads list has the phone masked, the detail each one masked (``contacts``), and only the reveal
returns one."""

from __future__ import annotations

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from core.serializers import StrictModelSerializer
from fleet import services as fleet_services
from fleet.models import Client

from . import contacts
from .models import (
    BODY_MAX,
    CONTACT_FIELDS,
    CURRENCY,
    ESTIMATE_MAX,
    OUTCOMES,
    PEOPLE_KINDS,
    Color,
    FollowUp,
    LostReason,
    Priority,
    Prospect,
    ProspectActivity,
    Source,
    Stage,
    followup_status,
)
from .services import BULK_MAX


class ClosedSerializer(serializers.Serializer):
    def validate(self, attrs):
        unknown = sorted(set(getattr(self, "initial_data", {}) or {}) - set(self.fields))
        if unknown:
            raise serializers.ValidationError({key: ["Unknown field."] for key in unknown})
        return attrs


class ClosedNested(serializers.Serializer):
    """A closed serializer used as a field of another (no ``initial_data`` of its own): unknown keys answer 400."""

    def to_internal_value(self, data):
        if isinstance(data, dict):
            unknown = sorted(set(data) - set(self.fields))
            if unknown:
                raise serializers.ValidationError({key: ["Unknown field."] for key in unknown})
        return super().to_internal_value(data)


def _version():
    return serializers.IntegerField(min_value=1, required=False)  # missing: 428 version_required (the service)


# --- outputs ----------------------------------------------------------------------------------------------------------


class StageSerializer(StrictModelSerializer):
    class Meta:
        model = Stage
        fields = ["id", "slug", "name", "order", "color", "kind", "is_active", "is_system", "version"]
        read_only_fields = fields


class LostReasonSerializer(StrictModelSerializer):
    class Meta:
        model = LostReason
        fields = ["id", "slug", "name", "order", "requires_description", "is_active", "version"]
        read_only_fields = fields


class SourceSerializer(StrictModelSerializer):
    class Meta:
        model = Source
        fields = ["id", "slug", "name", "order", "is_active", "version"]
        read_only_fields = fields


def due_facts(due_on, due_time, now) -> dict:
    """An open follow-up's date, time and derived status: never its title or its prospect."""
    status = followup_status(FollowUp(due_on=due_on, due_time=due_time), now)
    return {"due_on": due_on.isoformat(), "due_time": due_time.isoformat() if due_time else None, "status": status}


def _next_followup(obj, now) -> dict | None:
    """The prospect's next open follow-up (the earliest due), when the list annotated it (``with_next_followup``):
    its date, time and derived status (§6: the list's "next follow-up" column, in its status colour). Never a title."""
    due_on = getattr(obj, "next_due_on", None)
    if due_on is None:
        return None
    return due_facts(due_on, getattr(obj, "next_due_time", None), now)


class ProspectSerializer(StrictModelSerializer):
    """A prospect in a list, with no contact data (§2.6; ``ProspectRowSerializer`` adds the masked phone). The
    queryset must ``select_related("assignee", "package")``. ``package``: the package the lead is interested in,
    archived or not. ``next_follow_up`` is set when the queryset was annotated by ``lead_list.with_next_followup`` (else
    null)."""

    stage = serializers.CharField(source="stage_id", read_only=True)
    source = serializers.CharField(source="source_id", read_only=True, allow_null=True)
    lost_reason = serializers.CharField(source="lost_reason_id", read_only=True, allow_null=True)
    assignee = serializers.UUIDField(source="assignee_id", read_only=True, allow_null=True)
    assignee_name = serializers.SerializerMethodField()
    next_follow_up = serializers.SerializerMethodField()
    estimate_currency = serializers.SerializerMethodField()
    package = serializers.SerializerMethodField()

    def get_assignee_name(self, obj) -> str | None:
        return obj.assignee.name if obj.assignee_id else None

    def get_estimate_currency(self, obj) -> str | None:
        return obj.estimate_currency or None

    def get_package(self, obj) -> dict | None:
        if obj.package_id is None:
            return None
        return {"id": str(obj.package_id), "name": obj.package.name, "archived": obj.package.archived_at is not None}

    def get_next_follow_up(self, obj) -> dict | None:
        return _next_followup(obj, self.context.get("now"))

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
            "estimate_minor",
            "estimate_currency",
            "package",
            "priority",
            "last_activity_at",
            "next_follow_up",
            "version",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


FIRST_LINE = 160


def last_action(activity, now) -> dict | None:
    """What a person last did on a lead, for its row: ``text`` is the first line of what was written, without the
    contacts in it (``contacts.hide_in_text``), at most ``FIRST_LINE`` characters. ``more`` says that the timeline has
    more of it."""
    if activity is None:
        return None
    whole = activity.body.strip()
    line = contacts.hide_in_text(whole.splitlines()[0].strip()) if whole else ""
    text = line if len(line) <= FIRST_LINE else line[: FIRST_LINE - 1].rstrip() + "\u2026"
    return {
        "id": str(activity.pk),
        "kind": activity.kind,
        "outcome": activity.outcome,
        "by": str(activity.author_id),
        "by_name": activity.author.name,
        "at": activity.occurred_at,
        "text": text,
        "more": text != whole,
    }


class ProspectRowSerializer(ProspectSerializer):
    """A row of the leads list: the prospect, its next step with its words, what was done last and its phone,
    **masked**. The context holds the page's own ``actions``, ``steps`` and ``contacted`` (``lead_list.row_facts``), so
    a page costs a fixed number of queries."""

    next_follow_up = serializers.SerializerMethodField()
    last_action = serializers.SerializerMethodField()
    never_contacted = serializers.SerializerMethodField()
    phone_masked = serializers.SerializerMethodField()
    has_whatsapp = serializers.SerializerMethodField()

    def get_next_follow_up(self, obj) -> dict | None:
        step = self.context["steps"].get(obj.pk)
        if step is None:
            return None
        facts = due_facts(step.due_on, step.due_time, self.context["now"])
        return {**facts, "id": str(step.pk), "kind": step.kind, "title": step.title, "version": step.version}

    def get_last_action(self, obj) -> dict | None:
        return last_action(self.context["actions"].get(obj.pk), self.context["now"])

    def get_never_contacted(self, obj) -> bool:
        return obj.pk not in self.context["contacted"]

    def get_phone_masked(self, obj) -> str | None:
        """The phone, or the WhatsApp number of a lead without one, as the sheet masks it."""
        field = "phone" if obj.has_contact("phone") else "whatsapp"
        return contacts.mask(field, contacts.unseal(obj, field))

    def get_has_whatsapp(self, obj) -> bool:
        return obj.has_contact("whatsapp")

    class Meta(ProspectSerializer.Meta):
        fields = [*ProspectSerializer.Meta.fields, "last_action", "never_contacted", "phone_masked", "has_whatsapp"]
        read_only_fields = fields


class ProspectDetailSerializer(ProspectSerializer):
    """The sheet: the list's fields, the standing notes, the lost and conversion facts, and each contact MASKED
    (``contacts``: ``{phone, whatsapp, email}``, null when not set). Revealing one is its own audited action."""

    created_by = serializers.UUIDField(source="created_by_id", read_only=True)
    created_by_name = serializers.SerializerMethodField()
    converted_client = serializers.SerializerMethodField()
    converted_client_name = serializers.SerializerMethodField()
    contacts = serializers.SerializerMethodField()

    def get_created_by_name(self, obj) -> str:
        return obj.created_by.name

    def _client(self, obj):
        """The client a converted prospect became, only for a caller who may see clients (``sees_clients`` in the
        context, PR C6): for anyone else the sheet says "converted" without naming or linking the client."""
        if obj.converted_client_id is None or not self.context.get("sees_clients"):
            return None
        return obj.converted_client

    def get_converted_client(self, obj) -> str | None:
        client = self._client(obj)
        return str(client.pk) if client is not None else None

    def get_converted_client_name(self, obj) -> str | None:
        client = self._client(obj)
        return client.name if client is not None else None

    def get_contacts(self, obj) -> dict:
        return {field: contacts.mask(field, contacts.unseal(obj, field)) for field in CONTACT_FIELDS}

    class Meta(ProspectSerializer.Meta):
        fields = [
            *ProspectSerializer.Meta.fields,
            "notes",
            "lost_description",
            "lost_at",
            "created_by",
            "created_by_name",
            "converted_client",
            "converted_client_name",
            "converted_at",
            "contacts",
        ]
        read_only_fields = fields


def _name(user) -> str | None:
    return user.name if user is not None else None


class ActivitySerializer(StrictModelSerializer):
    """One timeline row (§2.3). ``body`` is plain text: the screens show it as text, never as markup. The queryset
    must ``select_related("author", "assignee", "previous_assignee")``."""

    author = serializers.UUIDField(source="author_id", read_only=True, allow_null=True)
    author_name = serializers.SerializerMethodField()
    assignee = serializers.UUIDField(source="assignee_id", read_only=True, allow_null=True)
    assignee_name = serializers.SerializerMethodField()
    previous_assignee = serializers.UUIDField(source="previous_assignee_id", read_only=True, allow_null=True)
    previous_assignee_name = serializers.SerializerMethodField()

    def get_author_name(self, obj) -> str | None:
        return _name(obj.author)

    def get_assignee_name(self, obj) -> str | None:
        return _name(obj.assignee)

    def get_previous_assignee_name(self, obj) -> str | None:
        return _name(obj.previous_assignee)

    class Meta:
        model = ProspectActivity
        fields = [
            "id",
            "kind",
            "outcome",
            "occurred_at",
            "duration_minutes",
            "body",
            "author",
            "author_name",
            "from_stage",
            "to_stage",
            "assignee",
            "assignee_name",
            "previous_assignee",
            "previous_assignee_name",
            "created_at",
        ]
        read_only_fields = fields


class FeedSerializer(StrictModelSerializer):
    """One action in the feed of all leads. The queryset must ``select_related("author", "prospect")``. The lead's name
    and stage, never a contact: ``body`` is plain text without those typed into it (``contacts.hide_in_text``)."""

    body = serializers.SerializerMethodField()
    author = serializers.UUIDField(source="author_id", read_only=True, allow_null=True)
    author_name = serializers.SerializerMethodField()
    prospect = serializers.SerializerMethodField()

    def get_author_name(self, obj) -> str | None:
        return _name(obj.author)

    def get_body(self, obj) -> str:
        return contacts.hide_in_text(obj.body)

    def get_prospect(self, obj) -> dict:
        lead = obj.prospect
        return {"id": str(lead.pk), "name": lead.name, "brand_name": lead.brand_name, "stage": lead.stage_id}

    class Meta:
        model = ProspectActivity
        fields = [
            "id", "kind", "outcome", "occurred_at", "duration_minutes", "body", "author", "author_name", "prospect",
            "from_stage", "to_stage",
        ]  # fmt: skip
        read_only_fields = fields


class FollowUpSerializer(StrictModelSerializer):
    """A follow-up with its derived ``status`` (now, Cairo time). The queryset must ``select_related("prospect",
    "assignee")``. No contact data: the prospect's name only, as in the list."""

    prospect = serializers.UUIDField(source="prospect_id", read_only=True)
    prospect_name = serializers.SerializerMethodField()
    assignee = serializers.UUIDField(source="assignee_id", read_only=True)
    assignee_name = serializers.SerializerMethodField()
    # whose lead it is: at scope 'own' the services let only that person complete, move or cancel the follow-up
    prospect_assignee = serializers.UUIDField(source="prospect.assignee_id", read_only=True, allow_null=True)
    created_by = serializers.UUIDField(source="created_by_id", read_only=True)
    done_by = serializers.UUIDField(source="done_by_id", read_only=True, allow_null=True)
    done_activity = serializers.UUIDField(source="done_activity_id", read_only=True, allow_null=True)
    cancelled_by = serializers.UUIDField(source="cancelled_by_id", read_only=True, allow_null=True)
    status = serializers.SerializerMethodField()

    def get_prospect_name(self, obj) -> str:
        return obj.prospect.name

    def get_assignee_name(self, obj) -> str:
        return obj.assignee.name

    def get_status(self, obj) -> str:
        return followup_status(obj, self.context.get("now"))

    class Meta:
        model = FollowUp
        fields = [
            "id",
            "prospect",
            "prospect_name",
            "kind",
            "title",
            "due_on",
            "due_time",
            "status",
            "assignee",
            "assignee_name",
            "prospect_assignee",
            "created_by",
            "created_at",
            "done_at",
            "done_by",
            "done_activity",
            "cancelled_at",
            "cancelled_by",
            "version",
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
    # both or neither (the service, which knows what an edit leaves as it is); null or "" clears
    estimate_minor = serializers.IntegerField(min_value=0, max_value=ESTIMATE_MAX, required=False, allow_null=True)
    estimate_currency = serializers.RegexField(CURRENCY, required=False, allow_null=True, allow_blank=True)
    package = serializers.UUIDField(required=False, allow_null=True)
    priority = serializers.ChoiceField(choices=Priority.choices, required=False)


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


class BulkStageSerializer(ClosedSerializer):
    stage = serializers.SlugField(max_length=40)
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


class AssigneeSerializer(serializers.Serializer):
    """A person a prospect can be assigned to (holds ``crm.view``): id and name only, never an email."""

    id = serializers.UUIDField(read_only=True)
    name = serializers.CharField(read_only=True)


class RevealSerializer(ClosedSerializer):
    field = serializers.ChoiceField(choices=CONTACT_FIELDS)


class FollowUpFields(ClosedNested):
    """A new follow-up: on its own (``POST .../follow-ups/``) or as an activity's ``next_follow_up``. ``assignee``
    left out: the prospect's assignee."""

    kind = serializers.ChoiceField(choices=FollowUp.Kind.choices)
    title = serializers.CharField(max_length=200)
    due_on = serializers.DateField()
    due_time = serializers.TimeField(required=False, allow_null=True)
    assignee = serializers.UUIDField(required=False, allow_null=True)


class FollowUpCreateSerializer(FollowUpFields, ClosedSerializer):
    pass


class CompletesSerializer(ClosedNested):
    id = serializers.UUIDField()
    version = _version()


class LostWithSerializer(ClosedNested):
    reason = serializers.SlugField(max_length=40)
    description = serializers.CharField(max_length=500, required=False, allow_blank=True)


class ActivityCreateSerializer(ClosedSerializer):
    """What a person did (§2.3), and optionally, in the same request: ``stage`` (with the prospect's ``version``),
    ``completes`` (an open follow-up of the prospect, with its ``version``) and ``next_follow_up``; or ``lost`` (with
    the ``version``) instead of a stage and a next step."""

    kind = serializers.ChoiceField(choices=PEOPLE_KINDS)
    outcome = serializers.ChoiceField(
        choices=sorted({o for outcomes in OUTCOMES.values() for o in outcomes}), required=False, allow_blank=True
    )
    occurred_at = serializers.DateTimeField(required=False)
    duration_minutes = serializers.IntegerField(min_value=1, max_value=1440, required=False, allow_null=True)
    body = serializers.CharField(max_length=BODY_MAX, required=False, allow_blank=True)
    stage = serializers.SlugField(max_length=40, required=False)
    version = _version()
    completes = CompletesSerializer(required=False)
    next_follow_up = FollowUpFields(required=False)
    lost = LostWithSerializer(required=False)


class NoteSerializer(ClosedSerializer):
    body = serializers.CharField(max_length=BODY_MAX)


class RescheduleSerializer(ClosedSerializer):
    due_on = serializers.DateField()
    due_time = serializers.TimeField(required=False, allow_null=True, default=None)
    version = _version()


# --- the pipeline's settings (PR C7) ---------------------------------------------------------------------------------
# Closed inputs: a name (the service trims it and checks its length and that it is unique), a colour from the closed
# list (a stage), whether a description is required (a lost reason), the active flag, and the version an edit names.
# No slug (the server makes it), no kind, no order (the reorder has its own request), no is_system.

PIPELINE_ORDER_MAX = 100


class StrictBoolean(serializers.BooleanField):
    """A JSON true or false only (DRF's BooleanField also takes "yes", 1 and "true")."""

    def to_internal_value(self, data):
        if type(data) is not bool:
            self.fail("invalid", input=data)
        return data


def _pipeline_name():
    return serializers.CharField(max_length=200, trim_whitespace=True)  # the service enforces 60 or 80


class StageCreateSerializer(ClosedSerializer):
    name = _pipeline_name()
    color = serializers.ChoiceField(choices=Color.choices, default=Color.NEUTRAL)


class StageUpdateSerializer(ClosedSerializer):
    name = _pipeline_name()
    color = serializers.ChoiceField(choices=Color.choices)
    is_active = StrictBoolean()
    version = _version()


class LostReasonCreateSerializer(ClosedSerializer):
    name = _pipeline_name()
    requires_description = StrictBoolean(default=False)


class LostReasonUpdateSerializer(ClosedSerializer):
    name = _pipeline_name()
    requires_description = StrictBoolean()
    is_active = StrictBoolean()
    version = _version()


class SourceCreateSerializer(ClosedSerializer):
    name = _pipeline_name()


class SourceUpdateSerializer(ClosedSerializer):
    name = _pipeline_name()
    is_active = StrictBoolean()
    version = _version()


class OrderItemSerializer(ClosedNested):
    id = serializers.UUIDField()
    version = _version()


class OrderSerializer(ClosedSerializer):
    """The full new order of a list, each row with its version."""

    items = OrderItemSerializer(many=True, allow_empty=False, max_length=PIPELINE_ORDER_MAX)


# --- the conversion to a client (PR C6) -------------------------------------------------------------------------------


def _client_slug(value: str) -> str:
    """Fleet's own slug rules, read through fleet's model and services (crm imports no other fleet module): the slug
    field's validators (lower-case letters, digits, single hyphens) and fleet's reserved registry account names. Fleet's
    service checks them again, and a taken slug is its 409 ``slug_taken``."""
    try:
        Client._meta.get_field("slug").run_validators(value)
    except DjangoValidationError as exc:
        raise serializers.ValidationError(exc.messages) from None
    if value in fleet_services.RESERVED_SLUGS:
        raise serializers.ValidationError("This name is reserved for a service account.")
    return value


class ConvertSerializer(ClosedSerializer):
    """The conversion (§3): the new client's slug (lower-case letters, digits and single hyphens, never a reserved
    registry account name) and name, whether to copy the contact (default yes), and the prospect's version."""

    slug = serializers.CharField(max_length=63, validators=[_client_slug])
    name = serializers.CharField(max_length=200)
    copy_contact = StrictBoolean(required=False, default=True)
    version = _version()
