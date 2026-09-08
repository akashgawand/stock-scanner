"""Error codes and the single application exception type.

Every client-visible failure is an ``AppError`` carrying a stable machine code.
The API layer renders these as::

    {"error": {"code": "...", "message": "...", "details": {}}}
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any


class ErrorCode(StrEnum):
    # --- Auth -------------------------------------------------------------
    UPSTOX_NOT_CONNECTED = "UPSTOX_NOT_CONNECTED"
    UPSTOX_AUTH_EXPIRED = "UPSTOX_AUTH_EXPIRED"
    UPSTOX_OAUTH_STATE_INVALID = "UPSTOX_OAUTH_STATE_INVALID"
    UPSTOX_OAUTH_FAILED = "UPSTOX_OAUTH_FAILED"
    UPSTOX_NOT_CONFIGURED = "UPSTOX_NOT_CONFIGURED"

    # --- Provider ---------------------------------------------------------
    PROVIDER_RATE_LIMITED = "PROVIDER_RATE_LIMITED"
    PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
    PROVIDER_BAD_RESPONSE = "PROVIDER_BAD_RESPONSE"
    SYNC_CANCELLED = "SYNC_CANCELLED"

    # --- Instruments ------------------------------------------------------
    INSTRUMENT_NOT_FOUND = "INSTRUMENT_NOT_FOUND"
    INSTRUMENT_AMBIGUOUS = "INSTRUMENT_AMBIGUOUS"
    INSTRUMENTS_STALE = "INSTRUMENTS_STALE"
    BENCHMARK_NOT_RESOLVED = "BENCHMARK_NOT_RESOLVED"

    # --- Data / scan ------------------------------------------------------
    NO_DATA = "NO_DATA"
    DATA_NOT_READY = "DATA_NOT_READY"
    INSUFFICIENT_HISTORY_EMA200 = "INSUFFICIENT_HISTORY_EMA200"
    INSUFFICIENT_HISTORY_SLOW_EMA = "INSUFFICIENT_HISTORY_SLOW_EMA"
    INSUFFICIENT_HISTORY_PULLBACK = "INSUFFICIENT_HISTORY_PULLBACK"
    INSUFFICIENT_HISTORY_BREAKOUT = "INSUFFICIENT_HISTORY_BREAKOUT"
    NO_WEEKLY_DATA = "NO_WEEKLY_DATA"
    INSUFFICIENT_WEEKLY_HISTORY = "INSUFFICIENT_WEEKLY_HISTORY"
    INSUFFICIENT_HISTORY_EMA800 = "INSUFFICIENT_HISTORY_EMA800"
    INSUFFICIENT_HISTORY_BANDS = "INSUFFICIENT_HISTORY_BANDS"
    INSUFFICIENT_HISTORY_COMPARISON = "INSUFFICIENT_HISTORY_COMPARISON"
    MISSING_BENCHMARK_ALIGNMENT = "MISSING_BENCHMARK_ALIGNMENT"
    STALE_LATEST_CANDLE = "STALE_LATEST_CANDLE"
    NO_SESSION_IN_WINDOW = "NO_SESSION_IN_WINDOW"
    NO_MATCH = "NO_MATCH"
    FUNDAMENTALS_UNAVAILABLE = "FUNDAMENTALS_UNAVAILABLE"
    DUPLICATE_CANDLES = "DUPLICATE_CANDLES"
    INVALID_CANDLE_DATA = "INVALID_CANDLE_DATA"

    # --- Application ------------------------------------------------------
    VALIDATION_ERROR = "VALIDATION_ERROR"
    NOT_FOUND = "NOT_FOUND"
    CONFLICT = "CONFLICT"
    SCAN_ALREADY_RUNNING = "SCAN_ALREADY_RUNNING"
    RATE_LIMITED = "RATE_LIMITED"
    CSV_INVALID = "CSV_INVALID"
    CSV_TOO_LARGE = "CSV_TOO_LARGE"
    REQUEST_TOO_LARGE = "REQUEST_TOO_LARGE"
    INTERNAL_ERROR = "INTERNAL_ERROR"


#: Human-readable text shown in the diagnostics UI.
DIAGNOSTIC_MESSAGES: dict[str, str] = {
    ErrorCode.UPSTOX_NOT_CONNECTED: "Connect Upstox to fetch market data.",
    ErrorCode.UPSTOX_AUTH_EXPIRED: "Reconnect Upstox to fetch current data.",
    ErrorCode.UPSTOX_OAUTH_STATE_INVALID: (
        "The login attempt expired or did not match. Start again."
    ),
    ErrorCode.UPSTOX_OAUTH_FAILED: "Upstox rejected the authorization attempt.",
    ErrorCode.UPSTOX_NOT_CONFIGURED: "Upstox client credentials are not configured on the server.",
    ErrorCode.PROVIDER_RATE_LIMITED: "Upstox rate-limited the request. Try again shortly.",
    ErrorCode.PROVIDER_UNAVAILABLE: "Upstox is temporarily unavailable.",
    ErrorCode.PROVIDER_BAD_RESPONSE: "Upstox returned a response the app could not read.",
    ErrorCode.SYNC_CANCELLED: "The data sync was stopped manually.",
    ErrorCode.INSTRUMENT_NOT_FOUND: "No active NSE instrument matches this symbol.",
    ErrorCode.INSTRUMENT_AMBIGUOUS: "Several instruments match this symbol. Pick one explicitly.",
    ErrorCode.INSTRUMENTS_STALE: "The instrument master is stale. Refresh it before scanning.",
    ErrorCode.BENCHMARK_NOT_RESOLVED: "Nifty 50 could not be resolved from the instrument master.",
    ErrorCode.NO_DATA: "No stored daily candles for this instrument.",
    ErrorCode.INSUFFICIENT_HISTORY_EMA200: (
        "Not enough completed daily history to detect an EMA 50 / EMA 200 crossover."
    ),
    ErrorCode.INSUFFICIENT_HISTORY_SLOW_EMA: (
        "Not enough completed daily history to calculate the configured slow SMA."
    ),
    ErrorCode.INSUFFICIENT_HISTORY_PULLBACK: (
        "Not enough completed daily history to calculate EMA 200, RSI 14 and ATR 14."
    ),
    ErrorCode.INSUFFICIENT_HISTORY_BREAKOUT: (
        "Not enough completed daily history to calculate breakout trend and volume evidence."
    ),
    ErrorCode.NO_WEEKLY_DATA: "No stored weekly candles for this instrument.",
    ErrorCode.INSUFFICIENT_WEEKLY_HISTORY: (
        "Not enough completed weekly history to detect a three-touch trendline breakout."
    ),
    ErrorCode.INSUFFICIENT_HISTORY_EMA800: "Not enough completed daily history for EMA 800.",
    ErrorCode.INSUFFICIENT_HISTORY_BANDS: "Not enough history to form 20-bar Bollinger Bands.",
    ErrorCode.INSUFFICIENT_HISTORY_COMPARISON: (
        "Not enough history for the 248-bar return comparison."
    ),
    ErrorCode.MISSING_BENCHMARK_ALIGNMENT: (
        "Nifty 50 has no usable close on the required anchor date."
    ),
    ErrorCode.STALE_LATEST_CANDLE: "Latest stored candle is older than the scan window.",
    ErrorCode.NO_SESSION_IN_WINDOW: (
        "This symbol has no candle in the latest three market sessions."
    ),
    ErrorCode.NO_MATCH: "No qualifying setup in the latest three market sessions.",
    ErrorCode.FUNDAMENTALS_UNAVAILABLE: (
        "Upstox fundamentals are unavailable for this instrument."
    ),
    ErrorCode.DUPLICATE_CANDLES: "Duplicate candles found for the same session date.",
    ErrorCode.INVALID_CANDLE_DATA: "Candle data contained invalid prices, OHLC ranges or volume.",
    ErrorCode.SCAN_ALREADY_RUNNING: "A scan for this watchlist is already running.",
}


def diagnostic_message(code: str, fallback: str = "") -> str:
    return DIAGNOSTIC_MESSAGES.get(code, fallback or code)


class AppError(Exception):
    """Base class for every deliberate, client-visible failure."""

    status_code: int = 400
    code: ErrorCode = ErrorCode.INTERNAL_ERROR

    def __init__(
        self,
        message: str | None = None,
        *,
        code: ErrorCode | None = None,
        status_code: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        if code is not None:
            self.code = code
        if status_code is not None:
            self.status_code = status_code
        self.message = message or diagnostic_message(self.code, "Request failed.")
        self.details = details or {}
        super().__init__(self.message)

    def to_payload(self) -> dict[str, Any]:
        return {
            "error": {
                "code": str(self.code),
                "message": self.message,
                "details": self.details,
            }
        }


class NotFoundError(AppError):
    status_code = 404
    code = ErrorCode.NOT_FOUND


class ConflictError(AppError):
    status_code = 409
    code = ErrorCode.CONFLICT


class ValidationError(AppError):
    status_code = 422
    code = ErrorCode.VALIDATION_ERROR


class RateLimitedError(AppError):
    status_code = 429
    code = ErrorCode.RATE_LIMITED


class AuthExpiredError(AppError):
    status_code = 401
    code = ErrorCode.UPSTOX_AUTH_EXPIRED


class NotConnectedError(AppError):
    status_code = 401
    code = ErrorCode.UPSTOX_NOT_CONNECTED


class ProviderError(AppError):
    """Provider-side failure. ``retryable`` drives the backoff policy."""

    status_code = 502
    code = ErrorCode.PROVIDER_UNAVAILABLE

    def __init__(
        self,
        message: str | None = None,
        *,
        code: ErrorCode | None = None,
        status_code: int | None = None,
        details: dict[str, Any] | None = None,
        retryable: bool = False,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message, code=code, status_code=status_code, details=details)
        self.retryable = retryable
        self.retry_after = retry_after
