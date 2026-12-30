"""Inputs of the finance API (PR F1). Closed: an unknown field, at any level, answers 400. Amounts are whole numbers of
minor units and rates whole basis points, given as JSON integers: a string, a boolean or any number with a decimal
point is refused, never rounded. No field has a default value:
what is not given is stored as not set (null)."""

from __future__ import annotations

from rest_framework import serializers

from .commission import TO_CONFIRM
from .models import (
    COMPANY_NAME_MAX,
    CURRENCY,
    INVOICE_FOOTER_MAX,
    MAX_BASIS_POINTS,
    MAX_DAYS_SETTING,
    NOTE_MAX,
    REASON_MAX,
    REFERENCE_MAX,
    CommissionTerms,
    ContractVersion,
    CorrectionClosing,
    FinanceSettings,
    Invoice,
    Payment,
    Service,
)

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
    bands = serializers.ListField(child=serializers.DictField(), required=False, allow_null=True)
    minimum_minor = _minor(required=False, allow_null=True)
    cap_minor = _minor(required=False, allow_null=True)
    per_order_minor = _minor(required=False, allow_null=True)  # only for per_order (the service checks)
    base = serializers.ChoiceField(CommissionTerms.Base.choices)
    currency = _currency()


class VersionInput(Closed):
    starts_on = serializers.DateField()
    plan = serializers.CharField(max_length=100)
    package = serializers.UUIDField(required=False, allow_null=True)
    base_fee_minor = _minor(required=False, allow_null=True)
    upfront_minor = _minor(required=False, allow_null=True)
    currency = _currency()
    billing_period = serializers.ChoiceField(ContractVersion.BillingPeriod.choices)
    signed_on = serializers.DateField(required=False, allow_null=True)


class StrictBoolean(serializers.BooleanField):
    """A JSON true or false only (DRF's BooleanField also takes "yes", 1 and "true")."""

    def to_internal_value(self, data):
        if type(data) is not bool:
            self.fail("invalid", input=data)
        return data


class CreateContractSerializer(Closed):
    client = serializers.UUIDField()
    number = serializers.CharField(max_length=40)
    first_version = VersionInput()
    commission_terms = TermsInput(required=False, allow_null=True)
    # copy the Settings' default commission terms (design/finance.md §11.1); an explicit commission_terms overrides
    commission_from_settings = StrictBoolean(required=False)


class AddVersionSerializer(VersionInput):
    version = _version()
    commission_terms = TermsInput(required=False, allow_null=True)
    commission_from_settings = StrictBoolean(required=False)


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


class RecordPaymentSerializer(Closed):
    kind = serializers.ChoiceField([Payment.Kind.PAYMENT, Payment.Kind.REFUND])
    method = serializers.ChoiceField(Payment.Method.choices)
    # optional until the payment form has the field; without it the row is "not classified"
    purpose = serializers.ChoiceField(Payment.Purpose.choices, required=False, allow_null=True)
    # optional; without it the purpose decides, or it stays "not said" (finance.payment_service)
    service = serializers.ChoiceField(Service.choices, required=False, allow_null=True)
    amount_minor = WholeNumber(min_value=1, max_value=MAX_MINOR)
    currency = _currency()
    # a decimal string (the service: finance.payment_fx): EGP for one unit; the service
    # requires it for another currency (``fx_rate_required``) and refuses it for EGP
    fx_rate = serializers.JSONField(required=False, allow_null=True)
    received_on = serializers.DateField()
    reference = serializers.CharField(max_length=REFERENCE_MAX, required=False, allow_null=True, allow_blank=True)
    note = serializers.CharField(max_length=NOTE_MAX, required=False, allow_blank=True)
    confirm_duplicate = StrictBoolean(required=False)
    duplicate_reason = serializers.ChoiceField(Payment.DuplicateReason.choices, required=False, allow_null=True)
    # "mark paid": the invoice this payment pays, with its whole amount or ``allocate_minor`` of it (a payment only)
    invoice = serializers.UUIDField(required=False, allow_null=True)
    allocate_minor = WholeNumber(min_value=1, max_value=MAX_MINOR, required=False, allow_null=True)


class AllocatePaymentSerializer(Closed):
    invoice = serializers.UUIDField()
    amount_minor = WholeNumber(min_value=1, max_value=MAX_MINOR)


class CancelAllocationSerializer(Closed):
    reason = serializers.CharField(max_length=NOTE_MAX)


class ReversePaymentSerializer(Closed):
    reason = serializers.CharField(max_length=NOTE_MAX)


class WithdrawReceiptSerializer(Closed):
    reason = serializers.CharField(max_length=NOTE_MAX, allow_blank=True)  # blank: 400 ``reason_required``


class PaymentServiceSerializer(Closed):
    """``service``: null takes the tag back. ``version``: the payment's ``service_version`` (missing: 428)."""

    service = serializers.ChoiceField(Service.choices, allow_null=True)
    version = WholeNumber(min_value=0, required=False)


class PaymentPurposeSerializer(Closed):
    """``purpose``: null takes the tag back. ``version``: the payment's ``purpose_version`` (missing: 428)."""

    purpose = serializers.ChoiceField(Payment.Purpose.choices, allow_null=True)
    version = WholeNumber(min_value=0, required=False)


# --- Settings and invoices (PR F5a) ----------------------------------------------------------------------------------


def _days():
    return WholeNumber(min_value=1, max_value=MAX_DAYS_SETTING, required=False)


