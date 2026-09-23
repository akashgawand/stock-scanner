"""Alpha Momentum Compounder: earnings-supported momentum setups."""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import date
from statistics import median
from typing import Any

import pandas as pd

from app.core.config import ScannerSettings
from app.core.errors import AppError, ErrorCode
from app.data_providers.base import CompanyIncome, FundamentalHistoryPoint
from app.indicators.ema import tradingview_ema
from app.indicators.momentum import average_true_range
from app.scans.engine import validated_candles
from app.scans.types import AmcSetup, Candle, SymbolScanResult

CONFIG: dict[str, Any] = {
    "minimumHistorySessions": 253,
    "minimumPriceInr": 50,
    "minimumAverageDailyTurnoverInr": 100_000_000,
    "maximumDistanceFrom52WeekHighPct": 20,
    "minimumIndustryMembers": 3,
    "minimumScore": 80,
    "maximumRiskPct": 7,
    "minimumRiskReward": 1.8,
    "maximumEntryExtensionAtr": 0.5,
    "holdingSessions": [5, 25],
    "rankingUniverse": "selected scan universe",
    "industrySource": "seeded Nifty Total Market industry membership",
}


def _pct_return(bars: Sequence[Candle], sessions: int) -> float:
    return (bars[-1].close / bars[-sessions - 1].close - 1) * 100


def _true_ranges(bars: Sequence[Candle]) -> list[float]:
    values: list[float] = []
    for index, bar in enumerate(bars):
        previous = bars[index - 1].close if index else bar.close
        values.append(max(bar.high - bar.low, abs(bar.high - previous), abs(bar.low - previous)))
    return values


def _tier(value: float, tiers: Sequence[tuple[float, int]]) -> int:
    return next((points for threshold, points in tiers if value >= threshold), 0)


def _regime(benchmark: Sequence[Candle]) -> tuple[str, int, int]:
    closes = pd.Series([bar.close for bar in benchmark], dtype="float64")
    sma50 = float(closes.iloc[-50:].mean())
    sma200 = float(closes.iloc[-200:].mean())
    atr = average_true_range(
        pd.Series([bar.high for bar in benchmark], dtype="float64"),
        pd.Series([bar.low for bar in benchmark], dtype="float64"),
        closes,
    )
    atr_pct = atr / closes * 100
    current_atr_pct = float(atr_pct.iloc[-1])
    threshold = float(atr_pct.iloc[-252:].quantile(0.75))
    if closes.iloc[-1] > sma50 > sma200:
        return "GREEN", 80, 100
    if closes.iloc[-1] < sma200 and current_atr_pct > threshold:
        return "RED", 0, 25
    return "YELLOW", 30, 60


def _up_down_volume_ratio(bars: Sequence[Candle]) -> float:
    up = down = 0.0
    for previous, current in zip(bars[-51:-1], bars[-50:], strict=True):
        if current.close > previous.close:
            up += current.volume
        elif current.close < previous.close:
            down += current.volume
    if down > 0:
        return up / down
    return 99.0 if up > 0 else 0.0


