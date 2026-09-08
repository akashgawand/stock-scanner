"""Daily EMA50/EMA200 pullback continuation strategy."""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date
from typing import Any

import pandas as pd

from app.core.config import ScannerSettings
from app.core.errors import AppError, ErrorCode, diagnostic_message
from app.indicators.ema import ema_frame
from app.indicators.momentum import average_true_range, relative_strength_index
from app.scans.engine import validated_candles
from app.scans.types import Candle, EmaPullbackSetup, SymbolScanResult

EMA_FAST = 50
EMA_SLOW = 200
RSI_LENGTH = 14
ATR_LENGTH = 14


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
    _settings: ScannerSettings,
) -> SymbolScanResult:
    window = tuple(sorted(set(sessions), reverse=True))
    payload: dict[str, Any] = {
        "window": [day.isoformat() for day in window],
        "emaFast": EMA_FAST,
        "emaSlow": EMA_SLOW,
        "rsiLength": RSI_LENGTH,
        "atrLength": ATR_LENGTH,
        "sessions": [],
        "candleCount": len(candles),
    }
    if not candles:
        return _no_match(instrument_key, symbol, ErrorCode.NO_DATA, None, payload)

    latest_data_date = max(candle.session_date for candle in candles)
    payload["latestDataDate"] = latest_data_date.isoformat()
    try:
        ordered = validated_candles(candles)
    except AppError as exc:
        payload["details"] = exc.details
        return _no_match(
            instrument_key,
            symbol,
            ErrorCode(exc.code),
            latest_data_date,
            payload,
        )

    index = pd.Index([candle.session_date for candle in ordered], name="session_date")
    closes = pd.Series([candle.close for candle in ordered], index=index, dtype="float64")
    highs = pd.Series([candle.high for candle in ordered], index=index, dtype="float64")
    lows = pd.Series([candle.low for candle in ordered], index=index, dtype="float64")
    emas = ema_frame(closes, (EMA_FAST, EMA_SLOW))
    rsi = relative_strength_index(closes, RSI_LENGTH)
    atr = average_true_range(highs, lows, closes, ATR_LENGTH)
    positions = {day: position for position, day in enumerate(index)}
    window_positions = [(day, positions[day]) for day in window if day in positions]
    payload["windowSessionsPresent"] = [day.isoformat() for day, _ in window_positions]

    if not window_positions:
        return _no_match(
            instrument_key,
            symbol,
            ErrorCode.NO_SESSION_IN_WINDOW,
            latest_data_date,
            payload,
        )

    evaluations: list[dict[str, Any]] = []
    setups: list[EmaPullbackSetup] = []
    for session_date, position in window_positions:
        ema50 = float(emas["ema_50"].iloc[position])
        ema200 = float(emas["ema_200"].iloc[position])
        rsi14 = float(rsi.iloc[position])
        atr14 = float(atr.iloc[position])
        available = all(math.isfinite(value) for value in (ema50, ema200, rsi14, atr14))
        uptrend = bool(available and ema50 > ema200)
        touched_ema50 = bool(available and lows.iloc[position] <= ema50)
        closed_above_ema50 = bool(available and closes.iloc[position] > ema50)
        momentum_confirmed = bool(available and rsi14 > 50.0)
        matched = uptrend and touched_ema50 and closed_above_ema50 and momentum_confirmed

        next_position = position + 1
        entry_available = matched and next_position < len(ordered)
        entry_date = index[next_position] if entry_available else None
        entry = float(ordered[next_position].open) if entry_available else None
        stop_loss = entry - atr14 if entry is not None and entry > atr14 > 0 else None
        take_profit = entry + 2.0 * atr14 if entry is not None and stop_loss is not None else None

        evaluations.append(
            {
                "date": session_date.isoformat(),
                "available": available,
                "ema50": ema50 if math.isfinite(ema50) else None,
                "ema200": ema200 if math.isfinite(ema200) else None,
                "rsi14": rsi14 if math.isfinite(rsi14) else None,
                "atr14": atr14 if math.isfinite(atr14) else None,
                "low": float(lows.iloc[position]),
                "close": float(closes.iloc[position]),
                "uptrend": uptrend,
                "touchedEma50": touched_ema50,
                "closedAboveEma50": closed_above_ema50,
                "momentumConfirmed": momentum_confirmed,
                "matched": matched,
            }
        )
        if matched:
            setups.append(
                EmaPullbackSetup(
                    date=session_date,
                    low=float(lows.iloc[position]),
                    close=float(closes.iloc[position]),
                    ema50=ema50,
                    ema200=ema200,
                    rsi14=rsi14,
                    atr14=atr14,
                    entry_date=entry_date,
                    entry=entry,
                    stop_loss=stop_loss,
                    take_profit=take_profit,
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
        ErrorCode.INSUFFICIENT_HISTORY_PULLBACK
        if evaluations and all(not item["available"] for item in evaluations)
        else ErrorCode.NO_MATCH
    )
    return _no_match(instrument_key, symbol, code, latest_data_date, payload)


def _no_match(
    instrument_key: str,
    symbol: str,
    code: ErrorCode,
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
