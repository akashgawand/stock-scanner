"""The bearish purple-setup scan engine.

Pure calculation: no FastAPI, no SQLAlchemy, no HTTP client, no provider. Feed it
``Candle`` sequences and it returns ``SymbolScanResult`` objects, which makes the
identical code path reachable from the API, from a CSV fixture and from a test.

A candle qualifies when **all** of the following hold on the same daily bar:

1. **Bearish** — ``close < open``. A doji (``close == open``) does not qualify.
2. **Fast lanes outside their bands** — at least ``minimum_fast_lanes`` (2) of the
   three distance histograms ``distance_10 / distance_20 / distance_50`` sit
   strictly outside their own 20-bar, 2-sigma Bollinger Bands. Upper, lower and
   mixed combinations all qualify: directional agreement is *not* required, and
   "outside" is a per-bar state, never a crossover event.
3. **Close above both slow EMAs** — ``distance_200`` and ``distance_800`` are both
   present and **strictly greater than zero**, i.e. the close sits above the EMA
   200 *and* the EMA 800. This is a long-term-trend filter, not merely a
   data-availability check: a close below either slow EMA disqualifies the
   candle, and a distance of exactly zero disqualifies it too (strict ``>``,
   consistent with every other inequality in this strategy).

   The two failure modes are reported separately. If a slow distance cannot be
   computed at all the symbol lacks history and gets
   ``INSUFFICIENT_HISTORY_EMA800``; if the distances exist and simply fail the
   ``> 0`` test that is an ordinary rule failure and falls through to
   ``NO_MATCH``.
4. **Outperformance vs Nifty 50** — over ``comparison_bars`` (248) of the
   *stock's own* trading bars, ``alpha = stock_return - nifty_return`` is
   strictly greater than zero.

Only candles whose ``session_date`` falls inside the supplied ``sessions`` window
(the benchmark's latest completed sessions, newest first) are ever evaluated. A
stock that did not trade on one of those sessions does **not** get to reach back
to an older fourth session — the window is the window.

Deliberately *not* implemented, because the strategy does not include them: any
breakout above the setup candle's high, any breakout-monitoring window, bullish
purple candles, order placement, stops/targets/sizing, intraday candles, and any
requirement that the outside lanes share a direction.

Precision policy: everything stays in float64 end to end. The engine never
rounds; rounding is a presentation concern for the API/UI layers.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from app.core.config import ScannerSettings
from app.core.errors import AppError, ErrorCode, diagnostic_message
from app.indicators.bollinger import band_direction, bollinger_bands, outside_band
from app.indicators.distance import distance_column, distance_frame
from app.indicators.ema import ema_frame
from app.scans.types import (
    BandDirection,
    Candle,
    LaneMix,
    LaneValues,
    SetupCandle,
    SymbolScanResult,
)

__all__ = [
    "build_indicator_frame",
    "scan_symbol",
    "scan_universe",
    "validated_candles",
]

_PRICE_FIELDS = ("open", "high", "low", "close")


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #
def _is_positive_finite(value: Any) -> bool:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    return math.isfinite(number) and number > 0.0


def _json_float(value: Any) -> float | None:
    """float64 -> JSON-safe float, with NaN/inf becoming ``None``."""
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _slow_distance(values: dict[int, float | None], length: int) -> float:
    """Slow-lane distance for the audit trail; missing lanes surface as NaN."""
    value = values.get(length)
    return float("nan") if value is None else float(value)


def _lane_payload(lane: LaneValues) -> dict[str, Any]:
    return {
        "ema": lane.ema,
        "distance": _json_float(lane.distance),
        "basis": _json_float(lane.basis),
        "upperBand": _json_float(lane.upper_band),
        "lowerBand": _json_float(lane.lower_band),
        "outside": lane.outside,
        "direction": str(lane.direction) if lane.direction else None,
    }


def _lane_mix(lanes: Sequence[LaneValues]) -> str | None:
    directions = {lane.direction for lane in lanes if lane.outside}
    if not directions:
        return None
    if directions == {BandDirection.UPPER}:
        return str(LaneMix.UPPER)
    if directions == {BandDirection.LOWER}:
        return str(LaneMix.LOWER)
    return str(LaneMix.MIXED)


def _unique_lengths(*groups: Iterable[int]) -> tuple[int, ...]:
    seen: dict[int, None] = {}
    for group in groups:
        for raw in group:
            seen.setdefault(int(raw), None)
    return tuple(seen)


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
        setups=(),
        diagnostic_code=str(code),
        diagnostic_message=diagnostic_message(code),
        latest_data_date=latest_data_date,
        payload=payload,
    )


# --------------------------------------------------------------------------- #
# candle validation + indicator frame
# --------------------------------------------------------------------------- #
def validated_candles(candles: Sequence[Candle]) -> list[Candle]:
    """Sort ascending and reject unusable input.

    Raises :class:`AppError` with ``NO_DATA``, ``DUPLICATE_CANDLES`` or
    ``INVALID_CANDLE_DATA``. Duplicates are rejected explicitly rather than
    silently de-duplicated: a symbol with two rows for one session date has a
    data-pipeline bug, and quietly picking one of them would hide it.
    """
    if not candles:
        raise AppError(code=ErrorCode.NO_DATA)

    ordered = sorted(candles, key=lambda candle: candle.session_date)

    seen: set[date] = set()
    duplicates: list[date] = []
    for candle in ordered:
        if candle.session_date in seen:
            duplicates.append(candle.session_date)
        seen.add(candle.session_date)
    if duplicates:
        raise AppError(
            code=ErrorCode.DUPLICATE_CANDLES,
            details={"dates": sorted({d.isoformat() for d in duplicates})},
        )

    for candle in ordered:
        for field_name in _PRICE_FIELDS:
            if not _is_positive_finite(getattr(candle, field_name)):
                raise AppError(
                    code=ErrorCode.INVALID_CANDLE_DATA,
                    details={
                        "date": candle.session_date.isoformat(),
                        "field": field_name,
                        "value": repr(getattr(candle, field_name)),
                    },
                )
        if (
            not candle.low
            <= min(candle.open, candle.close)
            <= max(candle.open, candle.close)
            <= candle.high
        ):
            raise AppError(
                code=ErrorCode.INVALID_CANDLE_DATA,
                details={"date": candle.session_date.isoformat(), "reason": "inconsistent_ohlc"},
            )
        volume = candle.volume
        if volume is not None:
            try:
                volume_f = float(volume)
            except (TypeError, ValueError):
                volume_f = float("nan")
            if not math.isfinite(volume_f) or volume_f < 0.0:
                raise AppError(
                    code=ErrorCode.INVALID_CANDLE_DATA,
                    details={
                        "date": candle.session_date.isoformat(),
                        "field": "volume",
                        "value": repr(volume),
                    },
                )

    return ordered


def build_indicator_frame(candles: Sequence[Candle], settings: ScannerSettings) -> pd.DataFrame:
    """OHLC plus every derived column, indexed by ``session_date`` ascending.

    Columns: ``open/high/low/close/volume``, ``bearish``, ``ema_{n}``,
    ``distance_{n}`` for every configured length, and for each *fast* lane
    ``basis_{n}``, ``deviation_{n}``, ``upper_{n}``, ``lower_{n}``,
    ``outside_{n}``, ``direction_{n}`` — finally ``fast_count``.

    Raises :class:`AppError` for empty, duplicated or invalid candle input so
    that callers cannot compute on data the scan would have rejected.
    """
    ordered = validated_candles(candles)

    index = pd.Index([candle.session_date for candle in ordered], name="session_date")
    frame = pd.DataFrame(
        {
            "open": np.array([c.open for c in ordered], dtype="float64"),
            "high": np.array([c.high for c in ordered], dtype="float64"),
            "low": np.array([c.low for c in ordered], dtype="float64"),
            "close": np.array([c.close for c in ordered], dtype="float64"),
            "volume": np.array([float(c.volume or 0.0) for c in ordered], dtype="float64"),
        },
        index=index,
    )
    frame["bearish"] = frame["close"] < frame["open"]

    lengths = _unique_lengths(
        settings.ema_lengths, settings.fast_ema_lengths, settings.slow_ema_lengths
    )
    emas = ema_frame(frame["close"], lengths)
    distances = distance_frame(frame["close"], emas, lengths)
    frame = frame.join(emas).join(distances)

    fast_lengths = tuple(int(n) for n in settings.fast_ema_lengths)
    for length in fast_lengths:
        column = distance_column(length)
        bands = bollinger_bands(frame[column], period=settings.bb_period, stddev=settings.bb_stddev)
        frame[f"basis_{length}"] = bands.basis
        frame[f"deviation_{length}"] = bands.deviation
        frame[f"upper_{length}"] = bands.upper
        frame[f"lower_{length}"] = bands.lower
        frame[f"outside_{length}"] = outside_band(frame[column], bands)
        frame[f"direction_{length}"] = band_direction(frame[column], bands)

    outside_columns = [f"outside_{length}" for length in fast_lengths]
    if outside_columns:
        frame["fast_count"] = frame[outside_columns].sum(axis=1).astype("int64")
    else:
        frame["fast_count"] = 0

    return frame


# --------------------------------------------------------------------------- #
# benchmark alignment
# --------------------------------------------------------------------------- #
def _benchmark_close_series(benchmark_candles: Sequence[Candle]) -> pd.Series:
    """Sorted, de-duplicated Nifty closes with unusable rows removed.

    The benchmark is *cleaned*, not rejected: unlike the scanned symbol, a bad or
    duplicated index row must not fail the whole scan. Duplicates keep the last
    occurrence (the most recently written value) and non-finite / non-positive
    closes are dropped so a later forward-fill carries the last genuinely valid
    close instead of propagating rubbish.
    """
    if not benchmark_candles:
        return pd.Series(dtype="float64", index=pd.Index([], name="session_date"))

    pairs: dict[date, float] = {}
    for candle in sorted(benchmark_candles, key=lambda c: c.session_date):
        if _is_positive_finite(candle.close):
            pairs[candle.session_date] = float(candle.close)
        else:
            pairs.pop(candle.session_date, None)

    ordered_dates = sorted(pairs)
    return pd.Series(
        [pairs[day] for day in ordered_dates],
        index=pd.Index(ordered_dates, name="session_date"),
        dtype="float64",
    )


def _align_benchmark(benchmark: pd.Series, stock_index: pd.Index) -> pd.Series:
    """Reindex the benchmark onto the stock's trading dates with forward-fill.

    The **stock's** trading-date index is the anchor calendar, so both series
    always start and end on exactly the same calendar dates and can never drift
    apart. Forward-fill covers dates the index did not print (or that were
    dropped as invalid); dates before the benchmark's history stay ``NaN``
    because back-filling would invent a price that never existed.
    """
    if benchmark.empty:
        return pd.Series(np.nan, index=stock_index, dtype="float64")
    aligned = benchmark.reindex(stock_index, method="ffill")
    aligned.index = stock_index
    return aligned.astype("float64")


# --------------------------------------------------------------------------- #
# per-session evaluation
# --------------------------------------------------------------------------- #
def _evaluate_session(
    *,
    frame: pd.DataFrame,
    position: int,
    aligned_nifty: pd.Series,
    settings: ScannerSettings,
    fast_lengths: tuple[int, ...],
    slow_lengths: tuple[int, ...],
) -> tuple[dict[str, Any], SetupCandle | None]:
    """Evaluate one in-window candle. Returns (audit payload, setup or None)."""
    row = frame.iloc[position]
    session_date: date = frame.index[position]

    bearish = bool(row["bearish"])
    bearish_ok = bearish or not settings.require_bearish_candle

    lanes: list[LaneValues] = []
    for length in fast_lengths:
        raw_direction = row[f"direction_{length}"]
        lanes.append(
            LaneValues(
                ema=length,
                distance=float(row[distance_column(length)]),
                basis=float(row[f"basis_{length}"]),
                upper_band=float(row[f"upper_{length}"]),
                lower_band=float(row[f"lower_{length}"]),
                outside=bool(row[f"outside_{length}"]),
                direction=BandDirection(raw_direction) if raw_direction else None,
            )
        )
    fast_count = int(row["fast_count"])
    fast_ok = fast_count >= settings.minimum_fast_lanes

    slow_values: dict[int, float | None] = {
        length: _json_float(row.get(distance_column(length))) for length in slow_lengths
    }
    slow_available = bool(slow_values) and all(value is not None for value in slow_values.values())
    slow_ready = slow_available and all(
        value > 0.0
        for value in slow_values.values()
        if value is not None  # narrowed by slow_available
    )

    # --- outperformance ---------------------------------------------------- #
    anchor_position = position - settings.comparison_bars
    comparison_available = anchor_position >= 0
    benchmark_aligned = False
    anchor_date: date | None = None
    stock_anchor_close: float | None = None
    nifty_anchor_close: float | None = None
    nifty_close: float | None = None
    stock_return: float | None = None
    nifty_return: float | None = None
    alpha: float | None = None

    if comparison_available:
        anchor_date = frame.index[anchor_position]
        stock_anchor_close = _json_float(frame["close"].iloc[anchor_position])
        nifty_anchor_close = _json_float(aligned_nifty.iloc[anchor_position])
        nifty_close = _json_float(aligned_nifty.iloc[position])
        usable = (
            stock_anchor_close is not None
            and stock_anchor_close != 0.0
            and nifty_anchor_close is not None
            and nifty_anchor_close != 0.0
            and nifty_close is not None
            and nifty_close != 0.0
        )
        benchmark_aligned = bool(usable)
        # The ``is not None`` tests are repeated so a type checker can narrow the
        # three optionals; ``usable`` already implies every one of them.
        if (
            usable
            and stock_anchor_close is not None
            and nifty_anchor_close is not None
            and nifty_close is not None
        ):
            close_now = float(row["close"])
            stock_return = ((close_now - stock_anchor_close) / stock_anchor_close) * 100.0
            nifty_return = ((nifty_close - nifty_anchor_close) / nifty_anchor_close) * 100.0
            alpha = stock_return - nifty_return

    alpha_ok = (
        (alpha is not None and alpha > 0.0)
        if settings.require_positive_alpha
        else alpha is not None
    )

    matched = bool(bearish_ok and fast_ok and slow_ready and alpha_ok)

    failure_code: str | None = None
    reason: str | None = None
    if not matched:
        if not bearish_ok:
            reason = "Candle is not bearish (close is not below open)."
        elif not fast_ok:
            reason = (
                f"Only {fast_count} of {len(fast_lengths)} fast lanes are outside "
                f"their bands; {settings.minimum_fast_lanes} required."
            )
        elif not slow_available:
            failure_code = str(ErrorCode.INSUFFICIENT_HISTORY_EMA800)
            reason = "EMA 200 / EMA 800 distance could not be computed."
        elif not slow_ready:
            below = ", ".join(
                f"EMA {length} distance {slow_values[length]:.4f}"
                for length in slow_lengths
                if (slow_values[length] or 0.0) <= 0.0
            )
            reason = f"Close is not above every slow EMA ({below})."
        elif not comparison_available:
            failure_code = str(ErrorCode.INSUFFICIENT_HISTORY_COMPARISON)
            reason = (
                f"Needs {settings.comparison_bars} earlier trading bars for the "
                f"return comparison; only {position} available."
            )
        elif not benchmark_aligned:
            failure_code = str(ErrorCode.MISSING_BENCHMARK_ALIGNMENT)
            reason = "No usable Nifty 50 close on the anchor or setup date."
        else:
            reason = f"Alpha {alpha:.4f} is not positive."

    payload: dict[str, Any] = {
        "date": session_date.isoformat(),
        "open": _json_float(row["open"]),
        "high": _json_float(row["high"]),
        "low": _json_float(row["low"]),
        "close": _json_float(row["close"]),
        "bearish": bearish,
        "fastCount": fast_count,
        "fastCondition": fast_ok,
        "laneMix": _lane_mix(lanes),
        "lanes": [_lane_payload(lane) for lane in lanes],
        "slowAvailable": slow_available,
        "slowReady": slow_ready,
        "slowDistances": {f"ema{length}": slow_values[length] for length in slow_lengths},
        "ema200Distance": slow_values.get(200),
        "ema800Distance": slow_values.get(800),
        "comparisonAvailable": comparison_available,
        "benchmarkAligned": benchmark_aligned,
        "comparisonAnchorDate": anchor_date.isoformat() if anchor_date else None,
        "stockAnchorClose": stock_anchor_close,
        "niftyAnchorClose": nifty_anchor_close,
        "niftyClose": nifty_close,
        "stockReturn": stock_return,
        "niftyReturn": nifty_return,
        "alpha": alpha,
        "alphaPositive": bool(alpha is not None and alpha > 0.0),
        "matched": matched,
        "failureCode": failure_code,
        "reason": reason,
    }

    if not matched:
        return payload, None

    setup = SetupCandle(
        date=session_date,
        open=float(row["open"]),
        high=float(row["high"]),
        low=float(row["low"]),
        close=float(row["close"]),
        bearish=bearish,
        fast_count=fast_count,
        lanes=tuple(lanes),
        ema200_distance=_slow_distance(slow_values, 200),
        ema800_distance=_slow_distance(slow_values, 800),
        stock_return=float(stock_return),  # type: ignore[arg-type]
        nifty_return=float(nifty_return),  # type: ignore[arg-type]
        alpha=float(alpha),  # type: ignore[arg-type]
        comparison_anchor_date=anchor_date,  # type: ignore[arg-type]
        stock_anchor_close=float(stock_anchor_close),  # type: ignore[arg-type]
        nifty_anchor_close=float(nifty_anchor_close),  # type: ignore[arg-type]
        nifty_close=float(nifty_close),  # type: ignore[arg-type]
    )
    return payload, setup


# --------------------------------------------------------------------------- #
# public entry points
# --------------------------------------------------------------------------- #
def scan_symbol(
    instrument_key: str,
    symbol: str,
    candles: Sequence[Candle],
    benchmark_candles: Sequence[Candle],
    sessions: Sequence[date],
    settings: ScannerSettings,
) -> SymbolScanResult:
    """Run the full purple-setup scan for one instrument.

    ``sessions`` is the benchmark-derived market-session window (newest first).
    Only candles on those dates are evaluated; every other candle exists purely
    to feed the indicators. When several window sessions qualify the symbol is
    returned once carrying all of them, newest first.
    """
    return _scan_symbol(
        instrument_key=instrument_key,
        symbol=symbol,
        candles=candles,
        benchmark=_benchmark_close_series(benchmark_candles),
        sessions=sessions,
        settings=settings,
    )


def scan_universe(
    items: Sequence[tuple[str, str, Sequence[Candle]]],
    benchmark_candles: Sequence[Candle],
    sessions: Sequence[date],
    settings: ScannerSettings,
) -> list[SymbolScanResult]:
    """Scan many instruments against one benchmark.

    Every symbol is computed completely independently — EMAs and rolling windows
    can never bleed from one instrument into another — so this is exactly a loop
    over :func:`scan_symbol` with the benchmark series prepared once.
    """
    benchmark = _benchmark_close_series(benchmark_candles)
    return [
        _scan_symbol(
            instrument_key=instrument_key,
            symbol=symbol,
            candles=candles,
            benchmark=benchmark,
            sessions=sessions,
            settings=settings,
        )
        for instrument_key, symbol, candles in items
    ]


def _scan_symbol(
    *,
    instrument_key: str,
    symbol: str,
    candles: Sequence[Candle],
    benchmark: pd.Series,
    sessions: Sequence[date],
    settings: ScannerSettings,
) -> SymbolScanResult:
    window = tuple(sorted({day for day in sessions if day is not None}, reverse=True))
    base_payload: dict[str, Any] = {
        "window": [day.isoformat() for day in window],
        "comparisonBars": settings.comparison_bars,
        "minimumFastLanes": settings.minimum_fast_lanes,
        "bbPeriod": settings.bb_period,
        "bbStddev": settings.bb_stddev,
        "candleCount": len(candles),
        "sessions": [],
    }

    if not candles:
        return _result(
            instrument_key,
            symbol,
            ErrorCode.NO_DATA,
            latest_data_date=None,
            payload=base_payload,
        )

    latest_data_date = max(candle.session_date for candle in candles)
    base_payload["latestDataDate"] = latest_data_date.isoformat()

    try:
        frame = build_indicator_frame(candles, settings)
    except AppError as exc:
        payload = {**base_payload, "details": exc.details}
        return _result(
            instrument_key,
            symbol,
            ErrorCode(exc.code),
            latest_data_date=latest_data_date,
            payload=payload,
        )

    fast_lengths = tuple(int(n) for n in settings.fast_ema_lengths)
    slow_lengths = tuple(int(n) for n in settings.slow_ema_lengths)
    longest_slow = max(slow_lengths) if slow_lengths else 0
    base_payload["barCount"] = len(frame)

    # 1. Enough clean history for the slowest EMA at all?
    if longest_slow and len(frame) < longest_slow:
        base_payload["requiredBars"] = longest_slow
        return _result(
            instrument_key,
            symbol,
            ErrorCode.INSUFFICIENT_HISTORY_EMA800,
            latest_data_date=latest_data_date,
            payload=base_payload,
        )

    # 2. Enough distance observations to form the bands on every fast lane?
    band_counts = {
        length: int(frame[distance_column(length)].notna().sum()) for length in fast_lengths
    }
    if any(count < settings.bb_period for count in band_counts.values()):
        base_payload["distanceObservations"] = {
            f"ema{length}": count for length, count in band_counts.items()
        }
        base_payload["requiredObservations"] = settings.bb_period
        return _result(
            instrument_key,
            symbol,
            ErrorCode.INSUFFICIENT_HISTORY_BANDS,
            latest_data_date=latest_data_date,
            payload=base_payload,
        )

    # 3. Does the symbol trade on any session in the window?
    positions = {day: idx for idx, day in enumerate(frame.index)}
    window_positions = [(day, positions[day]) for day in window if day in positions]
    base_payload["windowSessionsPresent"] = [day.isoformat() for day, _ in window_positions]
    if not window_positions:
        return _result(
            instrument_key,
            symbol,
            ErrorCode.NO_SESSION_IN_WINDOW,
            latest_data_date=latest_data_date,
            payload=base_payload,
        )

    aligned_nifty = _align_benchmark(benchmark, frame.index)
    base_payload["benchmarkBars"] = int(benchmark.shape[0])

    evaluations: list[dict[str, Any]] = []
    setups: list[SetupCandle] = []
    for _day, position in window_positions:
        evaluation, setup = _evaluate_session(
            frame=frame,
            position=position,
            aligned_nifty=aligned_nifty,
            settings=settings,
            fast_lengths=fast_lengths,
            slow_lengths=slow_lengths,
        )
        evaluations.append(evaluation)
        if setup is not None:
            setups.append(setup)

    base_payload["sessions"] = evaluations

    if setups:
        setups.sort(key=lambda setup: setup.date, reverse=True)
        base_payload["matchedDates"] = [setup.date.isoformat() for setup in setups]
        return SymbolScanResult(
            instrument_key=instrument_key,
            symbol=symbol,
            matched=True,
            setups=tuple(setups),
            diagnostic_code=None,
            diagnostic_message=None,
            latest_data_date=latest_data_date,
            payload=base_payload,
        )

    base_payload["matchedDates"] = []
    code = _non_match_code(evaluations)
    return _result(
        instrument_key,
        symbol,
        code,
        latest_data_date=latest_data_date,
        payload=base_payload,
    )


def _non_match_code(evaluations: Sequence[dict[str, Any]]) -> ErrorCode:
    """Most specific diagnostic for a symbol where no window session qualified.

    Data-availability problems outrank a plain "did not qualify": if the engine
    could not even finish evaluating a session it says so, rather than implying
    the session was evaluated and rejected on the merits. A slow distance that
    *was* computed and merely failed the ``> 0`` trend filter is a rule failure,
    not a history problem, so it deliberately falls through to ``NO_MATCH``.
    """
    if evaluations and all(not item["slowAvailable"] for item in evaluations):
        return ErrorCode.INSUFFICIENT_HISTORY_EMA800
    if any(not item["comparisonAvailable"] for item in evaluations):
        return ErrorCode.INSUFFICIENT_HISTORY_COMPARISON
    if any(not item["benchmarkAligned"] for item in evaluations):
        return ErrorCode.MISSING_BENCHMARK_ALIGNMENT
    return ErrorCode.NO_MATCH
