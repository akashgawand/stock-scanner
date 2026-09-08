"""Weekly Stage-2 base scanner: the sequence that precedes a sustained rally.

The strategy looks for one shape, on completed weekly candles only::

    downtrend -> base -> volatility contraction -> higher lows
              -> resistance test -> volume expansion -> breakout

and reports a symbol at **two** points on that path:

``RALLY_SETUP_EARLY``
    Still under resistance, but everything that normally precedes a break is
    already in place: the weekly trend has turned, range and volume have dried
    up inside the base, lows are rising and the stock is beating the index.
    This is the watch list — the whole point is to see it *before* the break.

``RALLY_BREAKOUT_CONFIRMED``
    The weekly candle closed above the base's resistance on expanded volume,
    while the trend, relative-strength and entry-quality conditions still hold.

Both verdicts carry a 0-100 **rally potential score** built from five buckets
(base and contraction, weekly trend, relative strength, breakout and volume,
entry quality and liquidity). A symbol scoring below the configured minimum is
not reported at all, so an empty result means "nothing qualified" rather than
"here is the least-bad thing I found".

Two deliberate choices worth knowing before changing anything:

* **Everything is weekly.** The relative-strength window is expressed in weeks
  (12 by default, which is the ~60 trading days the daily form of this idea
  uses) so the strategy needs one timeframe rather than two. A stock is
  compared against the benchmark on the stock's own weekly calendar; benchmark
  closes are aligned onto it and forward-filled only where a week is genuinely
  missing, the same rule :mod:`app.scans.engine` uses for alpha.

* **An early setup can never be labelled explosive.** The band is derived from
  the score, then clamped to ``STRONG_RALLY_CANDIDATE`` for a setup that has
  not broken out. A stock still inside its base has not proved the thing the
  top band is meant to describe, and letting a high score imply otherwise
  would be the one dishonest number in the output.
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
from app.indicators.momentum import average_true_range, relative_strength_index
from app.scans.engine import validated_candles
from app.scans.types import Candle, RallySetup, SymbolScanResult

#: One configuration surface for the evaluator and the public strategy record.
CONFIG: dict[str, Any] = {
    "emaFast": 20,
    "emaSlow": 50,
    "emaTrail": 10,
    "slopeWeeks": 4,
    "minimumSlowSlopePct": -0.5,
    "resistanceWeeks": 26,
    "basePeakWeeks": 30,
    "minimumBaseWeeks": 8,
    "maximumBaseWeeks": 30,
    "atrLength": 20,
    "atrContractionWeeks": 10,
    "maximumAtrContractionRatio": 1.0,
    "volumeAverageWeeks": 20,
    "maximumBaseVolumeRatio": 1.0,
    "breakoutVolumeMultiple": 1.8,
    "relativeStrengthWeeks": 12,
    "rsiLength": 14,
    "rsiMinimum": 55,
    "rsiMaximum": 75,
    "maximumExtensionAtr": 1.5,
    "earlyProximityPct": 3.0,
    # Weekly traded-value proxy; INR10 crore per week (not a daily threshold).
    "minimumAverageTurnoverInr": 100_000_000,
    "turnoverTimeframe": "week",
    "minimumScore": 65,
    "watchScore": 65,
    "strongScore": 75,
    "explosiveScore": 85,
    "stopPivotWeeks": 10,
    "maximumStopPct": 12.0,
    "partialExitR": 2.0,
    "partialExitPct": 50.0,
    "entrySemantics": "planned_at_latest_completed_close",
    "trailSemantics": "trail_remainder_below_weekly_ema10",
}

#: EMA 50 needs 50 weeks before it emits anything, and the trend slope looks a
#: further ``slopeWeeks`` back, so 60 is the smallest history that can produce
#: a verdict on the merits rather than a shrug.
MIN_WEEKLY_BARS = 60

VERDICT_CONFIRMED = "RALLY_BREAKOUT_CONFIRMED"
VERDICT_EARLY = "RALLY_SETUP_EARLY"

BAND_EXPLOSIVE = "EXPLOSIVE_RALLY_CANDIDATE"
BAND_STRONG = "STRONG_RALLY_CANDIDATE"
BAND_WATCH = "WATCH_BEFORE_BREAKOUT"


def scan_universe(
    items: Sequence[tuple[str, str, Sequence[Candle]]],
    benchmark_candles: Sequence[Candle],
    sessions: Sequence[date],
    settings: ScannerSettings,
) -> list[SymbolScanResult]:
    benchmark = _benchmark_series(benchmark_candles)
    return [
        scan_symbol(instrument_key, symbol, candles, benchmark, sessions, settings)
        for instrument_key, symbol, candles in items
    ]


def _benchmark_series(candles: Sequence[Candle]) -> pd.Series:
    """Benchmark closes indexed by week, sorted and de-duplicated."""
    if not candles:
        return pd.Series(dtype="float64")
    frame = pd.DataFrame(
        {
            "session_date": [candle.session_date for candle in candles],
            "close": [candle.close for candle in candles],
        }
    )
    frame = frame.sort_values("session_date").drop_duplicates("session_date", keep="last")
    return pd.Series(
        frame["close"].to_numpy(dtype="float64"),
        index=pd.Index(frame["session_date"]),
        dtype="float64",
    )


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


def _band(score: int, verdict: str, config: dict[str, Any]) -> str:
    if score >= int(config["explosiveScore"]) and verdict == VERDICT_CONFIRMED:
        return BAND_EXPLOSIVE
    if score >= int(config["strongScore"]):
        return BAND_STRONG
    return BAND_WATCH


def _higher_lows(lows: pd.Series, start: int, end: int) -> bool:
    """True when the base's lows step up across its three thirds.

    A 2% tolerance on the middle-to-late comparison keeps a single noisy wick
    from disqualifying an otherwise textbook base.
    """
    span = end - start + 1
    if span < 6:
        return False
    third = span // 3
    first = float(lows.iloc[start : start + third].min())
    second = float(lows.iloc[start + third : start + 2 * third].min())
    last = float(lows.iloc[start + 2 * third : end + 1].min())
    if not all(math.isfinite(value) for value in (first, second, last)):
        return False
    return last > first and last >= second * 0.98


def _relative_strength(
    closes: pd.Series,
    benchmark: pd.Series,
    position: int,
    weeks: int,
) -> tuple[float, float, float]:
    """Stock return minus benchmark return over ``weeks`` completed weeks."""
    if position < weeks or benchmark.empty:
        return (math.nan, math.nan, math.nan)
    anchor_index = position - weeks
    stock_now = float(closes.iloc[position])
    stock_then = float(closes.iloc[anchor_index])
    if not (math.isfinite(stock_now) and math.isfinite(stock_then)) or stock_then <= 0:
        return (math.nan, math.nan, math.nan)

    aligned = benchmark.reindex(closes.index.union(benchmark.index)).ffill()
    aligned = aligned.reindex(closes.index)
    bench_now = float(aligned.iloc[position])
    bench_then = float(aligned.iloc[anchor_index])
    if not (math.isfinite(bench_now) and math.isfinite(bench_then)) or bench_then <= 0:
        return (math.nan, math.nan, math.nan)

    stock_return = (stock_now / stock_then - 1.0) * 100.0
    bench_return = (bench_now / bench_then - 1.0) * 100.0
    return (stock_return, bench_return, stock_return - bench_return)


def scan_symbol(
    instrument_key: str,
    symbol: str,
    candles: Sequence[Candle],
    benchmark: pd.Series,
    sessions: Sequence[date],
    settings: ScannerSettings,
) -> SymbolScanResult:
    config = _config_for(settings)
    window = tuple(sorted({day for day in sessions if day is not None}, reverse=True))
    payload: dict[str, Any] = {
        "timeframe": "week",
        "window": [day.isoformat() for day in window],
        "config": dict(config),
        "candleCount": len(candles),
        "evaluations": [],
        "vetoes": [],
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

    if len(ordered) < MIN_WEEKLY_BARS:
        payload["vetoes"] = ["insufficient_weekly_history"]
        return _no_match(
            instrument_key, symbol, ErrorCode.INSUFFICIENT_WEEKLY_HISTORY, latest_data_date, payload
        )

    index = pd.Index([candle.session_date for candle in ordered], name="session_date")
    closes = pd.Series([candle.close for candle in ordered], index=index, dtype="float64")
    highs = pd.Series([candle.high for candle in ordered], index=index, dtype="float64")
    lows = pd.Series([candle.low for candle in ordered], index=index, dtype="float64")
    volumes = pd.Series([candle.volume for candle in ordered], index=index, dtype="float64")

    ema_fast = tradingview_ema(closes, int(config["emaFast"]))
    ema_slow = tradingview_ema(closes, int(config["emaSlow"]))
    ema_trail = tradingview_ema(closes, int(config["emaTrail"]))
    atr = average_true_range(highs, lows, closes, int(config["atrLength"]))
    rsi = relative_strength_index(closes, int(config["rsiLength"]))

    positions = {day: position for position, day in enumerate(index)}
    window_positions = [(day, positions[day]) for day in window if day in positions]
    payload["windowSessionsPresent"] = [day.isoformat() for day, _ in window_positions]
    if not window_positions:
        return _no_match(
            instrument_key, symbol, ErrorCode.NO_SESSION_IN_WINDOW, latest_data_date, payload
        )

    evaluations: list[dict[str, Any]] = []
    setups: list[RallySetup] = []
    for session_day, position in window_positions:
        setup, evaluation = _evaluate(
            session_day,
            position,
            closes,
            highs,
            lows,
            volumes,
            ema_fast,
            ema_slow,
            ema_trail,
            atr,
            rsi,
            benchmark,
            config,
        )
        evaluations.append(evaluation)
        if setup is not None:
            setups.append(setup)

    payload["evaluations"] = evaluations
    payload["vetoes"] = sorted({veto for item in evaluations for veto in item.get("vetoes", [])})
    if setups:
        # Highest score wins; a tie goes to the more recent week.
        setups.sort(key=lambda item: (item.score, item.date), reverse=True)
        payload["matchedDates"] = [setup.date.isoformat() for setup in setups]
        return SymbolScanResult(
            instrument_key=instrument_key,
            symbol=symbol,
            matched=True,
            setups=tuple(setups),
            latest_data_date=latest_data_date,
            payload=payload,
        )

    return _no_match(instrument_key, symbol, ErrorCode.NO_MATCH, latest_data_date, payload)


def _config_for(settings: ScannerSettings) -> dict[str, Any]:
    """Overlay the per-run knobs onto the strategy defaults."""
    config = dict(CONFIG)
    config["minimumScore"] = int(settings.rally_minimum_score)
    config["stage"] = str(settings.rally_stage)
    return config


def _evaluate(
    session_day: date,
    position: int,
    closes: pd.Series,
    highs: pd.Series,
    lows: pd.Series,
    volumes: pd.Series,
    ema_fast: pd.Series,
    ema_slow: pd.Series,
    ema_trail: pd.Series,
    atr: pd.Series,
    rsi: pd.Series,
    benchmark: pd.Series,
    config: dict[str, Any],
) -> tuple[RallySetup | None, dict[str, Any]]:
    evaluation: dict[str, Any] = {"date": session_day.isoformat(), "vetoes": []}
    vetoes: list[str] = evaluation["vetoes"]

    slope_weeks = int(config["slopeWeeks"])
    peak_weeks = int(config["basePeakWeeks"])
    volume_weeks = int(config["volumeAverageWeeks"])
    atr_weeks = int(config["atrContractionWeeks"])
    required = max(peak_weeks, volume_weeks, int(config["emaSlow"]) + slope_weeks)
    if position < required:
        vetoes.append("insufficient_weekly_history")
        evaluation["available"] = False
        return None, evaluation

    close = float(closes.iloc[position])
    fast = float(ema_fast.iloc[position])
    slow = float(ema_slow.iloc[position])
    trail = float(ema_trail.iloc[position])
    fast_then = float(ema_fast.iloc[position - slope_weeks])
    slow_then = float(ema_slow.iloc[position - slope_weeks])
    atr_now = float(atr.iloc[position])
    atr_then = float(atr.iloc[position - atr_weeks]) if position >= atr_weeks else math.nan
    rsi_now = float(rsi.iloc[position])

    finite = all(
        math.isfinite(value)
        for value in (close, fast, slow, trail, fast_then, slow_then, atr_now, atr_then, rsi_now)
    )
    evaluation["available"] = finite
    if not finite or fast_then <= 0 or slow_then <= 0 or atr_then <= 0 or atr_now <= 0:
        vetoes.append("indicators_not_available")
        return None, evaluation

    # --- base geometry ---------------------------------------------------- #
    peak_slice = highs.iloc[position - peak_weeks : position]
    peak_offset = int(peak_slice.to_numpy().argmax())
    peak_position = position - peak_weeks + peak_offset
    base_weeks = position - peak_position
    base_start = peak_position + 1
    resistance_weeks = int(config["resistanceWeeks"])
    resistance = float(highs.iloc[position - resistance_weeks : position].max())

    fast_slope_pct = (fast / fast_then - 1.0) * 100.0
    slow_slope_pct = (slow / slow_then - 1.0) * 100.0
    atr_ratio = atr_now / atr_then
    average_volume = float(volumes.iloc[position - volume_weeks : position].mean())
    volume_ratio = float(volumes.iloc[position]) / average_volume if average_volume > 0 else 0.0

    pre_base_start = max(0, peak_position - volume_weeks)
    pre_base_volume = (
        float(volumes.iloc[pre_base_start:peak_position].mean())
        if peak_position > pre_base_start
        else math.nan
    )
    base_volume = (
        float(volumes.iloc[base_start:position].mean()) if position > base_start else math.nan
    )
    reference_volume = (
        pre_base_volume
        if math.isfinite(pre_base_volume) and pre_base_volume > 0
        else average_volume
    )
    base_volume_ratio = (
        base_volume / reference_volume
        if math.isfinite(base_volume) and reference_volume > 0
        else math.nan
    )

    average_turnover = float(
        (
            volumes.iloc[position - volume_weeks : position]
            * closes.iloc[position - volume_weeks : position]
        ).mean()
    )
    stock_return, benchmark_return, relative_strength = _relative_strength(
        closes, benchmark, position, int(config["relativeStrengthWeeks"])
    )
    higher_lows = _higher_lows(lows, base_start, position)
    distance_pct = (resistance / close - 1.0) * 100.0 if close > 0 else math.inf
    extension_atr = (close - resistance) / atr_now
    broke_out = close > resistance

    evaluation.update(
        {
            "close": close,
            "emaFast": fast,
            "emaSlow": slow,
            "emaFastSlopePct": fast_slope_pct,
            "emaSlowSlopePct": slow_slope_pct,
            "resistance": resistance,
            "baseWeeks": base_weeks,
            "atrContractionRatio": atr_ratio,
            "volumeRatio": volume_ratio,
            "baseVolumeRatio": base_volume_ratio if math.isfinite(base_volume_ratio) else None,
            "relativeStrengthPct": relative_strength if math.isfinite(relative_strength) else None,
            "rsi": rsi_now,
            "higherLows": higher_lows,
            "brokeOut": broke_out,
        }
    )

    # --- gates every candidate must pass ---------------------------------- #
    if not (close > fast and close > slow):
        vetoes.append("close_below_weekly_emas")
    if fast_slope_pct <= 0:
        vetoes.append("fast_ema_not_rising")
    if slow_slope_pct < float(config["minimumSlowSlopePct"]):
        vetoes.append("slow_ema_falling")
    if not int(config["minimumBaseWeeks"]) <= base_weeks <= int(config["maximumBaseWeeks"]):
        vetoes.append("base_length_outside_range")
    if not float(config["rsiMinimum"]) <= rsi_now <= float(config["rsiMaximum"]):
        vetoes.append("momentum_outside_range")
    if not math.isfinite(relative_strength) or relative_strength <= 0:
        vetoes.append("not_outperforming_benchmark")
    if average_turnover < float(config["minimumAverageTurnoverInr"]):
        vetoes.append("insufficient_liquidity")

    stage = str(config.get("stage", "any"))
    if broke_out:
        verdict = VERDICT_CONFIRMED
        if stage == "early":
            vetoes.append("stage_filtered_out")
        if volume_ratio < float(config["breakoutVolumeMultiple"]):
            vetoes.append("breakout_volume_too_low")
        if extension_atr > float(config["maximumExtensionAtr"]):
            vetoes.append("entry_too_extended")
        if not close > fast > slow:
            vetoes.append("weekly_ema_stack_not_aligned")
    else:
        verdict = VERDICT_EARLY
        if stage == "confirmed":
            vetoes.append("stage_filtered_out")
        if distance_pct > float(config["earlyProximityPct"]):
            vetoes.append("too_far_below_resistance")
        if atr_ratio >= float(config["maximumAtrContractionRatio"]):
            vetoes.append("volatility_not_contracting")
        if not math.isfinite(base_volume_ratio) or base_volume_ratio >= float(
            config["maximumBaseVolumeRatio"]
        ):
            vetoes.append("volume_not_drying_up")
        if not higher_lows:
            vetoes.append("no_higher_lows")

    evaluation["verdict"] = verdict
    if vetoes:
        return None, evaluation

    # --- score ------------------------------------------------------------ #
    base_points = (8 if 10 <= base_weeks <= 26 else 6) + _atr_points(atr_ratio)
    base_points += _base_volume_points(base_volume_ratio)
    trend_points = 8 + _fast_slope_points(fast_slope_pct) + _slow_slope_points(slow_slope_pct)
    strength_points = _strength_points(relative_strength)
    if broke_out:
        breakout_points = 10 + _breakout_volume_points(volume_ratio) + (5 if higher_lows else 0)
        entry_points = _extension_points(extension_atr)
    else:
        breakout_points = _proximity_points(distance_pct) + (5 if higher_lows else 0)
        entry_points = 8
    entry_points += _turnover_points(average_turnover, float(config["minimumAverageTurnoverInr"]))

    breakdown = {
        "base": base_points,
        "trend": trend_points,
        "relativeStrength": strength_points,
        "breakout": breakout_points,
        "entryQuality": entry_points,
    }
    score = int(sum(breakdown.values()))
    evaluation["score"] = score
    evaluation["scoreBreakdown"] = dict(breakdown)

    if score < int(config["minimumScore"]):
        vetoes.append("score_below_minimum")
        return None, evaluation

    band = _band(score, verdict, config)
    evaluation["band"] = band

    # --- plan -------------------------------------------------------------- #
    # The stop hangs off the *recent* pivot low, not the base's deepest point.
    # A 27-week base can be 15% deep, and anchoring there would make the 2R
    # partial a +30% target — a number that quietly never fills.
    stop_lookback = int(config["stopPivotWeeks"])
    pivot_start = max(base_start, position - stop_lookback + 1)
    structural_low = float(lows.iloc[pivot_start : position + 1].min())
    stop_loss = structural_low - 0.1 * atr_now
    entry = close
    risk = entry - stop_loss
    if risk <= 0:
        vetoes.append("unreasonable_stop")
        return None, evaluation
    risk_pct = risk / entry * 100.0
    if risk_pct > float(config["maximumStopPct"]):
        vetoes.append("stop_too_wide")
        return None, evaluation
    partial_target = entry + float(config["partialExitR"]) * risk

    setup = RallySetup(
        date=session_day,
        verdict=verdict,
        band=band,
        score=score,
        score_breakdown=breakdown,
        close=close,
        ema_fast=fast,
        ema_slow=slow,
        ema_trail=trail,
        ema_fast_slope_pct=fast_slope_pct,
        ema_slow_slope_pct=slow_slope_pct,
        resistance=resistance,
        resistance_weeks=resistance_weeks,
        base_weeks=base_weeks,
        distance_to_resistance_pct=distance_pct,
        atr=atr_now,
        atr_contraction_ratio=atr_ratio,
        average_volume=average_volume,
        volume_ratio=volume_ratio,
        base_volume_ratio=base_volume_ratio if math.isfinite(base_volume_ratio) else 0.0,
        stock_return_pct=stock_return,
        benchmark_return_pct=benchmark_return,
        relative_strength_pct=relative_strength,
        rsi=rsi_now,
        higher_lows=higher_lows,
        extension_atr=extension_atr,
        average_turnover=average_turnover,
        entry=entry,
        stop_loss=stop_loss,
        risk_pct=risk_pct,
        partial_target=partial_target,
        partial_exit_pct=float(config["partialExitPct"]),
        trail_reference=trail,
        reasons=_reasons(
            verdict, base_weeks, atr_ratio, relative_strength, volume_ratio, higher_lows
        ),
    )
    return setup, evaluation


# --------------------------------------------------------------------------- #
# score buckets — each returns points, never a verdict
# --------------------------------------------------------------------------- #
def _atr_points(ratio: float) -> int:
    if ratio < 0.70:
        return 8
    if ratio <= 0.85:
        return 6
    if ratio <= 1.00:
        return 4
    return 0


def _base_volume_points(ratio: float) -> int:
    if not math.isfinite(ratio):
        return 0
    if ratio < 0.75:
        return 4
    if ratio < 0.90:
        return 3
    if ratio < 1.00:
        return 2
    return 0


def _fast_slope_points(slope_pct: float) -> int:
    if slope_pct >= 2.0:
        return 6
    if slope_pct >= 0.5:
        return 5
    return 4


def _slow_slope_points(slope_pct: float) -> int:
    if slope_pct >= 1.0:
        return 6
    if slope_pct >= 0.0:
        return 5
    return 3


def _strength_points(relative_strength: float) -> int:
    if relative_strength >= 20.0:
        return 20
    if relative_strength >= 12.0:
        return 17
    if relative_strength >= 6.0:
        return 14
    if relative_strength >= 2.0:
        return 11
    return 8


def _breakout_volume_points(ratio: float) -> int:
    if ratio >= 2.5:
        return 10
    if ratio >= 2.0:
        return 9
    return 8


def _proximity_points(distance_pct: float) -> int:
    if distance_pct <= 1.0:
        return 7
    if distance_pct <= 2.0:
        return 6
    return 5


def _extension_points(extension_atr: float) -> int:
    if extension_atr <= 0.5:
        return 8
    if extension_atr <= 1.0:
        return 6
    return 4


def _turnover_points(turnover: float, minimum: float) -> int:
    if turnover >= minimum * 5:
        return 7
    if turnover >= minimum * 2:
        return 6
    return 5


def _reasons(
    verdict: str,
    base_weeks: int,
    atr_ratio: float,
    relative_strength: float,
    volume_ratio: float,
    higher_lows: bool,
) -> tuple[str, ...]:
    reasons = [
        f"Based for {base_weeks} weeks under resistance.",
        f"ATR contracted to {atr_ratio:.2f}x its level 10 weeks ago.",
        f"Outperforming the benchmark by {relative_strength:.1f}% over the window.",
    ]
    if verdict == VERDICT_CONFIRMED:
        reasons.append(f"Broke out on {volume_ratio:.2f}x the 20-week average volume.")
    else:
        reasons.append("Still under resistance — watching for the break.")
    if higher_lows:
        reasons.append("Lows are stepping up through the base.")
    return tuple(reasons)
