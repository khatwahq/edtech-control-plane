"""Which service money is for (design/finance.md §1.8): said with a payment, or corrected later by a newer append-only
tag that leaves the payment and its money as they are; derived for upfront and revenue share; a reversal follows its
row. Amounts are made up, in ``XXX``. (Invoice lines: ``test_charges``.)"""

from __future__ import annotations

import pytest
from django.db import DatabaseError, IntegrityError, connection, transaction

from finance.models import Payment, PaymentChangeError, PaymentServiceTag

from . import test_payments as kit
from .conftest import events, make_client
from .test_payments import MISSING, PURPOSE, _snapshot, paid, pay, payment_path, reverse

# the payment tests' fixtures, shared by name
recorder = kit.recorder
viewer = kit.viewer

pytestmark = pytest.mark.django_db


def tag(actor, clock, pk, service, version):
    actor.step_up(clock, PURPOSE)
    body = {"service": service} | ({} if version is None else {"version": version})
    return actor.send("post", payment_path(pk, "service"), body)


def said(row: dict) -> tuple:
    return row["service"], row["service_from"], row["service_version"]


def tags() -> list:
    # guard: unscoped-ok: test
    return list(PaymentServiceTag.objects.order_by("created_at").values_list("number", "service"))


@pytest.mark.parametrize("kind", ["payment", "refund"])
def test_a_service_is_said_with_the_payment_and_audited(recorder, clock, kind):
    row = paid(recorder, clock, make_client(), kind=kind, service="khatwa_ai", purpose="other")

    assert said(row) == ("khatwa_ai", "tag", 1)
    action = "finance.refund_recorded" if kind == "refund" else "finance.payment_recorded"
    assert events(action)[-1].details["service"] == "khatwa_ai"


@pytest.mark.parametrize(
    ("purpose", "expected"),
    [
        ("upfront", ("lms", "purpose", 0)),
        ("revenue_share", ("lms", "purpose", 0)),
        ("other", (None, None, 0)),
        (None, (None, None, 0)),
    ],
)
def test_unsaid_only_the_platform_s_purposes_are_lms(recorder, clock, purpose, expected):
    row = paid(recorder, clock, make_client(), purpose=purpose)

    assert said(row) == expected and tags() == []


def test_an_unknown_service_is_refused(recorder, clock):
    client = make_client()
    row = paid(recorder, clock, client)

    for wrong in ("crm", ""):
        assert pay(recorder, clock, client, service=wrong, method="cash").status_code == 400
        assert tag(recorder, clock, row["id"], wrong, 0).status_code == 400
    assert tag(recorder, clock, row["id"], "lms", True).status_code == 400
    assert tags() == []


def test_a_correction_adds_a_tag_and_the_payment_stays(recorder, viewer, clock):
    row = paid(recorder, clock, make_client(), purpose="upfront", service="vstream")
    before = _snapshot()

    corrected = tag(recorder, clock, row["id"], "khatwa_ai", 1)
    assert corrected.status_code == 200 and said(corrected.json()) == ("khatwa_ai", "tag", 2)
    taken_back = tag(recorder, clock, row["id"], None, 2).json()

    assert said(taken_back) == ("lms", "purpose", 3)  # the purpose decides again
    assert _snapshot() == before and tags() == [(1, "vstream"), (2, "khatwa_ai"), (3, "")]
    assert said(viewer.get(payment_path(row["id"])).json()) == ("lms", "purpose", 3)
    client = row["client"]["id"]
    assert [e.details for e in events("finance.payment_service_tagged")] == [
        {"payment_id": row["id"], "client_id": client, "service": "khatwa_ai", "previous_service": "vstream",
         "version": 2},
        {"payment_id": row["id"], "client_id": client, "service": None, "previous_service": "khatwa_ai",
         "version": 3},
    ]  # fmt: skip


def test_a_correction_names_the_version_it_saw(recorder, clock):
    row = paid(recorder, clock, make_client(), service="lms")

    assert tag(recorder, clock, row["id"], "vstream", None).status_code == 428
    stale = tag(recorder, clock, row["id"], "vstream", 0)
    assert (stale.status_code, stale.json()["code"], stale.json()["version"]) == (409, "stale_version", 1)
    same = tag(recorder, clock, row["id"], "lms", 1)
    assert (same.status_code, same.json()["code"]) == (409, "service_unchanged")
    assert tags() == [(1, "lms")]


def test_a_reversal_follows_its_payment(recorder, clock):
    row = paid(recorder, clock, make_client(), service="lms")
    reversal = reverse(recorder, clock, row["id"]).json()
    assert said(reversal) == ("lms", "tag", 1)

    refused = tag(recorder, clock, reversal["id"], "vstream", 1)
    assert (refused.status_code, refused.json()["code"]) == (409, "cannot_tag_reversal")
    assert tag(recorder, clock, row["id"], "vstream", 1).status_code == 200  # a reversed payment can be corrected
    assert said(recorder.get(payment_path(reversal["id"])).json()) == ("vstream", "tag", 2)


def test_a_purpose_corrected_later_moves_the_unsaid_service_with_it(recorder, clock):
    row = paid(recorder, clock, make_client(), purpose="upfront")
    recorder.step_up(clock, PURPOSE)
    answer = recorder.send("post", payment_path(row["id"], "purpose"), {"purpose": "other", "version": 0})
    assert said(answer.json()) == (None, None, 0)


def test_who_may_correct_it(recorder, viewer, clock):
    row = paid(recorder, clock, make_client())
    for pk, body in ((row["id"], {"service": "lms", "version": 0}), (row["id"], {"x": 1}), (MISSING, {"x": 1})):
        viewer.step_up(clock, PURPOSE)
        assert viewer.send("post", payment_path(pk, "service"), body).status_code == 403
    assert [e.outcome for e in events("finance.payment_service_tagged")] == ["refused"] * 3

    assert tag(recorder, clock, MISSING, "lms", 0).status_code == 404
    paid(recorder, clock, make_client())  # spends the step-up left over
    refused = recorder.send("post", payment_path(row["id"], "service"), {"service": "lms", "version": 0})
    assert (refused.status_code, refused.json()["code"]) == (403, "step_up_required")
    assert tags() == []


def test_nothing_changes_or_deletes_a_tag(recorder, clock):
    paid(recorder, clock, make_client(), service="lms")
    held = PaymentServiceTag.objects.get()  # guard: unscoped-ok: test
    rows = PaymentServiceTag.objects.all()  # guard: unscoped-ok: test
    for attempt in (held.save, held.delete, rows.delete, lambda: rows.update(service="vstream")):
        with pytest.raises(PaymentChangeError):
            attempt()
    for sql in (
        "UPDATE finance_paymentservicetag SET service = 'vstream'",
        "DELETE FROM finance_paymentservicetag",
        "TRUNCATE finance_paymentservicetag",
    ):
        with pytest.raises(DatabaseError, match="immutable"), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
            cursor.execute(sql)
    assert tags() == [(1, "lms")]


def test_the_database_refuses_a_tag_on_a_reversal_or_out_of_turn(recorder, clock):
    row = paid(recorder, clock, make_client())
    reversal = reverse(recorder, clock, row["id"]).json()
    for pk, number in ((reversal["id"], 1), (row["id"], 2)):
        with pytest.raises(IntegrityError), transaction.atomic():
            # guard: unscoped-ok: test
            PaymentServiceTag.objects.create(payment_id=pk, number=number, service="lms", tagged_by=recorder.user)
    assert Payment.objects.count() == 2 and tags() == []  # guard: unscoped-ok: test
