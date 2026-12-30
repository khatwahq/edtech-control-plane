"""Receipts of a payment or refund (owner, 25 Dec): the type decided by the file's own bytes, private and
permission-checked, append-only with a withdrawal, and an audit trail without the file's name. The check of the bytes is
tested case by case in tests/expenses/test_receipts.py (``core.receipt_files``). Every file here is made up."""

from __future__ import annotations

import hashlib

import pytest
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from finance import payment_receipts
from finance.models import Payment, PaymentChangeError, PaymentReceipt, PaymentReceiptWithdrawal
from finance.services import cairo_today
from tests.expenses.test_receipts import FILES, JPG, PDF, PNG, ZIP_END

from .conftest import events, make_client, sign_in

pytestmark = pytest.mark.django_db

PURPOSE = "finance.payment"
PAYMENTS = "/api/finance/payments/"
MISSING = "00000000-0000-4000-8000-000000000042"


@pytest.fixture
def recorder(db, clock):
    return sign_in(clock, "recorder@example.test", {"finance.record_payment": "all"})


@pytest.fixture
def viewer(db, clock):
    return sign_in(clock, "viewer@example.test", {"finance.view": "all"})


def pay(actor, client=None, **fields) -> Payment:
    values = {"kind": "payment", "method": "cash", "amount_minor": 1_000, "currency": "EGP", **fields}
    return Payment.objects.create(  # guard: unscoped-ok: test
        client=client or make_client(), received_on=cairo_today(), recorded_by=actor.user,
        recorded_at=timezone.now(), **values,
    )  # fmt: skip


@pytest.fixture
def payment(recorder):
    return pay(recorder)


def path_of(payment) -> str:
    return f"{PAYMENTS}{payment.pk if isinstance(payment, Payment) else payment}/receipts/"


def upload(actor, clock, payment, data=PDF, name="scan.pdf", declared="application/pdf"):
    cache.clear()  # the step-up throttle is tested in tests/accounts
    actor.step_up(clock, PURPOSE)
    return actor.client.post(path_of(payment), {"file": SimpleUploadedFile(name, data, content_type=declared)})


def withdraw(actor, clock, payment, receipt, reason="Wrong payment"):
    cache.clear()
    actor.step_up(clock, PURPOSE)
    return actor.send("post", f"{path_of(payment)}{receipt['id']}/withdraw/", {"reason": reason})


def stored() -> int:
    return PaymentReceipt.objects.count()  # guard: unscoped-ok: test


@pytest.mark.parametrize("kind", FILES)
def test_each_type_is_kept_listed_and_downloaded_as_it_was(clock, recorder, viewer, payment, kind):
    data, content_type = FILES[kind]
    made = upload(recorder, clock, payment, data, f"Private name.{kind}", content_type)
    assert made.status_code == 201, made.content
    made = made.json()
    assert (made["type"], made["size"], made["withdrawn"]) == (kind, len(data), False)
    assert made["sha256"] == hashlib.sha256(data).hexdigest()  # guard: not-a-secret: the hash of a test file
    # every read of the payment lists it, without its bytes or its name
    client = f"/api/finance/clients/{payment.client_id}/payments/"
    assert viewer.send("get", f"{PAYMENTS}{payment.pk}/").json()["receipts"] == [made]
    for path in (PAYMENTS, client):
        assert viewer.send("get", path).json()["results"][0]["receipts"] == [made]
    file = viewer.client.get(f"{path_of(payment)}{made['id']}/")
    assert file.status_code == 200 and file.content == data and file["Content-Type"] == content_type
    name = f"payment-{payment.pk.hex[:8]}-receipt-{made['id'][:8]}.{kind}"
    assert file["Content-Disposition"] == f'attachment; filename="{name}"'
    assert file["X-Content-Type-Options"] == "nosniff" and file["Cache-Control"] == "no-store"
    assert file["Content-Security-Policy"].startswith("sandbox; default-src 'none'")


