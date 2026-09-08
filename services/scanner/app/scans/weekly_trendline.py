"""Completed-week breakout above a descending three-touch resistance line."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.core.config import ScannerSettings
from app.core.errors import AppError, ErrorCode, diagnostic_message
from app.scans.engine import validated_candles
from app.scans.types import (
    Candle,
    SymbolScanResult,
    TrendlineTouch,
    WeeklyTrendlineBreakoutSetup,
)

LOOKBACK_WEEKS = 104
MIN_HISTORY_WEEKS = 30
PIVOT_RADIUS = 2
MIN_TOUCHES = 3
MIN_TOUCH_SEPARATION = 3
TOUCH_TOLERANCE = 0.015


@dataclass(frozen=True, slots=True)
class _Line:
    first: int
    slope: float
    intercept: float
    touches: tuple[int, ...]
    mean_error: float

    def at(self, position: int) -> float:
        return self.intercept + self.slope * position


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
        "timeframe": "week",
        "window": [day.isoformat() for day in window],
        "lookbackWeeks": LOOKBACK_WEEKS,
        "pivotRadius": PIVOT_RADIUS,
        "minimumTouches": MIN_TOUCHES,
        "touchTolerancePct": TOUCH_TOLERANCE * 100.0,
        "sessions": [],
        "candleCount": len(candles),
    }
    if not candles:
        return _no_match(instrument_key, symbol, ErrorCode.NO_WEEKLY_DATA, None, payload)

    latest_data_date = max(candle.session_date for candle in candles)
    payload["latestDataDate"] = latest_data_date.isoformat()
    try:
        ordered = validated_candles(candles)
    except AppError as exc:
        payload["details"] = exc.details
        return _no_match(instrument_key, symbol, ErrorCode(exc.code), latest_data_date, payload)

    positions = {candle.session_date: position for position, candle in enumerate(ordered)}
    window_positions = [(day, positions[day]) for day in window if day in positions]
    payload["windowSessionsPresent"] = [day.isoformat() for day, _ in window_positions]
    if not window_positions:
        return _no_match(
            instrument_key, symbol, ErrorCode.NO_SESSION_IN_WINDOW, latest_data_date, payload
        )

    evaluations: list[dict[str, Any]] = []
    setups: list[WeeklyTrendlineBreakoutSetup] = []
    for session_date, position in window_positions:
        enough_history = position >= MIN_HISTORY_WEEKS - 1
        line = _best_line(ordered, position) if enough_history else None
        trendline_value = line.at(position) if line is not None else None
        previous_line = line.at(position - 1) if line is not None else None
        previous_close = ordered[position - 1].close if position > 0 else None
        matched = bool(
            line is not None
            and trendline_value is not None
            and trendline_value > 0
            and previous_line is not None
            and previous_close is not None
            and previous_close <= previous_line
            and ordered[position].close > trendline_value
        )
        evaluations.append(
            {
                "date": session_date.isoformat(),
                "available": enough_history,
                "pivotCount": len(_pivot_highs(ordered, position)),
                "touchCount": len(line.touches) if line is not None else 0,
                "trendlineValue": trendline_value,
                "slopePerWeek": line.slope if line is not None else None,
                "close": ordered[position].close,
                "matched": matched,
            }
        )
        if not matched or line is None or trendline_value is None:
            continue

        next_position = position + 1
        entry_available = next_position < len(ordered)
        entry_date = ordered[next_position].session_date if entry_available else None
        entry = ordered[next_position].open if entry_available else None
        setups.append(
            WeeklyTrendlineBreakoutSetup(
                date=session_date,
                open=ordered[position].open,
                high=ordered[position].high,
                low=ordered[position].low,
                close=ordered[position].close,
                trendline_value=trendline_value,
                slope_per_week=line.slope,
                touches=tuple(
                    TrendlineTouch(
                        date=ordered[index].session_date,
                        high=ordered[index].high,
                        line_value=line.at(index),
                    )
                    for index in line.touches
                ),
                entry_date=entry_date,
                entry=entry,
                stop_loss=ordered[position].low,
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
        ErrorCode.INSUFFICIENT_WEEKLY_HISTORY
        if evaluations and all(not item["available"] for item in evaluations)
        else ErrorCode.NO_MATCH
    )
    return _no_match(instrument_key, symbol, code, latest_data_date, payload)


def _pivot_highs(candles: Sequence[Candle], signal_position: int) -> list[int]:
    start = max(PIVOT_RADIUS, signal_position - LOOKBACK_WEEKS)
    stop = signal_position - PIVOT_RADIUS
    pivots: list[int] = []
    for position in range(start, stop):
        window = candles[position - PIVOT_RADIUS : position + PIVOT_RADIUS + 1]
        if candles[position].high == max(candle.high for candle in window):
            if not pivots or position - pivots[-1] >= MIN_TOUCH_SEPARATION:
                pivots.append(position)
            elif candles[position].high > candles[pivots[-1]].high:
                pivots[-1] = position
    return pivots


def _best_line(candles: Sequence[Candle], signal_position: int) -> _Line | None:
    pivots = _pivot_highs(candles, signal_position)
    candidates: list[_Line] = []
    for first_offset, first in enumerate(pivots):
        for last in pivots[first_offset + 1 :]:
            slope = (candles[last].high - candles[first].high) / (last - first)
            if slope >= 0:
                continue
            intercept = candles[first].high - slope * first

            def at(position: int, *, base: float = intercept, rate: float = slope) -> float:
                return base + rate * position

            if at(signal_position) <= 0:
                continue
            touches = tuple(
                pivot
                for pivot in pivots
                if first <= pivot <= last
                and abs(candles[pivot].high - at(pivot)) / at(pivot) <= TOUCH_TOLERANCE
            )
            if len(touches) < MIN_TOUCHES:
                continue
            if any(
                candles[position].high > at(position) * (1.0 + TOUCH_TOLERANCE)
                for position in range(first, signal_position)
            ):
                continue
            if any(
                candles[position].close > at(position) for position in range(first, signal_position)
            ):
                continue
            mean_error = sum(
                abs(candles[touch].high - at(touch)) / at(touch) for touch in touches
            ) / len(touches)
            candidates.append(
                _Line(
                    first=first,
                    slope=slope,
                    intercept=intercept,
                    touches=touches,
                    mean_error=mean_error,
                )
            )
    if not candidates:
        return None
    return max(
        candidates,
        key=lambda line: (
            len(line.touches),
            line.touches[-1],
            line.touches[-1] - line.first,
            -line.mean_error,
        ),
    )


def _no_match(
    instrument_key: str,
    symbol: str,
    code: ErrorCode,
    latest_data_date: date | None,
    payload: dict[str, Any],
) -> SymbolScanResult:
    message = (
        "No qualifying weekly trendline breakout in the latest completed week."
        if code is ErrorCode.NO_MATCH
        else diagnostic_message(code)
    )
    return SymbolScanResult(
        instrument_key=instrument_key,
        symbol=symbol,
        matched=False,
        diagnostic_code=str(code),
        diagnostic_message=message,
        latest_data_date=latest_data_date,
        payload=payload,
    )
