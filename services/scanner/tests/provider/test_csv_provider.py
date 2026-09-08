"""CSV upload parsing and the CSV fallback provider."""

from __future__ import annotations

from datetime import date

import pytest
from app.core.errors import ErrorCode, ValidationError
from app.data_providers.csv_provider import (
    CsvProvider,
    csv_instrument_key,
    parse_candles_csv,
    sanitize_filename,
)

HEADER = "date,symbol,open,high,low,close,volume"
VALID = f"""{HEADER}
2024-03-06,RELIANCE,2900.0,2950.5,2880.0,2940.25,1500000
2024-03-07,RELIANCE,2940.0,2960.0,2900.0,2910.0,1200000
2024-03-06,TCS,3800.0,3850.0,3780.0,3820.0,900000
"""

MAX_BYTES = 1024 * 1024
MAX_ROWS = 10_000


def parse(text: str, *, filename: str | None = "candles.csv", **kw):
    params = {"max_bytes": MAX_BYTES, "max_rows": MAX_ROWS}
    params.update(kw)
    return parse_candles_csv(text.encode("utf-8"), filename=filename, **params)


def expect_invalid(text: str, *, filename: str | None = "candles.csv", **kw) -> ValidationError:
    with pytest.raises(ValidationError) as excinfo:
        parse(text, filename=filename, **kw)
    return excinfo.value


# --------------------------------------------------------------------------
# Happy path
# --------------------------------------------------------------------------


def test_valid_file_parses():
    result = parse(VALID)

    assert result.rows == 3
    assert result.symbols == ["RELIANCE", "TCS"]
    assert list(result.candles_by_symbol) == ["RELIANCE", "TCS"]

    reliance = result.candles_by_symbol["RELIANCE"]
    assert [c.session_date for c in reliance] == [date(2024, 3, 6), date(2024, 3, 7)]
    first = reliance[0]
    assert first.open == 2900.0
    assert first.high == 2950.5
    assert first.low == 2880.0
    assert first.close == 2940.25
    assert first.volume == 1_500_000
    assert first.open_interest is None
    assert first.provider == "CSV"
    assert first.instrument_key == "CSV|RELIANCE"
    assert first.timestamp.tzinfo is not None
    assert first.timestamp.date() == date(2024, 3, 6)


def test_rows_are_sorted_ascending_even_when_the_file_is_not():
    text = f"""{HEADER}
2024-03-08,ACC,10,11,9,10.5,100
2024-03-06,ACC,10,11,9,10.5,100
2024-03-07,ACC,10,11,9,10.5,100
"""
    dates = [c.session_date for c in parse(text).candles_by_symbol["ACC"]]
    assert dates == sorted(dates)


def test_header_is_case_and_order_insensitive():
    text = """Volume,CLOSE,Low,High,Open,Symbol,Date
1000,10.5,9,11,10,acc,2024-03-06
"""
    result = parse(text)
    assert result.symbols == ["ACC"]
    assert result.candles_by_symbol["ACC"][0].close == 10.5


def test_extra_columns_are_ignored_with_a_warning():
    text = f"""{HEADER},adj_close,notes
2024-03-06,ACC,10,11,9,10.5,1000,10.4,hello
"""
    result = parse(text)
    assert result.rows == 1
    assert any("extra column" in w for w in result.warnings)


def test_blank_rows_are_skipped_with_a_warning():
    text = f"""{HEADER}

2024-03-06,ACC,10,11,9,10.5,1000

"""
    result = parse(text)
    assert result.rows == 1
    assert any("blank row" in w for w in result.warnings)


@pytest.mark.parametrize(
    "value",
    ["2024-03-06", "06-03-2024", "06/03/2024", "2024/03/06", "06-Mar-2024", "2024-03-06T00:00:00"],
)
def test_supported_date_formats(value):
    text = f"{HEADER}\n{value},ACC,10,11,9,10.5,1000\n"
    assert parse(text).candles_by_symbol["ACC"][0].session_date == date(2024, 3, 6)


