"""Which service a payment is for (``lms``, ``khatwa_ai``, ``vstream``), design/finance.md §1.8. The one place that
holds the rule:

1. the payment's newest ``PaymentServiceTag``, when it names a service;
2. else ``lms`` for the purposes ``upfront`` and ``revenue_share`` (both are the platform contract's);
3. else nothing: not said. It is never guessed, and reports show it apart.

A reversal follows the row it cancels, tags included. A refund names no payment, so it is tagged by itself, as it
states its own purpose.

``finance.payments`` writes the tags: with the payment, and later to correct it (``payments.tag_service``).
"""

from __future__ import annotations

from django.db.models import Case, CharField, F, IntegerField, OuterRef, Q, Subquery, Value, When
from django.db.models.functions import Coalesce, NullIf

from .models import Payment, PaymentServiceTag, Service

LMS_PURPOSES = (Payment.Purpose.UPFRONT, Payment.Purpose.REVENUE_SHARE)
TAG, PURPOSE = "tag", "purpose"


def with_service(rows):
    """``rows`` (payments) with ``service`` ("" when not said), ``service_from`` (``tag``, ``purpose`` or "") and
    ``service_version`` (the number of the newest tag, 0: none), in the database."""
    # guard: unscoped-ok: the tags of the payments in ``rows``, which the caller scoped
    tags = PaymentServiceTag.objects.filter(payment_id=OuterRef("tagged_row")).order_by("-number")
    text = CharField()
    rows = rows.annotate(tagged_row=Coalesce(F("reverses_id"), F("id")))
    rows = rows.annotate(
        said=NullIf(Subquery(tags.values("service")[:1]), Value(""), output_field=text),
        service_version=Coalesce(Subquery(tags.values("number")[:1]), Value(0), output_field=IntegerField()),
    )
    by_purpose = Q(purpose__in=LMS_PURPOSES)
    return rows.annotate(
        service=Coalesce(
            F("said"),
            Case(When(by_purpose, then=Value(Service.LMS.value)), default=Value(""), output_field=text),
            output_field=text,
        ),
        service_from=Case(
            When(said__isnull=False, then=Value(TAG)),
            When(by_purpose, then=Value(PURPOSE)),
            default=Value(""),
            output_field=text,
        ),
    )
