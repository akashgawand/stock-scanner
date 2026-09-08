"""Lightweight daily/weekly confluence ranking for long swing trades."""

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
from app.scans.types import Candle, SwingConfluenceSetup, SymbolScanResult
from app.scans.weekly_trendline import scan_symbol as scan_weekly_trendline

# One configuration surface for both the evaluator and the public strategy definition.
CONFIG: dict[str, Any] = {
    "freshDailyBars": 2,
    "freshWeeklyBars": 2,
    "dailyEmaLengths": [20, 50, 200],
    "weeklyEmaLengths": [20, 50],
    "weeklyStageSma": 30,
    "rsiLength": 14,
    "atrLength": 14,
    "breakoutBars": 20,
    "breakoutVolumeMultiple": 1.5,
    "minimumVolumeRatio": 0.8,
    "minimumAverageTurnoverInr20": 20_000_000,
    "maximumExtensionPct": 10.0,
    "maximumStopPct": 8.0,
    "minimumRiskReward": 1.8,
    "minimumFrameworkAgreement": 4,
    "strongScore": 75,
    "watchScore": 60,
    "entrySemantics": "planned_at_latest_completed_close",
}

MIN_DAILY_BARS = 252
MIN_WEEKLY_BARS = 54


def scan_universe(
    daily_items: Sequence[tuple[str, str, Sequence[Candle]]],
    weekly_items: Sequence[tuple[str, str, Sequence[Candle]]],
    daily_sessions: Sequence[date],
    weekly_sessions: Sequence[date],
    settings: ScannerSettings,
) -> list[SymbolScanResult]:
    weekly_by_key = {key: candles for key, _symbol, candles in weekly_items}
    return [
        scan_symbol(
            key,
            symbol,
            daily,
            weekly_by_key.get(key, ()),
            daily_sessions,
            weekly_sessions,
            settings,
        )
        for key, symbol, daily in daily_items
    ]


