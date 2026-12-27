"""The one place that writes a CSV. A text cell that a spreadsheet would read as a formula gets a leading ``'``; a
number (``int`` or ``Decimal``) is written as it is, so a negative amount stays a number."""

from __future__ import annotations

import csv
import io
from decimal import Decimal

# = + - @, tab, CR and LF, and the full-width forms of the four signs
_FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r", "\n", "\uff1d", "\uff0b", "\uff0d", "\uff20")
_BOM = "\ufeff"  # Excel reads the file as UTF-8 (Arabic names)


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
    return f"'{text}" if text.startswith(_FORMULA_STARTS) else text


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
