"""Market data providers.

``base`` defines the contract; ``upstox`` and ``csv_provider`` implement it.
Import from here so callers never depend on a provider module directly.
"""

from __future__ import annotations

from app.data_providers.base import (
    DailyCandleRequest,
    DailyCandleResult,
    InstrumentRecord,
    MarketDataProvider,
    NormalizedCandle,
    ProviderName,
)
from app.data_providers.csv_provider import (
    CsvParseResult,
    CsvProvider,
    csv_instrument_key,
    parse_candles_csv,
    sanitize_filename,
)
from app.data_providers.http import ResilientClient
from app.data_providers.instruments import (
    NSE_EQUITY_SEGMENT,
    NSE_INDEX_SEGMENT,
    is_supported_instrument,
    normalize_symbol,
    parse_symbol_list,
    resolve_benchmark,
)
from app.data_providers.upstox import (
    UpstoxProvider,
    normalize_candle_rows,
    parse_instrument_master,
)

__all__ = [
    "NSE_EQUITY_SEGMENT",
    "NSE_INDEX_SEGMENT",
    "CsvParseResult",
    "CsvProvider",
    "DailyCandleRequest",
    "DailyCandleResult",
    "InstrumentRecord",
    "MarketDataProvider",
    "NormalizedCandle",
    "ProviderName",
    "ResilientClient",
    "UpstoxProvider",
    "csv_instrument_key",
    "is_supported_instrument",
    "normalize_candle_rows",
    "normalize_symbol",
    "parse_candles_csv",
    "parse_instrument_master",
    "parse_symbol_list",
    "resolve_benchmark",
    "sanitize_filename",
]