def scan_symbol(
    instrument_key: str,
    symbol: str,
    daily_candles: Sequence[Candle],
    weekly_candles: Sequence[Candle],
    daily_sessions: Sequence[date],
    weekly_sessions: Sequence[date],
    settings: ScannerSettings,
) -> SymbolScanResult:
    daily_window = tuple(sorted(set(daily_sessions), reverse=True)[: CONFIG["freshDailyBars"]])
    weekly_window = tuple(sorted(set(weekly_sessions), reverse=True)[: CONFIG["freshWeeklyBars"]])
    latest_date = max((c.session_date for c in daily_candles), default=None)
    payload: dict[str, Any] = {
        "timeframes": ["day", "week"],
        "dailyWindow": [day.isoformat() for day in daily_window],
        "weeklyWindow": [day.isoformat() for day in weekly_window],
        "config": dict(CONFIG),
        "vetoes": [],
    }
    if not daily_candles:
        return _no_match(instrument_key, symbol, ErrorCode.NO_DATA, latest_date, payload)
    if not weekly_candles:
        return _no_match(instrument_key, symbol, ErrorCode.NO_WEEKLY_DATA, latest_date, payload)

    try:
        daily = validated_candles(daily_candles)
        weekly = validated_candles(weekly_candles)
    except AppError as exc:
        payload["details"] = exc.details
        return _no_match(instrument_key, symbol, ErrorCode(exc.code), latest_date, payload)

    if len(daily) < MIN_DAILY_BARS or len(weekly) < MIN_WEEKLY_BARS:
        payload["vetoes"] = ["insufficient_history"]
        return _no_match(
            instrument_key,
            symbol,
            ErrorCode.INSUFFICIENT_HISTORY_BREAKOUT,
            latest_date,
            payload,
        )
    if not daily_window or not weekly_window:
        return _no_match(
            instrument_key, symbol, ErrorCode.NO_SESSION_IN_WINDOW, latest_date, payload
        )

    daily_positions = {c.session_date: i for i, c in enumerate(daily)}
    weekly_positions = {c.session_date: i for i, c in enumerate(weekly)}
    if daily_window[0] not in daily_positions or weekly_window[0] not in weekly_positions:
        payload["vetoes"] = ["stale_data"]
        return _no_match(instrument_key, symbol, ErrorCode.NO_MATCH, latest_date, payload)

    d_index = pd.Index([c.session_date for c in daily])
    d_close = pd.Series([c.close for c in daily], index=d_index, dtype="float64")
    d_high = pd.Series([c.high for c in daily], index=d_index, dtype="float64")
    d_low = pd.Series([c.low for c in daily], index=d_index, dtype="float64")
    d_volume = pd.Series([c.volume for c in daily], index=d_index, dtype="float64")
    d_ema = ema_frame(d_close, CONFIG["dailyEmaLengths"])
    d_rsi = relative_strength_index(d_close, CONFIG["rsiLength"])
    d_atr = average_true_range(d_high, d_low, d_close, CONFIG["atrLength"])

    w_index = pd.Index([c.session_date for c in weekly])
    w_close = pd.Series([c.close for c in weekly], index=w_index, dtype="float64")
    w_ema = ema_frame(w_close, CONFIG["weeklyEmaLengths"])
    w_sma30 = w_close.rolling(CONFIG["weeklyStageSma"]).mean()
    w_pos = weekly_positions[weekly_window[0]]
    weekly_values = (
        float(w_close.iloc[w_pos]),
        float(w_ema["ema_20"].iloc[w_pos]),
        float(w_ema["ema_50"].iloc[w_pos]),
    )
    weekly_slopes_available = w_pos >= 4
    weekly_ema20_slope = (
        weekly_values[1] - float(w_ema["ema_20"].iloc[w_pos - 4])
        if weekly_slopes_available
        else math.nan
    )
    weekly_ema50_slope = (
        weekly_values[2] - float(w_ema["ema_50"].iloc[w_pos - 4])
        if weekly_slopes_available
        else math.nan
    )
    weekly_bullish = bool(
        all(math.isfinite(value) for value in weekly_values)
        and weekly_values[0] > weekly_values[1] > weekly_values[2]
        and weekly_ema20_slope > 0
        and weekly_ema50_slope > 0
    )
    weekly_stage2 = bool(
        w_pos >= CONFIG["weeklyStageSma"] + 3
        and math.isfinite(float(w_sma30.iloc[w_pos]))
        and weekly_values[0] > float(w_sma30.iloc[w_pos])
        and float(w_sma30.iloc[w_pos]) > float(w_sma30.iloc[w_pos - 4])
    )
    if not weekly_bullish or not weekly_stage2:
        payload["vetoes"] = ["weekly_trend_not_bullish"]
        return _no_match(instrument_key, symbol, ErrorCode.NO_MATCH, latest_date, payload)

    trendline_result = scan_weekly_trendline(
        instrument_key, symbol, weekly, weekly_window, settings
    )
    weekly_trendline_breakout = trendline_result.matched

    signal: tuple[str, int, float, float, float, float, float, float] | None = None
    evaluations: list[dict[str, Any]] = []
    for session_day in daily_window:
        position = daily_positions.get(session_day)
        if position is None or position < CONFIG["breakoutBars"]:
            continue
        ema20 = float(d_ema["ema_20"].iloc[position])
        ema50 = float(d_ema["ema_50"].iloc[position])
        ema200 = float(d_ema["ema_200"].iloc[position])
        rsi14 = float(d_rsi.iloc[position])
        atr14 = float(d_atr.iloc[position])
        resistance20 = float(d_high.iloc[position - 20 : position].max())
        average_volume20 = float(d_volume.iloc[position - 20 : position].mean())
        volume_ratio = (
            float(d_volume.iloc[position]) / average_volume20 if average_volume20 > 0 else 0.0
        )
        available = all(
            math.isfinite(value) for value in (ema20, ema50, ema200, rsi14, atr14, resistance20)
        )
        daily_trend = bool(available and d_close.iloc[position] > ema50 > ema200)
        breakout = bool(
            daily_trend
            and d_close.iloc[position] > resistance20
            and volume_ratio >= CONFIG["breakoutVolumeMultiple"]
            and 50 <= rsi14 <= 70
        )
        pullback = bool(
            daily_trend
            and d_low.iloc[position] <= ema50
            and d_close.iloc[position] > ema50
            and rsi14 > 50
        )
        evaluations.append(
            {
                "date": session_day.isoformat(),
                "breakout": breakout,
                "pullback": pullback,
                "volumeRatio": volume_ratio,
            }
        )
        if signal is None and (breakout or pullback):
            signal = (
                "BREAKOUT" if breakout else "EMA50_PULLBACK",
                position,
                ema20,
                ema50,
                ema200,
                rsi14,
                atr14,
                volume_ratio,
            )

    payload["dailyEvaluations"] = evaluations
    if signal is None:
        payload["vetoes"] = ["no_fresh_daily_trigger"]
        return _no_match(instrument_key, symbol, ErrorCode.NO_MATCH, latest_date, payload)

    setup_type, signal_pos, ema20, ema50, ema200, rsi14, atr14, volume_ratio = signal
    latest_pos = daily_positions[daily_window[0]]
    entry = float(d_close.iloc[latest_pos])
    latest_ema20 = float(d_ema["ema_20"].iloc[latest_pos])
    latest_ema50 = float(d_ema["ema_50"].iloc[latest_pos])
    latest_ema200 = float(d_ema["ema_200"].iloc[latest_pos])
    trend_template = _trend_template(d_close, d_high, d_low, latest_pos)
    volatility_contraction = _volatility_contraction(d_high, d_low, d_close, d_volume, signal_pos)
    chaikin_money_flow = _chaikin_money_flow(d_high, d_low, d_close, d_volume, signal_pos)
    extension_pct = (entry / latest_ema20 - 1.0) * 100.0
    average_turnover20 = float(
        (
            d_volume.iloc[latest_pos - 20 : latest_pos] * d_close.iloc[latest_pos - 20 : latest_pos]
        ).mean()
    )
    support_start = max(0, signal_pos - 9)
    structural_low = float(d_low.iloc[support_start : latest_pos + 1].min())
    latest_atr = float(d_atr.iloc[latest_pos])
    stop_loss = structural_low - 0.1 * latest_atr
    risk = entry - stop_loss
    risk_pct = risk / entry * 100.0 if entry > 0 else math.inf
    uncapped_target = entry + 2.0 * risk
    prior_resistance50 = float(d_high.iloc[max(0, latest_pos - 50) : latest_pos].max())
    resistance_blocks = entry < prior_resistance50 < uncapped_target
    target1 = prior_resistance50 if resistance_blocks else uncapped_target
    risk_reward = (target1 - entry) / risk if risk > 0 else 0.0
    target2 = entry + 2.5 * risk

    vetoes: list[str] = []
    if (
        average_turnover20 < CONFIG["minimumAverageTurnoverInr20"]
        or volume_ratio < CONFIG["minimumVolumeRatio"]
    ):
        vetoes.append("weak_liquidity_or_volume")
    if not entry > latest_ema50 > latest_ema200 or entry <= stop_loss:
        vetoes.append("latest_daily_trend_invalidated")
    if not trend_template:
        vetoes.append("trend_template_not_confirmed")
    if not volatility_contraction and chaikin_money_flow <= 0:
        vetoes.append("no_contraction_or_accumulation_confirmation")
    if not 45 <= rsi14 <= 72:
        vetoes.append("momentum_outside_range")
    if extension_pct > CONFIG["maximumExtensionPct"]:
        vetoes.append("price_overextended")
    if risk <= 0 or risk_pct > CONFIG["maximumStopPct"]:
        vetoes.append("unreasonable_stop")
    if risk_reward < CONFIG["minimumRiskReward"]:
        vetoes.append("risk_reward_below_minimum")
    payload["vetoes"] = vetoes
    if vetoes:
        return _no_match(instrument_key, symbol, ErrorCode.NO_MATCH, latest_date, payload)

    frameworks = (
        "WEINSTEIN_STAGE_2",
        "MINERVINI_TREND_TEMPLATE",
        *(("VCP_CONTRACTION",) if volatility_contraction else ()),
        *(("CHAIKIN_ACCUMULATION",) if chaikin_money_flow > 0 else ()),
        "FRESH_BREAKOUT_OR_PULLBACK",
    )
    agreement_count = len(frameworks)
    if agreement_count < CONFIG["minimumFrameworkAgreement"]:
        payload["vetoes"] = ["insufficient_framework_agreement"]
        return _no_match(instrument_key, symbol, ErrorCode.NO_MATCH, latest_date, payload)

    weekly_points = 15 + (5 if weekly_trendline_breakout else 0)
    daily_points = 20 if setup_type == "BREAKOUT" else 17
    framework_points = (
        8 + (6 if volatility_contraction else 0) + (6 if chaikin_money_flow > 0 else 0)
    )
    volume_points = (
        15 if volume_ratio >= 1.5 else 12 if volume_ratio >= 1.2 else 8 if volume_ratio >= 1 else 5
    )
    momentum_points = 5  # close > EMA50 > EMA200 is mandatory above
    momentum_points += 5 if 50 <= rsi14 <= 68 else 2
    momentum_points += (
        3 if latest_pos >= 4 and latest_ema20 > d_ema["ema_20"].iloc[latest_pos - 4] else 0
    )
    momentum_points += (
        2 if latest_pos >= 2 and d_low.iloc[latest_pos] > d_low.iloc[latest_pos - 2] else 0
    )
    risk_points = 10 if risk_reward >= 2 else 8
    risk_points += 5 if risk_pct <= 5 else 3
    risk_points += 5 if not resistance_blocks else 2
    score = min(
        100,
        weekly_points
        + daily_points
        + framework_points
        + volume_points
        + momentum_points
        + risk_points,
    )
    verdict = (
        "STRONG_SWING_CANDIDATE"
        if score >= CONFIG["strongScore"]
        and agreement_count == 5
        and volume_ratio >= 1.0
        and rsi14 <= 68
        else "WATCH_FOR_ENTRY"
    )
    if score < CONFIG["watchScore"]:
        payload["vetoes"] = ["score_below_watch_threshold"]
        return _no_match(instrument_key, symbol, ErrorCode.NO_MATCH, latest_date, payload)

    reasons = (
        "Weekly trend is a Stage 2 proxy above rising EMA20, EMA50 and SMA30.",
        "Daily price passes the technical trend-template checks.",
        f"Fresh {setup_type.lower().replace('_', ' ')} trigger occurred within two sessions.",
        f"{agreement_count} of 5 overlapping technical checks agree.",
        f"Signal volume is {volume_ratio:.2f}x its prior 20-session average.",
        f"Planned risk/reward is 1:{risk_reward:.2f} with a {risk_pct:.2f}% structural stop.",
    )
    setup = SwingConfluenceSetup(
        date=daily[signal_pos].session_date,
        verdict=verdict,
        score=score,
        setup_type=setup_type,
        entry=entry,
        stop_loss=stop_loss,
        target1=target1,
        target2=target2,
        risk_reward=risk_reward,
        risk_pct=risk_pct,
        volume_ratio=volume_ratio,
        rsi14=rsi14,
        atr14=latest_atr,
        ema20=ema20,
        ema50=ema50,
        ema200=ema200,
        weekly_ema20=weekly_values[1],
        weekly_ema50=weekly_values[2],
        weekly_trendline_breakout=weekly_trendline_breakout,
        weekly_stage2=weekly_stage2,
        trend_template=trend_template,
        volatility_contraction=volatility_contraction,
        chaikin_money_flow=chaikin_money_flow,
        agreement_count=agreement_count,
        frameworks=frameworks,
        reasons=reasons,
    )
    payload.update(
        score=score,
        verdict=verdict,
        setupType=setup_type,
        weeklyTrendlineBreakout=weekly_trendline_breakout,
        extensionPct=extension_pct,
        averageTurnoverInr20=average_turnover20,
        signalAtr14=atr14,
        frameworks=list(frameworks),
        agreementCount=agreement_count,
        chaikinMoneyFlow=chaikin_money_flow,
    )
    return SymbolScanResult(
        instrument_key=instrument_key,
        symbol=symbol,
        matched=True,
        setups=(setup,),
        latest_data_date=latest_date,
        payload=payload,
    )


