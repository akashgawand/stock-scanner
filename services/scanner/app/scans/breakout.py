"""Daily compression-watch and confirmed-breakout strategies."""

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
from app.scans.types import BreakoutSetup, Candle, SymbolScanResult

EMA_FAST = 50
EMA_SLOW = 200
RSI_LENGTH = 14
ATR_LENGTH = 14
RESISTANCE_LENGTH = 20
ATR_COMPARISON_BARS = 10
MAX_EXTENSION = 0.15
NEAR_RESISTANCE = 0.95
BREAKOUT_VOLUME_MULTIPLE = 1.5


def scan_watch_universe(
    items: Sequence[tuple[str, str, Sequence[Candle]]],
    _benchmark_candles: Sequence[Candle],
    sessions: Sequence[date],
    settings: ScannerSettings,
) -> list[SymbolScanResult]:
    return [
        scan_symbol(instrument_key, symbol, candles, sessions, settings, confirmed=False)
        for instrument_key, symbol, candles in items
    ]


def scan_confirmed_universe(
    items: Sequence[tuple[str, str, Sequence[Candle]]],
    _benchmark_candles: Sequence[Candle],
    sessions: Sequence[date],
    settings: ScannerSettings,
) -> list[SymbolScanResult]:
    return [
        scan_symbol(instrument_key, symbol, candles, sessions, settings, confirmed=True)
        for instrument_key, symbol, candles in items
    ]


def scan_symbol(
    instrument_key: str,
    symbol: str,
    candles: Sequence[Candle],
    sessions: Sequence[date],
    _settings: ScannerSettings,
    *,
    confirmed: bool,
) -> SymbolScanResult:
    window = tuple(sorted(set(sessions), reverse=True))
    payload: dict[str, Any] = {
        "window": [day.isoformat() for day in window],
        "confirmed": confirmed,
        "emaFast": EMA_FAST,
        "emaSlow": EMA_SLOW,
        "rsiLength": RSI_LENGTH,
        "atrLength": ATR_LENGTH,
        "resistanceLength": RESISTANCE_LENGTH,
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
        return _no_match(instrument_key, symbol, ErrorCode(exc.code), latest_data_date, payload)

    index = pd.Index([candle.session_date for candle in ordered], name="session_date")
    closes = pd.Series([candle.close for candle in ordered], index=index, dtype="float64")
    highs = pd.Series([candle.high for candle in ordered], index=index, dtype="float64")
    lows = pd.Series([candle.low for candle in ordered], index=index, dtype="float64")
    volumes = pd.Series([candle.volume for candle in ordered], index=index, dtype="float64")
    emas = ema_frame(closes, (EMA_FAST, EMA_SLOW))
    rsi = relative_strength_index(closes, RSI_LENGTH)
    atr = average_true_range(highs, lows, closes, ATR_LENGTH)
    positions = {day: position for position, day in enumerate(index)}
    window_positions = [(day, positions[day]) for day in window if day in positions]
    payload["windowSessionsPresent"] = [day.isoformat() for day, _ in window_positions]
    if not window_positions:
        return _no_match(
            instrument_key, symbol, ErrorCode.NO_SESSION_IN_WINDOW, latest_data_date, payload
        )

    evaluations: list[dict[str, Any]] = []
    setups: list[BreakoutSetup] = []
    for session_date, position in window_positions:
        ema50 = float(emas["ema_50"].iloc[position])
        ema200 = float(emas["ema_200"].iloc[position])
        rsi14 = float(rsi.iloc[position])
        atr14 = float(atr.iloc[position])
        prior_atr14 = (
            float(atr.iloc[position - ATR_COMPARISON_BARS])
            if position >= ATR_COMPARISON_BARS
            else math.nan
        )
        enough_ranges = position >= RESISTANCE_LENGTH
        resistance20 = (
            float(highs.iloc[position - RESISTANCE_LENGTH : position].max())
            if enough_ranges
            else math.nan
        )
        average_volume20 = (
            float(volumes.iloc[position - RESISTANCE_LENGTH : position].mean())
            if enough_ranges
            else math.nan
        )
        values = (ema50, ema200, rsi14, atr14, prior_atr14, resistance20, average_volume20)
        available = (
            enough_ranges and all(math.isfinite(value) for value in values) and average_volume20 > 0
        )
        close = float(closes.iloc[position])
        volume = float(volumes.iloc[position])
        extension_pct = (close / ema50 - 1.0) * 100.0 if math.isfinite(ema50) else math.nan
        volume_ratio = volume / average_volume20 if average_volume20 > 0 else math.nan
        trend = bool(available and close > ema50 > ema200)
        not_extended = bool(available and close <= ema50 * (1.0 + MAX_EXTENSION))

        if confirmed:
            resistance_rule = bool(available and close > resistance20)
            volume_rule = bool(available and volume > BREAKOUT_VOLUME_MULTIPLE * average_volume20)
            rsi_rule = bool(available and 50.0 <= rsi14 <= 70.0)
            compression_rule = True
        else:
            resistance_rule = bool(
                available and NEAR_RESISTANCE * resistance20 <= close <= resistance20
            )
            volume_rule = bool(available and volume > average_volume20)
            rsi_rule = bool(available and 50.0 <= rsi14 <= 68.0)
            compression_rule = bool(available and atr14 < prior_atr14)

        matched = (
            trend
            and not_extended
            and resistance_rule
            and volume_rule
            and rsi_rule
            and compression_rule
        )
        next_position = position + 1
        entry_available = confirmed and matched and next_position < len(ordered)
        entry_date = index[next_position] if entry_available else None
        entry = float(ordered[next_position].open) if entry_available else None
        planned_stop = float(lows.iloc[position]) - atr14 if entry is not None else None
        stop_loss = (
            planned_stop
            if entry is not None and planned_stop is not None and entry > planned_stop > 0
            else None
        )
        risk = entry - stop_loss if entry is not None and stop_loss is not None else None
        take_profit = (
            entry + 2.0 * risk if entry is not None and risk is not None and risk > 0 else None
        )

        evaluations.append(
            {
                "date": session_date.isoformat(),
                "available": available,
                "trend": trend,
                "notExtended": not_extended,
                "resistanceRule": resistance_rule,
                "volumeRule": volume_rule,
                "rsiRule": rsi_rule,
                "compressionRule": compression_rule,
                "matched": matched,
            }
        )
        if matched:
            setups.append(
                BreakoutSetup(
                    date=session_date,
                    high=float(highs.iloc[position]),
                    low=float(lows.iloc[position]),
                    close=close,
                    volume=volume,
                    average_volume20=average_volume20,
                    volume_ratio=volume_ratio,
                    resistance20=resistance20,
                    ema50=ema50,
                    ema200=ema200,
                    rsi14=rsi14,
                    atr14=atr14,
                    prior_atr14=prior_atr14,
                    extension_pct=extension_pct,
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
        ErrorCode.INSUFFICIENT_HISTORY_BREAKOUT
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
