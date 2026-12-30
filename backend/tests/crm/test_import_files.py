"""Reading an uploaded table (crm.import_files): what each type gives, and hostile files, which cost little and are
refused with a fixed code. Every file here is made up in the test."""

from __future__ import annotations

import contextlib
import io
import random
import struct
import time
import tracemalloc
import zipfile

import pytest

from crm import import_files
from crm.exceptions import Invalid
from exports import csvfile, xlsxfile

MAIN = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
OFFICE = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
WORKBOOK = f'<workbook {MAIN} {OFFICE}><sheets><sheet name="A" sheetId="1" r:id="rId1"/></sheets></workbook>'
RELATIONS = '<Relationships><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>'


def book(rows: str = "", shared: str | None = None, *, head: str = "", packing=zipfile.ZIP_DEFLATED, **parts) -> bytes:
    """An .xlsx with ``rows`` as its sheet's XML; ``parts`` replaces a whole part (workbook, relations, sheet)."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", packing) as archive:
        archive.writestr("xl/workbook.xml", parts.get("workbook", WORKBOOK))
        archive.writestr("xl/_rels/workbook.xml.rels", parts.get("relations", RELATIONS))
        if shared is not None:
            archive.writestr("xl/sharedStrings.xml", f"<sst {MAIN}>{shared}</sst>")
        sheet = f"{head}<worksheet {MAIN}><sheetData>{rows}</sheetData></worksheet>"
        archive.writestr("xl/worksheets/sheet1.xml", parts.get("sheet", sheet))
    return out.getvalue()


def rows_of(content: bytes, name: str = "leads.xlsx", max_rows: int = 1000):
    return import_files.read(content, name, max_rows=max_rows).rows


def refusal(content: bytes, name: str = "leads.xlsx", max_rows: int = 1000) -> Invalid:
    with pytest.raises(Invalid) as caught:
        import_files.read(content, name, max_rows=max_rows)
    return caught.value


# --- CSV --------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("bom", ["", "\ufeff"])
@pytest.mark.parametrize("separator", [",", ";", "\t"])
def test_a_csv_with_or_without_a_bom_and_with_each_separator(bom, separator):
    digits = "\u0660\u0661\u0660\u0660"
    text = f"{bom}الاسم{separator}Phone\r\n\r\nأحمد{separator}{digits}\r\n"
    assert rows_of(text.encode(), "leads.CSV") == [(1, ["الاسم", "Phone"]), (3, ["أحمد", digits])]


def test_our_own_csv_comes_back_as_it_was_written():
    values = ["=1+1", "+20 100", "-5", "@name", 'He said "hi", twice', "two\nlines", "'quoted'"]
    content = csvfile.render(["name"], [{"name": value} for value in values])
    assert [cells[0] for _, cells in rows_of(content, "a.csv")] == ["name", *values]


@pytest.mark.parametrize("encoding", ["cp1256", "utf-16", "utf-16-le", "utf-8+null"])
def test_another_encoding_is_refused_and_never_guessed(encoding):
    text = "الاسم\nأحمد\n"
    content = b"Name\nA\0b\n" if encoding == "utf-8+null" else text.encode(encoding)
    assert refusal(content, "a.csv").code in ("file_encoding",)
    assert refusal("Name\nAhmed\n".encode("utf-16-le"), "a.csv").code in ("file_encoding",)


@pytest.mark.parametrize("content", [b'Name\n"never ends\nB\n', b"Name\n" + b"x" * 200_000 + b"\n", b'Name\n"a"b\n'])
def test_a_broken_csv_is_refused_whole(content):
    assert refusal(content, "a.csv").code in ("file_unreadable",)


# --- what a file is ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("content", "name"),
    [
        (book(), "leads.csv"),
        (b"Name\nA\n", "leads.xlsx"),
        (b"Name\nA\n", "leads"),
        (b"Name\nA\n", "leads.txt"),
        (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "leads.xls"),
        (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "leads.csv"),
        (book(), "leads.xlsm"),
    ],
)
def test_the_bytes_and_the_name_must_agree(content, name):
    assert refusal(content, name).code in ("file_type",)


def test_limits_are_named_in_the_refusal():
    assert refusal(b"", "a.csv").code in ("file_empty",)
    assert len(rows_of(b"Name\n" + b"A\n" * 5 + b"\n" * 50, "a.csv", max_rows=5)) == 6  # empty rows do not count
    rows = refusal(b"Name\n" + b"A\n" * 6, "a.csv", max_rows=5)
    assert (rows.code, rows.extra) in (("too_many_rows", {"max_rows": 5}),)
    wide = refusal(b"," * 100 + b"Name\n", "a.csv")
    assert (wide.code, wide.extra) in (("too_many_columns", {"max_columns": 100}),)
    far = refusal(book('<row r="1"><c r="XFD1"><v>1</v></c></row>'))
    assert far.code in ("too_many_columns",)


# --- Excel ------------------------------------------------------------------------------------------------------------


def test_our_own_excel_file_comes_back_as_it_was_written():
    values = ["=1+1", "+20 100", "سارة", "a & <b>", 150]
    content = xlsxfile.render(["Name"], ["name"], [{"name": v} for v in values], sheet="A", right_to_left=True)
    assert [cells[0] for _, cells in rows_of(content)] == ["Name", *(str(value) for value in values)]


def test_every_kind_of_excel_cell():
    shared = "<si><t>Name</t></si><si><r><t>Sa</t></r><r><t>ra</t></r><rPh><t>spoken</t></rPh></si>"
    rows = """<row r="1"><c r="A1" t="s"><v>0</v></c></row>
    <row r="4"><c r="A4" t="s"><v>1</v></c><c r="C4"><v>1001234567</v></c><c><v>1.001234567E9</v></c>
      <c><v>150.55000000000001</v></c><c t="b"><v>1</v></c><c t="str"><f>A1</f><v>Name</v></c><c><f>1+1</f></c>
      <c><v>1e999</v></c><c t="inlineStr"><is><t> in line </t></is></c></row>
    <row><c r="A5" t="s"><v>0</v></c></row>"""
    [heading, (number, cells), (after, _)] = rows_of(book(rows, shared))
    assert heading == (1, ["Name"]) and (number, after) == (4, 5)
    assert cells == ["Sara", "", "1001234567", "1001234567", "150.55", "1", "Name", "=", "1e999", "in line"]
    assert [place for place, cell in enumerate(cells) if isinstance(cell, import_files.Formula)] == [6, 7]


def test_only_the_first_sheet_is_read_and_the_others_are_counted():
    workbook = WORKBOOK.replace("</sheets>", '<sheet name="B" sheetId="2" r:id="rId2"/></sheets>')
    relations = RELATIONS.replace("</R", '<Relationship Id="rId2" Target="/xl/worksheets/sheet2.xml"/></R')
    table = import_files.read(
        book('<row><c t="str"><v>Name</v></c></row>', workbook=workbook, relations=relations), "a.xlsx", max_rows=5
    )
    assert (table.sheets, table.rows) == (2, [(1, ["Name"])])


# --- hostile files ----------------------------------------------------------------------------------------------------


def test_a_zip_bomb_is_stopped_while_it_unpacks():
    content = book(sheet=" " * 200_000_000)
    assert len(content) < 900_000
    started = time.monotonic()
    refused = refusal(content)
    assert (refused.code, refused.extra) in (("file_too_big_unpacked", {"max_bytes": 10_000_000}),)
    assert time.monotonic() - started < 5


def test_the_parts_share_one_budget():
    six_megabytes = "<si><t>" + "a" * 6_000_000 + "</t></si>"
    padding = "<!--" + " " * 6_000_000 + "-->"
    assert rows_of(book('<row><c t="s"><v>0</v></c></row>', six_megabytes))[0][1] == ["a" * 2001]
    assert refusal(book(padding, six_megabytes)).code in ("file_too_big_unpacked",)


LAUGHS = '<!DOCTYPE x [<!ENTITY a "ha"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;">]>'
OUTSIDE = '<!DOCTYPE x [<!ENTITY a SYSTEM "file:///etc/hosts">]>'


@pytest.mark.parametrize("head", [LAUGHS, OUTSIDE, '<!DOCTYPE x SYSTEM "http://example.test/x.dtd">', "<!DOCTYPE x>"])
def test_a_document_type_is_refused_so_no_entity_expands(head):
    assert refusal(book('<row><c t="str"><v>Name</v></c></row>', head=head)).code in ("file_unreadable",)
    assert refusal(book(workbook=head + WORKBOOK)).code in ("file_unreadable",)


@pytest.mark.parametrize(
    "content",
    [
        b"PK\x03\x04 and nothing else",
        book()[:-30],
        book(packing=zipfile.ZIP_BZIP2),
        book(workbook="<workbook/>"),
        book(workbook="not xml"),
        book(relations="<Relationships/>"),
        book(relations=RELATIONS.replace("sheet1", "../../../../etc/passwd")),
        book('<row><c t="s"><v>5</v></c></row>', "<si/>"),
        book('<row><c t="s"><v>-1</v></c></row>', "<si><t>a</t></si>"),
        book('<row><c t="s"><v>x</v></c></row>'),
        book("<row><c><v>x</v></c></row>"),
        book('<row r="0"><c><v>1</v></c></row>'),
        book('<row r="99999999999"><c><v>1</v></c></row>'),
        book('<row><c r="1A"><v>1</v></c></row>'),
        book("<row><c><v>1</v></row>"),
        book('<row><c t="str"><v>\0</v></c></row>'),
    ],
)
def test_a_broken_excel_file_is_refused_with_one_code(content):
    assert refusal(content).code in ("file_unreadable",)


def test_a_file_with_a_password_is_refused():
    content = bytearray(book())
    at = content.find(b"PK\x01\x02")
    while at >= 0:  # the flag of a packed part, in the directory
        struct.pack_into("<H", content, at + 8, 1)
        at = content.find(b"PK\x01\x02", at + 1)
    assert refusal(bytes(content)).code in ("file_unreadable",)


def test_a_damaged_file_never_gives_anything_but_rows_or_a_refusal():
    whole = book('<row><c t="s"><v>0</v></c><c><v>12</v></c></row>', "<si><t>Name</t></si>", packing=zipfile.ZIP_STORED)
    packed = book('<row><c t="s"><v>0</v></c><c><v>12</v></c></row>', "<si><t>Name</t></si>")
    chance = random.Random(7)  # noqa: S311  (the same damage each run)
    for original in (whole, packed):
        for _ in range(1500):
            content = bytearray(original)
            for _ in range(chance.randint(1, 4)):
                content[chance.randrange(4, len(content))] = chance.randrange(256)
            with contextlib.suppress(Invalid):
                import_files.read(bytes(content), "a.xlsx", max_rows=5)


def test_a_sheet_of_nothing_but_cells_is_read_in_bounded_time():
    started = time.monotonic()
    assert rows_of(book("<row>" + "<c/>" * 2_400_000 + "</row>")) == []
    assert time.monotonic() - started < 20


def test_a_sheet_of_too_many_rows_is_left_at_the_limit_not_after_the_last_row():
    """A small file can hold hundreds of thousands of rows, each with one cell far to the right."""
    content = book('<row><c r="CV1"><v>1</v></c></row>' * 200_000)
    assert len(content) < 900_000
    tracemalloc.start()
    try:
        found = refusal(content)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert (found.code, found.extra) in (("too_many_rows", {"max_rows": 1000}),)
    assert peak < 3 * import_files.UNPACKED_MAX  # the unpacked part itself, not 200,000 lists of 100 cells
    assert len(rows_of(book("<row><c><v>1</v></c></row>" * 1001))) == 1001  # the headings and 1,000 rows
