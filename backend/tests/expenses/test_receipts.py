"""Receipts of an expense: the type decided by the file's own bytes, private and permission-checked, append-only with
a withdrawal, and an audit trail without the file's name. Every file here is made up in the test."""

from __future__ import annotations

import hashlib
import struct
import zlib

import pytest
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from expenses import receipts
from expenses.models import (
    RECEIPT_MAX_BYTES,
    ExpenseChangeError,
    ExpenseReceipt,
    ExpenseReceiptWithdrawal,
    Partner,
    PartnerEntry,
)
from finance.services import cairo_today
from tests.accounts.conftest import new_client

from .conftest import PURPOSE, add_vendor, category, events, sign_in, write
from .test_ledger import EXPENSES, MISSING, reverse, spend

pytestmark = pytest.mark.django_db

PDF = b"%PDF-1.7\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n%%EOF\n"
PNG = (
    b"\x89PNG\r\n\x1a\n"
    + struct.pack(">I", 13)
    + b"IHDR"
    + b"\0\0\0\1\0\0\0\1\x08\x02\0\0\0"
    + zlib.compress(b"\0" * 4)
)
JPG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + b"\x01" * 40 + b"\xff\xd9"
WEBP = b"RIFF" + struct.pack("<I", 26) + b"WEBPVP8L" + b"\0" * 14
ZIP_END = b"PK\x05\x06" + b"\0" * 18
FILES = {
    "pdf": (PDF, "application/pdf"),
    "png": (PNG, "image/png"),
    "jpg": (JPG, "image/jpeg"),
    "webp": (WEBP, "image/webp"),
}


@pytest.fixture
def expense(manager, clock):
    return spend(manager, clock, add_vendor(manager, clock, category=str(category("tools").pk)))


def path_of(expense) -> str:
    return f"{EXPENSES}{expense['id']}/receipts/"


def send(actor, path, data=PDF, name="scan.pdf", declared="application/pdf", **extra):
    return actor.client.post(path, {"file": SimpleUploadedFile(name, data, content_type=declared), **extra})


def upload(actor, clock, expense, *args, **kwargs):
    cache.clear()  # the step-up throttle is tested in tests/accounts
    actor.step_up(clock, PURPOSE)
    return send(actor, path_of(expense), *args, **kwargs)


def stored() -> int:
    return ExpenseReceipt.objects.count()  # guard: unscoped-ok: test


@pytest.mark.parametrize("kind", FILES)
def test_each_type_is_kept_listed_and_downloaded_as_it_was(clock, manager, viewer, expense, kind):
    data, content_type = FILES[kind]
    made = upload(manager, clock, expense, data, f"Private name.{kind}", content_type)
    assert made.status_code == 201, made.content
    made = made.json()
    assert (made["type"], made["size"], made["withdrawn"]) == (kind, len(data), False)
    expected = {**made, "sha256": hashlib.sha256(data).hexdigest()}
    assert made == expected

    # every read of the expense lists it, without its bytes or its name
    assert viewer.send("get", f"{EXPENSES}{expense['id']}/").json()["receipts"] == [made]
    assert viewer.send("get", EXPENSES).json()["results"][0]["receipts"] == [made]

    file = viewer.client.get(f"{path_of(expense)}{made['id']}/")
    assert file.status_code == 200 and file.content == data
    name = f"expense-{expense['id'][:8]}-receipt-{made['id'][:8]}.{kind}"
    assert file["Content-Type"] == content_type
    assert file["Content-Disposition"] == f'attachment; filename="{name}"'
    assert file["X-Content-Type-Options"] == "nosniff" and file["Cache-Control"] == "no-store"
    assert file["Content-Security-Policy"].startswith("sandbox; default-src 'none'")


