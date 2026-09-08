"""Instrument-master helpers: filtering, symbol hygiene, benchmark resolution.

The Upstox master contains every tradable contract on every exchange. The
scanner only cares about NSE cash equity and NSE indices, so the filtering
rules live here - one place, easy to audit.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from app.data_providers.base import InstrumentRecord

#: Upstox segment for NSE cash equity.
NSE_EQUITY_SEGMENT = "NSE_EQ"

#: Upstox segment for NSE indices (Nifty 50 and friends).
NSE_INDEX_SEGMENT = "NSE_INDEX"

SUPPORTED_SEGMENTS: frozenset[str] = frozenset({NSE_EQUITY_SEGMENT, NSE_INDEX_SEGMENT})

#: ``instrument_type`` values that mean "cash equity" in the master.
#:
#: ``EQ`` is the ordinary rolling-settlement series and covers the large and
#: mid caps. The rest are the narrower NSE cash-market series, and every one of
#: them is a real, tradable share:
#:
#: * ``BE`` / ``BZ`` - trade-for-trade. Same shares, settled without netting,
#:   usually because the name is under surveillance. ``BZ`` in particular is
#:   where a stock lands after a PCA or a price-band action.
#: * ``SM`` / ``ST`` - the SME platform (``ST`` is its trade-for-trade tier).
#:
#: ``EQUITY``, ``ES`` and ``""`` are aliases seen from non-Upstox providers and
#: from the CSV provider, kept so a hand-built master still resolves.
#:
#: Deliberately absent: ``SG`` / ``GS`` / ``TB`` / ``N0``.. (government
#: securities, T-bills and debentures) and ``IV`` (InvITs). They live in the
#: ``NSE_EQ`` segment but they are not shares, and their candles would be
#: meaningless input to a momentum scan.
#:
#: Widening this set widens what a sync ingests. See
#: ``docs/DATA_NOTES.md`` on thin instruments before adding to it: SME and
#: trade-for-trade names are illiquid, and an illiquid series produces wide,
#: unstable Bollinger Bands on every distance lane.
EQUITY_INSTRUMENT_TYPES: frozenset[str] = frozenset(
    {"EQ", "EQUITY", "ES", "BE", "BZ", "SM", "ST", ""}
)

#: ``instrument_type`` values seen on index rows.
INDEX_INSTRUMENT_TYPES: frozenset[str] = frozenset({"INDEX", "IN", "EQ", ""})

_SPLIT_PATTERN = re.compile(r"[,;\r\n\t]+")
_WHITESPACE_PATTERN = re.compile(r"\s+")


def normalize_symbol(raw: str) -> str:
    """Trim, collapse internal whitespace and upper-case a symbol.

    ``"  nifty   50 "`` -> ``"NIFTY 50"``.
    """
    if raw is None:
        return ""
    return _WHITESPACE_PATTERN.sub(" ", str(raw).strip()).upper()


def parse_symbol_list(raw: str) -> list[str]:
    """Split a free-text symbol blob into a de-duplicated, ordered list.

    Accepts commas, semicolons, tabs and newlines as separators. Order is
    preserved so a user's paste keeps its shape in the results table.
    """
    if not raw:
        return []
    seen: set[str] = set()
    symbols: list[str] = []
    for chunk in _SPLIT_PATTERN.split(str(raw)):
        symbol = normalize_symbol(chunk)
        if not symbol or symbol in seen:
            continue
        seen.add(symbol)
        symbols.append(symbol)
    return symbols


def _clean(value: str | None) -> str:
    return (value or "").strip().upper()


def is_supported_instrument(record: InstrumentRecord) -> bool:
    """True for an active NSE cash-equity or NSE index record.

    Everything else - derivatives, BSE, MCX, currency, commodities - is
    rejected here so it never reaches the database or a scan.
    """
    if record is None or not record.active:
        return False
    if not (record.instrument_key or "").strip() or not (record.symbol or "").strip():
        return False

    segment = _clean(record.segment)
    if segment not in SUPPORTED_SEGMENTS:
        return False

    exchange = _clean(record.exchange)
    if exchange and not exchange.startswith("NSE"):
        return False

    instrument_type = _clean(record.instrument_type)
    if segment == NSE_EQUITY_SEGMENT:
        return instrument_type in EQUITY_INSTRUMENT_TYPES
    return instrument_type in INDEX_INSTRUMENT_TYPES


def _matches_name(record: InstrumentRecord, wanted: str) -> bool:
    candidates = {normalize_symbol(record.symbol), normalize_symbol(record.name)}
    if wanted in candidates:
        return True
    compact = wanted.replace(" ", "")
    return any(candidate.replace(" ", "") == compact for candidate in candidates if candidate)


def resolve_benchmark(
    records: Sequence[InstrumentRecord],
    preferred_key: str,
    symbol: str,
) -> InstrumentRecord | None:
    """Find the benchmark index in a fetched instrument master.

    Tries the configured ``instrument_key`` first (exact, then case-insensitive),
    then falls back to matching the symbol/name among NSE index rows. Returns
    ``None`` when nothing matches so the caller can raise
    ``BENCHMARK_NOT_RESOLVED`` instead of trusting a hardcoded key.
    """
    if not records:
        return None

    key = (preferred_key or "").strip()
    if key:
        for record in records:
            if record.instrument_key == key:
                return record
        lowered = key.lower()
        for record in records:
            if (record.instrument_key or "").strip().lower() == lowered:
                return record

    wanted = normalize_symbol(symbol)
    if not wanted:
        return None

    indices = [r for r in records if _clean(r.segment) == NSE_INDEX_SEGMENT and r.active]
    for record in indices:
        if _matches_name(record, wanted):
            return record
    for record in records:
        if record.active and _matches_name(record, wanted):
            return record
    return None