@pytest.mark.parametrize(
    ("data", "name", "declared", "expected"),
    [
        (b"", "scan.pdf", "application/pdf", "receipt_empty"),
        (b"<html><script>1</script></html>", "scan.pdf", "application/pdf", "receipt_type"),
        (PNG, "scan.pdf", "image/png", "receipt_mismatch"),
        (PNG + ZIP_END, "scan.png", "image/png", "receipt_mixed"),
        (PDF + b"\0" * (5 * 1024 * 1024), "scan.pdf", "application/pdf", "receipt_too_big"),
    ],
)
def test_a_wrong_file_is_refused(clock, recorder, payment, data, name, declared, expected):
    response = upload(recorder, clock, payment, data, name, declared)
    assert response.status_code == 400 and response.json()["code"] == expected, response.content
    assert stored() == 0


def test_one_file_and_nothing_else(clock, recorder, payment):
    recorder.step_up(clock, PURPOSE)
    path = path_of(payment)
    assert recorder.client.post(path, {}).json()["code"] == "file_required"
    two = {"file": [SimpleUploadedFile("a.pdf", PDF), SimpleUploadedFile("b.pdf", PDF)]}
    assert recorder.client.post(path, two).json()["code"] == "file_required"
    assert recorder.client.post(path, {"file": SimpleUploadedFile("a.pdf", PDF), "note": "x"}).status_code == 400
    assert recorder.send("post", path, {"file": "x"}).status_code == 415
    assert stored() == 0


def test_permissions_and_step_up(clock, recorder, viewer, payment):
    made = upload(recorder, clock, payment).json()
    file = f"{path_of(payment)}{made['id']}/"
    # a reader reads and cannot write, whatever is sent and whether or not the payment exists
    assert upload(viewer, clock, payment, b"").json()["code"] == "permission_denied"
    assert upload(viewer, clock, MISSING).status_code == 403
    assert withdraw(viewer, clock, payment, made).status_code == 403
    assert [event.outcome for event in events("finance.payment_receipt_added")].count("refused") == 2
    # someone who reads no payment, and nobody at all
    for number, held in enumerate(("finance.revenue", "finance.expenses.view", "clients.view")):
        outsider = sign_in(clock, f"outsider-{number}@example.test", {held: "all"})
        assert outsider.client.get(file).status_code == 403
        assert upload(outsider, clock, payment).status_code == 403
    assert type(viewer.client)().get(file).status_code == 401
    # every write needs its own fresh code
    png = {"file": SimpleUploadedFile("a.png", PNG, content_type="image/png")}
    assert recorder.client.post(path_of(payment), png).json()["code"] == "step_up_required"
    assert recorder.send("post", f"{file}withdraw/", {"reason": "x"}).json()["code"] == "step_up_required"
    assert stored() == 1


def test_a_receipt_is_reached_only_through_its_own_payment(clock, recorder, viewer, payment):
    other = pay(recorder, payment.client)
    made = upload(recorder, clock, payment).json()
    assert viewer.client.get(f"{path_of(other)}{made['id']}/").status_code == 404
    assert viewer.client.get(f"/api/finance/expenses/{payment.pk}/receipts/{made['id']}/").status_code == 403
    assert withdraw(recorder, clock, other, made).status_code == 404
    assert upload(recorder, clock, MISSING).status_code == 404
    assert viewer.send("get", f"{PAYMENTS}{other.pk}/").json()["receipts"] == []


def test_a_withdrawn_receipt_is_kept_and_marked_once(clock, recorder, viewer, payment):
    made = upload(recorder, clock, payment).json()
    assert withdraw(recorder, clock, payment, made, " ").json()["code"] == "reason_required"
    done = withdraw(recorder, clock, payment, made)
    assert done.status_code == 201, done.content
    done = done.json()
    assert (done["withdrawn"], done["withdrawn_reason"]) == (True, "Wrong payment")
    assert withdraw(recorder, clock, payment, made).json()["code"] == "already_withdrawn"
    assert viewer.send("get", f"{PAYMENTS}{payment.pk}/").json()["receipts"] == [done]
    assert viewer.client.get(f"{path_of(payment)}{made['id']}/").content == PDF
    assert upload(recorder, clock, payment).status_code == 201  # the same file again, now that the first is withdrawn
    assert upload(recorder, clock, payment).json()["code"] == "receipt_repeated"


