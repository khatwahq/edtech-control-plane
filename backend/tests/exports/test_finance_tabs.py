"""The Finance page's tabs as files: each says what its tab says, in CSV or Excel, with words in Arabic or English."""

from __future__ import annotations

import io
import re
import zipfile
from datetime import date
from decimal import Decimal
from urllib.parse import urlencode
from xml.etree import ElementTree

import pytest

from expenses.models import Service
from exports import datasets, labels, xlsxfile
from finance import settlement
from finance.models import Payment
from tests.expenses.test_profit_loss import books, reader, today  # noqa: F401  (fixtures)
from tests.finance.conftest import create

from .conftest import URL, events, export, make_client, sign_in, table
from .test_exports import FINANCE, money, owner  # noqa: F401  (fixture)

pytestmark = pytest.mark.django_db
SHEET = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def ask(actor, clock, dataset, *, form="xlsx", language="ar", filters=None):
    actor.step_up(clock, "exports.create")
    body = {"dataset": dataset, "format": form, "language": language, "filters": filters or {}}
    response = actor.send("post", URL, body)
    assert response.status_code == 200, response.content
    return response


def sheet(response) -> list[list]:
    """The cells of the file as Excel would read them: text, or the number of a numeric cell."""
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert archive.testzip() is None
        for name in archive.namelist():
            ElementTree.fromstring(archive.read(name))  # noqa: S314  (our own file: every part is well formed)
        root = ElementTree.fromstring(archive.read("xl/worksheets/sheet1.xml"))  # noqa: S314
    lines = []
    for row in root.iter(f"{SHEET}row"):
        cells = {}
        for cell in row.iter(f"{SHEET}c"):
            text = "".join(cell.itertext())
            cells[cell.get("r").rstrip("0123456789")] = text if cell.get("t") else Decimal(text)
        lines.append(cells)
    return lines


# --- the words --------------------------------------------------------------------------------------------------------


def test_every_column_of_every_dataset_has_words_and_every_dataset_a_name():
    for dataset in datasets.DATASETS.values():
        shown = [name for name in dataset.columns if name not in labels.IDS]
        assert [name for name in shown if name not in labels.COLUMNS] == []
        assert shown and dataset.key in labels.DATASETS
    for words in (*labels.COLUMNS.values(), *labels.DATASETS.values(), *labels.WORDS.values()):
        assert len(words) == 2 and all(words)


def test_the_codes_people_meet_in_finance_have_words():
    codes = {*Payment.Kind.values, *Payment.Method.values, *Payment.Purpose.values, *Service.values}
    codes |= {*settlement.SETTLEMENTS, "draft", "issued", "overdue", "void", "matched", "mismatch", "pending"}
    assert codes - set(labels.WORDS) == set()


# --- the files --------------------------------------------------------------------------------------------------------


def test_an_excel_file_in_arabic_has_headings_words_and_real_numbers(owner, clock):  # noqa: F811
    money(owner, clock)
    response = ask(owner, clock, "invoices")
    assert response["Content-Type"].endswith("spreadsheetml.sheet")
    assert response["Content-Disposition"].endswith('.xlsx"')
    head, *rows = sheet(response)
    at = {text: place for place, text in head.items()}
    assert {"العميل", "الحالة", "المبلغ", "الباقي"} <= set(at) and "client_id" not in at
    assert [row[at["المبلغ"]] for row in rows] == [Decimal("1234.05")] * 2
    assert {row[at["الحالة"]] for row in rows} == {"مسودة"} and {row[at["النوع"]] for row in rows} == {"فاتورة"}
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert b'rightToLeft="1"' in archive.read("xl/worksheets/sheet1.xml")
        assert "الفواتير" in archive.read("xl/workbook.xml").decode()
    [event] = events()
    assert (event.details["format"], event.details["language"], event.details["row_count"]) == ("xlsx", "ar", 2)


def test_a_csv_with_a_language_has_words_and_one_without_keeps_the_api_names(owner, clock):  # noqa: F811
    money(owner, clock)
    [row] = table(ask(owner, clock, "payments", form="csv"))
    assert row["المبلغ"] == "0.05" and row["طريقة الدفع"] == "كاش" and row["النوع"] == "دفعة"
    [row] = table(ask(owner, clock, "payments", form="csv", language="en"))
    assert row["Amount"] == "0.05" and row["Type"] == "Payment"
    [row] = table(export(owner, clock, "payments"))
    assert row["amount"] == "0.05" and row["record_type"] == "payment" and row["client_id"]


