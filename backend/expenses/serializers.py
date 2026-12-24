"""Closed input shapes: an unknown field is a 400, never ignored."""

from __future__ import annotations

from rest_framework import serializers

from .models import LABEL_MAX, NAME_MAX, NOTE_MAX, PURPOSE_MAX, Service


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
    note = _text(NOTE_MAX)
    active = serializers.BooleanField(required=False)
    version = WholeNumber(min_value=1, required=False)
