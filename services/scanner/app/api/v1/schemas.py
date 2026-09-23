"""Public API schemas.

These models are the contract between the FastAPI service and the Next.js
frontend. Field names are serialised in camelCase; requests accept either
camelCase or snake_case. Changing a field here is a breaking API change.
"""

from __future__ import annotations

from datetime import date, datetime
from datetime import date as DateType
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel


class ApiModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True,
        ser_json_timedelta="float",
    )


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


#: Upper bound on any client-supplied symbol/instrument list. A single request
#: must not be able to order an unbounded six-year backfill. Kept in step with
#: ``MAX_SYMBOLS_PER_WATCHLIST`` so a universe the server will happily store can
#: also be posted back in one request.
MAX_UNIVERSE_ITEMS = 5000


class ErrorBody(ApiModel):
    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class ErrorResponse(ApiModel):
    error: ErrorBody


# ---------------------------------------------------------------------------
# Health & auth
# ---------------------------------------------------------------------------


class HealthResponse(ApiModel):
    status: Literal["ok", "degraded"]
    version: str
    database: bool
    time: datetime


class AuthStatusResponse(ApiModel):
    connected: bool
    configured: bool
    expires_at: datetime | None = None
    expires_in_seconds: int | None = None
    needs_reconnect: bool = False
    upstox_user_id: str | None = None
    connected_at: datetime | None = None


class AuthStartResponse(ApiModel):
    authorization_url: str


# ---------------------------------------------------------------------------
# Instruments
# ---------------------------------------------------------------------------


class InstrumentOut(ApiModel):
    instrument_key: str
    symbol: str
    name: str
    exchange: str
    segment: str
    instrument_type: str
    isin: str | None = None
    active: bool = True


class InstrumentSearchResponse(ApiModel):
    query: str
    results: list[InstrumentOut]


class InstrumentRefreshResponse(ApiModel):
    provider: str
    total: int
    stored: int
    refreshed_at: datetime
    benchmark_instrument_key: str | None = None


class SymbolResolution(ApiModel):
    """Outcome of resolving one user-entered symbol."""

    input: str
    status: Literal["RESOLVED", "NOT_FOUND", "AMBIGUOUS"]
    instrument: InstrumentOut | None = None
    candidates: list[InstrumentOut] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Watchlists
# ---------------------------------------------------------------------------


class WatchlistCreate(ApiModel):
    name: str = Field(min_length=1, max_length=120)
    symbols: list[str] = Field(default_factory=list, max_length=MAX_UNIVERSE_ITEMS)


class WatchlistSymbolsUpdate(ApiModel):
    symbols: list[str] = Field(default_factory=list, max_length=MAX_UNIVERSE_ITEMS)
    instrument_keys: list[str] = Field(default_factory=list, max_length=MAX_UNIVERSE_ITEMS)


class WatchlistOut(ApiModel):
    id: int
    name: str
    preset_slug: str | None = None
    created_at: datetime
    updated_at: datetime
    instrument_count: int = 0
    instruments: list[InstrumentOut] = Field(default_factory=list)
    unresolved: list[SymbolResolution] = Field(default_factory=list)


class WatchlistListResponse(ApiModel):
    watchlists: list[WatchlistOut]


class WatchlistSummaryOut(ApiModel):
    id: int
    name: str
    preset_slug: str | None = None
    created_at: datetime
    updated_at: datetime
    instrument_count: int = 0


class WatchlistSummaryListResponse(ApiModel):
    watchlists: list[WatchlistSummaryOut]


class PresetCatalogItem(ApiModel):
    slug: str
    name: str
    group: Literal["custom", "broad", "sectoral", "industry"]
    provenance: Literal["screened", "official", "derived"]
    description: str
    price_filtered: bool


class PresetCatalogResponse(ApiModel):
    presets: list[PresetCatalogItem]


# ---------------------------------------------------------------------------
# Data sync
# ---------------------------------------------------------------------------


class DataSyncRequest(ApiModel):
    watchlist_id: int | None = None
    instrument_keys: list[str] = Field(default_factory=list, max_length=MAX_UNIVERSE_ITEMS)
    full: bool = False
    timeframe: Literal["day", "week"] = "day"


