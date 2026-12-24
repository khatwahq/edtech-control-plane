"""Closed input shapes: an unknown field is a 400, never ignored."""

from __future__ import annotations

from rest_framework import serializers

from .models import FULL_SHARE, LABEL_MAX, NAME_MAX, NOTE_MAX, PURPOSE_MAX, Billing, PartnerEntry, Service


class Closed(serializers.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, dict):
            unknown = sorted(set(data) - set(self.fields))
            if unknown:
                raise serializers.ValidationError({key: ["Unknown field."] for key in unknown})
        return super().to_internal_value(data)


class WholeNumber(serializers.IntegerField):
    """A JSON integer only (DRF's IntegerField also takes "12" and 12.0)."""

    def to_internal_value(self, data):
        if type(data) is not int:
            self.fail("invalid")
        return super().to_internal_value(data)


def _text(limit: int):
    return serializers.CharField(max_length=limit, allow_blank=True, required=False)


class CategoryInput(Closed):
    name = serializers.CharField(max_length=NAME_MAX, required=False)
    name_ar = _text(NAME_MAX)
    active = serializers.BooleanField(required=False)
    version = WholeNumber(min_value=1, required=False)  # a change: the version it was made from


class VendorInput(Closed):
    name = serializers.CharField(max_length=NAME_MAX, required=False)
    purpose = _text(PURPOSE_MAX)
    category = serializers.UUIDField(required=False, allow_null=True)
    currency = _text(3)
    paid_from = _text(LABEL_MAX)
    service = serializers.ChoiceField(Service.choices, required=False, allow_blank=True, allow_null=True)
    billing = serializers.ChoiceField(Billing.choices, required=False, allow_blank=True, allow_null=True)
    due_day = WholeNumber(min_value=1, max_value=31, required=False, allow_null=True)
    due_month = WholeNumber(min_value=1, max_value=12, required=False, allow_null=True)
    owner = serializers.UUIDField(required=False, allow_null=True)
    note = _text(NOTE_MAX)
    active = serializers.BooleanField(required=False)
    version = WholeNumber(min_value=1, required=False)


class AllocationLine(Closed):
    client = serializers.UUIDField(required=False, allow_null=True)
    service = serializers.ChoiceField(Service.choices, required=False, allow_blank=True, allow_null=True)
    amount_minor = WholeNumber(min_value=1)


class ExpenseInput(Closed):
    spent_on = serializers.DateField()
    vendor = serializers.UUIDField()
    category = serializers.UUIDField(required=False, allow_null=True)
    amount_minor = WholeNumber(min_value=1)
    currency = serializers.CharField(max_length=3)
    fx_rate = serializers.JSONField(required=False, allow_null=True)  # a decimal string (the service)
    fx_currency = _text(3)
    paid_from = _text(LABEL_MAX)
    recurring = serializers.BooleanField(required=False)
    cycle = _text(7)
    note = _text(NOTE_MAX)
    allocations = AllocationLine(many=True, required=False)


class ReverseInput(Closed):
    reason = serializers.CharField(max_length=NOTE_MAX, allow_blank=True)


class PartnerInput(Closed):
    name = serializers.CharField(max_length=NAME_MAX, required=False)
    active = serializers.BooleanField(required=False)
    version = WholeNumber(min_value=1, required=False)


class ShareLine(Closed):
    partner = serializers.UUIDField()
    share_bps = WholeNumber(min_value=0, max_value=FULL_SHARE)


class SharesInput(Closed):
    starts_on = serializers.DateField()
    shares = ShareLine(many=True, allow_empty=False)
    version = WholeNumber(min_value=0, required=False)  # of the share history, as the read gave it


class PartnerEntryInput(Closed):
    partner = serializers.UUIDField()
    kind = serializers.ChoiceField(PartnerEntry.Kind.choices)
    happened_on = serializers.DateField()
    amount_minor = WholeNumber(min_value=1)
    currency = serializers.CharField(max_length=3)
    note = _text(NOTE_MAX)
