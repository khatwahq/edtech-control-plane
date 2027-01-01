"""Inputs of the video billing API. Closed: an unknown field answers 400. Numbers are JSON whole numbers: a string, a
boolean or any number with a decimal point is refused, never rounded. ``version`` is checked by the service (428)."""

from __future__ import annotations

from rest_framework import serializers

from .models import NOTE_MAX, PRICED_ITEMS, NoMarginReason, VideoPlan

# typing guards, not business rules; every one is below 2^53, so a browser reads the number exactly
MAX_PRICE_MICRO = 1_000_000_000_000  # a million dollars
MAX_BYTES = 1_000_000_000_000_000  # 10^15
MAX_MARKUP_BP = 100_000  # ten times the cost on top of it
MAX_GPU_MINUTES = 10_000_000

DEFAULT_MODE = VideoPlan.Mode.PRICE_LIST  # a plan asked for without a mode; a client nobody gave a plan has none

# the fields each mode needs; a field of another mode is refused, never ignored
MODE_FIELDS = {
    VideoPlan.Mode.PRICE_LIST: (),
    VideoPlan.Mode.PASS_THROUGH: (),
    VideoPlan.Mode.MARKUP: ("markup_bp",),
    VideoPlan.Mode.PACKAGE: ("package_price_micro", "storage_limit_bytes", "delivery_limit_bytes"),
}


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


def _version():
    return WholeNumber(min_value=0, required=False)


def _price():
    return WholeNumber(min_value=0, max_value=MAX_PRICE_MICRO)


class _WithReason(Closed):
    """Why there is no margin. Null, or left out: not given. The service says when it is needed."""

    reason = serializers.ChoiceField(choices=NoMarginReason.values, required=False, allow_null=True)
    note = serializers.CharField(max_length=NOTE_MAX, required=False, allow_null=True, allow_blank=True)

    def validate(self, attrs):
        return {**attrs, "reason": attrs.get("reason") or "", "note": attrs.get("note") or ""}


class LibrarySerializer(Closed):
    version = _version()
    library_id = serializers.UUIDField()


class VersionSerializer(Closed):
    version = _version()


class LibraryKeySerializer(VersionSerializer):
    # its form is checked by the service, whose words are fixed: no error here repeats it
    library_key = serializers.CharField(required=False, allow_blank=False, max_length=512)


class ExtraUsageSerializer(Closed):
    version = _version()
    gpu_minutes = WholeNumber(min_value=0, max_value=MAX_GPU_MINUTES)


class PlanSerializer(_WithReason):
    version = _version()
    mode = serializers.ChoiceField(choices=VideoPlan.Mode.values, default=DEFAULT_MODE)
    markup_bp = WholeNumber(min_value=1, max_value=MAX_MARKUP_BP, required=False, allow_null=True)
    package_price_micro = WholeNumber(min_value=0, max_value=MAX_PRICE_MICRO, required=False, allow_null=True)
    storage_limit_bytes = WholeNumber(min_value=1, max_value=MAX_BYTES, required=False, allow_null=True)
    delivery_limit_bytes = WholeNumber(min_value=1, max_value=MAX_BYTES, required=False, allow_null=True)
    drm_tier = serializers.ChoiceField(choices=VideoPlan.DrmTier.values)
    gpu_allowed = YesNo()
    starts_on = serializers.DateField()

    def validate(self, attrs):
        needed = MODE_FIELDS[attrs["mode"]]
        errors = {}
        for name in (name for names in MODE_FIELDS.values() for name in names):
            given = attrs.get(name) is not None
            if given and name not in needed:
                errors[name] = ["This plan does not use it."]
            elif not given and name in needed:
                errors[name] = ["This plan needs it."]
        if errors:
            raise serializers.ValidationError(errors)
        return super().validate(attrs)


class RateSerializer(Closed):
    version = _version()
    storage_gb_month_micro = _price()
    delivery_gb_basic_micro = _price()
    delivery_gb_enterprise_micro = _price()
    gpu_hour_micro = _price()
    account_minimum_month_micro = _price()
    free_gpu_minutes_month = WholeNumber(min_value=0, max_value=MAX_GPU_MINUTES)
    starts_on = serializers.DateField()


class PriceSerializer(_WithReason):
    version = _version()
    no_margin_items = serializers.MultipleChoiceField(choices=PRICED_ITEMS, required=False, allow_null=True)
    storage_gb_month_micro = _price()
    delivery_gb_basic_micro = _price()
    delivery_gb_enterprise_micro = _price()
    gpu_hour_micro = _price()
    starts_on = serializers.DateField()

    def validate(self, attrs):
        named = attrs.get("no_margin_items") or ()
        return {**super().validate(attrs), "no_margin_items": [name for name in PRICED_ITEMS if name in named]}