class InstrumentDataStatus(ApiModel):
    instrument_key: str
    symbol: str
    candle_count: int
    first_session: date | None = None
    latest_session: date | None = None
    stale: bool = False


class DataSyncResponse(ApiModel):
    timeframe: Literal["day", "week"] = "day"
    requested: int
    synced: int
    failed: int
    candles_upserted: int
    benchmark_latest_session: date | None = None
    latest_completed_session: date | None = None
    failures: list[ErrorBody] = Field(default_factory=list)
    instruments: list[InstrumentDataStatus] = Field(default_factory=list)


class DataSyncAcceptedResponse(ApiModel):
    id: UUID
    status: Literal["PENDING", "RUNNING"]
    poll_url: str


class DataSyncRunOut(ApiModel):
    id: UUID
    status: Literal["PENDING", "RUNNING", "COMPLETED", "PARTIAL", "FAILED", "CANCELLED"]
    requested: int
    synced: int
    failed: int
    candles_upserted: int
    timeframe: Literal["day", "week"] = "day"
    failures: list[ErrorBody] = Field(default_factory=list)
    error_summary: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    rate_limited_until: datetime | None = None


class DataStatusResponse(ApiModel):
    timeframe: Literal["day", "week"] = "day"
    provider: str
    instruments_refreshed_at: datetime | None = None
    instruments_stale: bool = True
    benchmark_instrument_key: str | None = None
    benchmark_latest_session: date | None = None
    latest_completed_session: date | None = None
    current_session_incomplete: bool = False
    market_close_finalization: str = "16:00"
    timezone: str = "Asia/Kolkata"
    instruments: list[InstrumentDataStatus] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Scans
# ---------------------------------------------------------------------------


#: Which way the fast average must cut the slow one to count as a crossover.
CrossDirectionLiteral = Literal["above", "below"]

#: Which rally verdicts a run reports; "any" keeps both.
RallyStage = Literal["any", "early", "confirmed"]


class ScanSettingsOut(ApiModel):
    ema_lengths: list[int]
    bb_period: int
    bb_std_dev: float = Field(serialization_alias="bbStdDev")
    minimum_fast_lanes: int
    comparison_bars: int
    lookback_sessions: int
    require_bearish_candle: bool
    require_positive_alpha: bool
    fast_ema: int = 50
    slow_ema: int = 200
    average_type: Literal["EMA", "SMA"] = "EMA"
    cross_direction: CrossDirectionLiteral = "above"
    rally_minimum_score: int = 65
    rally_stage: RallyStage = "any"


StrategyIdLiteral = Literal[
    "purple_setup",
    "ema_golden_cross",
    "daily_ema_pullback",
    "about_to_breakout",
    "breakout_confirmed",
    "weekly_trendline_breakout",
    "swing_confluence",
    "minervini_vcp",
    "j_law_confluence",
    "ema_crossover",
    "ema_cluster_cross",
    "weekly_rally_setup",
    "relative_strength_breakout",
    "momentum_leaders",
    "alpha_momentum_compounder",
    "fundamental_growth",
    "gap_up_momentum",
]


class StrategyOut(ApiModel):
    id: StrategyIdLiteral
    name: str
    description: str
    required_history_bars: int
    timeframe: Literal["day", "week"] = "day"
    #: True when the client may run this strategy on either timeframe.
    timeframe_selectable: bool = False
    requires_fundamentals: bool = False
    supports_csv: bool = True


class StrategyListResponse(ApiModel):
    strategies: list[StrategyOut]


class BacktestRequest(ApiModel):
    watchlist_id: int = Field(gt=0)
    strategy_id: StrategyIdLiteral
    start_date: date
    end_date: date
    holding_bars: int = Field(default=20, ge=1, le=60)
    initial_capital: float = Field(default=100_000, gt=0, le=1_000_000_000)


class BacktestTradeOut(ApiModel):
    symbol: str
    instrument_key: str
    signal_date: date
    entry_date: date
    exit_date: date
    entry_price: float
    exit_price: float
    return_pct: float
    won: bool


