"""Phase 5 building blocks that need no database: phone numbers, CSV reading and writing."""

from __future__ import annotations

import io

import pytest

from app.modules.contacts.csv_io import (
    CsvFormatError,
    CsvWriter,
    neutralize,
    normalize_email,
    normalize_field_value,
    read_header,
    sanitize_excerpt,
    text_stream,
)
from app.modules.contacts.models import CustomFieldType
from app.modules.contacts.phones import (
    PhoneProblem,
    e164_from_wa_id,
    normalize_phone,
    wa_id_from_e164,
)


class TestPhones:
    @pytest.mark.parametrize(
        ("raw", "country", "expected"),
        [
            ("+92 300 1234567", None, "+923001234567"),
            ("0092-300-1234567", None, "+923001234567"),
            ("0300 1234567", "PK", "+923001234567"),
            ("'+923001234567", None, "+923001234567"),  # as our own export writes it
            ("(415) 555-2671", "US", "+14155552671"),
        ],
    )
    def test_common_formats_become_e164(self, raw: str, country: str | None, expected: str) -> None:
        assert normalize_phone(raw, country) == expected

    @pytest.mark.parametrize(
        ("raw", "country", "code"),
        [
            ("0300 1234567", None, "PHONE_NEEDS_COUNTRY"),
            ("+92 12", None, "PHONE_INVALID"),
            ("call me", "PK", "PHONE_INVALID"),
            ("+" + "1" * 70, None, "PHONE_TOO_LONG"),
        ],
    )
    def test_bad_numbers_say_why(self, raw: str, country: str | None, code: str) -> None:
        problem = normalize_phone(raw, country)
        assert isinstance(problem, PhoneProblem)
        assert problem.code == code

    def test_wa_id_round_trip(self) -> None:
        assert wa_id_from_e164("+923001234567") == "923001234567"
        assert e164_from_wa_id("923001234567") == "+923001234567"


def _read(content: str) -> tuple[list[str], list[list[str]]]:
    stream = text_stream(io.BytesIO(content.encode("utf-8")))
    header, rows = read_header(stream)
    return header.columns, list(rows)


class TestCsvReading:
    def test_semicolons_bom_and_blank_lines(self) -> None:
        columns, rows = _read("\ufeffName;Phone\nAli;+923001234567\n\nSara;\n")
        assert columns == ["Name", "Phone"]
        assert rows == [["Ali", "+923001234567"], [], ["Sara", ""]]

    def test_short_rows_are_padded(self) -> None:
        _, rows = _read("a,b,c\n1\n")
        assert rows == [["1", "", ""]]

    @pytest.mark.parametrize(
        ("content", "code"),
        [
            ("", "CSV_EMPTY"),
            ("a,,b\n", "CSV_HEADER_EMPTY_NAME"),
            ("Phone,phone\n", "CSV_HEADER_DUPLICATE_NAME"),
            (",".join(f"c{i}" for i in range(51)) + "\n", "CSV_TOO_MANY_COLUMNS"),
        ],
    )
    def test_bad_headers_are_refused(self, content: str, code: str) -> None:
        with pytest.raises(CsvFormatError) as caught:
            _read(content)
        assert caught.value.code == code

    def test_bad_rows_are_refused(self) -> None:
        with pytest.raises(CsvFormatError) as caught:
            _read("a,b\n1,2,3\n")
        assert caught.value.code == "CSV_ROW_TOO_MANY_CELLS"
        with pytest.raises(CsvFormatError) as caught:
            _read("a\n" + "x" * 1001 + "\n")
        assert caught.value.code == "CSV_CELL_TOO_LONG"

    def test_not_utf8_is_refused(self) -> None:
        stream = text_stream(io.BytesIO("name\nJosé\n".encode("latin-1")))
        with pytest.raises(CsvFormatError) as caught:
            _, rows = read_header(stream)
            list(rows)
        assert caught.value.code == "CSV_NOT_UTF8"


class TestFormulaInjection:
    @pytest.mark.parametrize("value", ["=1+1", "+92300", "-5", "@SUM(A1)", "\tx", "\rx"])
    def test_risky_starts_get_a_quote(self, value: str) -> None:
        assert neutralize(value) == "'" + value

    def test_plain_text_is_unchanged(self) -> None:
        assert neutralize("Ali Khan") == "Ali Khan"

    def test_writer_neutralizes_every_cell(self) -> None:
        target = io.BytesIO()
        writer = CsvWriter(target)
        writer.write(['=HYPERLINK("x")', "Ali"])
        writer.detach()
        text = target.getvalue().decode("utf-8-sig")
        assert text == '"\'=HYPERLINK(""x"")",Ali\r\n'
        assert target.getvalue().startswith(b"\xef\xbb\xbf")

    def test_excerpt_is_short_and_inert(self) -> None:
        excerpt = sanitize_excerpt("=cmd|' /C calc'!A0" + "x" * 300)
        assert excerpt is not None
        assert excerpt.startswith("'=")
        assert len(excerpt) <= 101
        assert sanitize_excerpt("a\x00b\nc") == "a b c"


class TestValues:
    def test_email(self) -> None:
        assert normalize_email(" Ali@Example.COM ") == "ali@example.com"
        assert normalize_email("not-an-email") is None

    @pytest.mark.parametrize(
        ("field_type", "raw", "expected"),
        [
            (CustomFieldType.TEXT, " Gold ", "Gold"),
            (CustomFieldType.NUMBER, "1,250.50", "1250.5"),
            (CustomFieldType.NUMBER, "abc", None),
            (CustomFieldType.NUMBER, "NaN", None),
            (CustomFieldType.DATE, "2026-12-17", "2026-12-17"),
            (CustomFieldType.DATE, "17/12/2026", None),
            (CustomFieldType.BOOLEAN, "Yes", "true"),
            (CustomFieldType.BOOLEAN, "0", "false"),
            (CustomFieldType.BOOLEAN, "maybe", None),
            (CustomFieldType.TEXT, "   ", None),
        ],
    )
    def test_custom_field_values(
        self, field_type: CustomFieldType, raw: str, expected: str | None
    ) -> None:
        assert normalize_field_value(field_type, raw) == expected