@pytest.mark.parametrize(
    ("data", "name", "declared", "expected"),
    [
        (b"", "scan.pdf", "application/pdf", "receipt_empty"),
        (b"<html><script>1</script></html>", "scan.pdf", "application/pdf", "receipt_type"),
        (b"GIF89a" + b"\0" * 20, "scan.png", "image/png", "receipt_type"),
        (b"MZ" + b"\0" * 80, "scan.pdf", "application/pdf", "receipt_type"),
        (b"<svg xmlns='http://www.w3.org/2000/svg'/>", "scan.svg", "image/svg+xml", "receipt_type"),
        (b"\n" + PDF, "scan.pdf", "application/pdf", "receipt_type"),  # the header is not at the start
        (b"\x89PNG\r\n\x1a\n" + b"\0" * 20, "scan.png", "image/png", "receipt_type"),
        (b"RIFF\x1a\0\0\0WAVEfmt " + b"\0" * 14, "scan.webp", "image/webp", "receipt_type"),
        (PNG, "scan.pdf", "image/png", "receipt_mismatch"),
        (PNG, "scan.png", "application/pdf", "receipt_mismatch"),
        (PDF, "scan.pdf.exe", "application/pdf", "receipt_mismatch"),
        (PDF, "scan.pdf", "text/html", "receipt_mismatch"),
        (JPG[:20] + PDF, "scan.jpg", "image/jpeg", "receipt_mixed"),
        (PDF[:9] + b"<HTML><script>1</script>" + PDF[9:], "scan.pdf", "application/pdf", "receipt_mixed"),
        (PNG + ZIP_END, "scan.png", "image/png", "receipt_mixed"),
        (PDF + ZIP_END[:-2] + b"\x03\x00abc", "scan.pdf", "application/pdf", "receipt_mixed"),
    ],
)
def test_a_wrong_or_mixed_file_is_refused(clock, manager, expense, data, name, declared, expected):
    response = upload(manager, clock, expense, data, name, declared)
    assert response.status_code == 400 and response.json()["code"] == expected, response.content
    assert stored() == 0


def test_a_name_or_type_that_says_nothing_or_the_same_is_accepted(clock, manager, expense):
    assert upload(manager, clock, expense, PDF, "scan", "application/octet-stream").status_code == 201
    assert upload(manager, clock, expense, JPG, "PHOTO.JPEG", "image/jpg").status_code == 201


def test_five_megabytes_is_the_limit(clock, manager, expense):
    whole = PDF + b"\0" * (RECEIPT_MAX_BYTES - len(PDF))
    response = upload(manager, clock, expense, whole + b"\0")
    assert response.status_code == 400 and response.json()["code"] == "receipt_too_big"
    with pytest.raises(receipts.Invalid):  # the service holds the limit too, not only the view
        receipts.checked_type(whole + b"\0", "scan.pdf", "")
    made = upload(manager, clock, expense, whole)
    assert made.status_code == 201 and made.json()["size"] == RECEIPT_MAX_BYTES


def test_one_file_and_nothing_else(clock, manager, expense):
    manager.step_up(clock, PURPOSE)
    path = path_of(expense)
    assert manager.client.post(path, {}).json()["code"] == "file_required"
    assert send(manager, path, note="x").json()["code"] == "file_required"
    two = {"file": [SimpleUploadedFile("a.pdf", PDF), SimpleUploadedFile("b.pdf", PDF)]}
    assert manager.client.post(path, two).json()["code"] == "file_required"
    assert manager.send("post", path, {"file": "x"}).status_code == 415
    assert stored() == 0


