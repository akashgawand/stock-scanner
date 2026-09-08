"""Provider-agnostic market data contract.

Every provider-specific quirk (Upstox URL shapes, CSV parsing) stays behind
this interface, so swapping or adding a provider never touches the scanner.
"""

from __future__ import annotations

import abc
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Any


class ProviderName(StrEnum):
    UPSTOX = "UPSTOX"
    CSV = "CSV"


@dataclass(frozen=True, slots=True)
class InstrumentRecord:
    """One row of the provider's instrument master."""

    provider: str
    instrument_key: str
    exchange: str
    segment: str
    symbol: str
    name: str
    instrument_type: str
    isin: str | None = None
    active: bool = True
    raw_metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class NormalizedCandle:
    """A provider candle after normalisation.

    ``session_date`` is the NSE trading date derived from ``timestamp`` in
    ``Asia/Kolkata``. ``timestamp`` is always timezone-aware.
    """

    instrument_key: str
    symbol: str
    session_date: date
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    open_interest: float | None
    provider: str
    fetched_at: datetime


@dataclass(frozen=True, slots=True)
class FundamentalHistoryPoint:
    period: str
    value: float
    change_pct: float | None = None


@dataclass(frozen=True, slots=True)
class CompanyIncome:
    revenue: tuple[FundamentalHistoryPoint, ...]
    net_profit: tuple[FundamentalHistoryPoint, ...]


@dataclass(frozen=True, slots=True)
class ShareHolding:
    category: str
    history: tuple[FundamentalHistoryPoint, ...]


@dataclass(frozen=True, slots=True)
class KeyRatio:
    name: str
    company_value: float
    sector_value: float


class MarketDataProvider(abc.ABC):
    """Interface the sync service depends on."""

    name: ProviderName

    @abc.abstractmethod
    async def fetch_instruments(self) -> list[InstrumentRecord]:
        """Return the provider's full active instrument master."""

    @abc.abstractmethod
    async def fetch_daily_candles(
        self,
        instrument_key: str,
        symbol: str,
        from_date: date,
        to_date: date,
    ) -> list[NormalizedCandle]:
        """Return completed daily candles in ``[from_date, to_date]``,
        sorted ascending by ``session_date`` and free of duplicates.

        Raises ``ProviderError`` for transport/provider failures and
        ``AuthExpiredError`` when the access token is no longer valid.
        """

    async def fetch_weekly_candles(
        self,
        instrument_key: str,
        symbol: str,
        from_date: date,
        to_date: date,
    ) -> list[NormalizedCandle]:
        """Return provider-native weekly candles when supported."""
        raise NotImplementedError

    async def fetch_income_statement(self, isin: str) -> CompanyIncome:
        raise NotImplementedError

    async def fetch_share_holdings(self, isin: str) -> tuple[ShareHolding, ...]:
        raise NotImplementedError

    async def fetch_key_ratios(self, isin: str) -> tuple[KeyRatio, ...]:
        raise NotImplementedError

    async def aclose(self) -> None:  # pragma: no cover - default no-op
        """Release any held network resources."""
        return None
