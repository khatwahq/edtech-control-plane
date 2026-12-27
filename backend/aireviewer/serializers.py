"""Inputs of the AI Speaking Reviewer API. Closed: an unknown field answers 400. Minutes are JSON whole numbers: a
string, a boolean or any number with a decimal point is refused, never rounded."""

from __future__ import annotations

from rest_framework import serializers

MAX_MINUTES = 10_000_000  # the service's own bound
LABEL_MAX = 100
MAX_PRICE_MICRO = 1_000_000_000_000  # a million dollars: a typing guard
MAX_PACKS = 20  # the service's own bound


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


class YesNo(serializers.BooleanField):
    """A JSON boolean: "true", 1 and the like are refused."""

    def to_internal_value(self, data):
        if type(data) is not bool:
            self.fail("invalid", input=data)
        return data


def _minutes():
    return WholeNumber(min_value=1, max_value=MAX_MINUTES, required=False)


def _cycle_day():
    """Every month has the 28th, so the renewal is on the day that was typed. A tenant that already has a later day
    keeps it until someone changes it."""
    return WholeNumber(min_value=1, max_value=28, required=False)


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
    prosody_enabled = YesNo(required=False)


class KeySerializer(Closed):
    label = serializers.CharField(max_length=LABEL_MAX, required=False, allow_blank=True, default="")


class EmptySerializer(Closed):
    pass


def _whole_cents(value: int | None) -> None:
    if value is not None and value % 10_000:
        raise serializers.ValidationError("Must be whole cents (a multiple of 10,000).", "not_whole_cents")


def plan_price(**options):
    """A month's price: whole cents, 0 allowed."""
    return WholeNumber(min_value=0, max_value=MAX_PRICE_MICRO, validators=[_whole_cents], **options)


def pack_price(**options):
    """A pack's price: whole cents, at least one."""
    return WholeNumber(min_value=10_000, max_value=MAX_PRICE_MICRO, validators=[_whole_cents], **options)


class PlanSerializer(Closed):
    """``price_micro`` and ``minutes`` are needed for a custom plan and ignored for the standard one. ``cycle_day`` is
    the renewal day, sent only to change it with the plan: one change on the service, one step-up."""

    kind = serializers.ChoiceField(choices=("standard", "custom"))
    price_micro = plan_price(required=False, allow_null=True)
    minutes = WholeNumber(min_value=1, max_value=MAX_MINUTES, required=False, allow_null=True)
    starts_on = serializers.DateField()
    cycle_day = _cycle_day()

    def validate(self, attrs):
        if attrs["kind"] == "custom":
            missing = [name for name in ("price_micro", "minutes") if attrs.get(name) is None]
            if missing:
                raise serializers.ValidationError({name: ["A custom plan needs this."] for name in missing})
        return attrs


class PackSerializer(Closed):
    id = serializers.CharField(max_length=64, required=False)  # left out for a new pack: the panel names it
    minutes = WholeNumber(min_value=1, max_value=MAX_MINUTES)
    price_micro = pack_price()


class PacksSerializer(Closed):
    version = WholeNumber(min_value=0)
    packs = PackSerializer(many=True, max_length=MAX_PACKS)
