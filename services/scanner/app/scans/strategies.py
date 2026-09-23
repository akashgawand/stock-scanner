"""Strategy registry used by API, orchestration, scheduling and the UI."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from app.core.config import ScannerSettings
from app.core.errors import ValidationError
from app.scans import (
    amc,
    breakout,
    confluence,
    ema_cluster_cross,
    ema_crossover,
    ema_pullback,
    engine,
    fundamental_growth,
    gap_up_momentum,
    golden_cross,
    momentum_leaders,
    rally,
    relative_strength_breakout,
    weekly_trendline,
)
from app.scans.types import Candle, StrategyId, SymbolScanResult

StrategyEvaluator = Callable[
    [
        Sequence[tuple[str, str, Sequence[Candle]]],
        Sequence[Candle],
        Sequence[date],
        ScannerSettings,
    ],
    list[SymbolScanResult],
]
CombinedStrategyEvaluator = Callable[
    [
        Sequence[tuple[str, str, Sequence[Candle]]],
        Sequence[tuple[str, str, Sequence[Candle]]],
        Sequence[date],
        Sequence[date],
        ScannerSettings,
    ],
    list[SymbolScanResult],
]


@dataclass(frozen=True, slots=True)
class StrategyDefinition:
    id: StrategyId
    name: str
    description: str
    evaluator: StrategyEvaluator
    required_history_bars: int
    config: dict[str, Any]
    timeframe: Literal["day", "week"] = "day"
    lookback_sessions: int | None = None
    secondary_timeframe: Literal["day", "week"] | None = None
    combined_evaluator: CombinedStrategyEvaluator | None = None
    history_limit: int | None = None
    secondary_history_limit: int | None = None
    #: True when the caller may run this strategy on either timeframe. Every
    #: other strategy is defined on exactly one, so its ``timeframe`` is fixed.
    timeframe_selectable: bool = False
    fundamental_playbook: Literal["minervini", "law", "amc", "fundamental_growth"] | None = None
    supports_csv: bool = True
    whole_universe: bool = False

    @property
    def requires_fundamentals(self) -> bool:
        return self.fundamental_playbook is not None


STRATEGIES: dict[StrategyId, StrategyDefinition] = {
    StrategyId.PURPLE_SETUP: StrategyDefinition(
        id=StrategyId.PURPLE_SETUP,
        name="Purple setup",
        description="Bearish pullback stretched from fast EMAs inside a market-beating uptrend.",
        evaluator=engine.scan_universe,
        required_history_bars=800,
        config={},
    ),
    StrategyId.EMA_GOLDEN_CROSS: StrategyDefinition(
        id=StrategyId.EMA_GOLDEN_CROSS,
        name="SMA golden cross",
        description="A configurable fast SMA crosses above a slower SMA on a completed session.",
        evaluator=golden_cross.scan_universe,
        required_history_bars=201,
        config={
            "fastEma": 50,
            "slowEma": 200,
            "averageType": "SMA",
            "crossDirection": "above",
        },
    ),
    StrategyId.DAILY_EMA_PULLBACK: StrategyDefinition(
        id=StrategyId.DAILY_EMA_PULLBACK,
        name="Daily EMA pullback",
        description="EMA50 uptrend pullback with RSI14 confirmation and ATR14 risk levels.",
        evaluator=ema_pullback.scan_universe,
        required_history_bars=201,
        config={
            "emaFast": 50,
            "emaSlow": 200,
            "rsiLength": 14,
            "atrLength": 14,
            "stopAtr": 1,
            "targetAtr": 2,
        },
    ),
    StrategyId.ABOUT_TO_BREAKOUT: StrategyDefinition(
        id=StrategyId.ABOUT_TO_BREAKOUT,
        name="About to Breakout",
        description=(
            "Technical watch stage: trend, compression, proximity to resistance and rising volume."
        ),
        evaluator=breakout.scan_watch_universe,
        required_history_bars=201,
        config={
            "resistanceBars": 20,
            "nearResistancePct": 95,
            "atrComparisonBars": 10,
            "volumeMultiple": 1,
            "maximumExtensionPct": 15,
            "rsiMinimum": 50,
            "rsiMaximum": 68,
            "fundamentalsApplied": False,
        },
    ),
    StrategyId.BREAKOUT_CONFIRMED: StrategyDefinition(
        id=StrategyId.BREAKOUT_CONFIRMED,
        name="Breakout Confirmed",
        description=(
            "20-session high breakout confirmed by volume, trend and RSI; entry uses the next open."
        ),
        evaluator=breakout.scan_confirmed_universe,
        required_history_bars=201,
        config={
            "resistanceBars": 20,
            "volumeMultiple": 1.5,
            "maximumExtensionPct": 15,
            "rsiMinimum": 50,
            "rsiMaximum": 70,
            "stopAtrBelowSignalLow": 1,
            "targetRiskMultiple": 2,
            "fundamentalsApplied": False,
        },
    ),
    StrategyId.WEEKLY_TRENDLINE_BREAKOUT: StrategyDefinition(
        id=StrategyId.WEEKLY_TRENDLINE_BREAKOUT,
        name="Weekly Trendline Breakout",
        description=(
            "First completed weekly close above a descending resistance line with at least "
            "three prior pivot-high touches."
        ),
        evaluator=weekly_trendline.scan_universe,
        required_history_bars=weekly_trendline.MIN_HISTORY_WEEKS,
        config={
            "pivotRadiusWeeks": weekly_trendline.PIVOT_RADIUS,
            "minimumTouches": weekly_trendline.MIN_TOUCHES,
            "minimumTouchSeparationWeeks": weekly_trendline.MIN_TOUCH_SEPARATION,
            "touchTolerancePct": weekly_trendline.TOUCH_TOLERANCE * 100,
            "lookbackWeeks": weekly_trendline.LOOKBACK_WEEKS,
            "entry": "next_week_open",
            "stop": "breakout_week_low",
            "takeProfit": None,
        },
        timeframe="week",
        lookback_sessions=3,
    ),
    StrategyId.SWING_CONFLUENCE: StrategyDefinition(
        id=StrategyId.SWING_CONFLUENCE,
        name="Swing Confluence",
        description=(
            "Fresh daily breakout or EMA50 pullback aligned with a rising weekly trend, "
            "volume, momentum and minimum 1.8 risk/reward."
        ),
        evaluator=engine.scan_universe,
        combined_evaluator=confluence.scan_universe,
        required_history_bars=confluence.MIN_DAILY_BARS,
        config=dict(confluence.CONFIG),
        timeframe="day",
        secondary_timeframe="week",
        lookback_sessions=2,
        history_limit=600,
        secondary_history_limit=160,
    ),
    StrategyId.MINERVINI_VCP: StrategyDefinition(
        id=StrategyId.MINERVINI_VCP,
        name="Minervini VCP confluence",
        description=(
            "Swing confluence plus positive quarterly revenue and net-profit growth "
            "and stable or rising institutional ownership."
        ),
        evaluator=engine.scan_universe,
        combined_evaluator=confluence.scan_universe,
        required_history_bars=confluence.MIN_DAILY_BARS,
        config={
            **confluence.CONFIG,
            "fundamentalsApplied": True,
            "requireVolatilityContraction": True,
        },
        timeframe="day",
        secondary_timeframe="week",
        lookback_sessions=2,
        history_limit=600,
        secondary_history_limit=160,
        fundamental_playbook="minervini",
        supports_csv=False,
    ),
    StrategyId.J_LAW_CONFLUENCE: StrategyDefinition(
        id=StrategyId.J_LAW_CONFLUENCE,
        name="J Law fundamental confluence",
        description=(
            "Swing confluence plus positive quarterly growth and company ROE and "
            "ROCE at or above their sector values."
        ),
        evaluator=engine.scan_universe,
        combined_evaluator=confluence.scan_universe,
        required_history_bars=confluence.MIN_DAILY_BARS,
        config={**confluence.CONFIG, "fundamentalsApplied": True},
        timeframe="day",
        secondary_timeframe="week",
        lookback_sessions=2,
        history_limit=600,
        secondary_history_limit=160,
        fundamental_playbook="law",
        supports_csv=False,
    ),
    StrategyId.EMA_CROSSOVER: StrategyDefinition(
        id=StrategyId.EMA_CROSSOVER,
        name="EMA crossover",
        description=(
            "A configurable fast EMA crosses a slower EMA, on either daily or weekly candles."
        ),
        evaluator=ema_crossover.scan_universe,
        required_history_bars=201,
        config={
            "fastEma": 50,
            "slowEma": 200,
            "averageType": "EMA",
            "crossDirection": "above",
            "timeframe": "day",
        },
        timeframe="day",
        timeframe_selectable=True,
    ),
    StrategyId.EMA_CLUSTER_CROSS: StrategyDefinition(
        id=StrategyId.EMA_CLUSTER_CROSS,
        name="EMA 20/50 cluster cross",
        description=(
            "EMA 20 and EMA 50 both cross above EMA 200 within seven completed sessions; "
            "signals remain visible for ten sessions."
        ),
        evaluator=ema_cluster_cross.scan_universe,
        required_history_bars=201,
        config={
            "emaLengths": [20, 50, 200],
            "pairWindowSessions": 7,
            "lookbackSessions": 10,
            "resistanceWindowSessions": 60,
        },
        lookback_sessions=10,
    ),
    StrategyId.WEEKLY_RALLY_SETUP: StrategyDefinition(
        id=StrategyId.WEEKLY_RALLY_SETUP,
        name="Weekly rally setup",
        description=(
            "Weekly Stage-2 base with contracting range, drying volume and relative "
            "strength — reported before the breakout and again once it confirms."
        ),
        evaluator=rally.scan_universe,
        required_history_bars=rally.MIN_WEEKLY_BARS,
        config=dict(rally.CONFIG),
        timeframe="week",
        lookback_sessions=2,
    ),
    StrategyId.RELATIVE_STRENGTH_BREAKOUT: StrategyDefinition(
        id=StrategyId.RELATIVE_STRENGTH_BREAKOUT,
        name="Relative-strength breakout",
        description=(
            "Top-20% six-month leaders breaking out on volume, with market trend "
            "and a full paper trade plan. Use the Nifty 500 equity watchlist."
        ),
        evaluator=relative_strength_breakout.scan_universe,
        required_history_bars=200,
        config=dict(relative_strength_breakout.CONFIG),
        lookback_sessions=1,
        whole_universe=True,
        supports_csv=False,
    ),
    StrategyId.MOMENTUM_LEADERS: StrategyDefinition(
        id=StrategyId.MOMENTUM_LEADERS,
        name="Momentum leaders (1-2 months)",
        description=(
            "Top-20% liquid leaders making higher highs and higher lows near their "
            "52-week high, with trend, market-regime and overextension filters."
        ),
        evaluator=momentum_leaders.scan_universe,
        required_history_bars=253,
        config=dict(momentum_leaders.CONFIG),
        lookback_sessions=1,
        history_limit=320,
        whole_universe=True,
        supports_csv=False,
    ),
    StrategyId.ALPHA_MOMENTUM_COMPOUNDER: StrategyDefinition(
        id=StrategyId.ALPHA_MOMENTUM_COMPOUNDER,
        name="Alpha Momentum Compounder — AMC 100",
        description=(
            "Earnings-supported leaders in the selected universe ranked on momentum, trend, "
            "volume, industry strength, contraction and asymmetric risk."
        ),
        evaluator=amc.scan_universe,
        required_history_bars=253,
        config=dict(amc.CONFIG),
        lookback_sessions=1,
        history_limit=320,
        fundamental_playbook="amc",
        whole_universe=True,
        supports_csv=False,
    ),
    StrategyId.FUNDAMENTAL_GROWTH: StrategyDefinition(
        id=StrategyId.FUNDAMENTAL_GROWTH,
        name="Fundamental Growth Rank",
        description=(
            "Pure fundamental ranking of companies with growing revenue and profit, "
            "positive capital returns, and sector-relative valuation."
        ),
        evaluator=fundamental_growth.scan_universe,
        required_history_bars=1,
        config=dict(fundamental_growth.CONFIG),
        lookback_sessions=1,
        history_limit=1,
        fundamental_playbook="fundamental_growth",
        whole_universe=True,
        supports_csv=False,
    ),
    StrategyId.GAP_UP_MOMENTUM: StrategyDefinition(
        id=StrategyId.GAP_UP_MOMENTUM,
        name="Gap-up open",
        description="Stocks whose latest completed session opened above the previous close.",
        evaluator=gap_up_momentum.scan_universe,
        required_history_bars=2,
        config=dict(gap_up_momentum.CONFIG),
        lookback_sessions=1,
        history_limit=2,
        whole_universe=True,
        supports_csv=False,
    ),
}


def resolve_timeframe(
    strategy: StrategyDefinition, requested: str | None
) -> Literal["day", "week"]:
    """The timeframe a run actually uses.

    A request may only choose one for a strategy that is defined on both; for
    every other strategy the definition wins, so asking a weekly-only strategy
    for daily candles is a validation error rather than a silently wrong scan.
    """
    if requested is None:
        return strategy.timeframe
    if requested not in ("day", "week"):
        raise ValidationError(
            f"Unknown timeframe '{requested}'.",
            details={"timeframe": requested, "available": ["day", "week"]},
        )
    if not strategy.timeframe_selectable and requested != strategy.timeframe:
        raise ValidationError(
            f"'{strategy.name}' is defined on {strategy.timeframe} candles only.",
            details={"strategyId": str(strategy.id), "timeframe": strategy.timeframe},
        )
    return "week" if requested == "week" else "day"


def get_strategy(strategy_id: str | StrategyId) -> StrategyDefinition:
    try:
        key = StrategyId(strategy_id)
    except ValueError as exc:
        raise ValidationError(
            f"Unknown strategy '{strategy_id}'.",
            details={"strategyId": str(strategy_id), "available": [str(key) for key in STRATEGIES]},
        ) from exc
    return STRATEGIES[key]


def list_strategies() -> tuple[StrategyDefinition, ...]:
    return tuple(STRATEGIES.values())
