"""What a payment is for, classified or corrected after it was recorded (design/finance.md §1.3): a newer tag
counts, the payment and its money stay, a reversal follows its row, and nothing reads the row's own purpose directly.
The balance: ``test_hub_money``. Amounts are made up, in ``XXX``."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from django.db import DatabaseError, IntegrityError, connection, transaction

from finance.models import PaymentChangeError, PaymentPurposeTag

from . import test_payments as kit
from .conftest import events, make_client
from .test_payments import MISSING, PURPOSE, _snapshot, client_payments, paid, payment_path, reverse

# the payment tests' fixtures, shared by name
recorder = kit.recorder
viewer = kit.viewer

pytestmark = pytest.mark.django_db


def tag(actor, clock, pk, purpose, version):
    actor.step_up(clock, PURPOSE)
    body = {"purpose": purpose} | ({} if version is None else {"version": version})
    return actor.send("post", payment_path(pk, "purpose"), body)


def said(row: dict) -> tuple:
    return row["purpose"], row["purpose_from"], row["purpose_version"]


def tags() -> list:
    # guard: unscoped-ok: test
    return list(PaymentPurposeTag.objects.order_by("created_at").values_list("number", "purpose"))


@pytest.mark.parametrize("kind", ["payment", "refund"])
@pytest.mark.parametrize(("own", "source"), [(None, None), ("other", "row")])
def test_a_tag_classifies_corrects_and_is_taken_back(recorder, viewer, clock, kind, own, source):
    row = paid(recorder, clock, make_client(), kind=kind, purpose=own)
    assert said(row) == (own, source, 0)
    before = _snapshot()

    classified = tag(recorder, clock, row["id"], "upfront", 0)
    assert classified.status_code == 200 and said(classified.json()) == ("upfront", "tag", 1)
    assert classified.json()["service"] == "lms"
    assert said(tag(recorder, clock, row["id"], "revenue_share", 1).json()) == ("revenue_share", "tag", 2)
    assert said(tag(recorder, clock, row["id"], None, 2).json()) == (own, source, 3)

    assert _snapshot() == before and tags() == [(1, "upfront"), (2, "revenue_share"), (3, "")]
    (listed,) = viewer.get(client_payments(row["client"]["id"])).json()["results"]
    assert said(listed) == (own, source, 3)
    assert [e.details for e in events("finance.payment_purpose_tagged")] == [
        {"payment_id": row["id"], "client_id": row["client"]["id"], "purpose": now, "previous_purpose": was,
         "version": number}
        for number, now, was in ((1, "upfront", None), (2, "revenue_share", "upfront"), (3, None, "revenue_share"))
    ]  # fmt: skip


def test_a_correction_names_a_known_purpose_and_the_version_it_saw(recorder, clock):
    row = paid(recorder, clock, make_client())

    for wrong in ("base_fee", ""):
        assert tag(recorder, clock, row["id"], wrong, 0).status_code == 400
    assert tag(recorder, clock, row["id"], "upfront", None).status_code == 428
    assert tag(recorder, clock, row["id"], "upfront", 0).status_code == 200
    stale = tag(recorder, clock, row["id"], "other", 0)
    assert (stale.status_code, stale.json()["code"], stale.json()["version"]) == (409, "stale_version", 1)
    same = tag(recorder, clock, row["id"], "upfront", 1)
    assert (same.status_code, same.json()["code"]) == (409, "purpose_unchanged")
    assert tags() == [(1, "upfront")]


def test_a_reversal_follows_its_payment(recorder, clock):
    row = paid(recorder, clock, make_client())
    tag(recorder, clock, row["id"], "upfront", 0)
    reversal = reverse(recorder, clock, row["id"]).json()  # the database still sees the two rows agree
    assert said(reversal) == ("upfront", "tag", 1)

    refused = tag(recorder, clock, reversal["id"], "other", 1)
    assert (refused.status_code, refused.json()["code"]) == (409, "cannot_tag_reversal")
    assert tag(recorder, clock, row["id"], "other", 1).status_code == 200
    assert said(recorder.get(payment_path(reversal["id"])).json()) == ("other", "tag", 2)


def test_who_may_classify(recorder, viewer, clock):
    row = paid(recorder, clock, make_client())
    for pk, body in ((row["id"], {"purpose": "other", "version": 0}), (row["id"], {"x": 1}), (MISSING, {"x": 1})):
        viewer.step_up(clock, PURPOSE)
        assert viewer.send("post", payment_path(pk, "purpose"), body).status_code == 403
    assert [e.outcome for e in events("finance.payment_purpose_tagged")] == ["refused"] * 3

    assert tag(recorder, clock, MISSING, "other", 0).status_code == 404
    paid(recorder, clock, make_client())  # spends the step-up left over
    refused = recorder.send("post", payment_path(row["id"], "purpose"), {"purpose": "other", "version": 0})
    assert (refused.status_code, refused.json()["code"]) == (403, "step_up_required")
    assert tags() == []


def test_nothing_changes_or_deletes_a_tag(recorder, clock):
    row = paid(recorder, clock, make_client())
    tag(recorder, clock, row["id"], "upfront", 0)
    held = PaymentPurposeTag.objects.get()  # guard: unscoped-ok: test
    rows = PaymentPurposeTag.objects.all()  # guard: unscoped-ok: test
    for attempt in (held.save, held.delete, rows.delete, lambda: rows.update(purpose="other")):
        with pytest.raises(PaymentChangeError):
            attempt()
    for sql in (
        "UPDATE finance_paymentpurposetag SET purpose = 'other'",
        "DELETE FROM finance_paymentpurposetag",
        "TRUNCATE finance_paymentpurposetag",
    ):
        with pytest.raises(DatabaseError, match="immutable"), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
            cursor.execute(sql)
    assert tags() == [(1, "upfront")]


def test_the_database_refuses_a_tag_on_a_reversal_or_out_of_turn(recorder, clock):
    row = paid(recorder, clock, make_client())
    reversal = reverse(recorder, clock, row["id"]).json()
    for pk, number in ((reversal["id"], 1), (row["id"], 2)):
        with pytest.raises(IntegrityError), transaction.atomic():
            # guard: unscoped-ok: test
            PaymentPurposeTag.objects.create(payment_id=pk, number=number, purpose="other", tagged_by=recorder.user)
    assert tags() == []


# --- one rule --------------------------------------------------------------------------------------------------------

DIRECT_READ = re.compile(
    r"""\b(?:filter|exclude|get|Q|When)\([^()]*\bpurpose(?:__\w+)?\s*=   # a filter on the row's own column
      | \bF\(["']purpose["']\)
      | \b(?:values|values_list|only|order_by)\([^()]*["']purpose["']
      | \bpurpose__\w+\s*=
      | \b(?!self\b)\w+\.purpose\b(?!\()                                # row.purpose
    """,
    re.VERBOSE,
)
# the rule itself, the column's own constraint, and the write that records, copies and audits what a row says
ALLOWED = {"finance/payment_purpose.py", "finance/models.py", "finance/payments.py"}


def test_nothing_reads_the_row_s_own_purpose():
    """A balance, a report or an export that filters ``Payment.purpose`` would miss every later classification: use
    ``finance.payment_purpose.with_purpose``."""
    for bad in ('rows.filter(purpose="other")', "Q(purpose__isnull=True)", 'F("purpose")', "item.purpose or None"):
        assert DIRECT_READ.search(bad), bad
    assert not DIRECT_READ.search('rows.filter(purpose_now="other")')
    backend = Path(__file__).resolve().parents[2]
    files = [*backend.glob("finance/**/*.py"), *backend.glob("exports/**/*.py"), backend / "expenses/reports.py"]
    files += backend.glob("expenses/profit_loss.py")
    found = {path.relative_to(backend).as_posix() for path in files if DIRECT_READ.search(path.read_text())}
    assert {name for name in found if "/migrations/" not in name} <= ALLOWED
