"""The one place that writes a CSV. A text cell that a spreadsheet would read as a formula gets a leading ``'``; a
number (``int`` or ``Decimal``) is written as it is, so a negative amount stays a number.

What stands before the sign does not hide it: a spreadsheet may trim spaces (an Arabic or ideographic one too) and the
marks nobody can see, and then read the formula."""

from __future__ import annotations

import csv
import io
import unicodedata
from decimal import Decimal

# = + - @, tab, CR and LF, and the full-width forms of the four signs
_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r", "\n", "\uff1d", "\uff0b", "\uff0d", "\uff20")
_BLANK_LETTERS = "\u115f\u1160\u2800\u3164\uffa0"  # drawn as nothing, though Unicode calls them letters or signs
_UNSEEN_KINDS = ("Cf", "Cc", "Mn", "Me")  # marks and controls; a combining accent with no letter before it too
_BOM = "\ufeff"  # Excel reads the file as UTF-8 (Arabic names)


def _is_formula(text: str) -> bool:
    for char in text:
        if char in _FORMULA_STARTS:
            return True
        if not char.isspace() and char not in _BLANK_LETTERS and unicodedata.category(char) not in _UNSEEN_KINDS:
            return False
    return False


def cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, int):
        return str(value)
    text = str(value)
    return f"'{text}" if _is_formula(text) else text


def render(columns, rows: list[dict], headings=None) -> bytes:
    """``columns`` in this order and nothing else: a key of a row that is not a column is never written. ``headings``
    stand in for the column names, when given. Every cell is quoted, so a separator inside a value does not start
    another cell."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writerow([cell(name) for name in headings or columns])
    for row in rows:
        writer.writerow([cell(row.get(column)) for column in columns])
    return (_BOM + buffer.getvalue()).encode()
