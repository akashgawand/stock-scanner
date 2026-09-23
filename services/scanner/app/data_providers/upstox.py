"""Upstox market-data provider.

Verified against the current Upstox developer documentation (August 2026).

Historical daily candles (V3)::

    GET {api_base}/v3/historical-candle/{instrument_key}/days/1/{to_date}/{from_date}
    Authorization: Bearer <access_token>

    {"status": "success",
     "data": {"candles": [["2025-01-01T00:00:00+05:30", o, h, l, c, volume, oi], ...]}}

Finalized incremental daily snapshots use the bulk OHLC V3 endpoint::

    GET {api_base}/v3/market-quote/ohlc?instrument_key=<comma-separated-keys>&interval=1d

The response carries ``prev_ohlc`` and ``live_ohlc`` with millisecond timestamps.
The sync service only selects this path after its configured market finalization.

``instrument_key`` contains a ``|`` and is percent-encoded into the path
(``NSE_EQ%7CINE848E01016``), exactly as the documented sample request shows.
The documented sample is small and its ordering is not authoritative, and the
live API has historically returned newest-first, so normalisation sorts
ascending unconditionally - correct under either ordering.

Instrument master: public gzipped JSON at ``settings.upstox_instruments_url``.
It needs no authorization, so no bearer token is attached to that request.

Security: the access token is only ever sent as an ``Authorization`` header. It
never appears in a URL, a log line, an exception message or a ``repr``.
"""

from __future__ import annotations

import asyncio
import gzip
import json
import logging
import math
from collections.abc import Awaitable, Callable, Iterable, Sequence
from datetime import UTC, date, datetime, timedelta
from threading import Event, Lock
from time import monotonic
from typing import Any
from urllib.parse import quote

from app.core.config import IST, Settings, get_settings
from app.core.errors import ErrorCode, NotConnectedError, ProviderError, ValidationError
from app.data_providers.base import (
    CompanyIncome,
    DailyCandleRequest,
    DailyCandleResult,
    FundamentalHistoryPoint,
    InstrumentRecord,
    KeyRatio,
    MarketDataProvider,
    NormalizedCandle,
    ProviderName,
    ShareHolding,
)
from app.data_providers.http import ResilientClient

logger = logging.getLogger(__name__)

CANDLE_INTERVAL = "1"
OHLC_QUOTE_BATCH_SIZE = 500
QUOTA_COOLDOWN_SECONDS = 30 * 60


class _HistoricalRequestPacer:
    """One process-wide, evenly-spaced lane for Upstox candle requests."""

    def __init__(self, requests_per_minute: int) -> None:
        self._interval = 60 / max(1, requests_per_minute)
        self._lock = Lock()
        self._next_request_at = 0.0
        self._paused_until = 0.0

    async def wait(self, cancelled: Event | None) -> None:
        with self._lock:
            now = monotonic()
            target = max(now, self._next_request_at, self._paused_until)
            self._next_request_at = target + self._interval
        while True:
            if cancelled is not None and cancelled.is_set():
                raise asyncio.CancelledError
            remaining = target - monotonic()
            if remaining <= 0:
                return
            await asyncio.sleep(min(remaining, 0.5))

    async def pause(self, seconds: float) -> datetime:
        with self._lock:
            now = monotonic()
            self._paused_until = max(self._paused_until, now + max(0.0, seconds))
            self._next_request_at = max(self._next_request_at, self._paused_until)
            remaining = max(0.0, self._paused_until - now)
        return datetime.now(UTC) + timedelta(seconds=remaining)


_PACERS: dict[int, _HistoricalRequestPacer] = {}


def _historical_pacer(requests_per_minute: int) -> _HistoricalRequestPacer:
    rate = max(1, int(requests_per_minute))
    if rate not in _PACERS:
        _PACERS[rate] = _HistoricalRequestPacer(rate)
    return _PACERS[rate]


#: gzip magic number - the master is served pre-compressed.
_GZIP_MAGIC = b"\x1f\x8b"

