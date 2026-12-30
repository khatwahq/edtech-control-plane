"""An Excel file, written with the standard library: the format is a zip of a few small XML parts. Text
is stored as text (an inline string), so a cell that starts like a formula is shown and never run. Numbers and days are
real numbers and days, so that Excel can add and sort them."""

from __future__ import annotations

import io
import re
import zipfile
from datetime import date, datetime
from decimal import Decimal
from xml.sax.saxutils import escape

_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PACKAGE = "http://schemas.openxmlformats.org/package/2006"
_TYPES = "application/vnd.openxmlformats-officedocument.spreadsheetml"
_NOT_XML = re.compile("[^\t\n\r\u0020-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")  # what XML 1.0 cannot hold
_CELL_MAX = 32_767  # Excel's own limit
_DAY_ZERO = date(1899, 12, 30)  # day 0 of Excel's calendar
CONTENT_TYPE = f"{_TYPES}.sheet"
_BOLD, _DAY = 1, 2  # places in cellXfs below
# a number shows as many decimals as it was given, zeros included: 1.500 KWD, 500 JPY, 1500.00 EGP
_DECIMALS = {0: 3, 1: 4, 2: 5, 3: 6}
_MORE = 7  # two at least and eight at most: a small amount in dollars, an exchange rate
_ZIP_DAY = (1980, 1, 1, 0, 0, 0)  # the same rows give the same bytes, so the same sha256

_STYLES = (
    f'{_HEAD}<styleSheet xmlns="{_MAIN}">'
    '<numFmts count="4"><numFmt numFmtId="164" formatCode="yyyy\\-mm\\-dd"/>'
    '<numFmt numFmtId="165" formatCode="#,##0.0"/><numFmt numFmtId="166" formatCode="#,##0.000"/>'
    '<numFmt numFmtId="167" formatCode="#,##0.00######"/></numFmts>'
    '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
    '<font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
    '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
    '</fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs>'
    '<cellXfs count="8"><xf/><xf fontId="1" applyFont="1"/><xf numFmtId="164" applyNumberFormat="1"/>'
    '<xf numFmtId="3" applyNumberFormat="1"/><xf numFmtId="165" applyNumberFormat="1"/>'
    '<xf numFmtId="4" applyNumberFormat="1"/><xf numFmtId="166" applyNumberFormat="1"/>'
    '<xf numFmtId="167" applyNumberFormat="1"/></cellXfs>'
    '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>'
)


def _letters(index: int) -> str:
    name = ""
    while index >= 0:
        name = chr(ord("A") + index % 26) + name
        index = index // 26 - 1
    return name


def _text(place: str, value: str, style: int = 0) -> str:
    clean = escape(_NOT_XML.sub("", value)[:_CELL_MAX])
    return f'<c r="{place}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{clean}</t></is></c>'


def _cell(place: str, value) -> str:
    if value is None or value == "":
        return ""
    if isinstance(value, bool):
        return _text(place, "yes" if value else "no")
    if isinstance(value, Decimal):
        style = _DECIMALS.get(max(0, -value.as_tuple().exponent), _MORE)
        return f'<c r="{place}" s="{style}"><v>{value:f}</v></c>'
    if isinstance(value, int):
        return f'<c r="{place}"><v>{value}</v></c>'
    if isinstance(value, date) and not isinstance(value, datetime):
        return f'<c r="{place}" s="{_DAY}"><v>{(value - _DAY_ZERO).days}</v></c>'
    return _text(place, str(value))


def _length(value) -> int:
    if isinstance(value, Decimal | int) and not isinstance(value, bool):
        return len(f"{value:,f}" if isinstance(value, Decimal) else f"{value:,}")
    return 10 if isinstance(value, date) else len(value) if isinstance(value, str) else 0