class BacktestPointOut(ApiModel):
    date: date
    value: float


class BacktestMonthOut(ApiModel):
    month: str
    return_pct: float


class BacktestSummaryOut(ApiModel):
    initial_capital: float
    ending_capital: float
    total_return_pct: float
    benchmark_return_pct: float
    signals: int
    wins: int
    losses: int
    win_rate_pct: float
    average_return_pct: float
    median_return_pct: float
    best_return_pct: float
    worst_return_pct: float
    profit_factor: float | None
    max_drawdown_pct: float


class BacktestOut(ApiModel):
    strategy_id: StrategyIdLiteral
    strategy_name: str
    watchlist_id: int
    timeframe: Literal["day", "week"]
    start_date: date
    end_date: date
    holding_bars: int
    evaluated_sessions: int
    evaluated_symbols: int
    technical_proxy: bool
    summary: BacktestSummaryOut
    equity_curve: list[BacktestPointOut]
    drawdown_curve: list[BacktestPointOut]
    monthly_returns: list[BacktestMonthOut]
    trades: list[BacktestTradeOut]
    limitations: list[str]


class ScanCreateRequest(ApiModel):
    watchlist_id: int | None = None
    instrument_keys: list[str] = Field(default_factory=list, max_length=MAX_UNIVERSE_ITEMS)
    sync: bool = True
    strategy_id: StrategyIdLiteral = "purple_setup"
    lookback_sessions: int | None = Field(default=None, ge=1, le=30)
    comparison_bars: int | None = Field(default=None, ge=2, le=2000)
    bb_period: int | None = Field(default=None, ge=2, le=500)
    bb_std_dev: float | None = Field(default=None, gt=0, le=10)
    minimum_fast_lanes: int | None = Field(default=None, ge=1, le=3)
    fast_ema: int | None = Field(default=None, ge=2, le=999)
    slow_ema: int | None = Field(default=None, ge=3, le=1000)
    cross_direction: CrossDirectionLiteral | None = None
    rally_minimum_score: int | None = Field(default=None, ge=0, le=100)
    rally_stage: RallyStage | None = None
    #: Only accepted for a strategy whose definition allows both timeframes.
    timeframe: Literal["day", "week"] | None = None


class ScanSummary(ApiModel):
    requested: int
    scanned: int
    matched: int
    invalid: int


class LaneOut(ApiModel):
    ema: int
    direction: Literal["UPPER", "LOWER"] | None = None
    distance: float
    basis: float
    upper_band: float
    lower_band: float
    outside: bool


class SetupOut(ApiModel):
    date: date
    open: float
    high: float
    low: float
    close: float
    bearish: bool
    fast_count: int
    lane_mix: Literal["UPPER", "LOWER", "MIXED"]
    lanes: list[LaneOut]
    outside_lanes: list[LaneOut]
    ema200_distance: float = Field(serialization_alias="ema200Distance")
    ema800_distance: float = Field(serialization_alias="ema800Distance")
    stock_return: float
    nifty_return: float
    alpha: float
    # ``date`` is a field name on this model, which shadows ``datetime.date``
    # for every annotation after it, so the alias is used here (same trick, and
    # same reason, as ``app/scans/types.py``).
    comparison_anchor_date: DateType


class GoldenCrossSetupOut(ApiModel):
    date: DateType
    close: float
    fast_ema_value: float
    slow_ema_value: float
    previous_date: DateType
    previous_fast_ema_value: float
    previous_slow_ema_value: float


class EmaCrossoverSetupOut(ApiModel):
    date: DateType
    close: float
    fast_length: int
    slow_length: int
    fast_value: float
    slow_value: float
    previous_date: DateType
    previous_fast_value: float
    previous_slow_value: float
    direction: CrossDirectionLiteral
    separation_pct: float


