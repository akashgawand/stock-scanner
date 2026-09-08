"""CSV fallback provider.

Lets a user scan without an Upstox connection by uploading daily OHLCV data.
Because the file comes from a browser, every byte is treated as hostile: size
and row caps are enforced before parsing, the filename is never used as a path,
and each field is validated with a message that says exactly which row is wrong.

Required header (case-insensitive, any order)::

    date,symbol,open,high,low,close,volume
"""

from __future__ import annotations

import csv
import io
import logging
import math
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from typing import Any

from app.core.config import IST
from app.core.errors import ErrorCode, ValidationError
from app.data_providers.base import (
    InstrumentRecord,
    MarketDataProvider,
    NormalizedCandle,
    ProviderName,
)
from app.data_providers.instruments import NSE_EQUITY_SEGMENT, normalize_symbol

logger = logging.getLogger(__name__)

#: Columns the file must provide.
REQUIRED_COLUMNS: tuple[str, ...] = ("date", "symbol", "open", "high", "low", "close", "volume")

#: Date formats accepted for the ``date`` column, tried in order.
DATE_FORMATS: tuple[str, ...] = (
    "%Y-%m-%d",
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%Y/%m/%d",
    "%d-%b-%Y",
    "%d %b %Y",
    "%b %d, %Y",
)

#: Synthetic instrument-key prefix for CSV symbols.
CSV_KEY_PREFIX = "CSV"

_UNSAFE_FILENAME = re.compile(r"[^A-Za-z0-9._-]+")


def _invalid(message: str) -> ValidationError:
    return ValidationError(message, code=ErrorCode.CSV_INVALID)


def _too_large(message: str) -> ValidationError:
    return ValidationError(message, code=ErrorCode.CSV_TOO_LARGE, status_code=413)


def sanitize_filename(filename: str) -> str:
    """Reduce a user-supplied filename to a bare, safe basename.

    Directory components from either platform are discarded - an upload named
    ``../../etc/passwd`` becomes ``passwd``. The result is only ever used in
    messages and metadata, never as a path.
    """
    base = str(filename or "").replace("\\", "/").split("/")[-1].strip()
    base = base.split("\0", 1)[0]
    base = _UNSAFE_FILENAME.sub("_", base).strip("._")
    return base[:120] or "upload.csv"


def csv_instrument_key(symbol: str) -> str:
    """Return the synthetic instrument key for a CSV symbol."""
    return f"{CSV_KEY_PREFIX}|{normalize_symbol(symbol)}"


@dataclass(frozen=True, slots=True)
class CsvParseResult:
    """Outcome of parsing an uploaded candle CSV."""

    candles_by_symbol: dict[str, list[NormalizedCandle]]
    symbols: list[str]
    rows: int
    warnings: list[str]


def _parse_date(value: str, *, line: int) -> date:
    text = (value or "").strip()
    if not text:
        raise _invalid(f"Row {line}: the 'date' column is empty.")
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError as exc:
        raise _invalid(
            f"Row {line}: '{text}' is not a date the scanner understands. "
            "Use YYYY-MM-DD (for example 2024-03-15)."
        ) from exc


def _parse_number(value: str, *, column: str, line: int) -> float:
    text = (value or "").strip().replace(",", "")
    if not text:
        raise _invalid(f"Row {line}: the '{column}' column is empty.")
    try:
        number = float(text)
    except ValueError as exc:
        raise _invalid(f"Row {line}: '{text}' in column '{column}' is not a number.") from exc
    if not math.isfinite(number):
        raise _invalid(f"Row {line}: the '{column}' value must be a finite number.")
    return number


def _read_header(reader: Any) -> tuple[list[str], int]:
    """Return the normalised header cells and the line number they came from."""
    line = 0
    for cells in reader:
        line += 1
        if not cells or all(not str(cell).strip() for cell in cells):
            continue
        header = [str(cell).strip().lstrip("﻿").lower() for cell in cells]
        return header, line
    raise _invalid("The uploaded CSV is empty.")


def _validate_header(header: list[str]) -> tuple[dict[str, int], list[str]]:
    warnings: list[str] = []
    index: dict[str, int] = {}
    duplicates: list[str] = []
    for position, name in enumerate(header):
        if not name:
            continue
        if name in index:
            if name in REQUIRED_COLUMNS:
                duplicates.append(name)
            continue
        index[name] = position
    if duplicates:
        raise _invalid(
            "The CSV header repeats required column(s): "
            + ", ".join(sorted(set(duplicates)))
            + ". Each column may appear only once."
        )

    missing = [column for column in REQUIRED_COLUMNS if column not in index]
    if missing:
        raise _invalid(
            "The CSV header is missing required column(s): "
            + ", ".join(missing)
            + ". Expected: date,symbol,open,high,low,close,volume."
        )

    extras = sorted(name for name in index if name not in REQUIRED_COLUMNS)
    if extras:
        warnings.append(f"Ignored {len(extras)} extra column(s): {', '.join(extras[:10])}.")
    return index, warnings