def _setup(
    bars: Sequence[Candle], ema10: pd.Series, ema20: pd.Series, atr14: float
) -> tuple[str, float, float, float, float] | None:
    """Return type, stop anchor, trigger, range ratio and volume ratio."""
    signal = bars[-1]
    tr = _true_ranges(bars)
    avg20_volume = sum(bar.volume for bar in bars[-21:-1]) / 20

    breakout_options: list[tuple[float, float, float, float, float]] = []
    for length in range(3, 11):
        base = bars[-length - 1 : -1]
        preceding_tr = tr[-length - 21 : -length - 1]
        preceding_volume = bars[-length - 21 : -length - 1]
        if len(preceding_tr) != 20:
            continue
        preceding_tr_average = sum(preceding_tr) / 20
        preceding_volume_average = sum(bar.volume for bar in preceding_volume) / 20
        if preceding_tr_average <= 0 or preceding_volume_average <= 0:
            continue
        base_high = max(bar.high for bar in base)
        base_low = min(bar.low for bar in base)
        price_range_pct = (base_high - base_low) / base_low * 100
        range_ratio = (sum(tr[-length - 1 : -1]) / length) / preceding_tr_average
        volume_ratio = (sum(bar.volume for bar in base) / length) / preceding_volume_average
        signal_volume_ratio = signal.volume / avg20_volume if avg20_volume > 0 else 0
        if (
            price_range_pct <= 8
            and range_ratio < 1
            and volume_ratio < 1
            and signal.close > base_high
            and signal_volume_ratio >= 1.5
            and signal.close <= base_high + CONFIG["maximumEntryExtensionAtr"] * atr14
        ):
            breakout_options.append(
                (range_ratio + volume_ratio, base_low, base_high, range_ratio, volume_ratio)
            )
    if breakout_options:
        _, low, trigger, range_ratio, volume_ratio = min(breakout_options)
        return "EARNINGS_BREAKOUT", low, trigger, range_ratio, volume_ratio

    pullback = bars[-6:-1]
    pullback_positions = range(len(bars) - 6, len(bars) - 1)
    touched = any(
        bar.low <= max(float(ema10.iloc[position]), float(ema20.iloc[position])) * 1.01
        for bar, position in zip(pullback, pullback_positions, strict=True)
    )
    prior_tr = tr[-26:-6]
    prior_tr_average = sum(prior_tr) / 20
    prior_volume_average = sum(bar.volume for bar in bars[-26:-6]) / 20
    if prior_tr_average <= 0 or prior_volume_average <= 0:
        return None
    range_ratio = (sum(tr[-6:-1]) / 5) / prior_tr_average
    volume_ratio = (sum(bar.volume for bar in pullback) / 5) / prior_volume_average
    signal_volume_ratio = signal.volume / avg20_volume if avg20_volume > 0 else 0
    recent_high = max(bar.high for bar in bars[-21:-1])
    pullback_low = min(bar.low for bar in pullback)
    if (
        touched
        and (recent_high - pullback_low) / recent_high <= 0.07
        and range_ratio < 1
        and volume_ratio < 1
        and signal.close > bars[-2].high
        and signal.close > float(ema10.iloc[-1])
        and signal.close > float(ema20.iloc[-1])
        and signal_volume_ratio >= 1.2
    ):
        return "MOMENTUM_PULLBACK", pullback_low, bars[-2].high, range_ratio, volume_ratio
    return None