#: Raw master keys worth keeping alongside the normalised record.
_METADATA_KEYS: tuple[str, ...] = (
    "security_type",
    "exchange_token",
    "lot_size",
    "tick_size",
    "short_name",
    "freeze_quantity",
)


def _first_str(raw: dict[str, Any], *keys: str) -> str:
    """Return the first non-empty string among ``keys`` - shapes differ per row."""
    for key in keys:
        value = raw.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, int | float) and not isinstance(value, bool):
            return str(value)
    return ""


def _bad_response(message: str, **details: Any) -> ProviderError:
    return ProviderError(
        message,
        code=ErrorCode.PROVIDER_BAD_RESPONSE,
        details=details,
        retryable=False,
    )


def _invalid_candle(message: str, **details: Any) -> ProviderError:
    return ProviderError(
        message,
        code=ErrorCode.INVALID_CANDLE_DATA,
        details=details,
        retryable=False,
    )


def _fundamental_number(value: Any, *, field: str, isin: str) -> float:
    if isinstance(value, bool) or value is None:
        raise _bad_response(f"Upstox fundamental field '{field}' is not numeric.", isin=isin)
    text = str(value).strip().replace(",", "").removesuffix("%")
    try:
        number = float(text)
    except ValueError as exc:
        raise _bad_response(
            f"Upstox fundamental field '{field}' is not numeric.", isin=isin
        ) from exc
    if not math.isfinite(number):
        raise _bad_response(f"Upstox fundamental field '{field}' is not finite.", isin=isin)
    return number


def _fundamental_data(payload: Any, *, endpoint: str, isin: str) -> Any:
    if not isinstance(payload, dict):
        raise _bad_response(
            "Upstox fundamentals response is not a JSON object.",
            endpoint=endpoint,
            isin=isin,
        )
    status = payload.get("status")
    if isinstance(status, str) and status.lower() not in {"success", "ok"}:
        raise _bad_response(
            f"Upstox fundamentals response reported status '{status}'.",
            endpoint=endpoint,
            isin=isin,
        )
    if "data" not in payload:
        raise _bad_response(
            "Upstox fundamentals response has no 'data' field.",
            endpoint=endpoint,
            isin=isin,
        )
    return payload["data"]


def _history_points(value: Any, *, field: str, isin: str) -> tuple[FundamentalHistoryPoint, ...]:
    if not isinstance(value, list):
        raise _bad_response(f"Upstox fundamental field '{field}' is not a list.", isin=isin)
    points: list[FundamentalHistoryPoint] = []
    for item in value:
        if not isinstance(item, dict) or not str(item.get("period", "")).strip():
            raise _bad_response(
                f"Upstox fundamental field '{field}' has an invalid history row.",
                isin=isin,
            )
        change = item.get("change")
        points.append(
            FundamentalHistoryPoint(
                period=str(item["period"]).strip(),
                value=_fundamental_number(item.get("value"), field=f"{field}.value", isin=isin),
                change_pct=(
                    _fundamental_number(change, field=f"{field}.change", isin=isin)
                    if change is not None
                    else None
                ),
            )
        )
    return tuple(points)


def parse_income_statement(payload: Any, *, isin: str) -> CompanyIncome:
    data = _fundamental_data(payload, endpoint="income-statement", isin=isin)
    if not isinstance(data, dict) or not isinstance(data.get("income_statement"), list):
        raise _bad_response("Upstox income statement has an invalid shape.", isin=isin)
    categories: dict[str, tuple[FundamentalHistoryPoint, ...]] = {}
    for item in data["income_statement"]:
        if not isinstance(item, dict):
            raise _bad_response("Upstox income statement contains an invalid row.", isin=isin)
        category = str(item.get("category", "")).strip().lower()
        if category in {"revenue", "net_profit"}:
            categories[category] = _history_points(item.get("history"), field=category, isin=isin)
    return CompanyIncome(
        revenue=categories.get("revenue", ()),
        net_profit=categories.get("net_profit", ()),
    )