def test_utf8_bom_is_tolerated():
    result = parse_candles_csv(
        VALID.encode("utf-8-sig"), filename="candles.csv", max_bytes=MAX_BYTES, max_rows=MAX_ROWS
    )
    assert result.rows == 3


def test_symbols_are_normalised():
    text = f"{HEADER}\n2024-03-06,  reliance  ,10,11,9,10.5,1000\n"
    assert parse(text).symbols == ["RELIANCE"]


def test_filename_is_optional():
    assert parse(VALID, filename=None).rows == 3


def test_zero_volume_is_allowed():
    text = f"{HEADER}\n2024-03-06,ACC,10,11,9,10.5,0\n"
    assert parse(text).candles_by_symbol["ACC"][0].volume == 0.0


# --------------------------------------------------------------------------
# Rejections
# --------------------------------------------------------------------------


def test_missing_column_is_rejected():
    text = "date,symbol,open,high,low,close\n2024-03-06,ACC,10,11,9,10.5\n"
    error = expect_invalid(text)
    assert error.code == ErrorCode.CSV_INVALID
    assert "volume" in error.message


def test_wrong_header_is_rejected():
    text = "d,s,o,h,l,c,v\n2024-03-06,ACC,10,11,9,10.5,1000\n"
    error = expect_invalid(text)
    assert error.code == ErrorCode.CSV_INVALID
    assert "date" in error.message


def test_duplicate_required_column_is_rejected():
    text = "date,symbol,open,high,low,close,volume,close\n2024-03-06,ACC,10,11,9,10.5,1000,9\n"
    error = expect_invalid(text)
    assert "repeats" in error.message


def test_empty_file_is_rejected():
    error = expect_invalid("")
    assert error.code == ErrorCode.CSV_INVALID
    assert "empty" in error.message.lower()


def test_whitespace_only_file_is_rejected():
    assert "empty" in expect_invalid("   \n  \n").message.lower()


def test_header_without_data_rows_is_rejected():
    error = expect_invalid(f"{HEADER}\n")
    assert "no data rows" in error.message


def test_file_over_the_byte_limit_is_rejected():
    error = expect_invalid(VALID, max_bytes=10)
    assert error.code == ErrorCode.CSV_TOO_LARGE
    assert error.status_code == 413


def test_file_over_the_row_limit_is_rejected():
    error = expect_invalid(VALID, max_rows=2)
    assert error.code == ErrorCode.CSV_TOO_LARGE
    assert "2 data rows" in error.message


def test_unparseable_date_is_rejected_with_the_row_number():
    text = f"{HEADER}\n2024-03-06,ACC,10,11,9,10.5,1000\nnot-a-date,ACC,10,11,9,10.5,1000\n"
    error = expect_invalid(text)
    assert error.code == ErrorCode.CSV_INVALID
    assert "Row 3" in error.message
    assert "not-a-date" in error.message


def test_duplicate_symbol_and_date_is_rejected():
    text = f"{HEADER}\n2024-03-06,ACC,10,11,9,10.5,1000\n2024-03-06,acc,10,11,9,10.5,1000\n"
    error = expect_invalid(text)
    assert "duplicate" in error.message.lower()
    assert "ACC" in error.message


def test_non_numeric_price_is_rejected():
    text = f"{HEADER}\n2024-03-06,ACC,ten,11,9,10.5,1000\n"
    error = expect_invalid(text)
    assert "not a number" in error.message
    assert "open" in error.message


def test_non_numeric_volume_is_rejected():
    text = f"{HEADER}\n2024-03-06,ACC,10,11,9,10.5,lots\n"
    assert "volume" in expect_invalid(text).message


@pytest.mark.parametrize("price", ["0", "-1", "-0.5"])
def test_zero_or_negative_price_is_rejected(price):
    text = f"{HEADER}\n2024-03-06,ACC,{price},11,9,10.5,1000\n"
    error = expect_invalid(text)
    assert "greater than zero" in error.message