def test_permissions_and_step_up(clock, manager, viewer, expense):
    made = upload(manager, clock, expense).json()
    file, withdraw = f"{path_of(expense)}{made['id']}/", f"{path_of(expense)}{made['id']}/withdraw/"
    # a reader reads and cannot write, whatever is sent and whether or not the expense exists
    assert upload(viewer, clock, expense, b"").json()["code"] == "permission_denied"
    assert send(viewer, f"{EXPENSES}{MISSING}/receipts/").status_code == 403
    assert write(viewer, clock, "post", withdraw, {"reason": "x"}).status_code == 403
    assert [event.outcome for event in events("finance.expense_receipt_added")].count("refused") == 2
    # someone with other finance permissions, and nobody at all
    outsider = sign_in(clock, "outsider@example.test", {"finance.view": "all"})
    assert outsider.client.get(file).status_code == 403
    assert upload(outsider, clock, expense).status_code == 403
    assert type(outsider.client)().get(file).status_code == 401
    # every write needs its own fresh code
    assert send(manager, path_of(expense), PNG, "a.png", "image/png").json()["code"] == "step_up_required"
    assert manager.send("post", withdraw, {"reason": "x"}).json()["code"] == "step_up_required"
    assert stored() == 1


def test_an_anonymous_upload_is_a_403_as_the_runbook_check_expects(expense):
    response = new_client(enforce_csrf_checks=True).post(
        path_of(expense), b"\0" * 100, content_type="application/octet-stream"
    )
    assert response.status_code == 403 and response.json()["code"] == "csrf_failed"


def test_a_receipt_is_reached_only_through_its_own_expense(clock, manager, viewer, expense):
    other = spend(manager, clock, add_vendor(manager, clock, "Vendor B", category=str(category("tools").pk)))
    made = upload(manager, clock, expense).json()
    assert viewer.client.get(f"{path_of(other)}{made['id']}/").status_code == 404
    assert viewer.client.get(f"{path_of(expense)}{MISSING}/").status_code == 404
    wrong = write(manager, clock, "post", f"{path_of(other)}{made['id']}/withdraw/", {"reason": "x"})
    assert wrong.status_code == 404
    assert upload(manager, clock, {"id": MISSING}).status_code == 404
    assert viewer.send("get", f"{EXPENSES}{other['id']}/").json()["receipts"] == []


def test_a_partner_entry_takes_no_receipt(clock, manager):
    partner = Partner.objects.create(name="Partner A", created_by=manager.user)  # guard: unscoped-ok: test
    entry = PartnerEntry.objects.create(  # guard: unscoped-ok: test
        partner=partner,
        kind="contribution",
        happened_on=cairo_today(),
        amount_minor=100,
        currency="XXX",
        recorded_by=manager.user,
        recorded_at=timezone.now(),
    )
    assert upload(manager, clock, {"id": str(entry.pk)}).status_code == 404
    assert send(manager, f"/api/finance/partner-entries/{entry.pk}/receipts/").status_code == 404
    assert stored() == 0


def test_a_withdrawn_receipt_is_kept_and_marked_once(clock, manager, viewer, expense):
    made = upload(manager, clock, expense).json()
    withdraw = f"{path_of(expense)}{made['id']}/withdraw/"
    assert write(manager, clock, "post", withdraw, {"reason": " "}).json()["code"] == "reason_required"
    done = write(manager, clock, "post", withdraw, {"reason": "Wrong month"})
    assert done.status_code == 201, done.content
    done = done.json()
    assert (done["withdrawn"], done["withdrawn_reason"], done["sha256"]) == (True, "Wrong month", made["sha256"])
    assert write(manager, clock, "post", withdraw, {"reason": "Again"}).json()["code"] == "already_withdrawn"
    assert viewer.send("get", f"{EXPENSES}{expense['id']}/").json()["receipts"] == [done]
    assert viewer.client.get(f"{path_of(expense)}{made['id']}/").content == PDF
    # the same file may be added again once the first is withdrawn
    assert upload(manager, clock, expense).status_code == 201
    assert upload(manager, clock, expense).json()["code"] == "receipt_repeated"