def parse_share_holdings(payload: Any, *, isin: str) -> tuple[ShareHolding, ...]:
    data = _fundamental_data(payload, endpoint="share-holdings", isin=isin)
    if not isinstance(data, list):
        raise _bad_response("Upstox share holdings have an invalid shape.", isin=isin)
    holdings: list[ShareHolding] = []
    for item in data:
        if not isinstance(item, dict) or not str(item.get("category", "")).strip():
            raise _bad_response("Upstox share holdings contain an invalid row.", isin=isin)
        category = str(item["category"]).strip().lower()
        holdings.append(
            ShareHolding(
                category=category,
                history=_history_points(item.get("history"), field=category, isin=isin),
            )
        )
    return tuple(holdings)


def parse_key_ratios(payload: Any, *, isin: str) -> tuple[KeyRatio, ...]:
    data = _fundamental_data(payload, endpoint="key-ratios", isin=isin)
    if not isinstance(data, list):
        raise _bad_response("Upstox key ratios have an invalid shape.", isin=isin)
    ratios: list[KeyRatio] = []
    for item in data:
        if not isinstance(item, dict) or not str(item.get("name", "")).strip():
            raise _bad_response("Upstox key ratios contain an invalid row.", isin=isin)
        name = str(item["name"]).strip().upper()
        ratios.append(
            KeyRatio(
                name=name,
                company_value=_fundamental_number(
                    item.get("company_value"), field=f"{name}.company_value", isin=isin
                ),
                sector_value=_fundamental_number(
                    item.get("sector_value"), field=f"{name}.sector_value", isin=isin
                ),
            )
        )
    return tuple(ratios)


def _parse_timestamp(value: Any, *, instrument_key: str) -> datetime:
    """Parse an ISO-8601 candle timestamp into an aware datetime."""
    if not isinstance(value, str) or not value.strip():
        raise _bad_response(
            "Upstox candle is missing an ISO-8601 timestamp.",
            instrument_key=instrument_key,
        )
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise _bad_response(
            "Upstox candle timestamp is not ISO-8601.",
            instrument_key=instrument_key,
        ) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=IST)
    return parsed


def _parse_price(value: Any, *, field: str, instrument_key: str) -> float:
    """Parse and validate one OHLC value."""
    if isinstance(value, bool) or value is None:
        raise _bad_response(
            f"Upstox candle field '{field}' is not numeric.",
            instrument_key=instrument_key,
        )
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise _bad_response(
            f"Upstox candle field '{field}' is not numeric.",
            instrument_key=instrument_key,
        ) from exc
    if not math.isfinite(number) or number <= 0:
        raise _invalid_candle(
            f"Upstox candle field '{field}' is not a positive finite price.",
            instrument_key=instrument_key,
            field=field,
        )
    return number


def _parse_volume(value: Any, *, instrument_key: str) -> float:
    if value is None:
        return 0.0
    if isinstance(value, bool):
        raise _bad_response("Upstox candle volume is not numeric.", instrument_key=instrument_key)
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise _bad_response(
            "Upstox candle volume is not numeric.",
            instrument_key=instrument_key,
        ) from exc
    if not math.isfinite(number) or number < 0:
        raise _invalid_candle(
            "Upstox candle volume is negative or non-finite.",
            instrument_key=instrument_key,
        )
    return number


def _parse_open_interest(row: Sequence[Any], *, instrument_key: str) -> float | None:
    if len(row) < 7:
        return None
    value = row[6]
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise _bad_response(
            "Upstox candle open interest is not numeric.",
            instrument_key=instrument_key,
        ) from exc
    return number if math.isfinite(number) else None