def test_high_below_low_is_rejected():
    text = f"{HEADER}\n2024-03-06,ACC,10,9,11,10.5,1000\n"
    error = expect_invalid(text)
    assert "below low" in error.message


def test_negative_volume_is_rejected():
    text = f"{HEADER}\n2024-03-06,ACC,10,11,9,10.5,-5\n"
    assert "negative" in expect_invalid(text).message


def test_empty_symbol_is_rejected():
    text = f"{HEADER}\n2024-03-06, ,10,11,9,10.5,1000\n"
    assert "symbol" in expect_invalid(text).message


def test_short_row_is_rejected():
    text = f"{HEADER}\n2024-03-06,ACC,10,11\n"
    assert "columns" in expect_invalid(text).message


def test_non_csv_extension_is_rejected():
    error = expect_invalid(VALID, filename="candles.xlsx")
    assert error.code == ErrorCode.CSV_INVALID
    assert ".csv" in error.message


def test_non_utf8_bytes_are_rejected():
    with pytest.raises(ValidationError) as excinfo:
        parse_candles_csv(
            b"date,symbol\n\xff\xfe\x00bad", filename="a.csv", max_bytes=MAX_BYTES, max_rows=10
        )
    assert excinfo.value.code == ErrorCode.CSV_INVALID


# --------------------------------------------------------------------------
# Filename sanitisation
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("candles.csv", "candles.csv"),
        ("../../etc/passwd", "passwd"),
        (r"C:\Users\me\Desktop\data.csv", "data.csv"),
        ("/tmp/../data.csv", "data.csv"),
        ("my file (1).csv", "my_file_1_.csv"),
        ("", "upload.csv"),
        ("...", "upload.csv"),
    ],
)
def test_sanitize_filename(raw, expected):
    result = sanitize_filename(raw)
    assert result == expected
    assert "/" not in result
    assert "\\" not in result


def test_traversal_filename_is_rejected_because_it_is_not_a_csv():
    error = expect_invalid(VALID, filename="../../etc/passwd")
    assert "passwd" in error.message
    assert "/" not in error.message


# --------------------------------------------------------------------------
# CsvProvider
# --------------------------------------------------------------------------


async def test_provider_synthesises_instruments():
    provider = CsvProvider(parse(VALID))
    instruments = await provider.fetch_instruments()

    assert [i.symbol for i in instruments] == ["RELIANCE", "TCS"]
    assert [i.instrument_key for i in instruments] == ["CSV|RELIANCE", "CSV|TCS"]
    assert all(i.provider == "CSV" and i.active for i in instruments)
    assert all(i.segment == "NSE_EQ" for i in instruments)


async def test_provider_returns_candles_within_the_window():
    provider = CsvProvider(parse(VALID))
    candles = await provider.fetch_daily_candles(
        "CSV|RELIANCE", "RELIANCE", date(2024, 3, 7), date(2024, 3, 31)
    )
    assert [c.session_date for c in candles] == [date(2024, 3, 7)]


async def test_provider_matches_a_lowercase_symbol():
    provider = CsvProvider(parse(VALID))
    candles = await provider.fetch_daily_candles(
        "CSV|RELIANCE", "reliance", date(2024, 1, 1), date(2024, 12, 31)
    )
    assert len(candles) == 2


async def test_provider_falls_back_to_the_instrument_key():
    provider = CsvProvider(parse(VALID))
    candles = await provider.fetch_daily_candles(
        "CSV|TCS", "", date(2024, 1, 1), date(2024, 12, 31)
    )
    assert [c.symbol for c in candles] == ["TCS"]


async def test_provider_returns_nothing_for_an_unknown_symbol():
    provider = CsvProvider(parse(VALID))
    assert (
        await provider.fetch_daily_candles("CSV|NOPE", "NOPE", date(2024, 1, 1), date(2024, 12, 31))
        == []
    )


def test_csv_instrument_key_normalises():
    assert csv_instrument_key(" reliance ") == "CSV|RELIANCE"
