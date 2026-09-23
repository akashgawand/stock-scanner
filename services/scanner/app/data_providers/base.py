"""Provider-agnostic market data contract.

Every provider-specific quirk (Upstox URL shapes, CSV parsing) stays behind
this interface, so swapping or adding a provider never touches the scanner.
"""

from __future__ import annotations

import abc
import asyncio
from collections.abc import Sequence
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
class DailyCandleRequest:
    """One provider-agnostic daily-candle fetch request."""

    instrument_key: str
    symbol: str
    from_date: date
    to_date: date


@dataclass(frozen=True, slots=True)
class DailyCandleResult:
    """One result from a multi-instrument daily-candle fetch."""

    instrument_key: str
    symbol: str
    candles: tuple[NormalizedCandle, ...] = ()
    error: Exception | None = None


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
    daily_candle_batch_size = 1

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

    async def fetch_daily_candles_many(
        self,
        requests: Sequence[DailyCandleRequest],
        *,
        max_concurrency: int,
    ) -> list[DailyCandleResult]:
        """Fetch several daily ranges while preserving per-symbol failures.

        Providers without a bulk endpoint automatically retain the existing
        per-instrument behavior. Providers with a native bulk endpoint may
        override this method and raise ``daily_candle_batch_size``.
        """
        semaphore = asyncio.Semaphore(max(1, int(max_concurrency)))

        async def one(request: DailyCandleRequest) -> DailyCandleResult:
            async with semaphore:
                try:
                    candles = await self.fetch_daily_candles(
                        request.instrument_key,
                        request.symbol,
                        request.from_date,
                        request.to_date,
                    )
                except Exception as exc:  # returned per symbol, like the sync service
                    return DailyCandleResult(
                        instrument_key=request.instrument_key,
                        symbol=request.symbol,
                        error=exc,
                    )
                return DailyCandleResult(
                    instrument_key=request.instrument_key,
                    symbol=request.symbol,
                    candles=tuple(candles),
                )

        return list(await asyncio.gather(*(one(request) for request in requests)))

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