def normalize_candle_rows(
    rows: Iterable[Any],
    *,
    instrument_key: str,
    symbol: str,
    fetched_at: datetime,
) -> list[NormalizedCandle]:
    """Convert raw V3 candle rows into validated, ascending ``NormalizedCandle``.

    * Timestamps are converted to ``Asia/Kolkata``; the IST calendar date is the
      session date (a 2025-01-01T00:00+05:30 candle is 2024-12-31 in UTC but is
      unambiguously the 1 January session).
    * Duplicate session dates collapse, last row wins.
    * Non-finite or non-positive prices raise ``INVALID_CANDLE_DATA``; anything
      structurally wrong raises ``PROVIDER_BAD_RESPONSE``.
    """
    if rows is None:
        return []
    if isinstance(rows, str | bytes | dict):
        raise _bad_response("Upstox candles payload is not a list.", instrument_key=instrument_key)

    by_session: dict[date, NormalizedCandle] = {}
    for row in rows:
        if not isinstance(row, list | tuple) or len(row) < 6:
            raise _bad_response(
                "Upstox candle row does not have the documented shape "
                "[timestamp, open, high, low, close, volume, open_interest].",
                instrument_key=instrument_key,
            )
        timestamp = _parse_timestamp(row[0], instrument_key=instrument_key)
        open_ = _parse_price(row[1], field="open", instrument_key=instrument_key)
        high = _parse_price(row[2], field="high", instrument_key=instrument_key)
        low = _parse_price(row[3], field="low", instrument_key=instrument_key)
        close = _parse_price(row[4], field="close", instrument_key=instrument_key)
        if not low <= min(open_, close) <= max(open_, close) <= high:
            raise _invalid_candle(
                "Upstox candle has an inconsistent OHLC range.",
                instrument_key=instrument_key,
            )
        volume = _parse_volume(row[5], instrument_key=instrument_key)
        open_interest = _parse_open_interest(row, instrument_key=instrument_key)

        session_date = timestamp.astimezone(IST).date()
        by_session[session_date] = NormalizedCandle(
            instrument_key=instrument_key,
            symbol=symbol,
            session_date=session_date,
            timestamp=timestamp,
            open=open_,
            high=high,
            low=low,
            close=close,
            volume=volume,
            open_interest=open_interest,
            provider=ProviderName.UPSTOX.value,
            fetched_at=fetched_at,
        )

    return [by_session[key] for key in sorted(by_session)]


def normalize_ohlc_quote(
    raw: Any,
    *,
    instrument_key: str,
    symbol: str,
    fetched_at: datetime,
) -> list[NormalizedCandle]:
    """Normalize the daily ``prev_ohlc`` and ``live_ohlc`` quote snapshots."""
    if not isinstance(raw, dict):
        raise _bad_response(
            "Upstox OHLC quote is not a JSON object.", instrument_key=instrument_key
        )

    by_session: dict[date, NormalizedCandle] = {}
    for field in ("prev_ohlc", "live_ohlc"):
        candle = raw.get(field)
        if candle is None:
            continue
        if not isinstance(candle, dict):
            raise _bad_response(
                f"Upstox OHLC quote field '{field}' is not an object.",
                instrument_key=instrument_key,
            )
        timestamp_ms = candle.get("ts")
        if isinstance(timestamp_ms, bool) or not isinstance(timestamp_ms, int | float):
            raise _bad_response(
                f"Upstox OHLC quote field '{field}.ts' is not a Unix timestamp.",
                instrument_key=instrument_key,
            )
        try:
            timestamp = datetime.fromtimestamp(float(timestamp_ms) / 1000, tz=UTC)
        except (OSError, OverflowError, ValueError) as exc:
            raise _bad_response(
                f"Upstox OHLC quote field '{field}.ts' is not a valid Unix timestamp.",
                instrument_key=instrument_key,
            ) from exc

        open_ = _parse_price(candle.get("open"), field="open", instrument_key=instrument_key)
        high = _parse_price(candle.get("high"), field="high", instrument_key=instrument_key)
        low = _parse_price(candle.get("low"), field="low", instrument_key=instrument_key)
        close = _parse_price(candle.get("close"), field="close", instrument_key=instrument_key)
        if not low <= min(open_, close) <= max(open_, close) <= high:
            raise _invalid_candle(
                "Upstox OHLC quote has an inconsistent OHLC range.",
                instrument_key=instrument_key,
            )
        session_date = timestamp.astimezone(IST).date()
        by_session[session_date] = NormalizedCandle(
            instrument_key=instrument_key,
            symbol=symbol,
            session_date=session_date,
            timestamp=timestamp,
            open=open_,
            high=high,
            low=low,
            close=close,
            volume=_parse_volume(candle.get("volume"), instrument_key=instrument_key),
            open_interest=None,
            provider=ProviderName.UPSTOX.value,
            fetched_at=fetched_at,
        )

    return [by_session[key] for key in sorted(by_session)]