def scan_universe(
    items: Sequence[tuple[str, str, Sequence[Candle]]],
    benchmark_candles: Sequence[Candle],
    sessions: Sequence[date],
    _settings: ScannerSettings,
    industry_by_key: Mapping[str, str] | None = None,
) -> list[SymbolScanResult]:
    if not sessions:
        return []
    as_of = max(sessions)
    industries = industry_by_key or {}
    errors: dict[str, tuple[str, str]] = {}
    histories: dict[str, list[Candle]] = {}
    try:
        benchmark = validated_candles(
            [bar for bar in benchmark_candles if bar.session_date <= as_of]
        )
    except AppError:
        benchmark = []
    if len(benchmark) < CONFIG["minimumHistorySessions"]:
        benchmark = []
    required_dates = {bar.session_date for bar in benchmark[-253:]}
    for key, _symbol, candles in items:
        try:
            bars = validated_candles([bar for bar in candles if bar.session_date <= as_of])
            if len(bars) < 253 or not required_dates.issubset(
                {bar.session_date for bar in bars[-270:]}
            ):
                raise ValueError
            histories[key] = bars
        except (AppError, ValueError):
            errors[key] = (str(ErrorCode.DATA_NOT_READY), "Need 253 aligned daily sessions.")

    if not benchmark:
        return [
            SymbolScanResult(
                key,
                symbol,
                False,
                diagnostic_code=str(ErrorCode.DATA_NOT_READY),
                diagnostic_message="Need 253 aligned Nifty 50 sessions.",
            )
            for key, symbol, _ in items
        ]

    benchmark_returns = {period: _pct_return(benchmark, period) for period in (21, 63, 126)}
    market_regime, exposure_min, exposure_max = _regime(benchmark)
    measurements: dict[str, dict[str, Any]] = {}
    for key, _symbol, _ in items:
        history = histories.get(key)
        if not history:
            continue
        signal = history[-1]
        closes = [bar.close for bar in history]
        sma50 = sum(closes[-50:]) / 50
        sma100 = sum(closes[-100:]) / 100
        sma200 = sum(closes[-200:]) / 200
        turnover = sum(bar.close * bar.volume for bar in history[-21:-1]) / 20
        high52 = max(bar.high for bar in history[-253:-1])
        returns = {period: _pct_return(history, period) for period in (21, 63, 126)}
        excess = {period: returns[period] - benchmark_returns[period] for period in returns}
        if not (
            signal.close > CONFIG["minimumPriceInr"]
            and turnover >= CONFIG["minimumAverageDailyTurnoverInr"]
            and signal.close > sma50 > sma100 > sma200
            and signal.close >= high52 * (1 - CONFIG["maximumDistanceFrom52WeekHighPct"] / 100)
            and excess[63] > 0
            and excess[126] > 0
        ):
            errors[key] = (str(ErrorCode.NO_MATCH), "AMC trend, liquidity or strength gate failed.")
            continue
        industry = industries.get(key)
        if not industry:
            errors[key] = (str(ErrorCode.NO_MATCH), "No seeded industry membership is available.")
            continue
        measurements[key] = {
            "bars": history,
            "returns": returns,
            "excess": excess,
            "sma50": sma50,
            "sma100": sma100,
            "sma200": sma200,
            "turnover": turnover,
            "high52": high52,
            "industry": industry,
            "composite": 0.2 * excess[21] + 0.3 * excess[63] + 0.5 * excess[126],
        }

    ranked = sorted(measurements, key=lambda key: (-measurements[key]["composite"], key))
    for position, key in enumerate(ranked):
        measurements[key]["percentile"] = 100 * (len(ranked) - position) / len(ranked)
    industry_members: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in measurements.values():
        industry_members[item["industry"]].append(item)

    setups: dict[str, tuple[AmcSetup, ...]] = {}
    for key in ranked:
        item = measurements[key]
        peers = industry_members[item["industry"]]
        if len(peers) < CONFIG["minimumIndustryMembers"]:
            errors[key] = (str(ErrorCode.NO_MATCH), "Industry cohort has fewer than three members.")
            continue
        bars = item["bars"]
        closes = pd.Series([bar.close for bar in bars], dtype="float64")
        ema10 = tradingview_ema(closes, 10)
        ema20 = tradingview_ema(closes, 20)
        atr = average_true_range(
            pd.Series([bar.high for bar in bars]),
            pd.Series([bar.low for bar in bars]),
            closes,
        )
        atr14 = float(atr.iloc[-1])
        pattern = _setup(bars, ema10, ema20, atr14)
        if pattern is None:
            errors[key] = (str(ErrorCode.NO_MATCH), "No confirmed AMC breakout or pullback setup.")
            continue
        setup_type, setup_low, trigger, range_ratio, contraction_volume_ratio = pattern
        entry = bars[-1].close
        stop = setup_low - 0.1 * atr14
        risk = entry - stop
        risk_pct = risk / entry * 100 if risk > 0 else math.inf
        if not 0 < risk_pct <= CONFIG["maximumRiskPct"]:
            errors[key] = (str(ErrorCode.NO_MATCH), "AMC structural stop exceeds 7%.")
            continue
        if setup_type == "EARNINGS_BREAKOUT":
            expected_target = entry + 2 * (trigger - setup_low)
        else:
            expected_target = item["high52"]
        risk_reward = (expected_target - entry) / risk
        if risk_reward < CONFIG["minimumRiskReward"]:
            errors[key] = (str(ErrorCode.NO_MATCH), "AMC expected reward/risk is below 1.8.")
            continue

        returns = item["returns"]
        excess = item["excess"]
        percentile = item["percentile"]
        relative_points = (
            (3 if excess[21] > 0 else 0)
            + 4
            + 5
            + (8 if percentile >= 80 else 5 if percentile >= 60 else 2 if percentile >= 40 else 0)
        )
        industry_3m = median(peer["returns"][63] for peer in peers)
        industry_6m = median(peer["returns"][126] for peer in peers)
        stock_vs_3m = returns[63] - industry_3m
        stock_vs_6m = returns[126] - industry_6m
        sector_points = (
            (2 if industry_3m > benchmark_returns[63] else 0)
            + (3 if industry_6m > benchmark_returns[126] else 0)
            + (2 if stock_vs_3m > 0 else 0)
            + (3 if stock_vs_6m > 0 else 0)
        )
        signal_volume_ratio = bars[-1].volume / (sum(bar.volume for bar in bars[-21:-1]) / 20)
        up_down = _up_down_volume_ratio(bars)
        volume_points = _tier(up_down, ((1.2, 5), (1.0, 3))) + _tier(
            signal_volume_ratio, ((2.0, 10), (1.5, 8), (1.2, 5))
        )
        contraction_points = (5 if range_ratio <= 0.8 else 3 if range_ratio <= 0.9 else 0) + (
            5 if contraction_volume_ratio <= 0.8 else 3 if contraction_volume_ratio <= 0.9 else 0
        )
        entry_points = (5 if risk_pct <= 4 else 4 if risk_pct <= 5.5 else 2) + _tier(
            risk_reward, ((4.0, 5), (3.0, 4), (2.0, 3), (1.8, 2))
        )
        breakdown: dict[str, float] = {
            "relativeStrength": relative_points,
            "earnings": 0,
            "trend": 15,
            "volume": volume_points,
            "sector": sector_points,
            "contraction": contraction_points,
            "entryRiskReward": entry_points,
        }
        technical_score = round(sum(breakdown.values()))
        if technical_score < CONFIG["minimumScore"] - 20:
            errors[key] = (str(ErrorCode.NO_MATCH), "AMC technical score cannot reach 80.")
            continue
        setups[key] = (
            AmcSetup(
                date=bars[-1].session_date,
                setup_type=setup_type,
                score=technical_score,
                grade="PENDING",
                verdict="PENDING_EARNINGS",
                score_breakdown=breakdown,
                close=entry,
                entry=entry,
                stop_loss=stop,
                risk_pct=risk_pct,
                expected_target=expected_target,
                target_2r=entry + 2 * risk,
                target_3r=entry + 3 * risk,
                risk_reward=risk_reward,
                return_1m_pct=returns[21],
                return_3m_pct=returns[63],
                return_6m_pct=returns[126],
                excess_1m_pct=excess[21],
                excess_3m_pct=excess[63],
                excess_6m_pct=excess[126],
                relative_strength_percentile=percentile,
                revenue_growth_pct=None,
                profit_growth_pct=None,
                revenue_accelerating=None,
                profit_accelerating=None,
                earnings_period=None,
                industry=item["industry"],
                industry_members=len(peers),
                industry_return_3m_pct=industry_3m,
                industry_return_6m_pct=industry_6m,
                stock_vs_industry_3m_pct=stock_vs_3m,
                stock_vs_industry_6m_pct=stock_vs_6m,
                volume_ratio=signal_volume_ratio,
                up_down_volume_ratio=up_down,
                range_contraction_ratio=range_ratio,
                volume_contraction_ratio=contraction_volume_ratio,
                atr14=atr14,
                sma50=item["sma50"],
                sma100=item["sma100"],
                sma200=item["sma200"],
                prior_52_week_high=item["high52"],
                market_regime=market_regime,
                exposure_min_pct=exposure_min,
                exposure_max_pct=exposure_max,
                minimum_holding_sessions=CONFIG["holdingSessions"][0],
                maximum_holding_sessions=CONFIG["holdingSessions"][1],
                reasons=(
                    f"{setup_type.replace('_', ' ').title()} confirmed at {entry:.2f}.",
                    f"Industry cohort contains {len(peers)} eligible selected-universe members.",
                ),
            ),
        )

    return [
        SymbolScanResult(
            instrument_key=key,
            symbol=symbol,
            matched=key in setups,
            setups=setups.get(key, ()),
            diagnostic_code=(
                None if key in setups else errors.get(key, (str(ErrorCode.NO_MATCH), ""))[0]
            ),
            diagnostic_message=(
                None if key in setups else errors.get(key, ("", "No qualifying AMC setup."))[1]
            ),
            latest_data_date=histories[key][-1].session_date if key in histories else None,
            payload={"industrySource": CONFIG["industrySource"]},
        )
        for key, symbol, _ in items
    ]


