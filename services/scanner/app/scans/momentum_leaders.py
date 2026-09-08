"""Rank liquid market leaders suited to a one-to-two month watchlist.

The scan is deliberately selective: cross-sectional momentum chooses the
leaders, while price structure and extension gates avoid weak or already
vertical charts.  It reports research candidates, not profit forecasts.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date
from typing import Any

import pandas as pd

from app.core.config import ScannerSettings
from app.core.errors import AppError, ErrorCode
from app.indicators.momentum import average_true_range, relative_strength_index
from app.scans.engine import validated_candles
from app.scans.types import Candle, MomentumLeaderSetup, SymbolScanResult

CONFIG: dict[str, Any] = {
    "minimumHistorySessions": 253,
    "returnSessions": [21, 63, 126],
    "topFraction": 0.2,
    "minimumEligibleUniverse": 5,
    "minimumAverageDailyTurnoverInr": 100_000_000,
    "near52WeekHighPct": 5,
    "maximumExtensionAtr": 2.5,
    "maximumRsi": 85,
    "structureSessions": 20,
    "stopSessions": 10,
    "maximumRiskPct": 8,
    "holdingSessions": [20, 40],
    "referenceTargetR": 2,
    "rankingUniverse": "eligible members of selected watchlist; use the Nifty 500 preset",
}


def _pct_return(bars: Sequence[Candle], sessions: int) -> float:
    return (bars[-1].close / bars[-sessions - 1].close - 1) * 100


def scan_universe(
    items: Sequence[tuple[str, str, Sequence[Candle]]],
    benchmark_candles: Sequence[Candle],
    sessions: Sequence[date],
    _settings: ScannerSettings,
) -> list[SymbolScanResult]:
    if not sessions:
        return []
    as_of = max(sessions)
    histories: dict[str, list[Candle]] = {}
    errors: dict[str, tuple[str, str]] = {}
    for key, _symbol, candles in items:
        try:
            histories[key] = validated_candles([c for c in candles if c.session_date <= as_of])
        except AppError as exc:
            errors[key] = (str(exc.code), exc.message)

    try:
        benchmark = validated_candles([c for c in benchmark_candles if c.session_date <= as_of])
    except AppError:
        benchmark = []
    benchmark_by_date = {bar.session_date: i for i, bar in enumerate(benchmark)}
    stock_by_date = {
        key: {bar.session_date: bar for bar in bars} for key, bars in histories.items()
    }
    setups: dict[str, list[MomentumLeaderSetup]] = {key: [] for key, _, _ in items}
    audit: dict[str, list[dict[str, Any]]] = {key: [] for key, _, _ in items}

    for day in sorted(set(sessions), reverse=True):
        benchmark_position = benchmark_by_date.get(day, -1)
        if benchmark_position < 252:
            for key in setups:
                errors.setdefault(
                    key, (str(ErrorCode.DATA_NOT_READY), "Need 253 aligned benchmark sessions.")
                )
            continue
        market = benchmark[: benchmark_position + 1]
        market_sma200 = sum(bar.close for bar in market[-200:]) / 200
        market_uptrend = market[-1].close > market_sma200
        benchmark_returns = {period: _pct_return(market, period) for period in (21, 63, 126)}

        eligible: list[tuple[float, str, list[Candle], float, dict[int, float]]] = []
        required_market = market[-253:]
        for key, _symbol, _raw in items:
            dates = stock_by_date.get(key, {})
            if any(bar.session_date not in dates for bar in required_market):
                audit[key].append({"date": day.isoformat(), "reason": "missing_aligned_history"})
                errors.setdefault(
                    key,
                    (str(ErrorCode.DATA_NOT_READY), "Need 253 stock bars aligned with Nifty 50."),
                )
                continue
            bars = [dates[bar.session_date] for bar in market if bar.session_date in dates]
            turnover = sum(bar.close * bar.volume for bar in bars[-21:-1]) / 20
            if turnover < CONFIG["minimumAverageDailyTurnoverInr"]:
                audit[key].append({"date": day.isoformat(), "reason": "daily_turnover"})
                continue
            returns = {period: _pct_return(bars, period) for period in (21, 63, 126)}
            score = (
                0.2 * (returns[21] - benchmark_returns[21])
                + 0.3 * (returns[63] - benchmark_returns[63])
                + 0.5 * (returns[126] - benchmark_returns[126])
            )
            eligible.append((score, key, bars, turnover, returns))

        eligible.sort(key=lambda item: (-item[0], item[1]))
        cutoff = math.ceil(len(eligible) * CONFIG["topFraction"])
        for rank, (momentum_score, key, bars, turnover, returns) in enumerate(eligible, start=1):
            signal = bars[-1]
            closes = [bar.close for bar in bars]
            sma20 = sum(closes[-20:]) / 20
            sma50 = sum(closes[-50:]) / 50
            sma200 = sum(closes[-200:]) / 200
            prior_52_week_high = max(bar.high for bar in bars[-253:-1])
            distance_from_high = (signal.close / prior_52_week_high - 1) * 100
            prior_structure = bars[-41:-21]
            recent_structure = bars[-21:-1]
            higher_highs = max(bar.high for bar in recent_structure) > max(
                bar.high for bar in prior_structure
            )
            higher_lows = min(bar.low for bar in recent_structure) > min(
                bar.low for bar in prior_structure
            )
            atr = average_true_range(
                pd.Series([bar.high for bar in bars]),
                pd.Series([bar.low for bar in bars]),
                pd.Series(closes),
            )
            atr14 = float(atr.iloc[-1])
            rsi14 = float(relative_strength_index(pd.Series(closes), 14).iloc[-1])
            extension_atr = (signal.close - sma20) / atr14 if atr14 > 0 else math.inf
            volume_average = sum(bar.volume for bar in bars[-21:-1]) / 20
            volume_ratio = signal.volume / volume_average if volume_average > 0 else 0
            checks = {
                "marketTrend": market_uptrend,
                "leadership": len(eligible) >= CONFIG["minimumEligibleUniverse"] and rank <= cutoff,
                "stockTrend": signal.close > sma20 > sma50 > sma200,
                "positiveMomentum": all(returns[period] > 0 for period in (21, 63, 126)),
                "relativeStrength": returns[63] > benchmark_returns[63]
                and returns[126] > benchmark_returns[126],
                "rallyStructure": higher_highs and higher_lows,
                "near52WeekHigh": distance_from_high >= -CONFIG["near52WeekHighPct"],
                "notOverextended": 0 <= extension_atr <= CONFIG["maximumExtensionAtr"]
                and rsi14 <= CONFIG["maximumRsi"],
            }
            audit[key].append(
                {
                    "date": day.isoformat(),
                    "rank": rank,
                    "eligibleCount": len(eligible),
                    "momentumScore": momentum_score,
                    "checks": checks,
                }
            )
            if not all(checks.values()):
                continue

            stop = min(bar.low for bar in bars[-CONFIG["stopSessions"] :])
            risk_pct = (signal.close - stop) / signal.close * 100
            if not 0 < risk_pct <= CONFIG["maximumRiskPct"]:
                audit[key][-1]["riskRejected"] = True
                continue
            target = signal.close + CONFIG["referenceTargetR"] * (signal.close - stop)
            verdict = "NEW_52_WEEK_HIGH" if signal.close > prior_52_week_high else "MOMENTUM_RALLY"
            setups[key].append(
                MomentumLeaderSetup(
                    date=day,
                    verdict=verdict,
                    close=signal.close,
                    rank=rank,
                    eligible_count=len(eligible),
                    momentum_score=momentum_score,
                    return_1m_pct=returns[21],
                    return_3m_pct=returns[63],
                    return_6m_pct=returns[126],
                    relative_strength_3m_pct=returns[63] - benchmark_returns[63],
                    relative_strength_6m_pct=returns[126] - benchmark_returns[126],
                    prior_52_week_high=prior_52_week_high,
                    distance_from_52_week_high_pct=distance_from_high,
                    higher_highs=higher_highs,
                    higher_lows=higher_lows,
                    sma20=sma20,
                    sma50=sma50,
                    sma200=sma200,
                    rsi14=rsi14,
                    atr14=atr14,
                    extension_atr=extension_atr,
                    volume_ratio=volume_ratio,
                    average_daily_turnover=turnover,
                    entry=signal.close,
                    stop_loss=stop,
                    risk_pct=risk_pct,
                    reference_target=target,
                    minimum_holding_sessions=CONFIG["holdingSessions"][0],
                    maximum_holding_sessions=CONFIG["holdingSessions"][1],
                )
            )

    return [
        SymbolScanResult(
            instrument_key=key,
            symbol=symbol,
            matched=bool(setups[key]),
            setups=tuple(setups[key]),
            diagnostic_code=(
                None if setups[key] else errors.get(key, (str(ErrorCode.NO_MATCH), ""))[0]
            ),
            diagnostic_message=None
            if setups[key]
            else errors.get(key, ("", "No qualifying momentum-leader setup."))[1],
            latest_data_date=histories[key][-1].session_date if key in histories else None,
            payload={"evaluations": audit[key], "rankingUniverse": CONFIG["rankingUniverse"]},
        )
        for key, symbol, _ in items
    ]
