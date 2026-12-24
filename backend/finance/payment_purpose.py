"""What a payment is for (``upfront``, ``revenue_share``, ``other``), as it counts now, design/finance.md §1.3. The one
place that holds the rule; every read uses ``with_purpose``, never ``Payment.purpose`` (a test greps for it):

1. the payment's newest ``PaymentPurposeTag``, when it names a purpose: a person classified or corrected the payment
   after it was recorded (``payments.tag_purpose``);
2. else what the row itself says;
3. else nothing: not classified. It is never guessed.

A reversal follows the row it cancels, tags included. A refund names no payment, so it is classified by itself.
"""

from __future__ import annotations

from django.db.models import Case, CharField, F, IntegerField, OuterRef, Subquery, Value, When
from django.db.models.functions import Coalesce, NullIf

from .models import PaymentPurposeTag

TAG, ROW = "tag", "row"


def newest_tag(rows, model, field: str, said: str, version: str):
    """``rows`` (payments) with ``said`` (what the newest ``model`` tag names in ``field``, null when nothing) and
    ``version`` (that tag's number, 0: none). A reversal takes those of the row it cancels."""
    # guard: unscoped-ok: the tags of the payments in ``rows``, which the caller scoped
    tags = model.objects.filter(payment_id=OuterRef("tagged_row")).order_by("-number")
    rows = rows.annotate(tagged_row=Coalesce(F("reverses_id"), F("id")))
    return rows.annotate(
        **{
            said: NullIf(Subquery(tags.values(field)[:1]), Value(""), output_field=CharField()),
            version: Coalesce(Subquery(tags.values("number")[:1]), Value(0), output_field=IntegerField()),
        }
    )


def with_purpose(rows):
    """``rows`` (payments) with ``purpose_now`` ("" when not classified), ``purpose_from`` (``tag``, ``row`` or "") and
    ``purpose_version`` (the number of the newest tag, 0: none), in the database."""
    text = CharField()
    rows = newest_tag(rows, PaymentPurposeTag, "purpose", "purpose_said", "purpose_version")
    return rows.annotate(
        purpose_now=Coalesce(F("purpose_said"), F("purpose"), Value(""), output_field=text),
        purpose_from=Case(
            When(purpose_said__isnull=False, then=Value(TAG)),
            When(purpose__isnull=False, then=Value(ROW)),
            default=Value(""),
            output_field=text,
        ),
    )
