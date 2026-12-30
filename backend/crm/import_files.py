"""Reads a table a person uploaded, a CSV or an Excel (.xlsx) file, into rows of text (docs/design/crm.md §13).
Nothing is kept, written or evaluated: a cell that starts like a formula is text, and a real Excel formula is only
marked as one.

**What a file is comes from its own first bytes**; a name that says another type is refused. The type the browser
declares is not used: browsers call the same CSV file four different things.

**CSV**: UTF-8 only, with or without a BOM. Another encoding is refused, never guessed: a wrong guess turns Arabic names
into noise. The separator is the one the heading row uses: a comma, a semicolon or a tab.

**Excel**: a zip of XML parts, read with the standard library (no dependency), as a hostile file:

- only the four parts needed are opened, and together they may unpack to at most ``UNPACKED_MAX`` bytes, counted while
  unpacking, never taken from what the zip says of itself;
- the XML is read as a stream; a document type stops it, and without one no entity can be declared, so nothing expands
  and nothing outside is read;
- a cell keeps at most ``CELL_MAX`` + 1 characters, enough for a field to be refused as too long.

Only the first sheet is read; ``Table.sheets`` says how many there are."""

from __future__ import annotations

import csv
import io
import posixpath
import re
import zipfile
import zlib
from dataclasses import dataclass
from decimal import Decimal
from xml.parsers import expat

from .exceptions import Invalid

CSV, XLSX = "csv", "xlsx"
UNPACKED_MAX = 10_000_000
COLUMNS_MAX = 100
CELL_MAX = 2_000  # above the longest field of a lead (the notes)
_EXCEL_ROWS = 1_048_576
_ZIP, _OLD_EXCEL = b"PK\x03\x04", b"\xd0\xcf\x11\xe0"
_PLACE = re.compile(r"([A-Z]{1,3})[0-9]{1,7}")
# what our own CSV export puts a ' before (exports.csvfile): the ' goes away again
_ESCAPED = re.compile("'[=+\\-@\t\r\n\uff1d\uff0b\uff0d\uff20]")


class Formula(str):
    """The text of a cell that Excel worked out: the caller refuses it, since nobody here saw it."""

    __slots__ = ()


@dataclass(frozen=True)
class Table:
    kind: str
    sheets: int
    rows: list[
        tuple[int, list[str]]
    ]  # (the row's number as Excel shows it, its cells); rows without a word are left out


def read(content: bytes, name: str, *, max_rows: int) -> Table:
    """The heading row and at most ``max_rows`` rows under it."""
    if not content:
        raise Invalid("This file is empty.", "file_empty")
    suffix = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    kind = XLSX if content.startswith(_ZIP) else CSV
    if content.startswith(_OLD_EXCEL) or suffix != kind:
        raise Invalid("Use a CSV or an Excel (.xlsx) file.", "file_type")
    sheets, found = (1, _csv_rows(content)) if kind == CSV else _xlsx_rows(content, max_rows)
    rows = []
    for number, cells in found:
        while cells and not cells[-1]:
            cells.pop()
        if not cells:
            continue
        if len(cells) > COLUMNS_MAX:
            raise _too_wide()
        if len(rows) > max_rows:
            raise _too_long(max_rows)
        rows.append((number, cells))
    return Table(kind, sheets, rows)


def _limit(message: str, code: str, **limit) -> Invalid:
    refusal = Invalid(message, code)
    refusal.extra = limit
    return refusal


def _too_wide() -> Invalid:
    return _limit(f"This file has more than {COLUMNS_MAX} columns.", "too_many_columns", max_columns=COLUMNS_MAX)


def _too_long(max_rows: int) -> Invalid:
    return _limit(f"This file has more than {max_rows} rows. Split it.", "too_many_rows", max_rows=max_rows)


def too_big(max_bytes: int) -> Invalid:
    return _limit(f"This file is too big: at most {max_bytes // 1000} KB.", "file_too_big", max_bytes=max_bytes)


def _unreadable() -> Invalid:
    return Invalid("This file cannot be read. Save it again as CSV or Excel (.xlsx).", "file_unreadable")


def _clip(text: str) -> str:
    return text.strip()[: CELL_MAX + 1]


# --- CSV --------------------------------------------------------------------------------------------------------------


def _csv_rows(content: bytes):
    refusal = Invalid('Save the file as "CSV UTF-8". Other encodings are not read.', "file_encoding")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise refusal from None
    if "\0" in text:  # UTF-16 without its mark, or no text at all
        raise refusal
    heading = text.lstrip("\r\n").split("\n", 1)[0]
    separator = max(",;\t", key=heading.count)
    try:
        for number, cells in enumerate(csv.reader(io.StringIO(text, newline=""), delimiter=separator, strict=True), 1):
            yield number, [_clip(cell[1:] if _ESCAPED.match(cell) else cell) for cell in cells]
    except csv.Error:  # a quote that never ends, a cell above the module's own limit
        raise _unreadable() from None


# --- Excel ------------------------------------------------------------------------------------------------------------


class _Parts:
    """The parts of the zip, against one budget of unpacked bytes."""

    def __init__(self, archive: zipfile.ZipFile):
        self.archive, self.left = archive, UNPACKED_MAX

    def __contains__(self, name: str) -> bool:
        return name in self.archive.NameToInfo

    def read(self, name: str) -> bytes:
        info = self.archive.getinfo(name)
        if info.flag_bits & 0x1 or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise _unreadable()  # a password, or a packing Excel never uses
        with self.archive.open(info) as part:
            data = part.read(self.left + 1)
        self.left -= len(data)
        if self.left < 0:
            raise _limit("This file is too big once unpacked.", "file_too_big_unpacked", max_bytes=UNPACKED_MAX)
        return data