def test_the_number_of_receipts_is_bounded(clock, manager, expense, monkeypatch):
    monkeypatch.setattr(receipts, "MAX_ACTIVE", 2)
    monkeypatch.setattr(receipts, "MAX_TOTAL", 3)
    first = upload(manager, clock, expense, PDF + b"1").json()
    assert upload(manager, clock, expense, PDF + b"2").status_code == 201
    assert upload(manager, clock, expense, PDF + b"3").json()["code"] == "too_many_receipts"
    write(manager, clock, "post", f"{path_of(expense)}{first['id']}/withdraw/", {"reason": "Wrong"})
    third = upload(manager, clock, expense, PDF + b"3")
    assert third.status_code == 201
    write(manager, clock, "post", f"{path_of(expense)}{third.json()['id']}/withdraw/", {"reason": "Wrong"})
    assert upload(manager, clock, expense, PDF + b"4").json()["code"] == "too_many_receipts"


def test_a_reversal_takes_no_receipt_and_the_expense_keeps_its_own(clock, manager, viewer, expense):
    made = upload(manager, clock, expense).json()
    undone = reverse(manager, clock, expense["id"]).json()
    assert undone["receipts"] == []
    assert upload(manager, clock, undone).json()["code"] == "receipt_on_reversal"
    assert viewer.send("get", f"{EXPENSES}{expense['id']}/").json()["receipts"] == [made]


def test_nothing_changes_or_deletes_a_receipt(clock, manager, expense):
    made = upload(manager, clock, expense).json()
    path = f"{path_of(expense)}{made['id']}/"
    write(manager, clock, "post", f"{path}withdraw/", {"reason": "Wrong"})
    for method in ("put", "patch", "delete"):
        assert manager.send(method, path).status_code == 405
    for model in (ExpenseReceipt, ExpenseReceiptWithdrawal):
        row = model.objects.get()  # guard: unscoped-ok: test
        with pytest.raises(ExpenseChangeError):
            row.save()
        with pytest.raises(ExpenseChangeError):
            row.delete()
        with pytest.raises(ExpenseChangeError):
            model.objects.all().delete()  # guard: unscoped-ok: test
        for statement in ("UPDATE {} SET created_at = now()", "DELETE FROM {}", "TRUNCATE {} CASCADE"):
            with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
                cursor.execute(statement.format(model._meta.db_table))


@pytest.mark.parametrize("wrong", [{"size": 1}, {"sha256": "0" * 64}])
def test_the_database_checks_size_and_hash_against_the_bytes(manager, expense, wrong):
    values = {"size": len(PDF), "sha256": hashlib.sha256(PDF).hexdigest(), **wrong}
    with pytest.raises(DatabaseError), transaction.atomic():
        # guard: unscoped-ok: test
        ExpenseReceipt.objects.create(
            expense_id=expense["id"],
            file_type="pdf",
            content=PDF,
            added_by=manager.user,
            added_at=timezone.now(),
            **values,
        )


def test_the_audit_never_holds_the_name_or_the_reason(clock, manager, expense):
    made = upload(manager, clock, expense, PDF, "Bluebird private.pdf").json()
    write(manager, clock, "post", f"{path_of(expense)}{made['id']}/withdraw/", {"reason": "Private reason"})
    (added,), (withdrawn,) = events("finance.expense_receipt_added"), events("finance.expense_receipt_withdrawn")
    ids = {"expense_id": expense["id"], "receipt_id": made["id"]}
    assert added.details == {**ids, "file_type": "pdf", "size": len(PDF)}
    assert withdrawn.details == {**ids, "reason_given": True}


def test_a_list_does_not_read_the_files(clock, manager, viewer, expense, django_assert_max_num_queries):
    upload(manager, clock, expense)
    upload(manager, clock, expense, PNG, "a.png", "image/png")
    with django_assert_max_num_queries(40) as captured:
        assert len(viewer.send("get", EXPENSES).json()["results"][0]["receipts"]) == 2
    queries = [query["sql"] for query in captured.captured_queries if "expenses_expensereceipt" in query["sql"]]
    assert len(queries) == 1 and '"content"' not in queries[0]
