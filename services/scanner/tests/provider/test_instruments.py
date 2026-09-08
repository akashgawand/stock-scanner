"""Instrument filtering, symbol hygiene and benchmark resolution."""

from __future__ import annotations

import pytest
from app.data_providers.base import InstrumentRecord
from app.data_providers.instruments import (
    NSE_EQUITY_SEGMENT,
    NSE_INDEX_SEGMENT,
    is_supported_instrument,
    normalize_symbol,
    parse_symbol_list,
    resolve_benchmark,
)


def record(**overrides) -> InstrumentRecord:
    base = {
        "provider": "UPSTOX",
        "instrument_key": "NSE_EQ|INE002A01018",
        "exchange": "NSE",
        "segment": NSE_EQUITY_SEGMENT,
        "symbol": "RELIANCE",
        "name": "RELIANCE INDUSTRIES LTD",
        "instrument_type": "EQ",
        "isin": "INE002A01018",
        "active": True,
    }
    base.update(overrides)
    return InstrumentRecord(**base)


NIFTY = record(
    instrument_key="NSE_INDEX|Nifty 50",
    segment=NSE_INDEX_SEGMENT,
    symbol="NIFTY 50",
    name="Nifty 50",
    instrument_type="INDEX",
    isin=None,
)


# --------------------------------------------------------------------------
# normalize_symbol / parse_symbol_list
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("reliance", "RELIANCE"),
        ("  tcs  ", "TCS"),
        ("nifty   50", "NIFTY 50"),
        ("nifty\t50", "NIFTY 50"),
        ("nifty\n50", "NIFTY 50"),
        ("M&M", "M&M"),
        ("bajaj-auto", "BAJAJ-AUTO"),
        ("", ""),
        ("   ", ""),
    ],
)
def test_normalize_symbol(raw, expected):
    assert normalize_symbol(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("RELIANCE,TCS", ["RELIANCE", "TCS"]),
        ("reliance, tcs , infy", ["RELIANCE", "TCS", "INFY"]),
        ("RELIANCE\nTCS\r\nINFY", ["RELIANCE", "TCS", "INFY"]),
        ("RELIANCE;TCS;INFY", ["RELIANCE", "TCS", "INFY"]),
        ("RELIANCE,tcs,RELIANCE", ["RELIANCE", "TCS"]),
        ("TCS,,,RELIANCE", ["TCS", "RELIANCE"]),
        (",,,", []),
        ("", []),
        ("   ", []),
        ("nifty 50, bank nifty", ["NIFTY 50", "BANK NIFTY"]),
    ],
)
def test_parse_symbol_list(raw, expected):
    assert parse_symbol_list(raw) == expected


def test_parse_symbol_list_preserves_paste_order():
    assert parse_symbol_list("ZEEL,ACC,TCS") == ["ZEEL", "ACC", "TCS"]


# --------------------------------------------------------------------------
# is_supported_instrument
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "candidate",
    [
        record(),
        record(instrument_type="EQUITY"),
        record(instrument_type=""),
        NIFTY,
        record(segment="nse_eq", exchange="nse"),
        record(
            instrument_key="NSE_INDEX|Nifty Bank",
            segment=NSE_INDEX_SEGMENT,
            symbol="NIFTY BANK",
            instrument_type="",
        ),
    ],
)
def test_supported_instruments(candidate):
    assert is_supported_instrument(candidate) is True


@pytest.mark.parametrize(
    "candidate",
    [
        record(active=False),
        record(segment="NSE_FO", instrument_type="FUT"),
        record(segment="BSE_EQ", exchange="BSE"),
        record(segment="MCX_FO", exchange="MCX"),
        record(segment="NCD_FO", exchange="NSE"),
        record(segment=""),
        record(symbol=""),
        record(instrument_key=""),
        record(instrument_type="PREFSHARES"),
    ],
)
def test_unsupported_instruments(candidate):
    assert is_supported_instrument(candidate) is False


# --------------------------------------------------------------------------
# resolve_benchmark
# --------------------------------------------------------------------------


def test_benchmark_by_exact_instrument_key():
    resolved = resolve_benchmark([record(), NIFTY], "NSE_INDEX|Nifty 50", "NIFTY 50")
    assert resolved is NIFTY


def test_benchmark_by_case_insensitive_key():
    resolved = resolve_benchmark([record(), NIFTY], "nse_index|nifty 50", "NIFTY 50")
    assert resolved is NIFTY


def test_benchmark_falls_back_to_the_symbol_when_the_key_changed():
    resolved = resolve_benchmark([record(), NIFTY], "NSE_INDEX|Nifty50Renamed", "Nifty 50")
    assert resolved is NIFTY


def test_benchmark_matches_a_spaceless_symbol():
    compact = InstrumentRecord(
        provider="UPSTOX",
        instrument_key="NSE_INDEX|NIFTY50",
        exchange="NSE",
        segment=NSE_INDEX_SEGMENT,
        symbol="NIFTY50",
        name="NIFTY50",
        instrument_type="INDEX",
    )
    assert resolve_benchmark([record(), compact], "NSE_INDEX|Nifty 50", "NIFTY 50") is compact


def test_benchmark_prefers_an_index_over_an_equity_of_the_same_name():
    equity_lookalike = record(symbol="NIFTY 50", segment=NSE_EQUITY_SEGMENT)
    resolved = resolve_benchmark([equity_lookalike, NIFTY], "NSE_INDEX|missing", "NIFTY 50")
    assert resolved is NIFTY


def test_benchmark_returns_none_when_absent():
    assert resolve_benchmark([record()], "NSE_INDEX|Nifty 50", "NIFTY 50") is None


def test_benchmark_returns_none_for_an_empty_master():
    assert resolve_benchmark([], "NSE_INDEX|Nifty 50", "NIFTY 50") is None


def test_benchmark_ignores_inactive_rows():
    retired = InstrumentRecord(
        provider="UPSTOX",
        instrument_key="NSE_INDEX|Nifty 50",
        exchange="NSE",
        segment=NSE_INDEX_SEGMENT,
        symbol="NIFTY 50",
        name="Nifty 50",
        instrument_type="INDEX",
        active=False,
    )
    assert resolve_benchmark([retired], "NSE_INDEX|other", "NIFTY 50") is None
