"""Inputs of the AI Speaking Reviewer API. Closed: an unknown field answers 400. Minutes are JSON whole numbers: a
string, a boolean or any number with a decimal point is refused, never rounded."""

from __future__ import annotations

from rest_framework import serializers

MAX_MINUTES = 10_000_000  # the service's own bound
LABEL_MAX = 100


class Closed(serializers.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, dict):
            unknown = sorted(set(data) - set(self.fields))
            if unknown:
                raise serializers.ValidationError({key: ["Unknown field."] for key in unknown})
        return super().to_internal_value(data)


class WholeNumber(serializers.IntegerField):
    def to_internal_value(self, data):
        if type(data) is not int:
            self.fail("invalid")
        return super().to_internal_value(data)


def _minutes():
    return WholeNumber(min_value=1, max_value=MAX_MINUTES, required=False)


def _cycle_day():
    return WholeNumber(min_value=1, max_value=31, required=False)


class LinkSerializer(Closed):
    """What is not given is the service's default."""

    pool_minutes = _minutes()
    default_student_minutes = _minutes()
    cycle_day = _cycle_day()


class UpdateSerializer(Closed):
    pool_minutes = _minutes()
    default_student_minutes = _minutes()
    cycle_day = _cycle_day()
    status = serializers.ChoiceField(choices=("active", "suspended"), required=False)


class KeySerializer(Closed):
    label = serializers.CharField(max_length=LABEL_MAX, required=False, allow_blank=True, default="")


class EmptySerializer(Closed):
    pass