class EmaClusterCrossSetupOut(ApiModel):
    date: DateType
    ema20_cross_date: DateType = Field(alias="ema20CrossDate")
    ema50_cross_date: DateType = Field(alias="ema50CrossDate")
    cross_gap_sessions: int
    signal_age_sessions: int
    close: float
    ema20: float
    ema50: float
    ema200: float
    next_resistance: float | None = None
    distance_to_resistance_pct: float | None = None
    ema20_volume_change_pct: float | None = Field(default=None, alias="ema20VolumeChangePct")
    ema20_volume_risen: bool | None = Field(default=None, alias="ema20VolumeRisen")
    ema50_volume_change_pct: float | None = Field(default=None, alias="ema50VolumeChangePct")
    ema50_volume_risen: bool | None = Field(default=None, alias="ema50VolumeRisen")


class EmaPullbackSetupOut(ApiModel):
    date: DateType
    low: float
    close: float
    ema50: float
    ema200: float
    rsi14: float
    atr14: float
    entry_date: DateType | None = None
    entry: float | None = None
    stop_loss: float | None = None
    take_profit: float | None = None


class PaperTradeEventOut(ApiModel):
    date: DateType
    action: Literal["PARTIAL_2R", "STOP_EXIT", "TIME_EXIT"]
    price: float


class BreakoutReplayOut(ApiModel):
    status: Literal["PENDING_OPEN", "SKIPPED_OPEN", "OPEN", "CLOSED", "TIME_EXIT_PENDING"]
    entry_date: DateType | None = None
    entry: float | None = None
    target: float | None = None
    active_stop: float
    holding_sessions: int
    events: list[PaperTradeEventOut]


class RelativeStrengthBreakoutSetupOut(ApiModel):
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
    replay: BreakoutReplayOut


class MomentumLeaderSetupOut(ApiModel):
    date: DateType
    verdict: Literal["NEW_52_WEEK_HIGH", "MOMENTUM_RALLY"]
    close: float
    rank: int
    eligible_count: int
    momentum_score: float
    return_1m_pct: float = Field(alias="return1mPct")
    return_3m_pct: float = Field(alias="return3mPct")
    return_6m_pct: float = Field(alias="return6mPct")
    relative_strength_3m_pct: float = Field(alias="relativeStrength3mPct")
    relative_strength_6m_pct: float = Field(alias="relativeStrength6mPct")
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
    entry_semantics: Literal["latest_completed_close_reference"]
    stop_loss: float
    risk_pct: float
    reference_target: float
    minimum_holding_sessions: int
    maximum_holding_sessions: int


class GapUpMomentumSetupOut(ApiModel):
    date: DateType
    rank: int = Field(ge=1)
    open: float
    prior_close: float
    opening_gap_pct: float


class AmcSetupOut(ApiModel):
    date: DateType
    setup_type: Literal["EARNINGS_BREAKOUT", "MOMENTUM_PULLBACK"]
    score: int = Field(ge=80, le=100)
    grade: Literal["A+", "A", "B+"]
    verdict: Literal["HIGH_QUALITY_CANDIDATE"]
    score_breakdown: dict[str, float]
    close: float
    entry: float
    entry_semantics: Literal["planned_at_latest_completed_close"]
    stop_loss: float
    risk_pct: float
    expected_target: float
    target_2r: float = Field(alias="target2R")
    target_3r: float = Field(alias="target3R")
    risk_reward: float
    return_1m_pct: float = Field(alias="return1mPct")
    return_3m_pct: float = Field(alias="return3mPct")
    return_6m_pct: float = Field(alias="return6mPct")
    excess_1m_pct: float = Field(alias="excess1mPct")
    excess_3m_pct: float = Field(alias="excess3mPct")
    excess_6m_pct: float = Field(alias="excess6mPct")
    relative_strength_percentile: float
    revenue_growth_pct: float | None = None
    profit_growth_pct: float | None = None
    revenue_accelerating: bool | None = None
    profit_accelerating: bool | None = None
    earnings_period: str | None = None
    industry: str
    industry_members: int
    industry_return_3m_pct: float = Field(alias="industryReturn3mPct")
    industry_return_6m_pct: float = Field(alias="industryReturn6mPct")
    stock_vs_industry_3m_pct: float = Field(alias="stockVsIndustry3mPct")
    stock_vs_industry_6m_pct: float = Field(alias="stockVsIndustry6mPct")
    volume_ratio: float
    up_down_volume_ratio: float
    range_contraction_ratio: float
    volume_contraction_ratio: float
    atr14: float
    sma50: float
    sma100: float
    sma200: float
    prior_52_week_high: float
    market_regime: Literal["GREEN", "YELLOW", "RED"]
    exposure_min_pct: int
    exposure_max_pct: int
    minimum_holding_sessions: int
    maximum_holding_sessions: int
    reasons: list[str]