def test_the_number_of_receipts_is_bounded(clock, recorder, payment, monkeypatch):
    monkeypatch.setattr(payment_receipts, "MAX_ACTIVE", 1)
    monkeypatch.setattr(payment_receipts, "MAX_TOTAL", 2)
    first = upload(recorder, clock, payment, PDF + b"1").json()
    assert upload(recorder, clock, payment, PDF + b"2").json()["code"] == "too_many_receipts"
    withdraw(recorder, clock, payment, first)
    second = upload(recorder, clock, payment, PDF + b"2").json()
    withdraw(recorder, clock, payment, second)
    assert upload(recorder, clock, payment, PDF + b"3").json()["code"] == "too_many_receipts"


def test_a_refund_takes_one_and_a_reversal_none(clock, recorder, viewer, payment):
    assert upload(recorder, clock, pay(recorder, kind="refund")).status_code == 201
    made = upload(recorder, clock, payment).json()
    recorder.step_up(clock, PURPOSE)
    undone = recorder.send("post", f"{PAYMENTS}{payment.pk}/reverse/", {"reason": "Wrong client"}).json()
    assert undone["receipts"] == []
    assert upload(recorder, clock, undone["id"]).json()["code"] == "receipt_on_reversal"
    assert viewer.send("get", f"{PAYMENTS}{payment.pk}/").json()["receipts"] == [made]
    with pytest.raises(DatabaseError), transaction.atomic():  # the database refuses it too
        PaymentReceipt.objects.create(  # guard: unscoped-ok: test
            payment_id=undone["id"], file_type="jpg", content=JPG, size=len(JPG),
            sha256=hashlib.sha256(JPG).hexdigest(), added_by=recorder.user, added_at=timezone.now(),
        )  # fmt: skip


def test_nothing_changes_or_deletes_a_receipt(clock, recorder, payment):
    made = upload(recorder, clock, payment).json()
    withdraw(recorder, clock, payment, made)
    for method in ("put", "patch", "delete"):
        assert recorder.send(method, f"{path_of(payment)}{made['id']}/").status_code == 405
    for model in (PaymentReceipt, PaymentReceiptWithdrawal):
        row = model.objects.get()  # guard: unscoped-ok: test
        with pytest.raises(PaymentChangeError):
            row.save()
        with pytest.raises(PaymentChangeError):
            row.delete()
        with pytest.raises(PaymentChangeError):
            model.objects.all().delete()  # guard: unscoped-ok: test
        for statement in ("UPDATE {} SET created_at = now()", "DELETE FROM {}", "TRUNCATE {} CASCADE"):
            with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
                cursor.execute(statement.format(model._meta.db_table))


@pytest.mark.parametrize("wrong", [{"size": 1}, {"sha256": "0" * 64}])
def test_the_database_checks_size_and_hash_against_the_bytes(recorder, payment, wrong):
    values = {"size": len(PDF), "sha256": hashlib.sha256(PDF).hexdigest(), **wrong}
    with pytest.raises(DatabaseError), transaction.atomic():
        PaymentReceipt.objects.create(  # guard: unscoped-ok: test
            payment=payment, file_type="pdf", content=PDF, added_by=recorder.user, added_at=timezone.now(), **values
        )


def test_the_audit_never_holds_the_name_or_the_reason(clock, recorder, payment):
    made = upload(recorder, clock, payment, PDF, "Bluebird private.pdf").json()
    withdraw(recorder, clock, payment, made, "Private reason")
    (added,), (withdrawn,) = events("finance.payment_receipt_added"), events("finance.payment_receipt_withdrawn")
    ids = {"payment_id": str(payment.pk), "client_id": str(payment.client_id), "receipt_id": made["id"]}
    assert added.details == {**ids, "file_type": "pdf", "size": len(PDF)}
    assert withdrawn.details == {**ids, "reason_given": True}


def test_a_list_reads_the_receipts_once_and_never_the_files(clock, recorder, viewer, payment):
    from django.test.utils import CaptureQueriesContext

    upload(recorder, clock, payment)
    upload(recorder, clock, pay(recorder), PNG, "a.png", "image/png")
    with CaptureQueriesContext(connection) as captured:
        assert len(viewer.send("get", PAYMENTS).json()["results"]) == 2
    queries = [query["sql"] for query in captured.captured_queries if "finance_paymentreceipt" in query["sql"]]
    assert len(queries) == 1 and '"content"' not in queries[0]
