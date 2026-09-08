"""Configurable EMA crossover on either daily or weekly bars.

Why this is a separate module from :mod:`app.scans.golden_cross`
----------------------------------------------------------------
``golden_cross`` is named for exponential averages but computes
``closes.rolling(n).mean()`` - a **simple** moving average. That is its defined
behaviour (its API contract reports ``averageType: "SMA"``), and changing it
would silently redefine an existing strategy for anyone who has already run it.
This module is the exponential counterpart, using
:func:`app.indicators.ema.tradingview_ema` so the values match TradingView's
``ta.ema`` rather than ``pandas.ewm`` - see the docstring there for why that
distinction matters.

What counts as a cross
----------------------
A bar matches when the fast EMA sits strictly on the signalled side of the slow
EMA *and* did not on the immediately preceding bar of the same series:

``above`` - ``fast > slow`` now and ``fast <= slow`` previously.
``below`` - ``fast < slow`` now and ``fast >= slow`` previously.

The previous-bar comparison is deliberately non-strict, so a bar where the two
EMAs were exactly equal and then separated is reported as the cross. This is an
**event**, not a state: a stock whose fast EMA has been above the slow one for
months does not match, which is the whole point of scanning for the crossing.

Timeframe
---------
Nothing here knows whether the candles are daily or weekly. The caller decides
which stored series to load and which completed-session window to evaluate; the
maths is identical either way, because a "bar" is whatever was passed in.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date
from typing import Any

import pandas as pd

from app.core.config import ScannerSettings
from app.core.errors import AppError, ErrorCode, diagnostic_message
from app.indicators.ema import tradingview_ema
from app.scans.engine import validated_candles
from app.scans.types import Candle, EmaCrossoverSetup, SymbolScanResult

__all__ = ["scan_symbol", "scan_universe"]


def _result(
    instrument_key: str,
    symbol: str,
    code: ErrorCode,
    *,
    latest_data_date: date | None,
    payload: dict[str, Any],
) -> SymbolScanResult:
    return SymbolScanResult(
        instrument_key=instrument_key,
        symbol=symbol,
        matched=False,
        diagnostic_code=str(code),
        diagnostic_message=diagnostic_message(code),
        latest_data_date=latest_data_date,
        payload=payload,
    )


def _crossed(
    fast: float,
    slow: float,
    previous_fast: float,
    previous_slow: float,
    direction: str,
) -> bool:
    """True when ``fast`` cut ``slow`` in ``direction`` on this bar."""
    if direction == "below":
        return fast < slow and previous_fast >= previous_slow
    return fast > slow and previous_fast <= previous_slow


def scan_universe(
    items: Sequence[tuple[str, str, Sequence[Candle]]],
    _benchmark_candles: Sequence[Candle],
    sessions: Sequence[date],
    settings: ScannerSettings,
) -> list[SymbolScanResult]:
    return [
        scan_symbol(instrument_key, symbol, candles, sessions, settings)
        for instrument_key, symbol, candles in items
    ]


def scan_symbol(
    instrument_key: str,
    symbol: str,
    candles: Sequence[Candle],
    sessions: Sequence[date],
    settings: ScannerSettings,
) -> SymbolScanResult:
    fast_length = settings.crossover_fast_length
    slow_length = settings.crossover_slow_length
    direction = settings.ema_crossover_direction
    window = tuple(sorted({day for day in sessions if day is not None}, reverse=True))
    payload: dict[str, Any] = {
        "window": [day.isoformat() for day in window],
        "fastEma": fast_length,
        "slowEma": slow_length,
        "crossDirection": direction,
        "averageType": "EMA",
        "sessions": [],
        "candleCount": len(candles),
    }
    if not candles:
        return _result(
            instrument_key,
            symbol,
            ErrorCode.NO_DATA,
            latest_data_date=None,
            payload=payload,
        )

    latest_data_date = max(candle.session_date for candle in candles)
    payload["latestDataDate"] = latest_data_date.isoformat()
    try:
        ordered = validated_candles(candles)
    except AppError as exc:
        payload["details"] = exc.details
        return _result(
            instrument_key,
            symbol,
            ErrorCode(exc.code),
            latest_data_date=latest_data_date,
            payload=payload,
        )

    index = pd.Index([candle.session_date for candle in ordered], name="session_date")
    closes = pd.Series([candle.close for candle in ordered], index=index, dtype="float64")
    fast_series = tradingview_ema(closes, fast_length)
    slow_series = tradingview_ema(closes, slow_length)

    positions = {day: position for position, day in enumerate(index)}
    window_positions = [(day, positions[day]) for day in window if day in positions]
    payload["windowSessionsPresent"] = [day.isoformat() for day, _ in window_positions]

    if not window_positions:
        return _result(
            instrument_key,
            symbol,
            ErrorCode.NO_SESSION_IN_WINDOW,
            latest_data_date=latest_data_date,
            payload=payload,
        )

    evaluations: list[dict[str, Any]] = []
    setups: list[EmaCrossoverSetup] = []
    for session_date, position in window_positions:
        previous_position = position - 1
        values = (
            float(fast_series.iloc[position]),
            float(slow_series.iloc[position]),
            float(fast_series.iloc[previous_position]) if previous_position >= 0 else math.nan,
            float(slow_series.iloc[previous_position]) if previous_position >= 0 else math.nan,
        )
        available = previous_position >= 0 and all(math.isfinite(value) for value in values)
        crossed = bool(available and _crossed(*values, direction))
        evaluations.append(
            {
                "date": session_date.isoformat(),
                "available": available,
                "close": float(closes.iloc[position]),
                "fastValue": values[0] if math.isfinite(values[0]) else None,
                "slowValue": values[1] if math.isfinite(values[1]) else None,
                "previousFastValue": values[2] if math.isfinite(values[2]) else None,
                "previousSlowValue": values[3] if math.isfinite(values[3]) else None,
                "crossed": crossed,
            }
        )
        if crossed:
            setups.append(
                EmaCrossoverSetup(
                    date=session_date,
                    close=float(closes.iloc[position]),
                    fast_length=fast_length,
                    slow_length=slow_length,
                    fast_value=values[0],
                    slow_value=values[1],
                    previous_date=index[previous_position],
                    previous_fast_value=values[2],
                    previous_slow_value=values[3],
                    direction=direction,
                    separation_pct=(values[0] - values[1]) / values[1] * 100.0,
                )
            )

    payload["sessions"] = evaluations
    payload["matchedDates"] = [setup.date.isoformat() for setup in setups]
    if setups:
        setups.sort(key=lambda setup: setup.date, reverse=True)
        return SymbolScanResult(
            instrument_key=instrument_key,
            symbol=symbol,
            matched=True,
            setups=tuple(setups),
            latest_data_date=latest_data_date,
            payload=payload,
        )

    # Every evaluated bar lacking a finite EMA pair means the series is shorter
    # than ``slow_length + 1`` bars, which is a data problem rather than a
    # verdict of "no cross here".
    code = (
        ErrorCode.INSUFFICIENT_HISTORY_SLOW_EMA
        if evaluations and all(not item["available"] for item in evaluations)
        else ErrorCode.NO_MATCH
    )
    return _result(
        instrument_key,
        symbol,
        code,
        latest_data_date=latest_data_date,
        payload=payload,
    )
