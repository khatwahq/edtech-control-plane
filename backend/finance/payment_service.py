"""Which service a payment is for (``lms``, ``khatwa_ai``, ``vstream``), design/finance.md §1.8. The one place that
holds the rule:

1. the payment's newest ``PaymentServiceTag``, when it names a service;
2. else ``lms`` for the purposes ``upfront`` and ``revenue_share`` (both are the platform contract's), as the
   purpose counts now (``finance.payment_purpose``);
3. else nothing: not said. It is never guessed, and reports show it apart.

A reversal follows the row it cancels, tags included. A refund names no payment, so it is tagged by itself, as it
states its own purpose.

``finance.payments`` writes the tags: with the payment, and later to correct it (``payments.tag_service``).
"""

from __future__ import annotations

from django.db.models import Case, CharField, F, Q, Value, When
from django.db.models.functions import Coalesce

from .models import Payment, PaymentServiceTag, Service
from .payment_purpose import TAG, newest_tag, with_purpose

LMS_PURPOSES = (Payment.Purpose.UPFRONT, Payment.Purpose.REVENUE_SHARE)
PURPOSE = "purpose"


def with_service(rows):
    """``rows`` (payments) with ``service`` ("" when not said), ``service_from`` (``tag``, ``purpose`` or "") and
    ``service_version`` (the number of the newest tag, 0: none), in the database. It brings ``with_purpose``'s too."""
    text = CharField()
    rows = newest_tag(with_purpose(rows), PaymentServiceTag, "service", "service_said", "service_version")
    by_purpose = Q(purpose_now__in=LMS_PURPOSES)
    return rows.annotate(
        service=Coalesce(
            F("service_said"),
            Case(When(by_purpose, then=Value(Service.LMS.value)), default=Value(""), output_field=text),
            output_field=text,
        ),
        service_from=Case(
            When(service_said__isnull=False, then=Value(TAG)),
            When(by_purpose, then=Value(PURPOSE)),
            default=Value(""),
            output_field=text,
        ),
    )