def test_invoices_and_payments_are_the_finance_file_in_two(owner, clock):  # noqa: F811
    money(owner, clock)
    whole = {row["id"] for row in table(export(owner, clock, "finance"))}
    parts = [{row["id"] for row in table(export(owner, clock, name))} for name in ("invoices", "payments")]
    assert parts[0] | parts[1] == whole and not parts[0] & parts[1]


def test_text_that_looks_like_a_formula_and_odd_characters_stay_text():
    rows = [{"name": "=1+1 <b> & \x00\x0b", "day": date(2027, 1, 2), "n": 3, "none": None, "big": Decimal("-1234.50")}]
    columns = ["name", "day", "n", "none", "big"]
    made = xlsxfile.render(columns, columns, rows, sheet='A "sheet"', right_to_left=False)
    assert made == xlsxfile.render(columns, columns, rows, sheet='A "sheet"', right_to_left=False)

    class Answer:
        content = made

    _, row = sheet(Answer)
    assert row == {"A": "=1+1 <b> & ", "B": Decimal(46389), "C": Decimal(3), "E": Decimal("-1234.50")}


def test_a_rate_keeps_its_decimals_and_an_amount_shows_two():
    columns = ["amount", "fx_rate"]
    rows = [{"amount": Decimal("1234.50"), "fx_rate": Decimal("48.1235")}]
    with zipfile.ZipFile(io.BytesIO(xlsxfile.render(columns, columns, rows, sheet="x", right_to_left=False))) as made:
        text = made.read("xl/worksheets/sheet1.xml").decode()
    assert '<c r="A2" s="5"><v>1234.50</v></c><c r="B2" s="7"><v>48.1235</v></c>' in text


# --- each says what its tab says --------------------------------------------------------------------------------------


def test_contracts_are_the_tabs_rows_and_status(owner, clock):  # noqa: F811
    money(owner, clock)
    listed = owner.get("/api/finance/contracts/").json()["results"]
    rows = {row["id"]: row for row in table(export(owner, clock, "contracts"))}
    assert len(rows) == len(listed) == 2
    for item in listed:
        row, now = rows[item["id"]], item["current"]
        assert (row["number"], row["status"], row["plan"]) == (item["number"], item["status"], now["plan"])
        assert row["starts_on"] == now["starts_on"] and row["value_kind"] == (now["value_kind"] or "")
    status = listed[0]["status"]
    assert len(table(export(owner, clock, "contracts", {"status": status}))) == 2
    assert table(export(owner, clock, "contracts", {"status": "ended"})) == []


def test_a_contracts_file_is_not_cut_at_the_tabs_page(owner, clock, monkeypatch):  # noqa: F811
    money(owner, clock)
    monkeypatch.setattr("finance.contract_list.PAGE", 1)
    assert len(table(export(owner, clock, "contracts"))) == 2
    monkeypatch.setattr(datasets, "MAX_ROWS", 1)
    assert export(owner, clock, "contracts").json()["code"] == "too_many_rows"


def test_the_revenue_share_is_the_tabs_month(owner, clock):  # noqa: F811
    owner.step_up(clock, "finance.contract")
    create(
        owner,
        clock,
        make_client(name="Shares", stage="live"),
        commission={"model": "percent", "rate_bp": 1000, "base": "paid_orders", "currency": "EGP"},
    )
    page = owner.get("/api/finance/revenue-share/").json()
    rows = table(export(owner, clock, "revenue_share"))
    assert {row["period"] for row in rows} == {page["month"]}
    assert [row["client_name"] for row in rows] == [item["client"]["name"] for item in page["results"]] != []
    for row, item in zip(rows, page["results"], strict=True):
        assert (row["reconciliation"], row["share_source"]) == (item["reconciliation"], item["share"]["source"])
        assert (row["share_amount"] == "") is (item["share"]["amount_minor"] is None)
    assert export(owner, clock, "revenue_share", {"period": "2099-01"}).json()["code"] == "invalid_filters"