class FundamentalGrowthSetupOut(ApiModel):
    date: DateType
    score: int = Field(ge=60, le=100)
    grade: Literal["A+", "A", "B"]
    score_breakdown: dict[str, float]
    revenue_growth_pct: float
    profit_growth_pct: float
    revenue_accelerating: bool | None = None
    profit_accelerating: bool | None = None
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
    watchouts: list[str]


class BreakoutSetupOut(ApiModel):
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


class TrendlineTouchOut(ApiModel):
    date: DateType
    high: float
    line_value: float


class WeeklyTrendlineBreakoutSetupOut(ApiModel):
    date: DateType
    open: float
    high: float
    low: float
    close: float
    trendline_value: float
    slope_per_week: float
    touch_count: int
    touches: list[TrendlineTouchOut]
    entry_date: DateType | None = None
    entry: float | None = None
    stop_loss: float


class SwingConfluenceSetupOut(ApiModel):
    date: DateType
    verdict: Literal["STRONG_SWING_CANDIDATE", "WATCH_FOR_ENTRY"]
    score: int = Field(ge=0, le=100)
    setup_type: Literal["BREAKOUT", "EMA50_PULLBACK"]
    entry: float
    entry_semantics: Literal["planned_at_latest_completed_close"]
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
    weekly_stage2: bool = False
    trend_template: bool = False
    volatility_contraction: bool = False
    chaikin_money_flow: float = 0.0
    agreement_count: int = Field(default=0, ge=0, le=5)
    frameworks: list[str] = Field(default_factory=list)
    reasons: list[str]


class RallySetupOut(ApiModel):
    date: DateType
    verdict: Literal["RALLY_BREAKOUT_CONFIRMED", "RALLY_SETUP_EARLY"]
    band: Literal["EXPLOSIVE_RALLY_CANDIDATE", "STRONG_RALLY_CANDIDATE", "WATCH_BEFORE_BREAKOUT"]
    score: int = Field(ge=0, le=100)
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
    entry_semantics: Literal["planned_at_latest_completed_close"]
    stop_loss: float
    risk_pct: float
    partial_target: float
    partial_exit_pct: float
    trail_reference: float
    trail_semantics: Literal["trail_remainder_below_weekly_ema10"]
    reasons: list[str]


class FundamentalCheckOut(ApiModel):
    key: str
    label: str
    actual: float
    benchmark: float
    comparison: Literal["gt", "gte"]
    period: str
    unit: Literal["%"] = "%"
    passed: bool


class FundamentalEvidenceOut(ApiModel):
    provider: Literal["UPSTOX"] = "UPSTOX"
    playbook_id: Literal["minervini", "law"]
    isin: str
    fetched_at: datetime
    passed: bool
    checks: list[FundamentalCheckOut]


class MatchOut(ApiModel):
    instrument_key: str
    symbol: str
    latest_data_date: date | None = None
    fundamentals: FundamentalEvidenceOut | None = None
    setups: list[
        SetupOut
        | GoldenCrossSetupOut
        | EmaCrossoverSetupOut
        | EmaClusterCrossSetupOut
        | EmaPullbackSetupOut
        | BreakoutSetupOut
        | WeeklyTrendlineBreakoutSetupOut
        | SwingConfluenceSetupOut
        | RallySetupOut
        | RelativeStrengthBreakoutSetupOut
        | MomentumLeaderSetupOut
        | GapUpMomentumSetupOut
        | AmcSetupOut
        | FundamentalGrowthSetupOut
    ]


class DiagnosticOut(ApiModel):
    instrument_key: str | None = None
    symbol: str
    code: str
    message: str
    latest_data_date: date | None = None