def _trend_template(closes: pd.Series, highs: pd.Series, lows: pd.Series, position: int) -> bool:
    """Price-only trend template; no unavailable fundamental rules are implied."""
    if position < 251:
        return False
    sma50 = float(closes.iloc[: position + 1].rolling(50).mean().iloc[-1])
    sma150 = float(closes.iloc[: position + 1].rolling(150).mean().iloc[-1])
    sma200 = closes.iloc[: position + 1].rolling(200).mean()
    close = float(closes.iloc[position])
    high252 = float(highs.iloc[position - 251 : position + 1].max())
    low252 = float(lows.iloc[position - 251 : position + 1].min())
    return bool(
        close > sma50 > sma150 > float(sma200.iloc[-1])
        and float(sma200.iloc[-1]) > float(sma200.iloc[-21])
        and close >= 1.30 * low252
        and close >= 0.75 * high252
    )


def _volatility_contraction(
    highs: pd.Series,
    lows: pd.Series,
    closes: pd.Series,
    volumes: pd.Series,
    position: int,
) -> bool:
    """Objective VCP-style proxy using only bars strictly before the signal."""
    if position < 25:
        return False
    ranges = (highs - lows) / closes.shift(1)
    recent_range = float(ranges.iloc[position - 5 : position].mean())
    earlier_range = float(ranges.iloc[position - 25 : position - 5].mean())
    recent_volume = float(volumes.iloc[position - 5 : position].mean())
    earlier_volume = float(volumes.iloc[position - 25 : position - 5].mean())
    return bool(
        earlier_range > 0
        and earlier_volume > 0
        and recent_range < earlier_range
        and recent_volume < earlier_volume
    )


def _chaikin_money_flow(
    highs: pd.Series,
    lows: pd.Series,
    closes: pd.Series,
    volumes: pd.Series,
    position: int,
    length: int = 21,
) -> float:
    if position < length - 1:
        return math.nan
    start = position - length + 1
    high = highs.iloc[start : position + 1]
    low = lows.iloc[start : position + 1]
    close = closes.iloc[start : position + 1]
    volume = volumes.iloc[start : position + 1]
    spread = high - low
    multiplier = ((close - low) - (high - close)) / spread.where(spread != 0)
    total_volume = float(volume.sum())
    return float((multiplier.fillna(0.0) * volume).sum() / total_volume) if total_volume else 0.0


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
