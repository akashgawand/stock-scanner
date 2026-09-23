"""Pure data contract for the scanner engine.

Nothing in this module may import FastAPI, SQLAlchemy or any provider. The
engine consumes ``Candle`` sequences and returns ``SymbolScanResult`` objects,
which makes it equally usable from the API, from CSV fixtures and from tests.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date as DateType
from enum import StrEnum
from typing import Any

# ``SetupCandle`` needs a field literally called ``date`` (it is serialised as
# ``date`` in the API contract), which would shadow ``datetime.date`` for every
# annotation that follows it. Importing the type under an alias keeps both.


class BandDirection(StrEnum):
    UPPER = "UPPER"
    LOWER = "LOWER"


class LaneMix(StrEnum):
    """Aggregate direction of the outside fast lanes on a setup candle."""

    UPPER = "UPPER"
    LOWER = "LOWER"
    MIXED = "MIXED"


class StrategyId(StrEnum):
    PURPLE_SETUP = "purple_setup"
    EMA_GOLDEN_CROSS = "ema_golden_cross"
    DAILY_EMA_PULLBACK = "daily_ema_pullback"
    ABOUT_TO_BREAKOUT = "about_to_breakout"
    BREAKOUT_CONFIRMED = "breakout_confirmed"
    WEEKLY_TRENDLINE_BREAKOUT = "weekly_trendline_breakout"
    SWING_CONFLUENCE = "swing_confluence"
    MINERVINI_VCP = "minervini_vcp"
    J_LAW_CONFLUENCE = "j_law_confluence"
    EMA_CROSSOVER = "ema_crossover"
    EMA_CLUSTER_CROSS = "ema_cluster_cross"
    WEEKLY_RALLY_SETUP = "weekly_rally_setup"
    RELATIVE_STRENGTH_BREAKOUT = "relative_strength_breakout"
    MOMENTUM_LEADERS = "momentum_leaders"
    ALPHA_MOMENTUM_COMPOUNDER = "alpha_momentum_compounder"
    FUNDAMENTAL_GROWTH = "fundamental_growth"
    GAP_UP_MOMENTUM = "gap_up_momentum"


@dataclass(frozen=True, slots=True)
class Candle:
    """One completed daily candle. Prices are floats; ``session_date`` is the
    NSE trading date derived in ``Asia/Kolkata``."""

    session_date: DateType
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0

    def __post_init__(self) -> None:  # pragma: no cover - trivial guard
        if self.session_date is None:
            raise ValueError("session_date is required")


@dataclass(frozen=True, slots=True)
class LaneValues:
    """Full Bollinger state for one fast EMA lane on one candle."""

    ema: int
    distance: float
    basis: float
    upper_band: float
    lower_band: float
    outside: bool
    direction: BandDirection | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "ema": self.ema,
            "distance": self.distance,
            "basis": self.basis,
            "upperBand": self.upper_band,
            "lowerBand": self.lower_band,
            "outside": self.outside,
            "direction": str(self.direction) if self.direction else None,
        }


@dataclass(frozen=True, slots=True)
class SetupCandle:
    """A candle that satisfied every rule. Carries the raw values used to
    decide, so any match can be audited without re-running the engine."""

    date: DateType
    open: float
    high: float
    low: float
    close: float
    bearish: bool
    fast_count: int
    lanes: tuple[LaneValues, ...]
    ema200_distance: float
    ema800_distance: float
    stock_return: float
    nifty_return: float
    alpha: float
    comparison_anchor_date: DateType
    stock_anchor_close: float
    nifty_anchor_close: float
    nifty_close: float

    @property
    def outside_lanes(self) -> tuple[LaneValues, ...]:
        return tuple(lane for lane in self.lanes if lane.outside)

    @property
    def lane_mix(self) -> LaneMix:
        directions = {lane.direction for lane in self.outside_lanes}
        if directions == {BandDirection.UPPER}:
            return LaneMix.UPPER
        if directions == {BandDirection.LOWER}:
            return LaneMix.LOWER
        return LaneMix.MIXED

    def as_dict(self) -> dict[str, Any]:
        return {
            "date": self.date.isoformat(),
            "open": self.open,
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "bearish": self.bearish,
            "fastCount": self.fast_count,
            "laneMix": str(self.lane_mix),
            "lanes": [lane.as_dict() for lane in self.lanes],
            "outsideLanes": [lane.as_dict() for lane in self.outside_lanes],
            "ema200Distance": self.ema200_distance,
            "ema800Distance": self.ema800_distance,
            "stockReturn": self.stock_return,
            "niftyReturn": self.nifty_return,
            "alpha": self.alpha,
            "comparisonAnchorDate": self.comparison_anchor_date.isoformat(),
            "stockAnchorClose": self.stock_anchor_close,
            "niftyAnchorClose": self.nifty_anchor_close,
            "niftyClose": self.nifty_close,
        }


@dataclass(frozen=True, slots=True)
class GoldenCrossSetup:
    """Audit evidence for a configured fast SMA crossing above a slow SMA."""

    date: DateType
    close: float
    fast_ema_value: float
    slow_ema_value: float
    previous_date: DateType
    previous_fast_ema_value: float
    previous_slow_ema_value: float

    def as_dict(self) -> dict[str, Any]:
        return {
            "date": self.date.isoformat(),
            "close": self.close,
            "fastEmaValue": self.fast_ema_value,
            "slowEmaValue": self.slow_ema_value,
            "previousDate": self.previous_date.isoformat(),
            "previousFastEmaValue": self.previous_fast_ema_value,
            "previousSlowEmaValue": self.previous_slow_ema_value,
        }


@dataclass(frozen=True, slots=True)
class EmaCrossoverSetup:
    """Audit evidence for one configurable EMA crossover bar.

    Both EMA lengths are carried on the setup rather than read back from the
    run configuration, so a stored match still says which averages produced it
    even if the same watchlist is later rescanned with different lengths.
    """

    date: DateType
    close: float
    fast_length: int
    slow_length: int
    fast_value: float
    slow_value: float
    previous_date: DateType
    previous_fast_value: float
    previous_slow_value: float
    direction: str
    #: Fast minus slow at the crossover bar, as a percentage of the slow EMA.
    separation_pct: float

    def as_dict(self) -> dict[str, Any]:
        return {
            "date": self.date.isoformat(),
            "close": self.close,
            "fastLength": self.fast_length,
            "slowLength": self.slow_length,
            "fastValue": self.fast_value,
            "slowValue": self.slow_value,
            "previousDate": self.previous_date.isoformat(),
            "previousFastValue": self.previous_fast_value,
            "previousSlowValue": self.previous_slow_value,
            "direction": self.direction,
            "separationPct": self.separation_pct,
        }


@dataclass(frozen=True, slots=True)
class EmaClusterCrossSetup:
    """Evidence for EMA 20 and EMA 50 crossing EMA 200 close together."""

    date: DateType
    ema20_cross_date: DateType
    ema50_cross_date: DateType
    cross_gap_sessions: int
    signal_age_sessions: int
    close: float
    ema20: float
    ema50: float
    ema200: float
    next_resistance: float | None
    distance_to_resistance_pct: float | None
    ema20_volume_change_pct: float | None
    ema20_volume_risen: bool | None
    ema50_volume_change_pct: float | None
    ema50_volume_risen: bool | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "date": self.date.isoformat(),
            "ema20CrossDate": self.ema20_cross_date.isoformat(),
            "ema50CrossDate": self.ema50_cross_date.isoformat(),
            "crossGapSessions": self.cross_gap_sessions,
            "signalAgeSessions": self.signal_age_sessions,
            "close": self.close,
            "ema20": self.ema20,
            "ema50": self.ema50,
            "ema200": self.ema200,
            "nextResistance": self.next_resistance,
            "distanceToResistancePct": self.distance_to_resistance_pct,
            "ema20VolumeChangePct": self.ema20_volume_change_pct,
            "ema20VolumeRisen": self.ema20_volume_risen,
            "ema50VolumeChangePct": self.ema50_volume_change_pct,
            "ema50VolumeRisen": self.ema50_volume_risen,
        }


@dataclass(frozen=True, slots=True)
class EmaPullbackSetup:
    """Audit evidence and risk levels for one EMA pullback signal."""

    date: DateType
    low: float
    close: float
    ema50: float
    ema200: float
    rsi14: float
    atr14: float
    entry_date: DateType | None
    entry: float | None
    stop_loss: float | None
    take_profit: float | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "date": self.date.isoformat(),
            "low": self.low,
            "close": self.close,
            "ema50": self.ema50,
            "ema200": self.ema200,
            "rsi14": self.rsi14,
            "atr14": self.atr14,
            "entryDate": self.entry_date.isoformat() if self.entry_date else None,
            "entry": self.entry,
            "stopLoss": self.stop_loss,
            "takeProfit": self.take_profit,
        }


@dataclass(frozen=True, slots=True)
class BreakoutSetup:
    """Price, volume and risk evidence for one breakout-stage signal."""

    date: DateType
    high: float
    low: float
    close: float
    volume: float
    average_volume20: float
    volume_ratio: float
    resistance20: float
    ema50: float
    ema200: float
    rsi14: float
    atr14: float
    prior_atr14: float
    extension_pct: float
    entry_date: DateType | None = None
    entry: float | None = None
    stop_loss: float | None = None
    take_profit: float | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "date": self.date.isoformat(),
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "volume": self.volume,
            "averageVolume20": self.average_volume20,
            "volumeRatio": self.volume_ratio,
            "resistance20": self.resistance20,
            "ema50": self.ema50,
            "ema200": self.ema200,
            "rsi14": self.rsi14,
            "atr14": self.atr14,
            "priorAtr14": self.prior_atr14,
            "extensionPct": self.extension_pct,
            "entryDate": self.entry_date.isoformat() if self.entry_date else None,
            "entry": self.entry,
            "stopLoss": self.stop_loss,
            "takeProfit": self.take_profit,
        }


@dataclass(frozen=True, slots=True)
class TrendlineTouch:
    date: DateType
    high: float
    line_value: float

    def as_dict(self) -> dict[str, Any]:
        return {
            "date": self.date.isoformat(),
            "high": self.high,
            "lineValue": self.line_value,
        }


@dataclass(frozen=True, slots=True)
class WeeklyTrendlineBreakoutSetup:
    """Evidence for a completed weekly close above descending resistance."""

    date: DateType
    open: float
    high: float
    low: float
    close: float
    trendline_value: float
    slope_per_week: float
    touches: tuple[TrendlineTouch, ...]
    entry_date: DateType | None = None
    entry: float | None = None
    stop_loss: float | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "date": self.date.isoformat(),
            "open": self.open,
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "trendlineValue": self.trendline_value,
            "slopePerWeek": self.slope_per_week,
            "touchCount": len(self.touches),
            "touches": [touch.as_dict() for touch in self.touches],
            "entryDate": self.entry_date.isoformat() if self.entry_date else None,
            "entry": self.entry,
            "stopLoss": self.stop_loss,
        }


@dataclass(frozen=True, slots=True)
class SwingConfluenceSetup:
    """Auditable daily entry plan backed by a mandatory weekly uptrend."""

    date: DateType
    verdict: str
    score: int
    setup_type: str
    entry: float
    stop_loss: float
    target1: float
    target2: float
    risk_reward: float
    risk_pct: float
    volume_ratio: float
    rsi14: float
    atr14: float
    ema20: float
    ema50: float
    ema200: float
    weekly_ema20: float
    weekly_ema50: float
    weekly_trendline_breakout: bool
    weekly_stage2: bool
    trend_template: bool
    volatility_contraction: bool
    chaikin_money_flow: float
    agreement_count: int
    frameworks: tuple[str, ...]
    reasons: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "date": self.date.isoformat(),
            "verdict": self.verdict,
            "score": self.score,
            "setupType": self.setup_type,
            "entry": self.entry,
            "entrySemantics": "planned_at_latest_completed_close",
            "stopLoss": self.stop_loss,
            "target1": self.target1,
            "target2": self.target2,
            "riskReward": self.risk_reward,
            "riskPct": self.risk_pct,
            "volumeRatio": self.volume_ratio,
            "rsi14": self.rsi14,
            "atr14": self.atr14,
            "ema20": self.ema20,
            "ema50": self.ema50,
            "ema200": self.ema200,
            "weeklyEma20": self.weekly_ema20,
            "weeklyEma50": self.weekly_ema50,
            "weeklyTrendlineBreakout": self.weekly_trendline_breakout,
            "weeklyStage2": self.weekly_stage2,
            "trendTemplate": self.trend_template,
            "volatilityContraction": self.volatility_contraction,
            "chaikinMoneyFlow": self.chaikin_money_flow,
            "agreementCount": self.agreement_count,
            "frameworks": list(self.frameworks),
            "reasons": list(self.reasons),
        }


@dataclass(frozen=True, slots=True)
class RallySetup:
    """Evidence for one weekly Stage-2 base, before or after it breaks out.

    Every number the score was built from is carried here, so a candidate can
    be argued with months later without re-running the scan.
    """

    date: DateType
    verdict: str
    band: str
    score: int
    score_breakdown: dict[str, int]
    close: float
    ema_fast: float
    ema_slow: float
    ema_trail: float
    ema_fast_slope_pct: float
    ema_slow_slope_pct: float
    resistance: float
    resistance_weeks: int
    base_weeks: int
    distance_to_resistance_pct: float
    atr: float
    atr_contraction_ratio: float
    average_volume: float
    volume_ratio: float
    base_volume_ratio: float
    stock_return_pct: float
    benchmark_return_pct: float
    relative_strength_pct: float
    rsi: float
    higher_lows: bool
    extension_atr: float
    average_turnover: float
    entry: float
    stop_loss: float
    risk_pct: float
    partial_target: float
    partial_exit_pct: float
    trail_reference: float
    reasons: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "date": self.date.isoformat(),
            "verdict": self.verdict,
            "band": self.band,
            "score": self.score,
            "scoreBreakdown": dict(self.score_breakdown),
            "close": self.close,
            "emaFast": self.ema_fast,
            "emaSlow": self.ema_slow,
            "emaTrail": self.ema_trail,
            "emaFastSlopePct": self.ema_fast_slope_pct,
            "emaSlowSlopePct": self.ema_slow_slope_pct,
            "resistance": self.resistance,
            "resistanceWeeks": self.resistance_weeks,
            "baseWeeks": self.base_weeks,
            "distanceToResistancePct": self.distance_to_resistance_pct,
            "atr": self.atr,
            "atrContractionRatio": self.atr_contraction_ratio,
            "averageVolume": self.average_volume,
            "volumeRatio": self.volume_ratio,
            "baseVolumeRatio": self.base_volume_ratio,
            "stockReturnPct": self.stock_return_pct,
            "benchmarkReturnPct": self.benchmark_return_pct,
            "relativeStrengthPct": self.relative_strength_pct,
            "rsi": self.rsi,
            "higherLows": self.higher_lows,
            "extensionAtr": self.extension_atr,
            "averageTurnover": self.average_turnover,
            "entry": self.entry,
            "entrySemantics": "planned_at_latest_completed_close",
            "stopLoss": self.stop_loss,
            "riskPct": self.risk_pct,
            "partialTarget": self.partial_target,
            "partialExitPct": self.partial_exit_pct,
            "trailReference": self.trail_reference,
            "trailSemantics": "trail_remainder_below_weekly_ema10",
            "reasons": list(self.reasons),
        }


@dataclass(frozen=True, slots=True)
class RelativeStrengthBreakoutSetup:
    date: DateType
    close: float
    breakout_level: float
    maximum_entry: float
    initial_stop: float
    atr14: float
    sma50: float
    sma200: float
    relative_strength_pct: float
    rank: int
    eligible_count: int
    average_daily_turnover: float
    volume_ratio: float
    replay: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {
            "date": self.date.isoformat(),
            "close": self.close,
            "breakoutLevel": self.breakout_level,
            "maximumEntry": self.maximum_entry,
            "initialStop": self.initial_stop,
            "atr14": self.atr14,
            "sma50": self.sma50,
            "sma200": self.sma200,
            "relativeStrengthPct": self.relative_strength_pct,
            "rank": self.rank,
            "eligibleCount": self.eligible_count,
            "averageDailyTurnover": self.average_daily_turnover,
            "volumeRatio": self.volume_ratio,
            "replay": self.replay,
        }


@dataclass(frozen=True, slots=True)
class MomentumLeaderSetup:
    """Evidence and a risk reference for a ranked medium-term leader."""

    date: DateType
    verdict: str
    close: float
    rank: int
    eligible_count: int
    momentum_score: float
    return_1m_pct: float
    return_3m_pct: float
    return_6m_pct: float
    relative_strength_3m_pct: float
    relative_strength_6m_pct: float
    prior_52_week_high: float
    distance_from_52_week_high_pct: float
    higher_highs: bool
    higher_lows: bool
    sma20: float
    sma50: float
    sma200: float
    rsi14: float
    atr14: float
    extension_atr: float
    volume_ratio: float
    average_daily_turnover: float
    entry: float
    stop_loss: float
    risk_pct: float
    reference_target: float
    minimum_holding_sessions: int
    maximum_holding_sessions: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "date": self.date.isoformat(),
            "verdict": self.verdict,
            "close": self.close,
            "rank": self.rank,
            "eligibleCount": self.eligible_count,
            "momentumScore": self.momentum_score,
            "return1mPct": self.return_1m_pct,
            "return3mPct": self.return_3m_pct,
            "return6mPct": self.return_6m_pct,
            "relativeStrength3mPct": self.relative_strength_3m_pct,
            "relativeStrength6mPct": self.relative_strength_6m_pct,
            "prior52WeekHigh": self.prior_52_week_high,
            "distanceFrom52WeekHighPct": self.distance_from_52_week_high_pct,
            "higherHighs": self.higher_highs,
            "higherLows": self.higher_lows,
            "sma20": self.sma20,
            "sma50": self.sma50,
            "sma200": self.sma200,
            "rsi14": self.rsi14,
            "atr14": self.atr14,
            "extensionAtr": self.extension_atr,
            "volumeRatio": self.volume_ratio,
            "averageDailyTurnover": self.average_daily_turnover,
            "entry": self.entry,
            "entrySemantics": "latest_completed_close_reference",
            "stopLoss": self.stop_loss,
            "riskPct": self.risk_pct,
            "referenceTarget": self.reference_target,
            "minimumHoldingSessions": self.minimum_holding_sessions,
            "maximumHoldingSessions": self.maximum_holding_sessions,
        }


@dataclass(frozen=True, slots=True)
class GapUpMomentumSetup:
    """One completed session whose open is above the previous close."""

    date: DateType
    rank: int
    open: float
    prior_close: float
    opening_gap_pct: float

    def as_dict(self) -> dict[str, Any]:
        return {
            "date": self.date.isoformat(),
            "rank": self.rank,
            "open": self.open,
            "priorClose": self.prior_close,
            "openingGapPct": self.opening_gap_pct,
        }


@dataclass(frozen=True, slots=True)
class AmcSetup:
    """Persisted evidence for one Alpha Momentum Compounder candidate."""

    date: DateType
    setup_type: str
    score: int
    grade: str
    verdict: str
    score_breakdown: dict[str, float]
    close: float
    entry: float
    stop_loss: float
    risk_pct: float
    expected_target: float
    target_2r: float
    target_3r: float
    risk_reward: float
    return_1m_pct: float
    return_3m_pct: float
    return_6m_pct: float
    excess_1m_pct: float
    excess_3m_pct: float
    excess_6m_pct: float
    relative_strength_percentile: float
    revenue_growth_pct: float | None
    profit_growth_pct: float | None
    revenue_accelerating: bool | None
    profit_accelerating: bool | None
    earnings_period: str | None
    industry: str
    industry_members: int
    industry_return_3m_pct: float
    industry_return_6m_pct: float
    stock_vs_industry_3m_pct: float
    stock_vs_industry_6m_pct: float
    volume_ratio: float
    up_down_volume_ratio: float
    range_contraction_ratio: float
    volume_contraction_ratio: float
    atr14: float
    sma50: float
    sma100: float
    sma200: float
    prior_52_week_high: float
    market_regime: str
    exposure_min_pct: int
    exposure_max_pct: int
    minimum_holding_sessions: int
    maximum_holding_sessions: int
    reasons: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "date": self.date.isoformat(),
            "setupType": self.setup_type,
            "score": self.score,
            "grade": self.grade,
            "verdict": self.verdict,
            "scoreBreakdown": dict(self.score_breakdown),
            "close": self.close,
            "entry": self.entry,
            "entrySemantics": "planned_at_latest_completed_close",
            "stopLoss": self.stop_loss,
            "riskPct": self.risk_pct,
            "expectedTarget": self.expected_target,
            "target2R": self.target_2r,
            "target3R": self.target_3r,
            "riskReward": self.risk_reward,
            "return1mPct": self.return_1m_pct,
            "return3mPct": self.return_3m_pct,
            "return6mPct": self.return_6m_pct,
            "excess1mPct": self.excess_1m_pct,
            "excess3mPct": self.excess_3m_pct,
            "excess6mPct": self.excess_6m_pct,
            "relativeStrengthPercentile": self.relative_strength_percentile,
            "revenueGrowthPct": self.revenue_growth_pct,
            "profitGrowthPct": self.profit_growth_pct,
            "revenueAccelerating": self.revenue_accelerating,
            "profitAccelerating": self.profit_accelerating,
            "earningsPeriod": self.earnings_period,
            "industry": self.industry,
            "industryMembers": self.industry_members,
            "industryReturn3mPct": self.industry_return_3m_pct,
            "industryReturn6mPct": self.industry_return_6m_pct,
            "stockVsIndustry3mPct": self.stock_vs_industry_3m_pct,
            "stockVsIndustry6mPct": self.stock_vs_industry_6m_pct,
            "volumeRatio": self.volume_ratio,
            "upDownVolumeRatio": self.up_down_volume_ratio,
            "rangeContractionRatio": self.range_contraction_ratio,
            "volumeContractionRatio": self.volume_contraction_ratio,
            "atr14": self.atr14,
            "sma50": self.sma50,
            "sma100": self.sma100,
            "sma200": self.sma200,
            "prior52WeekHigh": self.prior_52_week_high,
            "marketRegime": self.market_regime,
            "exposureMinPct": self.exposure_min_pct,
            "exposureMaxPct": self.exposure_max_pct,
            "minimumHoldingSessions": self.minimum_holding_sessions,
            "maximumHoldingSessions": self.maximum_holding_sessions,
            "reasons": list(self.reasons),
        }


@dataclass(frozen=True, slots=True)
class FundamentalGrowthSetup:
    """Pure fundamental growth, quality and valuation evidence."""

    date: DateType
    score: int
    grade: str
    score_breakdown: dict[str, float]
    revenue_growth_pct: float
    profit_growth_pct: float
    revenue_accelerating: bool | None
    profit_accelerating: bool | None
    reporting_period: str
    pe_ratio: float
    sector_pe_ratio: float
    pb_ratio: float
    sector_pb_ratio: float
    roa_pct: float
    sector_roa_pct: float
    roe_pct: float
    sector_roe_pct: float
    roce_pct: float
    sector_roce_pct: float
    ev_ebitda: float
    sector_ev_ebitda: float
    expectation: str
    watchouts: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "date": self.date.isoformat(),
            "score": self.score,
            "grade": self.grade,
            "scoreBreakdown": dict(self.score_breakdown),
            "revenueGrowthPct": self.revenue_growth_pct,
            "profitGrowthPct": self.profit_growth_pct,
            "revenueAccelerating": self.revenue_accelerating,
            "profitAccelerating": self.profit_accelerating,
            "reportingPeriod": self.reporting_period,
            "peRatio": self.pe_ratio,
            "sectorPeRatio": self.sector_pe_ratio,
            "pbRatio": self.pb_ratio,
            "sectorPbRatio": self.sector_pb_ratio,
            "roaPct": self.roa_pct,
            "sectorRoaPct": self.sector_roa_pct,
            "roePct": self.roe_pct,
            "sectorRoePct": self.sector_roe_pct,
            "rocePct": self.roce_pct,
            "sectorRocePct": self.sector_roce_pct,
            "evEbitda": self.ev_ebitda,
            "sectorEvEbitda": self.sector_ev_ebitda,
            "expectation": self.expectation,
            "watchouts": list(self.watchouts),
        }


@dataclass(frozen=True, slots=True)
class SymbolScanResult:
    """Engine verdict for a single instrument.

    ``matched`` is True only when at least one setup fell inside the evaluated
    session window. Otherwise ``diagnostic_code`` explains why, and is never
    left empty for a non-match.
    """

    instrument_key: str
    symbol: str
    matched: bool
    setups: tuple[
        SetupCandle
        | GoldenCrossSetup
        | EmaCrossoverSetup
        | EmaClusterCrossSetup
        | EmaPullbackSetup
        | BreakoutSetup
        | WeeklyTrendlineBreakoutSetup
        | SwingConfluenceSetup
        | RallySetup
        | RelativeStrengthBreakoutSetup
        | MomentumLeaderSetup
        | GapUpMomentumSetup
        | AmcSetup
        | FundamentalGrowthSetup,
        ...,
    ] = ()
    diagnostic_code: str | None = None
    diagnostic_message: str | None = None
    latest_data_date: DateType | None = None
    payload: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "instrumentKey": self.instrument_key,
            "symbol": self.symbol,
            "matched": self.matched,
            "latestDataDate": self.latest_data_date.isoformat() if self.latest_data_date else None,
            "setups": [s.as_dict() for s in self.setups],
            "diagnosticCode": self.diagnostic_code,
            "diagnosticMessage": self.diagnostic_message,
        }


@dataclass(frozen=True, slots=True)
class ScanWindow:
    """The market sessions a scan evaluated, newest first."""

    sessions: tuple[DateType, ...]

    @property
    def as_of(self) -> DateType | None:
        return self.sessions[0] if self.sessions else None

    def contains(self, day: DateType) -> bool:
        return day in self.sessions