class ScanOut(ApiModel):
    id: UUID
    status: Literal["PENDING", "RUNNING", "COMPLETED", "PARTIAL", "FAILED"]
    source: Literal["UPSTOX", "CSV"]
    strategy_id: StrategyIdLiteral
    strategy_name: str
    timeframe: Literal["day", "week"] = "day"
    started_at: datetime | None = None
    completed_at: datetime | None = None
    as_of_session: date | None = None
    sessions_checked: list[date] = Field(default_factory=list)
    settings: ScanSettingsOut
    summary: ScanSummary
    matches: list[MatchOut] = Field(default_factory=list)
    diagnostics: list[DiagnosticOut] = Field(default_factory=list)
    error_summary: str | None = None
    watchlist_id: int | None = None
    watchlist_name: str | None = None


class ScanListItem(ApiModel):
    id: UUID
    status: str
    source: str
    strategy_id: str
    strategy_name: str
    started_at: datetime | None = None
    completed_at: datetime | None = None
    as_of_session: date | None = None
    symbols_requested: int
    symbols_scanned: int
    symbols_matched: int
    watchlist_id: int | None = None
    watchlist_name: str | None = None


class ScanListResponse(ApiModel):
    scans: list[ScanListItem]


class ScanAcceptedResponse(ApiModel):
    id: UUID
    status: str
    poll_url: str


# ---------------------------------------------------------------------------
# Schedule
# ---------------------------------------------------------------------------


class ScheduleSettings(ApiModel):
    enabled: bool
    time_of_day: str = Field(pattern=r"^\d{2}:\d{2}$")
    timezone: str = "Asia/Kolkata"
    watchlist_id: int | None = None
    strategy_id: StrategyIdLiteral = "purple_setup"
    last_run_at: datetime | None = None
    last_run_session: date | None = None
    last_run_status: str | None = None
    last_run_error_code: str | None = None
    next_run_at: datetime | None = None

    @field_validator("time_of_day")
    @classmethod
    def _valid_time(cls, v: str) -> str:
        hh, mm = v.split(":")
        if not (0 <= int(hh) <= 23 and 0 <= int(mm) <= 59):
            raise ValueError("time_of_day must be a valid HH:MM")
        return v


class ScheduleUpdate(ApiModel):
    enabled: bool | None = None
    time_of_day: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    watchlist_id: int | None = None
    strategy_id: StrategyIdLiteral | None = None


# ---------------------------------------------------------------------------
# Single-symbol swing analysis
# ---------------------------------------------------------------------------


#: Upper bound on one analysis request. The route resolves, optionally syncs
#: and then scores every symbol inline, so the cap is what keeps a single call
#: from turning into a multi-minute Upstox backfill.
MAX_ANALYSIS_SYMBOLS = 25

FactorVerdictLiteral = Literal["STRONG", "OK", "WEAK", "UNAVAILABLE"]

PillarKeyLiteral = Literal[
    "TREND",
    "MOMENTUM",
    "RELATIVE_STRENGTH",
    "VOLUME",
    "VOLATILITY",
    "FUNDAMENTALS",
]

SwingVerdictLiteral = Literal[
    "HIGH_CONVICTION",
    "CONSTRUCTIVE",
    "NEUTRAL",
    "WEAK",
    "AVOID",
]


class SwingFactorOut(ApiModel):
    """One measured input to the score, with the points it earned and why."""

    key: str
    label: str
    pillar: PillarKeyLiteral
    value: float | None = None
    display: str
    unit: str
    points: float
    max_points: float
    available: bool
    verdict: FactorVerdictLiteral
    note: str


class SwingPillarOut(ApiModel):
    """A group of factors, weighted to its share of the 100-point total."""

    key: PillarKeyLiteral
    label: str
    description: str
    points: float
    max_points: float
    #: Weight that was actually measurable; 0 when the whole pillar is missing.
    available_points: float
    #: The pillar's own 0-100 reading, independent of its weight.
    score: float
    available: bool
    factors: list[SwingFactorOut]


class SwingRiskFlagOut(ApiModel):
    code: str
    label: str
    detail: str
    severity: Literal["high", "medium", "low"]


