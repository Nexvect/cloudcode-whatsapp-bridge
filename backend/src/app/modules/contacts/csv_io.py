"""Reading and writing CSV files safely. Pure functions: no database, no storage.

Reading: the file must be UTF-8 (a BOM is fine), have a header row with unique, non-empty
names, and stay within the column and cell limits. The delimiter (comma, semicolon or tab) is
detected from the header line, because spreadsheets in many countries save with semicolons.

Writing: every cell that starts with ``=``, ``+``, ``-``, ``@``, a tab or a carriage return
gets a leading apostrophe. Spreadsheet programs run such cells as formulas, so a contact named
``=HYPERLINK("http://evil", "click")`` could otherwise attack whoever opens the export (CSV
injection, OWASP). Phone numbers start with ``+``, so they are exported as ``'+923001234567``;
the importer drops that apostrophe again.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import IO

from app.modules.contacts.models import CustomFieldType

MAX_COLUMNS = 50
MAX_CELL_CHARS = 1000
MAX_HEADER_CHARS = 100
EXCERPT_CHARS = 100
_DELIMITERS = (",", ";", "\t")
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
_CONTROL = {chr(c) for c in range(32)} - {"\t"}
EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
_EMAIL = re.compile(EMAIL_PATTERN)


class CsvFormatError(Exception):
    """The file cannot be read as a CSV with a header. ``code`` says why."""

    def __init__(self, code: str, detail: str | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True, slots=True)
class CsvHeader:
    delimiter: str
    columns: list[str]


def text_stream(binary: IO[bytes]) -> io.TextIOWrapper:
    """Decode as UTF-8, dropping a BOM. Invalid bytes raise ``UnicodeDecodeError`` on read."""
    return io.TextIOWrapper(binary, encoding="utf-8-sig", errors="strict", newline="")


def _detect_delimiter(header_line: str) -> str:
    counts = {delimiter: header_line.count(delimiter) for delimiter in _DELIMITERS}
    best = max(_DELIMITERS, key=lambda d: counts[d])
    return best if counts[best] > 0 else ","


def read_header(stream: IO[str]) -> tuple[CsvHeader, Iterator[list[str]]]:
    """Read and check the header; return it with an iterator over the data rows.

    The iterator raises ``CsvFormatError`` for a row it cannot accept (too many columns, a cell
    too long, bad encoding) because that means the file is not what the header promised.
    """
    try:
        first = stream.readline()
    except UnicodeDecodeError as exc:
        raise CsvFormatError("CSV_NOT_UTF8") from exc
    if not first.strip():
        raise CsvFormatError("CSV_EMPTY")
    delimiter = _detect_delimiter(first)
    header_row = next(csv.reader([first], delimiter=delimiter))
    columns = [name.strip() for name in header_row]
    if len(columns) > MAX_COLUMNS:
        raise CsvFormatError("CSV_TOO_MANY_COLUMNS", str(MAX_COLUMNS))
    if any(not name for name in columns):
        raise CsvFormatError("CSV_HEADER_EMPTY_NAME")
    if any(len(name) > MAX_HEADER_CHARS for name in columns):
        raise CsvFormatError("CSV_HEADER_TOO_LONG")
    if len({name.casefold() for name in columns}) != len(columns):
        raise CsvFormatError("CSV_HEADER_DUPLICATE_NAME")

    def rows() -> Iterator[list[str]]:
        reader = csv.reader(stream, delimiter=delimiter, strict=True)
        try:
            for row in reader:
                if not any(cell.strip() for cell in row):
                    yield []  # a blank line is still a row: row numbers must match the file
                    continue
                if len(row) > len(columns):
                    raise CsvFormatError("CSV_ROW_TOO_MANY_CELLS", str(reader.line_num))
                if any(len(cell) > MAX_CELL_CHARS for cell in row):
                    raise CsvFormatError("CSV_CELL_TOO_LONG", str(reader.line_num))
                yield row + [""] * (len(columns) - len(row))
        except UnicodeDecodeError as exc:
            raise CsvFormatError("CSV_NOT_UTF8") from exc
        except csv.Error as exc:
            raise CsvFormatError("CSV_MALFORMED", str(reader.line_num)) from exc

    return CsvHeader(delimiter=delimiter, columns=columns), rows()


def neutralize(value: str) -> str:
    """Make a cell safe to open in a spreadsheet (see the module docstring)."""
    return "'" + value if value.startswith(_FORMULA_START) else value


def sanitize_excerpt(value: str | None) -> str | None:
    """A short, inert copy of a bad cell, to show back in the import report."""
    if value is None:
        return None
    cleaned = "".join(" " if ch in _CONTROL else ch for ch in value).strip()
    if len(cleaned) > EXCERPT_CHARS:
        cleaned = cleaned[: EXCERPT_CHARS - 1] + "…"
    return neutralize(cleaned) if cleaned else None


class CsvWriter:
    """Writes neutralized rows to a binary file as UTF-8 with a BOM (Excel then reads accents
    correctly)."""

    def __init__(self, target: IO[bytes]) -> None:
        self._text = io.TextIOWrapper(target, encoding="utf-8-sig", newline="", write_through=True)
        self._writer = csv.writer(self._text, lineterminator="\r\n")

    def write(self, row: list[str]) -> None:
        self._writer.writerow([neutralize(cell) for cell in row])

    def detach(self) -> None:
        """Flush and let go of the binary file without closing it."""
        self._text.flush()
        self._text.detach()


def normalize_email(raw: str) -> str | None:
    """Lower-cased email, or None if it does not look like one."""
    value = raw.strip().lower()
    if len(value) > 320 or not _EMAIL.fullmatch(value):  # noqa: PLR2004
        return None
    return value


# --- custom field values ------------------------------------------------------------------------

_TRUE = {"true", "yes", "y", "1"}
_FALSE = {"false", "no", "n", "0"}


def normalize_field_value(field_type: CustomFieldType, raw: str) -> str | None:  # noqa: PLR0911
    """The stored form of ``raw`` for a field of this type, or None if it does not fit.

    An empty string is never a value: callers treat it as "leave unchanged" (import) or
    "clear" (API) before calling this.
    """
    value = raw.strip()
    if not value or len(value) > MAX_CELL_CHARS:
        return None
    match field_type:
        case CustomFieldType.TEXT:
            return value
        case CustomFieldType.NUMBER:
            try:
                number = Decimal(value.replace(",", ""))
            except InvalidOperation:
                return None
            if not number.is_finite():
                return None
            return format(number.normalize(), "f")
        case CustomFieldType.DATE:
            try:
                return date.fromisoformat(value).isoformat()
            except ValueError:
                return None
        case CustomFieldType.BOOLEAN:
            lowered = value.casefold()
            if lowered in _TRUE:
                return "true"
            if lowered in _FALSE:
                return "false"
            return None