class DefaultTermsInput(Closed):
    """The Settings' default commission terms: a model, and any of its numbers (what is not given stays not set)."""

    model = serializers.ChoiceField(CommissionTerms.Model.choices)
    rate_bp = WholeNumber(min_value=0, max_value=MAX_BASIS_POINTS, required=False, allow_null=True)
    minimum_minor = _minor(required=False, allow_null=True)
    bands = serializers.ListField(child=serializers.DictField(), required=False, allow_null=True)
    currency = _currency(required=False, allow_null=True)


class SettingsInput(Closed):
    version = _version()
    commission_terms = DefaultTermsInput(required=False, allow_null=True)
    student_count_source = serializers.ChoiceField(FinanceSettings.CountSource.choices, required=False, allow_null=True)
    payment_terms_days = _days()
    overdue_proposal_days = _days()
    company_name = serializers.CharField(
        max_length=COMPANY_NAME_MAX, required=False, allow_blank=True, trim_whitespace=False
    )
    invoice_footer = serializers.CharField(
        max_length=INVOICE_FOOTER_MAX, required=False, allow_blank=True, trim_whitespace=False
    )


class BuildDraftSerializer(Closed):
    client = serializers.UUIDField()
    period = serializers.RegexField(r"^\d{4}-(0[1-9]|1[0-2])$")


class InvoiceVersionSerializer(Closed):
    version = _version()


class ReasonCodes(serializers.ListField):
    """A list of the reasons ``commission.TO_CONFIRM``, or one of them as a plain string."""

    child = serializers.ChoiceField(sorted(TO_CONFIRM))

    def to_internal_value(self, data):
        return super().to_internal_value([data] if isinstance(data, str) else data)


class IssueSerializer(InvoiceVersionSerializer):
    # issue without revenue share that the draft says is missing: every reason it gives, one code or a list of them
    confirm_missing_commission = ReasonCodes(required=False, allow_null=True)


class AdjustSerializer(InvoiceVersionSerializer):
    amount_minor = WholeNumber(min_value=-MAX_MINOR, max_value=MAX_MINOR)  # signed; zero is refused by the service
    reason = serializers.CharField(max_length=REASON_MAX)
    service = serializers.ChoiceField(Service.choices, required=False)  # lms when not given


class VoidSerializer(InvoiceVersionSerializer):
    reason = serializers.CharField(max_length=REASON_MAX)
    reason_code = serializers.ChoiceField(Invoice.VoidReason.choices)


class CreditSerializer(InvoiceVersionSerializer):
    amount_minor = WholeNumber(min_value=1, max_value=MAX_MINOR)
    reason = serializers.CharField(max_length=REASON_MAX)
    # asked only while the invoice has an open order credit (409 order_credit_open without it)
    for_reversed_orders = StrictBoolean(required=False, allow_null=True)


class CloseCorrectionSerializer(InvoiceVersionSerializer):
    """What a person decides on an issued invoice's correction (``finance.corrections``). ``version``: the correction's,
    not the invoice's (missing: 428; stale: 409). Which fields go together is the service's check."""

    outcome = serializers.ChoiceField(CorrectionClosing.Outcome.choices)
    credit_note = serializers.UUIDField(required=False, allow_null=True)
    adjustment = serializers.UUIDField(required=False, allow_null=True)
    reason = serializers.CharField(max_length=REASON_MAX, required=False, allow_blank=True, allow_null=True)


class ReverseChargeSerializer(Closed):
    reason = serializers.CharField(max_length=REASON_MAX)


class ResolveConflictSerializer(Closed):
    """FQ12: ``choice`` is ``"kept"`` (the report already held) or one open candidate's id; ``version`` the conflict's
    version the person decided on (missing: 428; stale: 409)."""

    choice = serializers.CharField(max_length=36)
    version = _version()


class DismissProposalSerializer(Closed):
    """PR F6: an Owner sets a suspension proposal aside. ``reason``: required (the service refuses an empty one,
    ``reason_required``); ``version``: the proposal alert's version (missing: 428; stale: 409)."""

    reason = serializers.CharField(max_length=REASON_MAX, required=False, allow_blank=True)
    version = _version()


class SendSerializer(Closed):
    """PR F9: email an issued invoice, or one of its credit notes (``credit_note``), to one of the client's contacts
    (``contact``: its id; the address is never sent by the browser)."""

    contact = serializers.UUIDField()
    credit_note = serializers.UUIDField(required=False, allow_null=True)


class StrictString(serializers.CharField):
    """A JSON string only (DRF's CharField also takes 48.125 and turns it into "48.125")."""

    def to_internal_value(self, data):
        if not isinstance(data, str):
            self.fail("invalid")
        return super().to_internal_value(data)


class FxRateInput(Closed):
    """A month's rate (PR F8). The rate is a decimal STRING (never a JSON number, so never a float); the service checks
    its digits. ``replaces``: the id of the newest rate of the month and pair, or null when there is none (missing:
    428 ``version_required``)."""

    month = serializers.RegexField(r"^\d{4}-(0[1-9]|1[0-2])$", max_length=7)
    from_currency = _currency()
    to_currency = _currency()
    rate = StrictString(max_length=32, trim_whitespace=True)
    source_note = serializers.CharField(max_length=100, required=False, allow_blank=True)
    replaces = serializers.UUIDField(required=False, allow_null=True)