class SwingTradePlanOut(ApiModel):
    """Arithmetic on the latest close and a structural low. Never advice."""

    entry: float | None = None
    entry_semantics: str
    stop_loss: float | None = None
    risk: float | None = None
    risk_pct: float | None = None
    target1: float | None = None
    target2: float | None = None
    risk_reward: float | None = None
    target1_pct: float | None = None
    target2_pct: float | None = None
    atr14: float | None = None
    atr_pct: float | None = None
    resistance_cap_applied: bool = False
    viable: bool = False
    note: str


class SwingKeyStatsOut(ApiModel):
    close: float | None = None
    previous_close: float | None = None
    change_pct: float | None = None
    open: float | None = None
    high: float | None = None
    low: float | None = None
    volume: float | None = None
    average_volume20: float | None = None
    volume_ratio: float | None = None
    average_turnover20: float | None = None
    ema20: float | None = None
    ema50: float | None = None
    ema200: float | None = None
    ema200_slope_pct: float | None = None
    weekly_ema20: float | None = None
    weekly_ema50: float | None = None
    weekly_sma30: float | None = None
    rsi14: float | None = None
    weekly_rsi14: float | None = None
    atr14: float | None = None
    atr_pct: float | None = None
    high_52_week: float | None = None
    low_52_week: float | None = None
    from_52_week_high_pct: float | None = None
    from_52_week_low_pct: float | None = None
    resistance20: float | None = None
    distance_to_resistance_pct: float | None = None
    extension_from_ema20_pct: float | None = None
    return_21_pct: float | None = None
    return_63_pct: float | None = None
    return_248_pct: float | None = None
    benchmark_return_248_pct: float | None = None
    alpha_248_pct: float | None = None
    relative_strength_63_pct: float | None = None
    chaikin_money_flow: float | None = None
    up_down_volume_ratio: float | None = None
    bollinger_width_pct: float | None = None
    bollinger_width_percentile: float | None = None


class SwingDataQualityOut(ApiModel):
    daily_bars: int
    weekly_bars: int
    daily_rows_dropped: int
    weekly_rows_dropped: int
    latest_daily_date: DateType | None = None
    latest_weekly_date: DateType | None = None
    benchmark_aligned: bool
    fundamentals_available: bool
    fundamentals_note: str = ""


class SwingReportOut(ApiModel):
    """The full graded report for one symbol."""

    instrument_key: str
    symbol: str
    name: str
    isin: str | None = None
    as_of_date: DateType | None = None
    score: int = Field(ge=0, le=100)
    earned_points: float
    #: What the score was measured out of before normalisation to 0-100.
    available_points: float
    verdict: SwingVerdictLiteral
    verdict_label: str
    headline: str
    summary: str
    pillars: list[SwingPillarOut]
    trade_plan: SwingTradePlanOut
    key_stats: SwingKeyStatsOut
    flags: list[SwingRiskFlagOut] = Field(default_factory=list)
    strengths: list[str] = Field(default_factory=list)
    weaknesses: list[str] = Field(default_factory=list)
    data_quality: SwingDataQualityOut
    config: dict[str, Any] = Field(default_factory=dict)
    #: Populated when a symbol was requested but could not be scored at all.
    error: ErrorBody | None = None


class SwingAnalysisRequest(ApiModel):
    """Score one or more symbols. Either form of identifier is accepted."""

    symbols: list[str] = Field(default_factory=list, max_length=MAX_ANALYSIS_SYMBOLS)
    instrument_keys: list[str] = Field(default_factory=list, max_length=MAX_ANALYSIS_SYMBOLS)
    #: Fetch missing or stale candles from Upstox before scoring.
    sync: bool = True
    #: Pull income statement, shareholding and key ratios for the fundamental pillar.
    include_fundamentals: bool = True


class SwingAnalysisResponse(ApiModel):
    requested: int
    analyzed: int
    latest_completed_session: DateType | None = None
    benchmark_instrument_key: str | None = None
    synced: bool = False
    reports: list[SwingReportOut] = Field(default_factory=list)
    unresolved: list[SymbolResolution] = Field(default_factory=list)
    failures: list[ErrorBody] = Field(default_factory=list)
