"""Configurable fast / slow SMA bullish crossover strategy.

The strategy matches a completed session when the configured fast SMA is above
the slow SMA and was at or below it on the previous instrument trading bar.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date
from typing import Any

import pandas as pd

from app.core.config import ScannerSettings
from app.core.errors import AppError, ErrorCode, diagnostic_message
from app.scans.engine import validated_candles
from app.scans.types import Candle, GoldenCrossSetup, SymbolScanResult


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
    fast_ema = settings.golden_cross_fast_ema
    slow_ema = settings.golden_cross_slow_ema
    window = tuple(sorted({day for day in sessions if day is not None}, reverse=True))
    payload: dict[str, Any] = {
        "window": [day.isoformat() for day in window],
        "fastEma": fast_ema,
        "slowEma": slow_ema,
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
    averages = pd.DataFrame(
        {
            f"ema_{fast_ema}": closes.rolling(fast_ema).mean(),
            f"ema_{slow_ema}": closes.rolling(slow_ema).mean(),
        },
        index=index,
    )
    fast_column = f"ema_{fast_ema}"
    slow_column = f"ema_{slow_ema}"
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
    setups: list[GoldenCrossSetup] = []
    for session_date, position in window_positions:
        previous_position = position - 1
        available = previous_position >= 0
        values = (
            float(averages[fast_column].iloc[position]),
            float(averages[slow_column].iloc[position]),
            float(averages[fast_column].iloc[previous_position]) if available else math.nan,
            float(averages[slow_column].iloc[previous_position]) if available else math.nan,
        )
        available = available and all(math.isfinite(value) for value in values)
        crossed = bool(available and values[0] > values[1] and values[2] <= values[3])
        evaluation = {
            "date": session_date.isoformat(),
            "available": available,
            "close": float(closes.iloc[position]),
            "fastEmaValue": values[0] if math.isfinite(values[0]) else None,
            "slowEmaValue": values[1] if math.isfinite(values[1]) else None,
            "previousFastEmaValue": values[2] if math.isfinite(values[2]) else None,
            "previousSlowEmaValue": values[3] if math.isfinite(values[3]) else None,
            "crossed": crossed,
        }
        evaluations.append(evaluation)
        if crossed:
            setups.append(
                GoldenCrossSetup(
                    date=session_date,
                    close=float(closes.iloc[position]),
                    fast_ema_value=values[0],
                    slow_ema_value=values[1],
                    previous_date=index[previous_position],
                    previous_fast_ema_value=values[2],
                    previous_slow_ema_value=values[3],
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
