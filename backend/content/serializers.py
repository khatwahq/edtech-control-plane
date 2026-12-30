"""Inputs of the content API. Closed: an unknown field answers 400. What is inside the parts is checked by
``content.checks``; ``version`` by the service (428)."""

from __future__ import annotations

from rest_framework import serializers

from .payload import PARTS


class Part(serializers.Field):
    default_error_messages = {"invalid": "Send an object."}

    def to_internal_value(self, data):
        if not isinstance(data, dict):
            self.fail("invalid")
        return data

    def to_representation(self, value):
        return value


class WholeNumber(serializers.IntegerField):
    def to_internal_value(self, data):
        if type(data) is not int:
            self.fail("invalid")
        return super().to_internal_value(data)


class DraftSerializer(serializers.Serializer):
    """The parts that change. A null inside a part takes a value away; ``landing: null`` is the built-in page."""

    version = WholeNumber(min_value=0, max_value=2**31 - 1, required=False)
    strings = Part(required=False)
    contacts = Part(required=False)
    page = Part(required=False)
    landing = Part(required=False, allow_null=True)
    assets = Part(required=False)

    def to_internal_value(self, data):
        if isinstance(data, dict) and set(data) - set(self.fields):
            raise serializers.ValidationError({"non_field_errors": ["Unknown field."]})
        return super().to_internal_value(data)

    def validate(self, attrs):
        if not set(attrs) & set(PARTS):
            raise serializers.ValidationError("Send at least one part of the content.")
        return attrs
