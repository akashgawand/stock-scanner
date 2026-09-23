"""Recent EMA 20 and EMA 50 crosses above EMA 200.

The setup is intentionally fixed: both bullish crosses must occur within seven
completed stock sessions of one another, and the scan window retains signals
from the latest ten completed market sessions.  Volume is evidence, not a
filter; it is compared with the 20 sessions immediately before each cross.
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
from app.scans.types import Candle, EmaClusterCrossSetup, SymbolScanResult

EMA20 = 20
EMA50 = 50
EMA200 = 200
PAIR_WINDOW = 7
RESISTANCE_WINDOW = 60

__all__ = ["scan_symbol", "scan_universe"]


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


def _volume_change(volumes: pd.Series, position: int) -> tuple[float | None, bool | None]:
    prior = volumes.iloc[position - 20 : position]
    average = float(prior.mean()) if len(prior) == 20 else math.nan
    if not math.isfinite(average) or average <= 0:
        return None, None
    change = (float(volumes.iloc[position]) / average - 1.0) * 100.0
    return change, change > 0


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
        "emaLengths": [EMA20, EMA50, EMA200],
        "pairWindowSessions": PAIR_WINDOW,
        "resistanceWindowSessions": RESISTANCE_WINDOW,
        "candleCount": len(candles),
    }
    if not candles:
        return _no_match(instrument_key, symbol, ErrorCode.NO_DATA, None, payload)

    latest_data_date = max(candle.session_date for candle in candles)
    try:
        ordered = validated_candles(candles)
    except AppError as exc:
        payload["details"] = exc.details
        return _no_match(instrument_key, symbol, ErrorCode(exc.code), latest_data_date, payload)

    index = pd.Index([candle.session_date for candle in ordered], name="session_date")
    closes = pd.Series([candle.close for candle in ordered], index=index, dtype="float64")
    volumes = pd.Series([candle.volume for candle in ordered], index=index, dtype="float64")
    ema20 = tradingview_ema(closes, EMA20)
    ema50 = tradingview_ema(closes, EMA50)
    ema200 = tradingview_ema(closes, EMA200)
    positions = {day: position for position, day in enumerate(index)}
    window_positions = [(day, positions[day]) for day in window if day in positions]
    payload["windowSessionsPresent"] = [day.isoformat() for day, _ in window_positions]
    if not window_positions:
        return _no_match(
            instrument_key, symbol, ErrorCode.NO_SESSION_IN_WINDOW, latest_data_date, payload
        )

    crosses: dict[int, list[int]] = {EMA20: [], EMA50: []}
    evaluations: list[dict[str, Any]] = []
    for session_date, position in window_positions:
        values = {
            EMA20: float(ema20.iloc[position]),
            EMA50: float(ema50.iloc[position]),
            EMA200: float(ema200.iloc[position]),
        }
        previous = {
            EMA20: float(ema20.iloc[position - 1]) if position else math.nan,
            EMA50: float(ema50.iloc[position - 1]) if position else math.nan,
            EMA200: float(ema200.iloc[position - 1]) if position else math.nan,
        }
        crossed: list[int] = []
        for length in (EMA20, EMA50):
            available = all(
                math.isfinite(value)
                for value in (values[length], values[EMA200], previous[length], previous[EMA200])
            )
            if (
                available
                and values[length] > values[EMA200]
                and previous[length] <= previous[EMA200]
            ):
                crosses[length].append(position)
                crossed.append(length)
        evaluations.append(
            {
                "date": session_date.isoformat(),
                "ema20": values[EMA20] if math.isfinite(values[EMA20]) else None,
                "ema50": values[EMA50] if math.isfinite(values[EMA50]) else None,
                "ema200": values[EMA200] if math.isfinite(values[EMA200]) else None,
                "crossed": crossed,
            }
        )
    payload["sessions"] = evaluations

    pairs = [
        (max(pos20, pos50), pos20, pos50)
        for pos20 in crosses[EMA20]
        for pos50 in crosses[EMA50]
        if abs(pos20 - pos50) <= PAIR_WINDOW
    ]
    if not pairs:
        unavailable = all(item["ema200"] is None for item in evaluations)
        code = ErrorCode.INSUFFICIENT_HISTORY_SLOW_EMA if unavailable else ErrorCode.NO_MATCH
        return _no_match(instrument_key, symbol, code, latest_data_date, payload)

    _, pos20, pos50 = max(pairs)
    signal_position = max(pos20, pos50)
    latest_position = max(position for _, position in window_positions)
    latest_close = float(closes.iloc[latest_position])
    prior_highs = (
        candle.high
        for candle in ordered[max(0, latest_position - RESISTANCE_WINDOW) : latest_position]
        if candle.high > latest_close
    )
    next_resistance = min(prior_highs, default=None)
    volume20, volume20_risen = _volume_change(volumes, pos20)
    volume50, volume50_risen = _volume_change(volumes, pos50)
    setup = EmaClusterCrossSetup(
        date=index[signal_position],
        ema20_cross_date=index[pos20],
        ema50_cross_date=index[pos50],
        cross_gap_sessions=abs(pos20 - pos50),
        signal_age_sessions=latest_position - signal_position,
        close=latest_close,
        ema20=float(ema20.iloc[latest_position]),
        ema50=float(ema50.iloc[latest_position]),
        ema200=float(ema200.iloc[latest_position]),
        next_resistance=float(next_resistance) if next_resistance is not None else None,
        distance_to_resistance_pct=(
            (float(next_resistance) / latest_close - 1.0) * 100.0
            if next_resistance is not None
            else None
        ),
        ema20_volume_change_pct=volume20,
        ema20_volume_risen=volume20_risen,
        ema50_volume_change_pct=volume50,
        ema50_volume_risen=volume50_risen,
    )
    payload["matchedPair"] = setup.as_dict()
    return SymbolScanResult(
        instrument_key=instrument_key,
        symbol=symbol,
        matched=True,
        setups=(setup,),
        latest_data_date=latest_data_date,
        payload=payload,
    )