def _chunk_ranges(from_date: date, to_date: date, chunk_days: int) -> list[tuple[date, date]]:
    """Split ``[from_date, to_date]`` into inclusive windows of ``chunk_days``."""
    span = max(1, int(chunk_days))
    windows: list[tuple[date, date]] = []
    cursor = from_date
    while cursor <= to_date:
        end = min(to_date, cursor + timedelta(days=span - 1))
        windows.append((cursor, end))
        cursor = end + timedelta(days=1)
    return windows


class UpstoxProvider(MarketDataProvider):
    """Market data from Upstox."""

    name = ProviderName.UPSTOX
    daily_candle_batch_size = OHLC_QUOTE_BATCH_SIZE

    def __init__(
        self,
        access_token: str | None = None,
        settings: Settings | None = None,
        client: ResilientClient | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._access_token = access_token.strip() if isinstance(access_token, str) else None
        self._owns_client = client is None
        self._client = client or ResilientClient(
            base_url=self._settings.upstox_api_base,
            timeout=self._settings.http_timeout_seconds,
            connect_timeout=self._settings.http_connect_timeout_seconds,
            max_retries=self._settings.http_max_retries,
            backoff_base=self._settings.http_backoff_base_seconds,
            backoff_max=self._settings.http_backoff_max_seconds,
            headers={"Accept": "application/json"},
        )
        self._pacer = _historical_pacer(self._settings.upstox_historical_requests_per_minute)
        self._cancelled: Event | None = None
        self._on_rate_limited: Callable[[datetime], Awaitable[None]] | None = None
        self._client.set_rate_limit_handler(self._handle_rate_limit)

    def __repr__(self) -> str:  # pragma: no cover - never expose the token
        return f"UpstoxProvider(authenticated={self._access_token is not None})"

    # -- Helpers --------------------------------------------------------------

    def _auth_headers(self) -> dict[str, str]:
        if not self._access_token:
            raise NotConnectedError()
        return {
            "Accept": "application/json",
            "Authorization": f"Bearer {self._access_token}",
        }

    def set_cancel_event(self, cancelled: Event) -> None:
        """Allow a background sync to interrupt queued provider requests."""
        self._cancelled = cancelled

    def set_rate_limit_handler(self, handler: Callable[[datetime], Awaitable[None]] | None) -> None:
        """Persist the provider quota pause for the sync activity UI."""
        self._on_rate_limited = handler

    async def _handle_rate_limit(self, retry_after: float | None) -> float:
        # A 429 does not identify which rolling Upstox window was exceeded.
        # Protect the account with the documented longest standard-API window.
        until = await self._pacer.pause(max(QUOTA_COOLDOWN_SECONDS, retry_after or 0.0))
        if self._on_rate_limited is not None:
            await self._on_rate_limited(until)
        return max(0.0, (until - datetime.now(UTC)).total_seconds())

    @staticmethod
    def candle_path(
        instrument_key: str,
        from_date: date,
        to_date: date,
        unit: str = "days",
    ) -> str:
        """Build a V3 historical-candle path with the instrument key encoded."""
        if unit not in {"days", "weeks"}:
            raise ValidationError(f"Unsupported candle unit '{unit}'.")
        encoded = quote(instrument_key, safe="")
        return (
            f"/v3/historical-candle/{encoded}/{unit}/{CANDLE_INTERVAL}"
            f"/{to_date.isoformat()}/{from_date.isoformat()}"
        )

    # -- Instrument master ----------------------------------------------------

    async def fetch_instruments(self) -> list[InstrumentRecord]:
        """Download and parse the public Upstox instrument master."""
        payload = await self._client.request_bytes(
            "GET",
            self._settings.upstox_instruments_url,
            headers={"Accept": "application/json"},
        )
        records = parse_instrument_master(payload)
        logger.info("Fetched Upstox instrument master: %d records", len(records))
        return records

    # -- Candles --------------------------------------------------------------

    async def fetch_daily_candles(
        self,
        instrument_key: str,
        symbol: str,
        from_date: date,
        to_date: date,
    ) -> list[NormalizedCandle]:
        """Fetch daily candles, chunked, merged, de-duplicated and ascending."""
        return await self._fetch_candles(
            instrument_key,
            symbol,
            from_date,
            to_date,
            unit="days",
            chunk_days=self._settings.candle_chunk_days,
        )

    async def fetch_daily_candles_many(
        self,
        requests: Sequence[DailyCandleRequest],
        *,
        max_concurrency: int,
    ) -> list[DailyCandleResult]:
        """Fetch finalized daily snapshots through Upstox's bulk OHLC V3 API."""
        del max_concurrency  # One provider-native request already covers the whole batch.
        if not requests:
            return []
        if len(requests) > OHLC_QUOTE_BATCH_SIZE:
            raise ValidationError(
                f"Upstox OHLC batches may contain at most {OHLC_QUOTE_BATCH_SIZE} instruments."
            )
        if self._cancelled is not None and self._cancelled.is_set():
            raise asyncio.CancelledError

        headers = self._auth_headers()
        fetched_at = datetime.now(UTC)
        try:
            payload = await self._client.request_json(
                "GET",
                "/v3/market-quote/ohlc",
                headers=headers,
                params={
                    "instrument_key": ",".join(request.instrument_key for request in requests),
                    "interval": "1d",
                },
            )
            quotes = _extract_ohlc_quotes(payload)
        except Exception as exc:
            return [
                DailyCandleResult(
                    instrument_key=request.instrument_key,
                    symbol=request.symbol,
                    error=exc,
                )
                for request in requests
            ]

        results: list[DailyCandleResult] = []
        for request in requests:
            raw = quotes.get(request.instrument_key)
            if raw is None:
                results.append(
                    DailyCandleResult(
                        instrument_key=request.instrument_key,
                        symbol=request.symbol,
                    )
                )
                continue
            try:
                candles = tuple(
                    candle
                    for candle in normalize_ohlc_quote(
                        raw,
                        instrument_key=request.instrument_key,
                        symbol=request.symbol,
                        fetched_at=fetched_at,
                    )
                    if request.from_date <= candle.session_date <= request.to_date
                )
            except Exception as exc:
                results.append(
                    DailyCandleResult(
                        instrument_key=request.instrument_key,
                        symbol=request.symbol,
                        error=exc,
                    )
                )
                continue
            results.append(
                DailyCandleResult(
                    instrument_key=request.instrument_key,
                    symbol=request.symbol,
                    candles=candles,
                )
            )
        logger.info("Fetched daily OHLC snapshots for %d instruments", len(results))
        return results

    async def fetch_weekly_candles(
        self,
        instrument_key: str,
        symbol: str,
        from_date: date,
        to_date: date,
    ) -> list[NormalizedCandle]:
        """Fetch provider-native weekly candles in one unlimited V3 request."""
        return await self._fetch_candles(
            instrument_key,
            symbol,
            from_date,
            to_date,
            unit="weeks",
            chunk_days=None,
        )

    # -- Fundamentals ---------------------------------------------------------

    async def fetch_income_statement(self, isin: str) -> CompanyIncome:
        encoded = self._fundamental_isin(isin)
        await self._pacer.wait(self._cancelled)
        payload = await self._client.request_json(
            "GET",
            f"/v2/fundamentals/{encoded}/income-statement",
            headers=self._auth_headers(),
            params={"type": "consolidated", "time_period": "quarterly"},
        )
        return parse_income_statement(payload, isin=isin)

    async def fetch_share_holdings(self, isin: str) -> tuple[ShareHolding, ...]:
        encoded = self._fundamental_isin(isin)
        await self._pacer.wait(self._cancelled)
        payload = await self._client.request_json(
            "GET",
            f"/v2/fundamentals/{encoded}/share-holdings",
            headers=self._auth_headers(),
        )
        return parse_share_holdings(payload, isin=isin)

    async def fetch_key_ratios(self, isin: str) -> tuple[KeyRatio, ...]:
        encoded = self._fundamental_isin(isin)
        await self._pacer.wait(self._cancelled)
        payload = await self._client.request_json(
            "GET",
            f"/v2/fundamentals/{encoded}/key-ratios",
            headers=self._auth_headers(),
        )
        return parse_key_ratios(payload, isin=isin)

    @staticmethod
    def _fundamental_isin(isin: str) -> str:
        normalized = isin.strip().upper()
        if not normalized:
            raise ValidationError("An ISIN is required to fetch fundamentals.")
        return quote(normalized, safe="")

    async def _fetch_candles(
        self,
        instrument_key: str,
        symbol: str,
        from_date: date,
        to_date: date,
        *,
        unit: str,
        chunk_days: int | None,
    ) -> list[NormalizedCandle]:
        if not instrument_key or not instrument_key.strip():
            raise ValidationError("An instrument key is required to fetch candles.")
        if from_date > to_date:
            raise ValidationError(
                f"from_date ({from_date.isoformat()}) is after to_date ({to_date.isoformat()})."
            )

        headers = self._auth_headers()
        fetched_at = datetime.now(UTC)
        merged: dict[date, NormalizedCandle] = {}

        windows = (
            _chunk_ranges(from_date, to_date, chunk_days)
            if chunk_days is not None
            else [(from_date, to_date)]
        )
        for window_start, window_end in windows:
            await self._pacer.wait(self._cancelled)
            path = self.candle_path(instrument_key, window_start, window_end, unit)
            payload = await self._client.request_json("GET", path, headers=headers)
            rows = _extract_candle_rows(payload, instrument_key=instrument_key)
            for candle in normalize_candle_rows(
                rows,
                instrument_key=instrument_key,
                symbol=symbol,
                fetched_at=fetched_at,
            ):
                if from_date <= candle.session_date <= to_date:
                    merged[candle.session_date] = candle

        candles = [merged[key] for key in sorted(merged)]
        logger.info(
            "Fetched %d %s candles for %s (%s..%s)",
            len(candles),
            unit,
            instrument_key,
            from_date.isoformat(),
            to_date.isoformat(),
        )
        return candles

    async def aclose(self) -> None:
        """Release the underlying HTTP transport when this provider owns it."""
        if self._owns_client:
            await self._client.aclose()


def _extract_candle_rows(payload: Any, *, instrument_key: str) -> list[Any]:
    """Pull ``data.candles`` out of a V3 response, defending against shape drift."""
    if not isinstance(payload, dict):
        raise _bad_response(
            "Upstox candle response is not a JSON object.",
            instrument_key=instrument_key,
        )
    status = payload.get("status")
    if isinstance(status, str) and status.lower() not in {"success", "ok"}:
        raise _bad_response(
            f"Upstox candle response reported status '{status}'.",
            instrument_key=instrument_key,
        )
    data = payload.get("data")
    if data is None:
        return []
    if not isinstance(data, dict):
        raise _bad_response(
            "Upstox candle response has no 'data' object.",
            instrument_key=instrument_key,
        )
    candles = data.get("candles")
    if candles is None:
        return []
    if not isinstance(candles, list):
        raise _bad_response(
            "Upstox candle response 'candles' is not a list.",
            instrument_key=instrument_key,
        )
    return candles


def _extract_ohlc_quotes(payload: Any) -> dict[str, dict[str, Any]]:
    """Index a V3 OHLC response by its canonical ``instrument_token`` value."""
    if not isinstance(payload, dict):
        raise _bad_response("Upstox OHLC response is not a JSON object.")
    status = payload.get("status")
    if isinstance(status, str) and status.lower() not in {"success", "ok"}:
        raise _bad_response(f"Upstox OHLC response reported status '{status}'.")
    data = payload.get("data")
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise _bad_response("Upstox OHLC response has no 'data' object.")

    quotes: dict[str, dict[str, Any]] = {}
    for raw in data.values():
        if not isinstance(raw, dict):
            raise _bad_response("Upstox OHLC response contains a non-object quote.")
        instrument_key = raw.get("instrument_token")
        if not isinstance(instrument_key, str) or not instrument_key.strip():
            raise _bad_response("Upstox OHLC quote is missing its instrument token.")
        quotes[instrument_key.strip()] = raw
    return quotes


def decompress_master(payload: bytes) -> bytes:
    """Gunzip the master if it is still compressed.

    Some proxies transparently decompress ``Content-Encoding: gzip``, so we
    sniff the magic number instead of assuming.
    """
    if payload[:2] == _GZIP_MAGIC:
        try:
            return gzip.decompress(payload)
        except (OSError, EOFError) as exc:
            raise _bad_response("Upstox instrument master is not valid gzip.") from exc
    return payload


def parse_instrument_master(payload: bytes) -> list[InstrumentRecord]:
    """Decode the gzipped JSON master into ``InstrumentRecord`` values.

    Equity and index rows have different shapes; missing optional keys are
    tolerated and unusable rows are skipped rather than aborting the sync.
    """
    if not payload:
        raise _bad_response("Upstox instrument master response was empty.")
    raw_bytes = decompress_master(payload)
    try:
        document = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise _bad_response("Upstox instrument master is not valid JSON.") from exc

    if isinstance(document, dict):
        document = document.get("data", [])
    if not isinstance(document, list):
        raise _bad_response("Upstox instrument master is not a JSON array.")

    records: list[InstrumentRecord] = []
    skipped = 0
    for entry in document:
        record = _to_instrument_record(entry)
        if record is None:
            skipped += 1
            continue
        records.append(record)
    if skipped:
        logger.info("Skipped %d unusable instrument master rows", skipped)
    return records


def _to_instrument_record(entry: Any) -> InstrumentRecord | None:
    """Map one master row defensively; return ``None`` when unusable."""
    if not isinstance(entry, dict):
        return None

    instrument_key = _first_str(entry, "instrument_key", "instrumentKey")
    if not instrument_key:
        return None

    segment = _first_str(entry, "segment").upper()
    exchange = _first_str(entry, "exchange").upper()
    if not segment and "|" in instrument_key:
        segment = instrument_key.split("|", 1)[0].upper()
    if not exchange and segment:
        exchange = segment.split("_", 1)[0]

    symbol = _first_str(entry, "trading_symbol", "tradingsymbol", "tradingSymbol", "short_name")
    name = _first_str(entry, "name")
    if not symbol:
        symbol = name
    if not symbol:
        return None

    metadata = {key: entry[key] for key in _METADATA_KEYS if key in entry}
    isin = _first_str(entry, "isin")

    return InstrumentRecord(
        provider=ProviderName.UPSTOX.value,
        instrument_key=instrument_key,
        exchange=exchange,
        segment=segment,
        symbol=symbol.upper(),
        name=name or symbol,
        instrument_type=_first_str(entry, "instrument_type", "instrumentType").upper(),
        isin=isin or None,
        active=True,
        raw_metadata=metadata,
    )