def _width(heading: str, column: str, rows: list[dict]) -> int:
    """Wide enough for the heading and what is under it, up to a limit. A number that does not fit shows as ####."""
    longest = max((_length(row.get(column)) for row in rows), default=0)
    return max(12, min(60, max(len(heading) + 4, longest + 2)))


def _sheet(headings: list[str], columns: list[str], rows: list[dict], right_to_left: bool) -> str:
    """``columns`` in this order and nothing else, under ``headings``; the first row stays in view."""
    names = [_letters(index) for index in range(len(columns))]
    lines = [f'<row r="1">{"".join(_text(f"{n}1", h, _BOLD) for n, h in zip(names, headings, strict=True))}</row>']
    for number, row in enumerate(rows, start=2):
        cells = "".join(_cell(f"{n}{number}", row.get(c)) for n, c in zip(names, columns, strict=True))
        lines.append(f'<row r="{number}">{cells}</row>')
    widths = "".join(
        f'<col min="{i}" max="{i}" width="{_width(h, c, rows)}" customWidth="1"/>'
        for i, (h, c) in enumerate(zip(headings, columns, strict=True), start=1)
    )
    view = ' rightToLeft="1"' if right_to_left else ""
    return (
        f'<worksheet xmlns="{_MAIN}"><sheetViews><sheetView{view} workbookViewId="0">'
        '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
        f"<cols>{widths}</cols><sheetData>{''.join(lines)}</sheetData></worksheet>"
    )


def render(headings: list[str], columns: list[str], rows: list[dict], *, sheet: str, right_to_left: bool) -> bytes:
    return workbook([(sheet, headings, columns, rows)], right_to_left=right_to_left)


def workbook(sheets: list[tuple[str, list[str], list[str], list[dict]]], *, right_to_left: bool) -> bytes:
    """``(name, headings, columns, rows)`` for each sheet, in this order. The names are the panel's own, each once."""
    numbers = range(1, len(sheets) + 1)
    styles = len(sheets) + 1
    parts = {
        "[Content_Types].xml": f'<Types xmlns="{_PACKAGE}/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        f'<Override PartName="/xl/workbook.xml" ContentType="{_TYPES}.sheet.main+xml"/>'
        + "".join(
            f'<Override PartName="/xl/worksheets/sheet{n}.xml" ContentType="{_TYPES}.worksheet+xml"/>' for n in numbers
        )
        + f'<Override PartName="/xl/styles.xml" ContentType="{_TYPES}.styles+xml"/></Types>',
        "_rels/.rels": f'<Relationships xmlns="{_PACKAGE}/relationships"><Relationship Id="rId1" '
        f'Type="{_OFFICE}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'<workbook xmlns="{_MAIN}" xmlns:r="{_OFFICE}"><sheets>'
        + "".join(
            f'<sheet name="{escape(sheet[0][:31], {chr(34): "&quot;"})}" sheetId="{n}" r:id="rId{n}"/>'
            for n, sheet in zip(numbers, sheets, strict=True)
        )
        + "</sheets></workbook>",
        "xl/_rels/workbook.xml.rels": f'<Relationships xmlns="{_PACKAGE}/relationships">'
        + "".join(
            f'<Relationship Id="rId{n}" Type="{_OFFICE}/worksheet" Target="worksheets/sheet{n}.xml"/>' for n in numbers
        )
        + f'<Relationship Id="rId{styles}" Type="{_OFFICE}/styles" Target="styles.xml"/></Relationships>',
    }
    for n, (_, headings, columns, rows) in zip(numbers, sheets, strict=True):
        parts[f"xl/worksheets/sheet{n}.xml"] = _sheet(headings, columns, rows, right_to_left)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, body in parts.items():
            archive.writestr(zipfile.ZipInfo(name, _ZIP_DAY), _HEAD + body, zipfile.ZIP_DEFLATED)
        archive.writestr(zipfile.ZipInfo("xl/styles.xml", _ZIP_DAY), _STYLES, zipfile.ZIP_DEFLATED)
    return buffer.getvalue()