def _growth(history: Sequence[FundamentalHistoryPoint]) -> tuple[str, float, bool | None] | None:
    if not history or history[0].change_pct is None:
        return None
    current = float(history[0].change_pct)
    previous = (
        float(history[1].change_pct)
        if len(history) > 1 and history[1].change_pct is not None
        else None
    )
    return history[0].period, current, current > previous if previous is not None else None


def apply_earnings(result: SymbolScanResult, income: CompanyIncome) -> SymbolScanResult:
    revenue = _growth(income.revenue)
    profit = _growth(income.net_profit)
    revenue_value = revenue[1] if revenue else None
    profit_value = profit[1] if profit else None
    if not (
        (revenue_value is not None and revenue_value >= 20)
        or (profit_value is not None and profit_value >= 25)
    ):
        return replace(
            result,
            matched=False,
            setups=(),
            diagnostic_code=str(ErrorCode.NO_MATCH),
            diagnostic_message="AMC requires revenue growth of 20% or profit growth of 25%.",
            payload={**result.payload, "vetoes": ["earnings_catalyst"]},
        )
    setup = result.setups[0]
    assert isinstance(setup, AmcSetup)
    earnings_points = (
        _tier(revenue_value or -math.inf, ((20, 7), (10, 5), (0.000001, 3)))
        + _tier(profit_value or -math.inf, ((25, 8), (15, 6), (0.000001, 3)))
        + (2.5 if revenue and revenue[2] is True else 0)
        + (2.5 if profit and profit[2] is True else 0)
    )
    breakdown = {**setup.score_breakdown, "earnings": earnings_points}
    score = min(100, round(sum(breakdown.values())))
    if score < CONFIG["minimumScore"]:
        return replace(
            result,
            matched=False,
            setups=(),
            diagnostic_code=str(ErrorCode.NO_MATCH),
            diagnostic_message=f"AMC score {score}/100 is below 80.",
            payload={**result.payload, "score": score, "scoreBreakdown": breakdown},
        )
    grade = "A+" if score >= 90 else "A" if score >= 85 else "B+"
    periods = [value[0] for value in (revenue, profit) if value]
    completed = replace(
        setup,
        score=score,
        grade=grade,
        verdict="HIGH_QUALITY_CANDIDATE",
        score_breakdown=breakdown,
        revenue_growth_pct=revenue_value,
        profit_growth_pct=profit_value,
        revenue_accelerating=revenue[2] if revenue else None,
        profit_accelerating=profit[2] if profit else None,
        earnings_period=" / ".join(dict.fromkeys(periods)) or None,
    )
    return replace(
        result,
        setups=(completed,),
        payload={**result.payload, "earnings": completed.as_dict()},
    )


__all__ = ["CONFIG", "apply_earnings", "scan_universe"]