def parse_candles_csv(
    data: bytes,
    *,
    filename: str | None = None,
    max_bytes: int,
    max_rows: int,
) -> CsvParseResult:
    """Validate and parse an uploaded daily-candle CSV.

    Raises ``ValidationError`` with ``CSV_INVALID`` or ``CSV_TOO_LARGE`` and a
    message naming the offending row, so the user can fix the file directly.
    """
    if filename is not None:
        safe_name = sanitize_filename(filename)
        if not safe_name.lower().endswith(".csv"):
            raise _invalid(
                f"'{safe_name}' is not a .csv file. Upload a comma-separated file with a "
                ".csv extension."
            )

    if data is None:
        raise _invalid("The uploaded CSV is empty.")
    if len(data) > max_bytes:
        raise _too_large(
            f"The uploaded file is {len(data):,} bytes, over the "
            f"{max_bytes:,} byte limit. Split it into smaller files."
        )
    if not data.strip():
        raise _invalid("The uploaded CSV is empty.")

    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise _invalid(
            "The uploaded CSV is not valid UTF-8 text. Re-export it as UTF-8 CSV."
        ) from exc

    reader = csv.reader(io.StringIO(text, newline=""))
    header, header_line = _read_header(reader)
    index, warnings = _validate_header(header)

    fetched_at = datetime.now(UTC)
    by_symbol: dict[str, dict[date, NormalizedCandle]] = {}
    seen: set[tuple[str, date]] = set()
    blank_rows = 0
    accepted = 0
    line = header_line
    required_width = max(index[column] for column in REQUIRED_COLUMNS) + 1

    for cells in reader:
        line += 1
        if not cells or all(not str(cell).strip() for cell in cells):
            blank_rows += 1
            continue
        accepted += 1
        if accepted > max_rows:
            raise _too_large(
                f"The uploaded file has more than {max_rows:,} data rows. "
                "Split it into smaller files."
            )
        if len(cells) < required_width:
            raise _invalid(
                f"Row {line}: expected at least {required_width} columns but found {len(cells)}."
            )

        symbol = normalize_symbol(cells[index["symbol"]])
        if not symbol:
            raise _invalid(f"Row {line}: the 'symbol' column is empty.")
        session_date = _parse_date(cells[index["date"]], line=line)

        key = (symbol, session_date)
        if key in seen:
            raise _invalid(
                f"Row {line}: duplicate entry for {symbol} on {session_date.isoformat()}. "
                "Each symbol may appear once per date."
            )
        seen.add(key)

        open_ = _parse_number(cells[index["open"]], column="open", line=line)
        high = _parse_number(cells[index["high"]], column="high", line=line)
        low = _parse_number(cells[index["low"]], column="low", line=line)
        close = _parse_number(cells[index["close"]], column="close", line=line)
        volume = _parse_number(cells[index["volume"]], column="volume", line=line)

        for column, value in (("open", open_), ("high", high), ("low", low), ("close", close)):
            if value <= 0:
                raise _invalid(
                    f"Row {line}: the '{column}' price must be greater than zero (found {value:g})."
                )
        if not low <= min(open_, close) <= max(open_, close) <= high:
            reason = "high is below low" if high < low else "inconsistent OHLC range"
            raise _invalid(f"Row {line}: {reason} for {symbol} on {session_date.isoformat()}.")
        if volume < 0:
            raise _invalid(f"Row {line}: volume cannot be negative (found {volume:g}).")

        by_symbol.setdefault(symbol, {})[session_date] = NormalizedCandle(
            instrument_key=csv_instrument_key(symbol),
            symbol=symbol,
            session_date=session_date,
            timestamp=datetime.combine(session_date, time(0, 0), tzinfo=IST),
            open=open_,
            high=high,
            low=low,
            close=close,
            volume=volume,
            open_interest=None,
            provider=ProviderName.CSV.value,
            fetched_at=fetched_at,
        )

    if accepted == 0:
        raise _invalid("The uploaded CSV has a header but no data rows.")
    if blank_rows:
        warnings.append(f"Skipped {blank_rows} blank row(s).")

    candles_by_symbol = {
        symbol: [rows[key] for key in sorted(rows)] for symbol, rows in by_symbol.items()
    }
    symbols = sorted(candles_by_symbol)
    logger.info("Parsed CSV upload: %d rows across %d symbols", accepted, len(symbols))
    return CsvParseResult(
        candles_by_symbol=candles_by_symbol,
        symbols=symbols,
        rows=accepted,
        warnings=warnings,
    )


class CsvProvider(MarketDataProvider):
    """Serve candles that were already parsed from an upload."""

    name = ProviderName.CSV

    def __init__(self, parsed: CsvParseResult) -> None:
        self._parsed = parsed

    def __repr__(self) -> str:  # pragma: no cover - diagnostics only
        return f"CsvProvider(symbols={len(self._parsed.symbols)}, rows={self._parsed.rows})"

    @property
    def parsed(self) -> CsvParseResult:
        return self._parsed

    async def fetch_instruments(self) -> list[InstrumentRecord]:
        """Synthesise one instrument per CSV symbol."""
        return [
            InstrumentRecord(
                provider=ProviderName.CSV.value,
                instrument_key=csv_instrument_key(symbol),
                exchange="NSE",
                segment=NSE_EQUITY_SEGMENT,
                symbol=symbol,
                name=symbol,
                instrument_type="EQ",
                isin=None,
                active=True,
                raw_metadata={"source": ProviderName.CSV.value},
            )
            for symbol in self._parsed.symbols
        ]

    async def fetch_daily_candles(
        self,
        instrument_key: str,
        symbol: str,
        from_date: date,
        to_date: date,
    ) -> list[NormalizedCandle]:
        """Return the uploaded candles for one symbol inside the date window."""
        wanted = normalize_symbol(symbol)
        if not wanted and instrument_key:
            wanted = normalize_symbol(str(instrument_key).split("|", 1)[-1])
        candles = self._parsed.candles_by_symbol.get(wanted, [])
        return [c for c in candles if from_date <= c.session_date <= to_date]