def test_profit_and_loss_is_the_pages_months(books, owner, clock, today):  # noqa: F811
    books.pay(date(2026, 12, 10), 100_000, "lms")
    books.spend(date(2026, 12, 11), 30_000)
    query = {"period": "custom", "from": "2026-11-01", "to": "2026-12-31"}
    page = owner.get(f"/api/finance/profit-and-loss/?{urlencode(query)}").json()["converted"]["by_month"]
    rows = table(export(owner, clock, "profit_and_loss", query))
    assert [row["period"] for row in rows] == [item["month"] for item in page] == ["2026-11", "2026-12"]
    assert [Decimal(row["profit"]) * 100 for row in rows] == [item["profit_minor"] for item in page] == [0, 70_000]
    assert (rows[1]["profit_lms"], rows[1]["shared_expenses"], rows[1]["margin_percent"]) == ("1000.00", "300.00", "70")


@pytest.mark.parametrize(
    ("dataset", "held", "missing"),
    [
        ("contracts", FINANCE, "finance.view"),
        ("invoices", FINANCE, "finance.export"),
        ("payments", FINANCE, "finance.view"),
        ("revenue_share", {**FINANCE, "sales.view": "all", "clients.business_metrics": "all"}, "sales.view"),
        ("revenue_share", {**FINANCE, "sales.view": "all", "clients.business_metrics": "all"},
         "clients.business_metrics"),
        ("profit_and_loss", {"finance.export": "all", "finance.expenses.view": "all", "finance.revenue": "all",
                             "clients.business_metrics": "all"}, "finance.revenue"),
    ],
)  # fmt: skip
def test_each_needs_what_its_tab_needs(clock, dataset, held, missing):
    assert export(sign_in(clock, "all@example.test", held), clock, dataset).status_code == 200
    less = sign_in(clock, "less@example.test", {key: scope for key, scope in held.items() if key != missing})
    refused = export(less, clock, dataset)
    assert (refused.status_code, refused.json()["code"]) == (403, "permission_denied")


def test_amounts_hidden_on_the_invoice_pages_are_hidden_here(owner, clock):  # noqa: F811
    money(owner, clock)
    staff = sign_in(clock, "exporter@example.test", FINANCE)
    rows = table(ask(staff, clock, "invoices", form="csv", language="en"))
    assert sorted((row["Amount"], row["Amount hidden"]) for row in rows) == [("", "yes"), ("1234.05", "no")]


@pytest.mark.parametrize(
    ("value", "shown"),
    [("500", "#,##0"), ("1.5", "#,##0.0"), ("1500.00", "#,##0.00"), ("1.500", "#,##0.000"),
     ("0.012300", "#,##0.00######"), ("50.123456", "#,##0.00######")],
)  # fmt: skip
def test_a_number_shows_the_decimals_it_was_given(value, shown):
    """1.500 KWD is no 1.5, and 500 JPY no 500.00."""
    made = xlsxfile.render(["a"], ["a"], [{"a": Decimal(value)}], sheet="x", right_to_left=False)
    with zipfile.ZipFile(io.BytesIO(made)) as archive:
        sheet, styles = (archive.read(f"xl/{name}.xml").decode() for name in ("worksheets/sheet1", "styles"))
    place = int(re.search(r'<c r="A2" s="(\d)"><v>([\d.]+)</v>', sheet)[1])
    chosen = re.findall(r'<xf (?:numFmtId="(\d+)")?', styles.split("<cellXfs")[1])[place - 8]
    formats = {"3": "#,##0", "4": "#,##0.00", **dict(re.findall(r'numFmtId="(\d+)" formatCode="([^"]+)"', styles))}
    assert formats[chosen] == shown


def test_a_column_is_wide_enough_for_its_texts():
    rows = [{"a": "x" * 45, "b": 1}, {"a": None, "b": 2}]
    with zipfile.ZipFile(
        io.BytesIO(xlsxfile.render(["a", "b"], ["a", "b"], rows, sheet="x", right_to_left=False))
    ) as made:
        sheet = made.read("xl/worksheets/sheet1.xml").decode()
    assert 'min="1" max="1" width="47"' in sheet and 'min="2" max="2" width="12"' in sheet


def test_a_column_is_wide_enough_for_its_numbers():
    made = xlsxfile.render(["a"], ["a"], [{"a": Decimal("-1500000.000")}, {"a": 5}], sheet="x", right_to_left=False)
    with zipfile.ZipFile(io.BytesIO(made)) as archive:
        assert 'width="16"' in archive.read("xl/worksheets/sheet1.xml").decode()  # -1,500,000.000 and 2 more