def _xml(data: bytes, start, end=None, text=None) -> None:
    """Reads ``data`` as a stream: ``start(name, attributes)``, ``end(name)`` and ``text(words)``, names without their
    namespace."""

    def refuse(*_):
        raise _unreadable()

    parser = expat.ParserCreate()
    parser.buffer_text = True
    parser.StartDoctypeDeclHandler = parser.EntityDeclHandler = refuse
    parser.StartElementHandler = lambda name, attributes: start(name.rpartition(":")[2], attributes)
    if end is not None:
        parser.EndElementHandler = lambda name: end(name.rpartition(":")[2])
    if text is not None:
        parser.CharacterDataHandler = text
    parser.Parse(data, True)


def _xlsx_rows(content: bytes, max_rows: int):
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            parts = _Parts(archive)
            sheets = _sheets(parts)
            shared = _shared(parts.read("xl/sharedStrings.xml")) if "xl/sharedStrings.xml" in parts else []
            sheet = _Sheet(shared, max_rows)
            _xml(parts.read(sheets[0]), sheet.start, sheet.end, sheet.text)
    # every way a broken zip, part or number shows itself; Invalid (a limit) is none of these and goes on
    except (zipfile.BadZipFile, zlib.error, expat.ExpatError, EOFError, LookupError, ValueError, NotImplementedError):
        raise _unreadable() from None
    return len(sheets), sheet.rows


def _sheets(parts: _Parts) -> list[str]:
    """The parts that hold the sheets, in the workbook's order."""
    wanted, targets = [], {}

    def in_workbook(name, attributes):
        if name == "sheet":
            wanted.append(next(value for key, value in attributes.items() if key.endswith(":id")))

    def in_relations(name, attributes):
        if name == "Relationship":
            targets[attributes["Id"]] = attributes["Target"]

    try:
        _xml(parts.read("xl/workbook.xml"), in_workbook)
    except StopIteration:
        raise _unreadable() from None
    _xml(parts.read("xl/_rels/workbook.xml.rels"), in_relations)
    if not wanted:
        raise _unreadable()
    return [posixpath.normpath(posixpath.join("/xl", targets[key])).lstrip("/") for key in wanted]


def _shared(data: bytes) -> list[str]:
    """The texts the cells point at. A text may be in runs of different fonts; how it is pronounced (``rPh``) is no part
    of it."""
    found: list[str] = []
    state = {"words": [], "in_text": False, "spoken": False}

    def start(name, _attributes):
        if name == "si":
            state["words"] = []
        elif name == "rPh":
            state["spoken"] = True
        elif name == "t":
            state["in_text"] = not state["spoken"]

    def end(name):
        if name == "si":
            found.append(_clip("".join(state["words"])))
        elif name == "rPh":
            state["spoken"] = False
        elif name == "t":
            state["in_text"] = False

    def text(words):
        if state["in_text"]:
            state["words"].append(words)

    _xml(data, start, end, text)
    return found


class _Sheet:
    def __init__(self, shared: list[str], max_rows: int):
        self.shared, self.max_rows = shared, max_rows
        self.rows: list[tuple[int, list[str]]] = []
        self.number = 0
        self.cells: dict[int, str] = {}
        self.column = -1
        self.type = ""
        self.formula = self.reading = self.spoken = False
        self.words: list[str] = []

    def start(self, name, attributes):
        if name == "c":
            place = attributes.get("r")
            self.column = self.column + 1 if place is None else _column(place)
            self.type, self.formula, self.words = attributes.get("t", "n"), False, []
        elif name in ("v", "t"):
            self.reading = not self.spoken
        elif name == "rPh":
            self.spoken = True
        elif name == "f":
            self.formula = True
        elif name == "row":
            self.number = int(attributes.get("r", self.number + 1))
            if not 0 < self.number <= _EXCEL_ROWS:
                raise _unreadable()
            self.cells, self.column = {}, -1

    def end(self, name):
        if name == "c":
            value = self._value()
            if value or self.formula:
                self.cells[self.column] = Formula(value or "=") if self.formula else value
        elif name in ("v", "t"):
            self.reading = False
        elif name == "rPh":
            self.spoken = False
        elif name == "row" and self.cells:
            if len(self.rows) > self.max_rows:  # now, not after a million rows are in memory
                raise _too_long(self.max_rows)
            width = max(self.cells) + 1
            if width > COLUMNS_MAX:  # before a list of 16,384 cells is made of one cell far to the right
                raise _too_wide()
            self.rows.append((self.number, [self.cells.get(place, "") for place in range(width)]))

    def text(self, words):
        if self.reading:
            self.words.append(words)

    def _value(self) -> str:
        text = _clip("".join(self.words))
        if self.type == "s" and text:
            place = int(text)
            if place < 0:
                raise _unreadable()
            return self.shared[place]
        return _number(text) if self.type == "n" else text


def _column(place: str) -> int:
    match = _PLACE.fullmatch(place)
    if match is None:
        raise _unreadable()
    column = 0
    for letter in match[1]:
        column = column * 26 + ord(letter) - ord("A") + 1
    return column - 1


def _number(text: str) -> str:
    """A number as a person reads it in Excel: ``1.00012E9`` is ``1000120000``, ``150.55000000000001`` is ``150.55``."""
    if not text:
        return ""
    value = float(text)
    if not abs(value) < 1e20:  # also "inf" and "nan"; writing 1e300 out in digits helps nobody
        return text
    written = format(Decimal(repr(value)), "f")
    return written.rstrip("0").rstrip(".") if "." in written else written
