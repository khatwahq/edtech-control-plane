"""Inputs of the finance API (PR F1). Closed: an unknown field, at any level, answers 400. Amounts are whole numbers of
minor units and rates whole basis points, given as JSON integers: a string, a boolean or any number with a decimal
point is refused, never rounded. No field has a default value:
what is not given is stored as not set (null)."""

from __future__ import annotations

from rest_framework import serializers

from .models import CURRENCY, MAX_BASIS_POINTS, NOTE_MAX, REFERENCE_MAX, CommissionTerms, ContractVersion, Payment

MAX_MINOR = 10**13  # an amount's upper bound in minor units (design/finance.md §2.2)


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


def _minor(**kwargs):
    return WholeNumber(min_value=0, max_value=MAX_MINOR, **kwargs)


def _currency(**kwargs):
    return serializers.RegexField(CURRENCY, max_length=3, **kwargs)


def _version():
    return serializers.IntegerField(min_value=1, required=False)  # missing: 428 version_required (the service)


class TermsInput(Closed):
    model = serializers.ChoiceField(CommissionTerms.Model.choices)
    rate_bp = WholeNumber(min_value=0, max_value=MAX_BASIS_POINTS, required=False, allow_null=True)
    tiers = serializers.ListField(child=serializers.DictField(), required=False, allow_null=True)
    minimum_minor = _minor(required=False, allow_null=True)
    cap_minor = _minor(required=False, allow_null=True)
    base = serializers.ChoiceField(CommissionTerms.Base.choices)
    currency = _currency()


class VersionInput(Closed):
    starts_on = serializers.DateField()
    plan = serializers.CharField(max_length=100)
    package = serializers.UUIDField(required=False, allow_null=True)
    base_fee_minor = _minor(required=False, allow_null=True)
    currency = _currency()
    billing_period = serializers.ChoiceField(ContractVersion.BillingPeriod.choices)
    signed_on = serializers.DateField(required=False, allow_null=True)


class CreateContractSerializer(Closed):
    client = serializers.UUIDField()
    number = serializers.CharField(max_length=40)
    first_version = VersionInput()
    commission_terms = TermsInput(required=False, allow_null=True)


class AddVersionSerializer(VersionInput):
    version = _version()
    commission_terms = TermsInput(required=False, allow_null=True)


class EndContractSerializer(Closed):
    version = _version()
    ends_on = serializers.DateField()
    reason = serializers.CharField(max_length=500)


class KeyChangeSerializer(Closed):
    version = _version()


class TrustKeySerializer(KeyChangeSerializer):
    # the fingerprint the platform's installer printed on the server, as the person read it (design/finance.md §2.3)
    fingerprint = serializers.CharField(max_length=71)


# --- payments (PR F4) ------------------------------------------------------------------------------------------------


class StrictBoolean(serializers.BooleanField):
    """A JSON true or false only (DRF's BooleanField also takes "yes", 1 and "true")."""

    def to_internal_value(self, data):
        if type(data) is not bool:
            self.fail("invalid", input=data)
        return data


class RecordPaymentSerializer(Closed):
    kind = serializers.ChoiceField([Payment.Kind.PAYMENT, Payment.Kind.REFUND])
    method = serializers.ChoiceField(Payment.Method.choices)
    amount_minor = WholeNumber(min_value=1, max_value=MAX_MINOR)
    currency = _currency()
    received_on = serializers.DateField()
    reference = serializers.CharField(max_length=REFERENCE_MAX, required=False, allow_null=True, allow_blank=True)
    note = serializers.CharField(max_length=NOTE_MAX, required=False, allow_blank=True)
    confirm_duplicate = StrictBoolean(required=False)
    duplicate_reason = serializers.ChoiceField(Payment.DuplicateReason.choices, required=False, allow_null=True)


class ReversePaymentSerializer(Closed):
    reason = serializers.CharField(max_length=NOTE_MAX)


class ResolveConflictSerializer(Closed):
    """FQ12: ``choice`` is ``"kept"`` (the report already held) or one open candidate's id; ``version`` the conflict's
    version the person decided on (missing: 428; stale: 409)."""

    choice = serializers.CharField(max_length=36)
    version = _version()
