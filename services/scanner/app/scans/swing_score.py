"""Always-scores swing analysis for a single symbol.

Every other module in :mod:`app.scans` is a **gate**. It asks "does this
symbol qualify?", and a symbol that fails one veto leaves with a diagnostic
code and no numbers at all. That is the right shape for scanning five hundred
instruments, because the answer you want there is a short list.

This module is the inverse, and exists for the opposite job: you already have
one symbol in mind — typed in by hand, or carried across from a scan result —
and you want to *decide*. So it never vetoes. It measures every factor it can,
awards graded points on each, and always returns a full report: the score, the
five (or six) pillars it is built from, every underlying number, a trade plan,
and the risks. A weak stock comes back as ``31 / 100`` with reasons rather
than vanishing.

How the score is built
----------------------
Twenty-odd **factors** are grouped into six **pillars**. Each factor is scored
on a graded curve, never a boolean, so "RSI 54" and "RSI 67" are not the same
answer::

    TREND                22 points   is the trend up, on both timeframes?
    MOMENTUM             15 points   is it moving, and not yet exhausted?
    RELATIVE_STRENGTH    18 points   is it beating Nifty 50?
    VOLUME               15 points   is real money participating?
    VOLATILITY           15 points   is the setup tight rather than extended?
    FUNDAMENTALS         15 points   is the business behind it growing?
                        ---
                        100 points

**Unavailable factors leave the denominator.** A symbol with 300 days of
history cannot have a 248-bar alpha, and a symbol Upstox publishes no
fundamentals for cannot have a fundamental pillar. Those factors are reported
with ``available = False`` and their maximum is removed from the total, so the
score stays on 0-100 and is never quietly deflated by data the market did not
supply. ``available_points`` says what the score was actually measured out of.

Two deliberate differences from the scanners
--------------------------------------------
* **Bad rows are cleaned, not fatal.** :func:`app.scans.engine.validated_candles`
  raises on a duplicate or non-finite bar, which is correct for a scan whose
  job is to be trustworthy across a whole universe. Here a single unusable row
  must not destroy a report the user asked for by name, so rows are sorted,
  de-duplicated (last wins) and dropped if unusable, and the count that
  survived is reported in ``data_quality``.

* **Thresholds are shared with the scanners on purpose.** The RSI band, the
  1.5x breakout volume multiple, the 20-bar resistance window, the
  ``structural low - 0.1 ATR`` stop and the 2R first target are the same
  numbers :mod:`app.scans.confluence` and :mod:`app.scans.rally` use. A symbol
  that this module rates highly and the scanners also match should agree with
  itself; divergent constants would make the two surfaces argue.

Nothing here is advice. The verdict bands describe the *evidence*, not an
action, and the trade plan is arithmetic on a structural low — it is not a
recommendation to take the trade.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date as DateType
from typing import Any, TypeGuard

import numpy as np
import pandas as pd

from app.indicators.ema import tradingview_ema
from app.indicators.momentum import average_true_range, relative_strength_index
from app.scans.types import Candle

__all__ = [
    "CONFIG",
    "DataQuality",
    "Factor",
    "FundamentalInputs",
    "KeyStats",
    "Pillar",
    "RiskFlag",
    "SwingScoreReport",
    "TradePlan",
    "analyze",
]


# --------------------------------------------------------------------------- #
# configuration
# --------------------------------------------------------------------------- #
#: One configuration surface, echoed back in the API response so the UI can
#: state the thresholds a reading was produced against.
CONFIG: dict[str, Any] = {
    "dailyEmaLengths": [20, 50, 200],
    "weeklyEmaLengths": [20, 50],
    "weeklyStageSma": 30,
    "rsiLength": 14,
    "atrLength": 14,
    "atrContractionBars": 20,
    "bollingerPeriod": 20,
    "bollingerStdDev": 2.0,
    "resistanceBars": 20,
    "targetResistanceBars": 50,
    "stopPivotBars": 10,
    "volumeAverageBars": 20,
    "upDownVolumeBars": 50,
    "chaikinLength": 21,
    "momentumRocBars": 21,
    "comparisonBars": 248,
    "mediumTermRsBars": 63,
    "yearBars": 252,
    "minimumAverageTurnoverInr": 20_000_000,
    "targetRiskMultiple": 2.0,
    "stretchRiskMultiple": 3.0,
    "maximumExtensionPct": 10.0,
    "maximumStopPct": 8.0,
    "minimumRiskReward": 1.8,
    "entrySemantics": "planned_at_latest_completed_close",
}

#: Points available in each pillar before anything is ruled unavailable.
PILLAR_WEIGHTS: dict[str, int] = {
    "TREND": 22,
    "MOMENTUM": 15,
    "RELATIVE_STRENGTH": 18,
    "VOLUME": 15,
    "VOLATILITY": 15,
    "FUNDAMENTALS": 15,
}

PILLAR_LABELS: dict[str, str] = {
    "TREND": "Trend",
    "MOMENTUM": "Momentum",
    "RELATIVE_STRENGTH": "Relative strength",
    "VOLUME": "Volume and participation",
    "VOLATILITY": "Volatility and setup quality",
    "FUNDAMENTALS": "Fundamentals",
}

PILLAR_DESCRIPTIONS: dict[str, str] = {
    "TREND": (
        "Is price above its averages, and are those averages rising, on both the "
        "daily and the weekly chart?"
    ),
    "MOMENTUM": (
        "Is the move actually progressing, without being so hot that the next buyer is late?"
    ),
    "RELATIVE_STRENGTH": "Is this stock beating Nifty 50, over a year and over the last quarter?",
    "VOLUME": "Is the move backed by participation and enough turnover to get in and out of?",
    "VOLATILITY": "Is the setup coiled and close to its trigger, or already extended away from it?",
    "FUNDAMENTALS": (
        "Is the business behind the chart growing, and are institutions still holding it?"
    ),
}

#: Score bands. These describe the weight of evidence, never an action.
VERDICT_BANDS: tuple[tuple[int, str, str], ...] = (
    (80, "HIGH_CONVICTION", "High conviction"),
    (68, "CONSTRUCTIVE", "Constructive"),
    (55, "NEUTRAL", "Neutral"),
    (40, "WEAK", "Weak"),
    (0, "AVOID", "Poor"),
)

#: A factor scoring at or above this share of its maximum reads as a strength.
STRONG_RATIO = 0.75
#: At or below this share, it reads as a weakness.
WEAK_RATIO = 0.40

#: Bars needed before a factor is even attempted.
MIN_DAILY_BARS = 60
MIN_WEEKLY_BARS = 12


# --------------------------------------------------------------------------- #
# result types
# --------------------------------------------------------------------------- #
@dataclass(frozen=True, slots=True)
class Factor:
    """One measured input to the score, with the points it earned and why.

    ``value`` is the raw number so the UI can chart or re-format it;
    ``display`` is the already-rounded string the report shows, because a
    ratio, a percentage and a rupee turnover do not format the same way.
    """

    key: str
    label: str
    pillar: str
    value: float | None
    display: str
    unit: str
    points: float
    max_points: float
    available: bool
    verdict: str
    note: str

    @property
    def ratio(self) -> float:
        return self.points / self.max_points if self.max_points > 0 else 0.0


@dataclass(frozen=True, slots=True)
class Pillar:
    """A group of factors and the share of its points they earned."""

    key: str
    label: str
    description: str
    points: float
    max_points: float
    available_points: float
    score: float
    available: bool
    factors: tuple[Factor, ...]


@dataclass(frozen=True, slots=True)
class RiskFlag:
    """Something true about this symbol that argues against the score."""

    code: str
    label: str
    detail: str
    severity: str


@dataclass(frozen=True, slots=True)
class TradePlan:
    """Arithmetic on the latest close and a structural low. Not advice.

    ``viable`` is False when the stop would sit at or above the entry, which
    happens on a symbol whose last ten sessions made no low worth hanging a
    stop below. The numbers are still reported so the reason is visible.
    """

    entry: float | None
    entry_semantics: str
    stop_loss: float | None
    risk: float | None
    risk_pct: float | None
    target1: float | None
    target2: float | None
    risk_reward: float | None
    target1_pct: float | None
    target2_pct: float | None
    atr14: float | None
    atr_pct: float | None
    resistance_cap_applied: bool
    viable: bool
    note: str


@dataclass(frozen=True, slots=True)
class KeyStats:
    """Everything the report shows that is a measurement rather than a score."""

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


@dataclass(frozen=True, slots=True)
class DataQuality:
    """How much history the reading actually stood on."""

    daily_bars: int
    weekly_bars: int
    daily_rows_dropped: int
    weekly_rows_dropped: int
    latest_daily_date: DateType | None
    latest_weekly_date: DateType | None
    benchmark_aligned: bool
    fundamentals_available: bool
    fundamentals_note: str


@dataclass(frozen=True, slots=True)
class FundamentalInputs:
    """Pre-extracted fundamental numbers, or ``None`` where Upstox had none.

    The provider call, the ISIN lookup and the JSON shape all stay in the
    service layer; this module only ever sees five numbers, which is what
    keeps it importable from a unit test with no network and no database.
    """

    revenue_growth_pct: float | None = None
    revenue_period: str = ""
    net_profit_growth_pct: float | None = None
    net_profit_period: str = ""
    institutional_holding_pct: float | None = None
    previous_institutional_holding_pct: float | None = None
    institutional_period: str = ""
    roe_pct: float | None = None
    sector_roe_pct: float | None = None
    roce_pct: float | None = None
    sector_roce_pct: float | None = None
    unavailable_reason: str = ""

    @property
    def any_available(self) -> bool:
        return any(
            value is not None
            for value in (
                self.revenue_growth_pct,
                self.net_profit_growth_pct,
                self.institutional_holding_pct,
                self.roe_pct,
                self.roce_pct,
            )
        )


@dataclass(frozen=True, slots=True)
class SwingScoreReport:
    """The complete answer for one symbol."""

    instrument_key: str
    symbol: str
    name: str
    isin: str | None
    as_of_date: DateType | None
    score: int
    earned_points: float
    available_points: float
    verdict: str
    verdict_label: str
    headline: str
    summary: str
    pillars: tuple[Pillar, ...]
    trade_plan: TradePlan
    key_stats: KeyStats
    flags: tuple[RiskFlag, ...]
    strengths: tuple[str, ...]
    weaknesses: tuple[str, ...]
    data_quality: DataQuality
    config: dict[str, Any] = field(default_factory=lambda: dict(CONFIG))

    @property
    def factors(self) -> tuple[Factor, ...]:
        return tuple(factor for pillar in self.pillars for factor in pillar.factors)


# --------------------------------------------------------------------------- #
# small numeric helpers
# --------------------------------------------------------------------------- #
def _finite(value: Any) -> float | None:
    """``float(value)`` when it is a usable number, else ``None``."""
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _positive(value: Any) -> TypeGuard[float]:
    """True for a usable, strictly positive number.

    A ``TypeGuard`` rather than a plain ``bool`` so that ``_positive(ema20)``
    also narrows ``ema20`` from ``float | None`` to ``float`` for the type
    checker — the alternative is repeating ``is not None and x > 0`` at every
    division in this module.
    """
    number = _finite(value)
    return number is not None and number > 0.0


def _tier(value: float, tiers: Sequence[tuple[float, float]], floor: float = 0.0) -> float:
    """Points for the first tier whose threshold ``value`` reaches.

    ``tiers`` is ordered best-first with descending thresholds, so it reads the
    way the rule is written down: "20% or better scores 8, 12% scores 7, ...".
    """
    for threshold, points in tiers:
        if value >= threshold:
            return points
    return floor


def _tier_low(value: float, tiers: Sequence[tuple[float, float]], floor: float = 0.0) -> float:
    """Points where a *smaller* value is better; thresholds ascend."""
    for threshold, points in tiers:
        if value <= threshold:
            return points
    return floor


def _verdict_for(points: float, max_points: float) -> str:
    if max_points <= 0:
        return "UNAVAILABLE"
    ratio = points / max_points
    if ratio >= STRONG_RATIO:
        return "STRONG"
    if ratio > WEAK_RATIO:
        return "OK"
    return "WEAK"


def _factor(
    key: str,
    label: str,
    pillar: str,
    *,
    value: float | None,
    display: str,
    unit: str,
    points: float,
    max_points: float,
    note: str,
) -> Factor:
    """A measured factor. ``value is None`` marks it unavailable."""
    available = value is not None
    return Factor(
        key=key,
        label=label,
        pillar=pillar,
        value=value,
        display=display if available else "—",
        unit=unit,
        points=points if available else 0.0,
        max_points=max_points,
        available=available,
        verdict=_verdict_for(points, max_points) if available else "UNAVAILABLE",
        note=note,
    )


def _pct(value: float | None, digits: int = 2) -> str:
    return "—" if value is None else f"{value:.{digits}f}%"


def _signed_pct(value: float | None, digits: int = 2) -> str:
    if value is None:
        return "—"
    return f"{value:+.{digits}f}%"


def _multiple(value: float | None, digits: int = 2) -> str:
    return "—" if value is None else f"{value:.{digits}f}x"


def _rupees(value: float | None) -> str:
    """Indian-market shorthand: a turnover reads as crore, not 2.4e8."""
    if value is None:
        return "—"
    if value >= 10_000_000:
        return f"₹{value / 10_000_000:.2f} Cr"
    if value >= 100_000:
        return f"₹{value / 100_000:.2f} L"
    return f"₹{value:,.0f}"


# --------------------------------------------------------------------------- #
# series preparation
# --------------------------------------------------------------------------- #
def _clean(candles: Sequence[Candle]) -> tuple[list[Candle], int]:
    """Sort, de-duplicate and drop unusable bars. Returns ``(rows, dropped)``.

    Deliberately tolerant — see the module docstring. A duplicate session keeps
    the *last* row, which is the most recently written one.
    """
    by_date: dict[DateType, Candle] = {}
    dropped = 0
    for candle in sorted(candles, key=lambda item: item.session_date):
        prices = (candle.open, candle.high, candle.low, candle.close)
        volume = _finite(candle.volume)
        if not all(_positive(price) for price in prices) or volume is None or volume < 0.0:
            dropped += 1
            continue
        if (
            not candle.low
            <= min(candle.open, candle.close)
            <= max(candle.open, candle.close)
            <= candle.high
        ):
            dropped += 1
            continue
        if candle.session_date in by_date:
            dropped += 1
        by_date[candle.session_date] = candle
    return [by_date[day] for day in sorted(by_date)], dropped


def _frame(candles: Sequence[Candle]) -> pd.DataFrame:
    index = pd.Index([candle.session_date for candle in candles], name="session_date")
    return pd.DataFrame(
        {
            "open": [candle.open for candle in candles],
            "high": [candle.high for candle in candles],
            "low": [candle.low for candle in candles],
            "close": [candle.close for candle in candles],
            "volume": [candle.volume for candle in candles],
        },
        index=index,
        dtype="float64",
    )


def _aligned_benchmark(candles: Sequence[Candle], index: pd.Index) -> pd.Series:
    """Benchmark closes on the stock's own calendar, forward-filled.

    The same rule :mod:`app.scans.engine` uses: the stock's trading dates are
    the anchor, gaps are carried forward, and dates before the benchmark's
    history stay NaN rather than being back-filled into a price that never
    existed.
    """
    pairs: dict[DateType, float] = {}
    for candle in sorted(candles, key=lambda item: item.session_date):
        close = _finite(candle.close)
        if close is not None and close > 0.0:
            pairs[candle.session_date] = close
        else:
            pairs.pop(candle.session_date, None)
    if not pairs:
        return pd.Series(np.nan, index=index, dtype="float64")
    ordered = sorted(pairs)
    series = pd.Series([pairs[day] for day in ordered], index=pd.Index(ordered), dtype="float64")
    aligned = series.reindex(index, method="ffill")
    aligned.index = index
    return aligned.astype("float64")


def _at(series: pd.Series, position: int) -> float | None:
    if position < 0 or position >= len(series):
        return None
    return _finite(series.iloc[position])


def _population_std(values: pd.Series, period: int) -> pd.Series:
    """Rolling ddof=0 standard deviation, matching :mod:`app.indicators.bollinger`."""
    return values.rolling(period).std(ddof=0)


def _return_pct(closes: pd.Series, position: int, bars: int) -> float | None:
    anchor = position - bars
    if anchor < 0:
        return None
    now = _at(closes, position)
    then = _at(closes, anchor)
    if now is None or then is None or then == 0.0:
        return None
    return (now / then - 1.0) * 100.0


def _chaikin_money_flow(frame: pd.DataFrame, position: int, length: int) -> float | None:
    """Accumulation/distribution over ``length`` bars, -1 to +1."""
    if position < length - 1:
        return None
    window = frame.iloc[position - length + 1 : position + 1]
    spread = window["high"] - window["low"]
    multiplier = ((window["close"] - window["low"]) - (window["high"] - window["close"])) / (
        spread.where(spread != 0)
    )
    total_volume = float(window["volume"].sum())
    if total_volume <= 0:
        return None
    return _finite((multiplier.fillna(0.0) * window["volume"]).sum() / total_volume)


def _up_down_volume_ratio(frame: pd.DataFrame, position: int, bars: int) -> float | None:
    """Volume traded on up closes divided by volume on down closes."""
    start = position - bars + 1
    if start < 1:
        return None
    window = frame.iloc[start : position + 1]
    previous = frame["close"].iloc[start - 1 : position]
    direction = window["close"].to_numpy() - previous.to_numpy()
    volume = window["volume"].to_numpy()
    up = float(volume[direction > 0].sum())
    down = float(volume[direction < 0].sum())
    if down <= 0:
        return 3.0 if up > 0 else None
    return _finite(up / down)


def _higher_lows_pct(frame: pd.DataFrame, position: int, half: int = 10) -> float | None:
    """How much the recent swing low sits above the one before it, in percent."""
    if position < 2 * half - 1:
        return None
    recent = _finite(frame["low"].iloc[position - half + 1 : position + 1].min())
    earlier = _finite(frame["low"].iloc[position - 2 * half + 1 : position - half + 1].min())
    if recent is None or earlier is None or earlier <= 0:
        return None
    return (recent / earlier - 1.0) * 100.0


# --------------------------------------------------------------------------- #
# pillars
# --------------------------------------------------------------------------- #
def _trend_factors(
    daily: pd.DataFrame,
    weekly: pd.DataFrame,
    d_ema: dict[int, pd.Series],
    w_ema: dict[int, pd.Series],
    w_sma30: pd.Series,
    d_pos: int,
    w_pos: int,
) -> list[Factor]:
    close = _at(daily["close"], d_pos)
    ema20 = _at(d_ema[20], d_pos)
    ema50 = _at(d_ema[50], d_pos)
    ema200 = _at(d_ema[200], d_pos)
    factors: list[Factor] = []

    # 1. Price against the fast average — the immediate short-term posture.
    if close is not None and ema20 is not None and ema20 > 0:
        gap = (close / ema20 - 1.0) * 100.0
        points = _tier(gap, ((2.0, 4.0), (0.0, 3.0), (-2.0, 2.0), (-5.0, 1.0)))
        posture = (
            "Price is holding above its fast average."
            if gap > 0
            else "Price has slipped below its fast average."
        )
        note = f"Close is {gap:+.2f}% against EMA 20. {posture}"
        factors.append(
            _factor(
                "price_vs_ema20",
                "Close vs EMA 20",
                "TREND",
                value=gap,
                display=_signed_pct(gap),
                unit="%",
                points=points,
                max_points=4.0,
                note=note,
            )
        )
    else:
        factors.append(
            _factor(
                "price_vs_ema20",
                "Close vs EMA 20",
                "TREND",
                value=None,
                display="—",
                unit="%",
                points=0.0,
                max_points=4.0,
                note="Not enough history for EMA 20.",
            )
        )

    # 2. The full daily stack. Ordered averages are the textbook definition of
    #    an uptrend, and partial credit distinguishes "above 200 only" from it.
    if None not in (close, ema20, ema50, ema200):
        assert close is not None and ema20 is not None and ema50 is not None and ema200 is not None
        if close > ema20 > ema50 > ema200:
            points, note = 6.0, "Full stack: close > EMA 20 > EMA 50 > EMA 200."
        elif close > ema50 > ema200:
            points, note = 4.0, "Close > EMA 50 > EMA 200, but EMA 20 is out of order."
        elif close > ema200:
            points, note = 2.0, "Above EMA 200 only; the faster averages are not aligned."
        else:
            points, note = 0.0, "Close is below EMA 200 — this is not a daily uptrend."
        stack_value = (close / ema200 - 1.0) * 100.0 if ema200 > 0 else None
        factors.append(
            _factor(
                "daily_ema_stack",
                "Daily EMA stack",
                "TREND",
                value=stack_value,
                display=_signed_pct(stack_value),
                unit="%",
                points=points,
                max_points=6.0,
                note=note,
            )
        )
    else:
        factors.append(
            _factor(
                "daily_ema_stack",
                "Daily EMA stack",
                "TREND",
                value=None,
                display="—",
                unit="%",
                points=0.0,
                max_points=6.0,
                note="Fewer than 200 daily bars, so EMA 200 has no value yet.",
            )
        )

    # 3. Slope of the slow average over a month — direction, not just position.
    slope = None
    prior = _at(d_ema[200], d_pos - 21)
    if ema200 is not None and prior is not None and prior > 0:
        slope = (ema200 / prior - 1.0) * 100.0
    if slope is not None:
        points = _tier(slope, ((3.0, 4.0), (1.0, 3.0), (0.0, 2.0), (-2.0, 1.0)))
        factors.append(
            _factor(
                "ema200_slope",
                "EMA 200 slope (21 bars)",
                "TREND",
                value=slope,
                display=_signed_pct(slope),
                unit="%",
                points=points,
                max_points=4.0,
                note=(
                    f"EMA 200 has moved {slope:+.2f}% over the last 21 sessions — "
                    f"the long-term trend is {'rising' if slope > 0 else 'flat or falling'}."
                ),
            )
        )
    else:
        factors.append(
            _factor(
                "ema200_slope",
                "EMA 200 slope (21 bars)",
                "TREND",
                value=None,
                display="—",
                unit="%",
                points=0.0,
                max_points=4.0,
                note="Not enough history to measure the EMA 200 slope.",
            )
        )

    # 4. The weekly stack. A daily uptrend inside a weekly downtrend is the
    #    single most common way a swing entry goes wrong, so it is scored
    #    separately rather than folded into the daily reading.
    w_close = _at(weekly["close"], w_pos)
    w20 = _at(w_ema[20], w_pos)
    w50 = _at(w_ema[50], w_pos)
    if None not in (w_close, w20, w50):
        assert w_close is not None and w20 is not None and w50 is not None
        if w_close > w20 > w50:
            points, note = 5.0, "Weekly close > EMA 20 > EMA 50 — the higher timeframe agrees."
        elif w_close > w50:
            points, note = 3.0, "Weekly close is above EMA 50 but the weekly EMAs are crossed."
        elif w_close > w20:
            points, note = 2.0, "Weekly close is above EMA 20 only."
        else:
            points, note = 0.0, "Weekly close is below both weekly EMAs."
        value = (w_close / w50 - 1.0) * 100.0 if w50 > 0 else None
        factors.append(
            _factor(
                "weekly_ema_stack",
                "Weekly EMA stack",
                "TREND",
                value=value,
                display=_signed_pct(value),
                unit="%",
                points=points,
                max_points=5.0,
                note=note,
            )
        )
    else:
        factors.append(
            _factor(
                "weekly_ema_stack",
                "Weekly EMA stack",
                "TREND",
                value=None,
                display="—",
                unit="%",
                points=0.0,
                max_points=5.0,
                note="Fewer than 50 weekly bars, so the weekly EMA 50 has no value yet.",
            )
        )

    # 5. Weinstein Stage 2 proxy: above a rising 30-week average.
    sma30 = _at(w_sma30, w_pos)
    sma30_prior = _at(w_sma30, w_pos - 4)
    if w_close is not None and sma30 is not None and sma30 > 0:
        rising = sma30_prior is not None and sma30 > sma30_prior
        above = w_close > sma30
        if above and rising:
            points, note = 3.0, "Above a rising 30-week average — a Stage 2 advance."
        elif above:
            points, note = 2.0, "Above the 30-week average, but that average is not rising."
        elif rising:
            points, note = 1.0, "The 30-week average is rising but price has dropped below it."
        else:
            points, note = 0.0, "Below a flat or falling 30-week average — not Stage 2."
        value = (w_close / sma30 - 1.0) * 100.0
        factors.append(
            _factor(
                "weekly_stage2",
                "Weekly Stage 2 (SMA 30)",
                "TREND",
                value=value,
                display=_signed_pct(value),
                unit="%",
                points=points,
                max_points=3.0,
                note=note,
            )
        )
    else:
        factors.append(
            _factor(
                "weekly_stage2",
                "Weekly Stage 2 (SMA 30)",
                "TREND",
                value=None,
                display="—",
                unit="%",
                points=0.0,
                max_points=3.0,
                note="Fewer than 30 weekly bars, so the Stage 2 average has no value yet.",
            )
        )

    return factors


def _momentum_factors(
    daily: pd.DataFrame,
    d_rsi: pd.Series,
    w_rsi: pd.Series,
    d_pos: int,
    w_pos: int,
) -> list[Factor]:
    factors: list[Factor] = []

    # RSI is scored as a *band*, not "higher is better". Above 72 the move is
    # extended and the next buyer is late, which is why the curve turns back
    # down rather than continuing to reward strength.
    rsi = _at(d_rsi, d_pos)
    if rsi is not None:
        if 55.0 <= rsi <= 68.0:
            points, note = 5.0, f"RSI 14 is {rsi:.1f} — inside the healthy 55-68 swing band."
        elif 50.0 <= rsi < 55.0 or 68.0 < rsi <= 72.0:
            points, note = 4.0, f"RSI 14 is {rsi:.1f} — just outside the ideal band."
        elif 45.0 <= rsi < 50.0:
            points, note = 3.0, f"RSI 14 is {rsi:.1f} — momentum has not turned up yet."
        elif 72.0 < rsi <= 80.0:
            points, note = 2.0, f"RSI 14 is {rsi:.1f} — overbought, so entry risk is higher."
        elif rsi > 80.0:
            points, note = 1.0, f"RSI 14 is {rsi:.1f} — deeply overbought."
        else:
            points, note = 1.0 if rsi >= 40.0 else 0.0, f"RSI 14 is {rsi:.1f} — momentum is weak."
        factors.append(
            _factor(
                "rsi14_daily",
                "Daily RSI 14",
                "MOMENTUM",
                value=rsi,
                display=f"{rsi:.1f}",
                unit="",
                points=points,
                max_points=5.0,
                note=note,
            )
        )
    else:
        factors.append(
            _factor(
                "rsi14_daily",
                "Daily RSI 14",
                "MOMENTUM",
                value=None,
                display="—",
                unit="",
                points=0.0,
                max_points=5.0,
                note="Not enough history for a 14-bar RSI.",
            )
        )

    w_value = _at(w_rsi, w_pos)
    if w_value is not None:
        points = _tier(w_value, ((55.0, 3.0), (50.0, 2.0), (45.0, 1.0)))
        factors.append(
            _factor(
                "rsi14_weekly",
                "Weekly RSI 14",
                "MOMENTUM",
                value=w_value,
                display=f"{w_value:.1f}",
                unit="",
                points=points,
                max_points=3.0,
                note=(
                    f"Weekly RSI is {w_value:.1f}; the higher timeframe momentum is "
                    f"{'positive' if w_value >= 50 else 'negative'}."
                ),
            )
        )
    else:
        factors.append(
            _factor(
                "rsi14_weekly",
                "Weekly RSI 14",
                "MOMENTUM",
                value=None,
                display="—",
                unit="",
                points=0.0,
                max_points=3.0,
                note="Not enough weekly history for a 14-week RSI.",
            )
        )

    roc = _return_pct(daily["close"], d_pos, int(CONFIG["momentumRocBars"]))
    if roc is not None:
        points = _tier(roc, ((10.0, 4.0), (5.0, 3.0), (0.0, 2.0), (-5.0, 1.0)))
        factors.append(
            _factor(
                "return_21d",
                "21-session return",
                "MOMENTUM",
                value=roc,
                display=_signed_pct(roc),
                unit="%",
                points=points,
                max_points=4.0,
                note=f"Price has moved {roc:+.2f}% over the last month of sessions.",
            )
        )
    else:
        factors.append(
            _factor(
                "return_21d",
                "21-session return",
                "MOMENTUM",
                value=None,
                display="—",
                unit="%",
                points=0.0,
                max_points=4.0,
                note="Fewer than 21 sessions of history.",
            )
        )

    higher_lows = _higher_lows_pct(daily, d_pos)
    if higher_lows is not None:
        points = _tier(higher_lows, ((2.0, 3.0), (0.0, 2.0), (-2.0, 1.0)))
        factors.append(
            _factor(
                "higher_lows",
                "Swing-low structure",
                "MOMENTUM",
                value=higher_lows,
                display=_signed_pct(higher_lows),
                unit="%",
                points=points,
                max_points=3.0,
                note=(
                    f"The last 10 sessions bottomed {higher_lows:+.2f}% against the 10 "
                    f"before them — lows are "
                    f"{'stepping up' if higher_lows > 0 else 'stepping down'}."
                ),
            )
        )
    else:
        factors.append(
            _factor(
                "higher_lows",
                "Swing-low structure",
                "MOMENTUM",
                value=None,
                display="—",
                unit="%",
                points=0.0,
                max_points=3.0,
                note="Fewer than 20 sessions of history.",
            )
        )

    return factors


def _relative_strength_factors(
    daily: pd.DataFrame,
    benchmark: pd.Series,
    d_pos: int,
) -> list[Factor]:
    closes = daily["close"]
    factors: list[Factor] = []

    # 1. The scanner's own alpha window, so the number agrees with a purple-setup match.
    bars = int(CONFIG["comparisonBars"])
    stock_return = _return_pct(closes, d_pos, bars)
    bench_return = _return_pct(benchmark, d_pos, bars)
    alpha = (
        stock_return - bench_return
        if stock_return is not None and bench_return is not None
        else None
    )
    if alpha is not None:
        points = _tier(alpha, ((25.0, 8.0), (15.0, 7.0), (5.0, 6.0), (0.0, 4.0), (-10.0, 2.0)))
        factors.append(
            _factor(
                "alpha_248",
                "Alpha vs Nifty 50 (248 bars)",
                "RELATIVE_STRENGTH",
                value=alpha,
                display=_signed_pct(alpha),
                unit="%",
                points=points,
                max_points=8.0,
                note=(
                    f"Up {stock_return:+.1f}% against Nifty 50's {bench_return:+.1f}% over 248 "
                    f"sessions — {'out' if alpha > 0 else 'under'}performing by {abs(alpha):.1f}%."
                ),
            )
        )
    else:
        factors.append(
            _factor(
                "alpha_248",
                "Alpha vs Nifty 50 (248 bars)",
                "RELATIVE_STRENGTH",
                value=None,
                display="—",
                unit="%",
                points=0.0,
                max_points=8.0,
                note="Fewer than 248 sessions, or no aligned Nifty 50 close on the anchor date.",
            )
        )

    # 2. A quarter-length window catches leadership that has only just started.
    medium = int(CONFIG["mediumTermRsBars"])
    stock_63 = _return_pct(closes, d_pos, medium)
    bench_63 = _return_pct(benchmark, d_pos, medium)
    rs63 = stock_63 - bench_63 if stock_63 is not None and bench_63 is not None else None
    if rs63 is not None:
        points = _tier(rs63, ((12.0, 6.0), (6.0, 5.0), (2.0, 4.0), (0.0, 3.0), (-5.0, 1.0)))
        factors.append(
            _factor(
                "relative_strength_63",
                "Relative strength (63 bars)",
                "RELATIVE_STRENGTH",
                value=rs63,
                display=_signed_pct(rs63),
                unit="%",
                points=points,
                max_points=6.0,
                note=(
                    f"Over the last quarter it has beaten Nifty 50 by {rs63:+.1f}%."
                    if rs63 > 0
                    else f"Over the last quarter it has lagged Nifty 50 by {abs(rs63):.1f}%."
                ),
            )
        )
    else:
        factors.append(
            _factor(
                "relative_strength_63",
                "Relative strength (63 bars)",
                "RELATIVE_STRENGTH",
                value=None,
                display="—",
                unit="%",
                points=0.0,
                max_points=6.0,
                note="Fewer than 63 sessions, or no aligned Nifty 50 close.",
            )
        )

    # 3. Where the RS line sits against its own year. A leader makes new RS
    #    highs before it makes new price highs, which is the whole point.
    year = int(CONFIG["yearBars"])
    from_high = None
    if d_pos >= year - 1:
        rs_line = (closes / benchmark).iloc[d_pos - year + 1 : d_pos + 1]
        rs_now = _finite(rs_line.iloc[-1])
        rs_peak = _finite(rs_line.max())
        if rs_now is not None and rs_peak is not None and rs_peak > 0:
            from_high = (rs_now / rs_peak - 1.0) * 100.0
    if from_high is not None:
        points = _tier(from_high, ((-2.0, 4.0), (-5.0, 3.0), (-10.0, 2.0), (-20.0, 1.0)))
        factors.append(
            _factor(
                "rs_line_from_high",
                "RS line vs its 1-year high",
                "RELATIVE_STRENGTH",
                value=from_high,
                display=_signed_pct(from_high),
                unit="%",
                points=points,
                max_points=4.0,
                note=(
                    f"The relative-strength line is {abs(from_high):.1f}% below its own one-year "
                    f"high — leadership is {'intact' if from_high > -5 else 'fading'}."
                ),
            )
        )
    else:
        factors.append(
            _factor(
                "rs_line_from_high",
                "RS line vs its 1-year high",
                "RELATIVE_STRENGTH",
                value=None,
                display="—",
                unit="%",
                points=0.0,
                max_points=4.0,
                note="Fewer than 252 sessions of aligned benchmark data.",
            )
        )

    return factors


def _volume_factors(daily: pd.DataFrame, d_pos: int) -> list[Factor]:
    factors: list[Factor] = []
    bars = int(CONFIG["volumeAverageBars"])

    average_volume = None
    ratio = None
    if d_pos >= bars:
        average_volume = _finite(daily["volume"].iloc[d_pos - bars : d_pos].mean())
        latest = _at(daily["volume"], d_pos)
        if average_volume is not None and average_volume > 0 and latest is not None:
            ratio = latest / average_volume
    if ratio is not None:
        points = _tier(ratio, ((1.5, 5.0), (1.2, 4.0), (1.0, 3.0), (0.8, 2.0)), floor=1.0)
        factors.append(
            _factor(
                "volume_ratio",
                "Latest volume vs 20-bar average",
                "VOLUME",
                value=ratio,
                display=_multiple(ratio),
                unit="x",
                points=points,
                max_points=5.0,
                note=(
                    f"The latest session traded {ratio:.2f}x its prior 20-session average — "
                    f"{'expansion' if ratio >= 1.2 else 'no meaningful expansion'}."
                ),
            )
        )
    else:
        factors.append(
            _factor(
                "volume_ratio",
                "Latest volume vs 20-bar average",
                "VOLUME",
                value=None,
                display="—",
                unit="x",
                points=0.0,
                max_points=5.0,
                note="Fewer than 20 prior sessions, or no volume recorded.",
            )
        )

    ud = _up_down_volume_ratio(daily, d_pos, int(CONFIG["upDownVolumeBars"]))
    if ud is not None:
        points = _tier(ud, ((1.5, 4.0), (1.2, 3.0), (1.0, 2.0)), floor=1.0)
        factors.append(
            _factor(
                "up_down_volume",
                "Up/down volume (50 bars)",
                "VOLUME",
                value=ud,
                display=_multiple(ud),
                unit="x",
                points=points,
                max_points=4.0,
                note=(
                    f"{ud:.2f}x as much volume traded on up closes as on down closes over 50 "
                    f"sessions — {'accumulation' if ud >= 1.2 else 'no clear accumulation'}."
                ),
            )
        )
    else:
        factors.append(
            _factor(
                "up_down_volume",
                "Up/down volume (50 bars)",
                "VOLUME",
                value=None,
                display="—",
                unit="x",
                points=0.0,
                max_points=4.0,
                note="Fewer than 50 sessions of volume history.",
            )
        )

    cmf = _chaikin_money_flow(daily, d_pos, int(CONFIG["chaikinLength"]))
    if cmf is not None:
        points = _tier(cmf, ((0.10, 3.0), (0.0, 2.0), (-0.05, 1.0)))
        factors.append(
            _factor(
                "chaikin_money_flow",
                "Chaikin money flow (21)",
                "VOLUME",
                value=cmf,
                display=f"{cmf:+.3f}",
                unit="",
                points=points,
                max_points=3.0,
                note=(
                    f"Money flow is {cmf:+.3f} — closes are landing in the "
                    f"{'upper' if cmf > 0 else 'lower'} half of their ranges on volume."
                ),
            )
        )
    else:
        factors.append(
            _factor(
                "chaikin_money_flow",
                "Chaikin money flow (21)",
                "VOLUME",
                value=None,
                display="—",
                unit="",
                points=0.0,
                max_points=3.0,
                note="Fewer than 21 sessions of volume history.",
            )
        )

    turnover = None
    if d_pos >= bars:
        window = daily.iloc[d_pos - bars : d_pos]
        turnover = _finite((window["volume"] * window["close"]).mean())
    minimum = float(CONFIG["minimumAverageTurnoverInr"])
    if turnover is not None:
        points = _tier(turnover, ((minimum * 5, 3.0), (minimum * 2, 2.0), (minimum, 1.0)))
        factors.append(
            _factor(
                "average_turnover",
                "Average daily turnover (20 bars)",
                "VOLUME",
                value=turnover,
                display=_rupees(turnover),
                unit="₹",
                points=points,
                max_points=3.0,
                note=(
                    f"{_rupees(turnover)} traded per session on average — "
                    + (
                        "liquid enough to size a position."
                        if turnover >= minimum
                        else "thin, so slippage and exits are a real risk."
                    )
                ),
            )
        )
    else:
        factors.append(
            _factor(
                "average_turnover",
                "Average daily turnover (20 bars)",
                "VOLUME",
                value=None,
                display="—",
                unit="₹",
                points=0.0,
                max_points=3.0,
                note="Fewer than 20 prior sessions of volume.",
            )
        )

    return factors


def _volatility_factors(
    daily: pd.DataFrame,
    d_atr: pd.Series,
    d_ema20: pd.Series,
    bb_width: pd.Series,
    d_pos: int,
    risk_reward: float | None,
) -> list[Factor]:
    factors: list[Factor] = []
    close = _at(daily["close"], d_pos)

    # 1. Volatility contraction — the VCP proxy the confluence scan also uses.
    contraction_bars = int(CONFIG["atrContractionBars"])
    atr_now = _at(d_atr, d_pos)
    atr_then = _at(d_atr, d_pos - contraction_bars)
    ratio = atr_now / atr_then if atr_now is not None and _positive(atr_then) else None
    if ratio is not None:
        points = _tier_low(ratio, ((0.70, 4.0), (0.85, 3.0), (1.00, 2.0), (1.20, 1.0)))
        factors.append(
            _factor(
                "atr_contraction",
                "ATR contraction (20 bars)",
                "VOLATILITY",
                value=ratio,
                display=_multiple(ratio),
                unit="x",
                points=points,
                max_points=4.0,
                note=(
                    f"ATR is {ratio:.2f}x its level 20 sessions ago — range is "
                    f"{'contracting, which is what precedes a move' if ratio < 1 else 'expanding'}."
                ),
            )
        )
    else:
        factors.append(
            _factor(
                "atr_contraction",
                "ATR contraction (20 bars)",
                "VOLATILITY",
                value=None,
                display="—",
                unit="x",
                points=0.0,
                max_points=4.0,
                note="Not enough history to compare ATR across 20 sessions.",
            )
        )

    # 2. Where today's Bollinger width sits inside its own year — a squeeze
    #    measured against the stock's own habits, not an absolute number.
    year = int(CONFIG["yearBars"])
    percentile = None
    if d_pos >= year - 1:
        window = bb_width.iloc[d_pos - year + 1 : d_pos + 1].dropna()
        current = _at(bb_width, d_pos)
        if current is not None and len(window) >= 20:
            percentile = float((window <= current).mean() * 100.0)
    if percentile is not None:
        points = _tier_low(percentile, ((20.0, 3.0), (40.0, 2.0), (60.0, 1.0)))
        factors.append(
            _factor(
                "bollinger_squeeze",
                "Bollinger width percentile",
                "VOLATILITY",
                value=percentile,
                display=f"{percentile:.0f}th",
                unit="percentile",
                points=points,
                max_points=3.0,
                note=(
                    f"Band width sits at the {percentile:.0f}th percentile of its own year — "
                    f"{'a genuine squeeze' if percentile <= 40 else 'no squeeze'}."
                ),
            )
        )
    else:
        factors.append(
            _factor(
                "bollinger_squeeze",
                "Bollinger width percentile",
                "VOLATILITY",
                value=None,
                display="—",
                unit="percentile",
                points=0.0,
                max_points=3.0,
                note="Fewer than 252 sessions, so there is no distribution to rank against.",
            )
        )

    # 3. Extension. Scored *downwards*: being far above EMA 20 is strength that
    #    has already been paid for, and it is where a swing entry gets punished.
    ema20 = _at(d_ema20, d_pos)
    extension = (close / ema20 - 1.0) * 100.0 if close is not None and _positive(ema20) else None
    if extension is not None:
        points = _tier_low(extension, ((3.0, 4.0), (6.0, 3.0), (10.0, 2.0), (15.0, 1.0)))
        factors.append(
            _factor(
                "extension_from_ema20",
                "Extension above EMA 20",
                "VOLATILITY",
                value=extension,
                display=_signed_pct(extension),
                unit="%",
                points=points,
                max_points=4.0,
                note=(
                    f"Price sits {extension:+.2f}% from EMA 20 — "
                    + (
                        "a controlled distance."
                        if extension <= 6
                        else "extended, so a pullback is the likelier next move."
                    )
                ),
            )
        )
    else:
        factors.append(
            _factor(
                "extension_from_ema20",
                "Extension above EMA 20",
                "VOLATILITY",
                value=None,
                display="—",
                unit="%",
                points=0.0,
                max_points=4.0,
                note="Not enough history for EMA 20.",
            )
        )

    # 4. Proximity to the trigger. Already through it scores full marks; a long
    #    way under it means there is nothing to act on yet.
    resistance_bars = int(CONFIG["resistanceBars"])
    distance = None
    if d_pos >= resistance_bars and close is not None:
        resistance = _finite(daily["high"].iloc[d_pos - resistance_bars : d_pos].max())
        if resistance is not None and resistance > 0:
            distance = (resistance / close - 1.0) * 100.0
    if distance is not None:
        if distance <= 0:
            points = 4.0
            note = (
                f"Already {abs(distance):.2f}% above its 20-session high — "
                "the breakout has happened."
            )
        else:
            points = _tier_low(distance, ((2.0, 4.0), (5.0, 3.0), (10.0, 2.0), (20.0, 1.0)))
            note = f"{distance:.2f}% below its 20-session high — the trigger is still overhead."
        factors.append(
            _factor(
                "distance_to_resistance",
                "Distance to 20-session high",
                "VOLATILITY",
                value=distance,
                display=_signed_pct(distance),
                unit="%",
                points=points,
                max_points=4.0,
                note=note,
            )
        )
    else:
        factors.append(
            _factor(
                "distance_to_resistance",
                "Distance to 20-session high",
                "VOLATILITY",
                value=None,
                display="—",
                unit="%",
                points=0.0,
                max_points=4.0,
                note="Fewer than 20 prior sessions.",
            )
        )

    # 5. What the structural stop actually buys. A setup can be textbook and
    #    still be a poor trade if the only sane stop is further away than the
    #    first target is above — that is a property of the setup, so it is
    #    scored here rather than left to the plan alone.
    if risk_reward is not None:
        points = _tier(risk_reward, ((2.5, 4.0), (2.0, 3.0), (1.5, 2.0), (1.0, 1.0)))
        factors.append(
            _factor(
                "planned_risk_reward",
                "Planned risk / reward",
                "VOLATILITY",
                value=risk_reward,
                display=f"1:{risk_reward:.2f}",
                unit="R",
                points=points,
                max_points=4.0,
                note=(
                    f"The first target sits {risk_reward:.2f}x the structural risk away — "
                    + (
                        "worth the stop."
                        if risk_reward >= 1.5
                        else "less than the stop risks, so the maths is against this entry."
                    )
                ),
            )
        )
    else:
        factors.append(
            _factor(
                "planned_risk_reward",
                "Planned risk / reward",
                "VOLATILITY",
                value=None,
                display="—",
                unit="R",
                points=0.0,
                max_points=4.0,
                note="No workable structural stop, so there is no risk to measure reward against.",
            )
        )

    return factors


def _fundamental_factors(inputs: FundamentalInputs) -> list[Factor]:
    """Five gates from the Minervini and J-Law playbooks, scored rather than vetoed."""
    factors: list[Factor] = []

    revenue = inputs.revenue_growth_pct
    period = f" ({inputs.revenue_period})" if inputs.revenue_period else ""
    if revenue is not None:
        points = _tier(revenue, ((20.0, 4.0), (10.0, 3.0), (0.0, 2.0), (-10.0, 1.0)))
        factors.append(
            _factor(
                "revenue_growth",
                "Revenue growth",
                "FUNDAMENTALS",
                value=revenue,
                display=_signed_pct(revenue),
                unit="%",
                points=points,
                max_points=4.0,
                note=f"Revenue changed {revenue:+.2f}% in the latest reported period{period}.",
            )
        )
    else:
        factors.append(
            _factor(
                "revenue_growth",
                "Revenue growth",
                "FUNDAMENTALS",
                value=None,
                display="—",
                unit="%",
                points=0.0,
                max_points=4.0,
                note="Upstox published no revenue history for this ISIN.",
            )
        )

    profit = inputs.net_profit_growth_pct
    period = f" ({inputs.net_profit_period})" if inputs.net_profit_period else ""
    if profit is not None:
        points = _tier(profit, ((20.0, 4.0), (10.0, 3.0), (0.0, 2.0), (-10.0, 1.0)))
        factors.append(
            _factor(
                "net_profit_growth",
                "Net-profit growth",
                "FUNDAMENTALS",
                value=profit,
                display=_signed_pct(profit),
                unit="%",
                points=points,
                max_points=4.0,
                note=f"Net profit changed {profit:+.2f}% in the latest reported period{period}.",
            )
        )
    else:
        factors.append(
            _factor(
                "net_profit_growth",
                "Net-profit growth",
                "FUNDAMENTALS",
                value=None,
                display="—",
                unit="%",
                points=0.0,
                max_points=4.0,
                note="Upstox published no net-profit history for this ISIN.",
            )
        )

    current = inputs.institutional_holding_pct
    previous = inputs.previous_institutional_holding_pct
    if current is not None and previous is not None:
        change = current - previous
        points = _tier(change, ((1.0, 3.0), (0.0, 2.5), (-0.5, 1.0)))
        factors.append(
            _factor(
                "institutional_holding",
                "Institutional ownership trend",
                "FUNDAMENTALS",
                value=change,
                display=_signed_pct(change),
                unit="%",
                points=points,
                max_points=3.0,
                note=(
                    f"FII, DII and mutual funds hold {current:.2f}% versus {previous:.2f}% the "
                    f"period before — institutions are {'adding' if change > 0 else 'trimming'}."
                ),
            )
        )
    else:
        factors.append(
            _factor(
                "institutional_holding",
                "Institutional ownership trend",
                "FUNDAMENTALS",
                value=None,
                display="—",
                unit="%",
                points=0.0,
                max_points=3.0,
                note="Upstox did not publish two comparable shareholding periods.",
            )
        )

    for key, label, company, sector in (
        ("roe", "ROE vs sector", inputs.roe_pct, inputs.sector_roe_pct),
        ("roce", "ROCE vs sector", inputs.roce_pct, inputs.sector_roce_pct),
    ):
        if company is not None and sector is not None:
            gap = company - sector
            points = _tier(gap, ((5.0, 2.0), (0.0, 1.5), (-5.0, 0.5)))
            factors.append(
                _factor(
                    key,
                    label,
                    "FUNDAMENTALS",
                    value=gap,
                    display=_signed_pct(gap),
                    unit="%",
                    points=points,
                    max_points=2.0,
                    note=(
                        f"{label.split(' ')[0]} is {company:.2f}% against a sector {sector:.2f}% — "
                        f"{'ahead of' if gap >= 0 else 'behind'} its peers."
                    ),
                )
            )
        else:
            factors.append(
                _factor(
                    key,
                    label,
                    "FUNDAMENTALS",
                    value=None,
                    display="—",
                    unit="%",
                    points=0.0,
                    max_points=2.0,
                    note=f"Upstox did not publish {label.split(' ')[0]} for this ISIN.",
                )
            )

    return factors


def _build_pillar(key: str, factors: Sequence[Factor]) -> Pillar:
    """Roll factors up, dropping unavailable ones from the denominator."""
    points = sum(factor.points for factor in factors)
    max_points = sum(factor.max_points for factor in factors)
    available_points = sum(factor.max_points for factor in factors if factor.available)
    return Pillar(
        key=key,
        label=PILLAR_LABELS[key],
        description=PILLAR_DESCRIPTIONS[key],
        points=round(points, 2),
        max_points=round(max_points, 2),
        available_points=round(available_points, 2),
        score=round(100.0 * points / available_points, 1) if available_points > 0 else 0.0,
        available=available_points > 0,
        factors=tuple(factors),
    )


def _rescale(pillars: Sequence[Pillar]) -> tuple[Pillar, ...]:
    """Scale factor points to pillar weights without inflating missing coverage."""
    rescaled: list[Pillar] = []
    for pillar in pillars:
        weight = float(PILLAR_WEIGHTS[pillar.key])
        share = pillar.points / pillar.max_points if pillar.max_points > 0 else 0.0
        coverage = pillar.available_points / pillar.max_points if pillar.max_points > 0 else 0.0
        rescaled.append(
            Pillar(
                key=pillar.key,
                label=pillar.label,
                description=pillar.description,
                points=round(weight * share, 2),
                max_points=weight,
                available_points=round(weight * coverage, 2),
                score=pillar.score,
                available=pillar.available,
                factors=pillar.factors,
            )
        )
    return tuple(rescaled)


# --------------------------------------------------------------------------- #
# plan, flags and narrative
# --------------------------------------------------------------------------- #
def _trade_plan(daily: pd.DataFrame, d_atr: pd.Series, d_pos: int) -> TradePlan:
    """Entry at the latest close, stop under the recent structural low.

    Identical arithmetic to :mod:`app.scans.confluence` — a ten-bar pivot low
    less a tenth of an ATR, a 2R first target capped at prior resistance, and a
    3R stretch target. It is reported even when it fails its own sanity checks,
    because "the stop would have to sit 14% away" is itself the answer.
    """
    entry = _at(daily["close"], d_pos)
    atr = _at(d_atr, d_pos)
    pivot_bars = int(CONFIG["stopPivotBars"])
    start = max(0, d_pos - pivot_bars + 1)
    structural_low = _finite(daily["low"].iloc[start : d_pos + 1].min())
    atr_pct = (atr / entry * 100.0) if atr is not None and _positive(entry) else None

    if entry is None or structural_low is None or atr is None:
        return TradePlan(
            entry=entry,
            entry_semantics=str(CONFIG["entrySemantics"]),
            stop_loss=None,
            risk=None,
            risk_pct=None,
            target1=None,
            target2=None,
            risk_reward=None,
            target1_pct=None,
            target2_pct=None,
            atr14=atr,
            atr_pct=atr_pct,
            resistance_cap_applied=False,
            viable=False,
            note="Not enough history to place a stop under a structural low.",
        )

    stop_loss = structural_low - 0.1 * atr
    risk = entry - stop_loss
    if risk <= 0 or stop_loss <= 0:
        return TradePlan(
            entry=entry,
            entry_semantics=str(CONFIG["entrySemantics"]),
            stop_loss=stop_loss,
            risk=risk,
            risk_pct=None,
            target1=None,
            target2=None,
            risk_reward=None,
            target1_pct=None,
            target2_pct=None,
            atr14=atr,
            atr_pct=atr_pct,
            resistance_cap_applied=False,
            viable=False,
            note=("A valid long stop must be positive and below the planned entry."),
        )

    risk_pct = risk / entry * 100.0
    target_bars = int(CONFIG["targetResistanceBars"])
    uncapped = entry + float(CONFIG["targetRiskMultiple"]) * risk
    prior_resistance = _finite(daily["high"].iloc[max(0, d_pos - target_bars) : d_pos].max())
    capped = prior_resistance is not None and entry < prior_resistance < uncapped
    target1 = prior_resistance if capped and prior_resistance is not None else uncapped
    target2 = entry + float(CONFIG["stretchRiskMultiple"]) * risk

    return TradePlan(
        entry=entry,
        entry_semantics=str(CONFIG["entrySemantics"]),
        stop_loss=stop_loss,
        risk=risk,
        risk_pct=risk_pct,
        target1=target1,
        target2=target2,
        risk_reward=(target1 - entry) / risk,
        target1_pct=(target1 / entry - 1.0) * 100.0,
        target2_pct=(target2 / entry - 1.0) * 100.0,
        atr14=atr,
        atr_pct=atr_pct,
        resistance_cap_applied=capped,
        note=(
            "The structural stop exceeds the maximum risk distance."
            if risk_pct > float(CONFIG["maximumStopPct"])
            else "Prior resistance leaves less than the minimum required risk/reward."
            if (target1 - entry) / risk < float(CONFIG["minimumRiskReward"])
            else "The 2R target sits above prior resistance, so the first target is pulled back "
            "to that resistance level instead."
            if capped
            else "Stop is a tenth of an ATR under the 10-session low; first target is 2R."
        ),
        viable=(
            risk_pct <= float(CONFIG["maximumStopPct"])
            and (target1 - entry) / risk >= float(CONFIG["minimumRiskReward"])
        ),
    )


def _flags(stats: KeyStats, plan: TradePlan, quality: DataQuality) -> tuple[RiskFlag, ...]:
    """Everything true about this symbol that argues against acting on the score."""
    flags: list[RiskFlag] = []

    def add(code: str, label: str, detail: str, severity: str) -> None:
        flags.append(RiskFlag(code=code, label=label, detail=detail, severity=severity))

    if stats.close is not None and stats.ema200 is not None and stats.close < stats.ema200:
        add(
            "below_ema200",
            "Below EMA 200",
            "The close is under its 200-session average, so this is a counter-trend idea "
            "however good the shorter-term reading looks.",
            "high",
        )
    if stats.extension_from_ema20_pct is not None and stats.extension_from_ema20_pct > float(
        CONFIG["maximumExtensionPct"]
    ):
        add(
            "overextended",
            "Extended from EMA 20",
            f"Price is {stats.extension_from_ema20_pct:.1f}% above EMA 20. Entering here means "
            "buying a move that has already run.",
            "high",
        )
    if plan.risk_pct is not None and plan.risk_pct > float(CONFIG["maximumStopPct"]):
        add(
            "wide_stop",
            "Wide structural stop",
            f"A structural stop is {plan.risk_pct:.1f}% away, so position size has to shrink to "
            "keep the rupee risk sane.",
            "medium",
        )
    if not plan.viable:
        add("no_stop", "No workable stop", plan.note, "high")
    if stats.average_turnover20 is not None and stats.average_turnover20 < float(
        CONFIG["minimumAverageTurnoverInr"]
    ):
        add(
            "thin_liquidity",
            "Thin liquidity",
            f"Average turnover is only {_rupees(stats.average_turnover20)} a session. Getting out "
            "in a hurry will move the price against you.",
            "high",
        )
    if stats.rsi14 is not None and stats.rsi14 > 75.0:
        add(
            "overbought",
            "Overbought",
            f"RSI 14 is {stats.rsi14:.1f}. Momentum is real but late-entry risk is elevated.",
            "medium",
        )
    # Guarded on history: on 40 stored bars the "52-week" low is six weeks old,
    # and calling that a falling knife would be an invented warning.
    if (
        stats.from_52_week_low_pct is not None
        and stats.from_52_week_low_pct < 20.0
        and quality.daily_bars >= 200
    ):
        add(
            "near_52w_low",
            "Near its 52-week low",
            f"Only {stats.from_52_week_low_pct:.1f}% above the 52-week low. Swing setups in this "
            "region are usually falling knives.",
            "high",
        )
    if stats.atr_pct is not None and stats.atr_pct > 5.0:
        add(
            "high_volatility",
            "High daily volatility",
            f"ATR is {stats.atr_pct:.1f}% of price, so normal noise alone can hit a tight stop.",
            "medium",
        )
    if stats.volume_ratio is not None and stats.volume_ratio < 0.7:
        add(
            "weak_participation",
            "Weak participation",
            f"The latest session traded only {stats.volume_ratio:.2f}x its 20-session average.",
            "low",
        )
    if quality.daily_bars < int(CONFIG["yearBars"]):
        add(
            "short_history",
            "Short price history",
            f"Only {quality.daily_bars} daily bars are stored, so the year-long relative-strength "
            "factors could not be measured.",
            "medium",
        )
    if quality.weekly_bars < 50:
        add(
            "short_weekly_history",
            "Short weekly history",
            f"Only {quality.weekly_bars} weekly bars are stored, so the weekly trend factors are "
            "partly or wholly unmeasured.",
            "medium",
        )
    if not quality.benchmark_aligned:
        add(
            "no_benchmark",
            "No benchmark alignment",
            "Nifty 50 closes could not be aligned to this symbol's calendar, so every "
            "relative-strength factor is unmeasured.",
            "medium",
        )
    if not quality.fundamentals_available:
        add(
            "fundamentals_unavailable",
            "Fundamentals unavailable",
            quality.fundamentals_note
            or (
                "Upstox published no fundamentals for this instrument, so the score is "
                "technical only."
            ),
            "low",
        )
    if quality.daily_rows_dropped > 0:
        add(
            "data_rows_dropped",
            "Some stored bars were unusable",
            f"{quality.daily_rows_dropped} daily row(s) were duplicated or non-finite and were "
            "dropped before any calculation.",
            "low",
        )
    return tuple(flags)


def _verdict(score: int) -> tuple[str, str]:
    for threshold, code, label in VERDICT_BANDS:
        if score >= threshold:
            return code, label
    return "AVOID", "Poor"


def _narrative(
    symbol: str,
    score: int,
    verdict_label: str,
    pillars: Sequence[Pillar],
    plan: TradePlan,
    flags: Sequence[RiskFlag],
) -> tuple[str, str, tuple[str, ...], tuple[str, ...]]:
    """Headline, summary paragraph, strengths and weaknesses — all derived."""
    measured = [pillar for pillar in pillars if pillar.available]
    ranked = sorted(measured, key=lambda pillar: pillar.score, reverse=True)
    best = ranked[0] if ranked else None
    worst = ranked[-1] if len(ranked) > 1 else None

    all_factors = [factor for pillar in pillars for factor in pillar.factors if factor.available]
    strengths = tuple(
        factor.note
        for factor in sorted(all_factors, key=lambda item: item.ratio, reverse=True)
        if factor.ratio >= STRONG_RATIO
    )[:5]
    weaknesses = tuple(
        factor.note
        for factor in sorted(all_factors, key=lambda item: item.ratio)
        if factor.ratio <= WEAK_RATIO
    )[:5]

    headline = f"{symbol} scores {score}/100 — {verdict_label.lower()} swing evidence."

    parts = [headline]
    if best is not None:
        parts.append(f"Its strongest pillar is {best.label.lower()} at {best.score:.0f}/100.")
    if worst is not None and worst.key != (best.key if best else ""):
        parts.append(f"The weakest is {worst.label.lower()} at {worst.score:.0f}/100.")
    if plan.viable and plan.risk_reward is not None and plan.risk_pct is not None:
        parts.append(
            f"A structural stop sits {plan.risk_pct:.1f}% below the close for a "
            f"1:{plan.risk_reward:.2f} first target."
        )
    else:
        parts.append("The trade plan does not meet the stop and risk/reward requirements.")
    high = [flag for flag in flags if flag.severity == "high"]
    if high:
        parts.append(
            f"{len(high)} high-severity risk{'s' if len(high) > 1 else ''} "
            f"noted: {', '.join(flag.label.lower() for flag in high)}."
        )
    return headline, " ".join(parts), strengths, weaknesses


# --------------------------------------------------------------------------- #
# entry point
# --------------------------------------------------------------------------- #
def analyze(
    instrument_key: str,
    symbol: str,
    daily_candles: Sequence[Candle],
    weekly_candles: Sequence[Candle],
    benchmark_daily: Sequence[Candle],
    *,
    name: str = "",
    isin: str | None = None,
    fundamentals: FundamentalInputs | None = None,
) -> SwingScoreReport:
    """Score one symbol on every factor that its stored history supports.

    This never raises for thin or dirty data. A symbol with three daily bars
    and no weekly history comes back with a report in which almost everything
    is ``available = False``, a low ``available_points``, and flags saying so —
    which is a truthful answer, and the one the caller can act on.
    """
    inputs = fundamentals or FundamentalInputs()
    daily_rows, daily_dropped = _clean(daily_candles)
    weekly_rows, weekly_dropped = _clean(weekly_candles)

    latest_daily = daily_rows[-1].session_date if daily_rows else None
    latest_weekly = weekly_rows[-1].session_date if weekly_rows else None

    daily = _frame(daily_rows)
    weekly = _frame(weekly_rows)
    d_pos = len(daily) - 1
    w_pos = len(weekly) - 1

    benchmark = (
        _aligned_benchmark(benchmark_daily, daily.index)
        if len(daily) > 0
        else pd.Series(dtype="float64")
    )
    benchmark_aligned = bool(len(benchmark) > 0 and benchmark.notna().any())

    # Indicators. Every one of these is NaN-safe on short input, which is what
    # lets the factor builders decide availability by simply asking for a value.
    if len(daily) > 0:
        d_ema = {length: tradingview_ema(daily["close"], length) for length in (20, 50, 200)}
        d_rsi = relative_strength_index(daily["close"], int(CONFIG["rsiLength"]))
        d_atr = average_true_range(
            daily["high"], daily["low"], daily["close"], int(CONFIG["atrLength"])
        )
        period = int(CONFIG["bollingerPeriod"])
        basis = daily["close"].rolling(period).mean()
        deviation = _population_std(daily["close"], period)
        bb_width = (2.0 * float(CONFIG["bollingerStdDev"]) * deviation / basis) * 100.0
    else:
        empty = pd.Series(dtype="float64")
        d_ema = dict.fromkeys((20, 50, 200), empty)
        d_rsi = d_atr = bb_width = empty

    if len(weekly) > 0:
        w_ema = {length: tradingview_ema(weekly["close"], length) for length in (20, 50)}
        w_sma30 = weekly["close"].rolling(int(CONFIG["weeklyStageSma"])).mean()
        w_rsi = relative_strength_index(weekly["close"], int(CONFIG["rsiLength"]))
    else:
        empty = pd.Series(dtype="float64")
        w_ema = dict.fromkeys((20, 50), empty)
        w_sma30 = w_rsi = empty

    # The plan is built before the pillars because setup quality scores the
    # risk/reward the plan produces.
    plan = _trade_plan(daily, d_atr, d_pos)

    raw_pillars = [
        _build_pillar("TREND", _trend_factors(daily, weekly, d_ema, w_ema, w_sma30, d_pos, w_pos)),
        _build_pillar("MOMENTUM", _momentum_factors(daily, d_rsi, w_rsi, d_pos, w_pos)),
        _build_pillar("RELATIVE_STRENGTH", _relative_strength_factors(daily, benchmark, d_pos)),
        _build_pillar("VOLUME", _volume_factors(daily, d_pos)),
        _build_pillar(
            "VOLATILITY",
            _volatility_factors(daily, d_atr, d_ema[20], bb_width, d_pos, plan.risk_reward),
        ),
        _build_pillar("FUNDAMENTALS", _fundamental_factors(inputs)),
    ]
    pillars = _rescale(raw_pillars)

    earned = sum(pillar.points for pillar in pillars)
    available = sum(pillar.available_points for pillar in pillars)
    score = round(100.0 * earned / available) if available > 0 else 0
    score = max(0, min(100, score))
    verdict_code, verdict_label = _verdict(score)

    stats = _key_stats(
        daily,
        weekly,
        benchmark,
        d_ema,
        w_ema,
        w_sma30,
        d_rsi,
        w_rsi,
        d_atr,
        bb_width,
        d_pos,
        w_pos,
    )
    quality = DataQuality(
        daily_bars=len(daily_rows),
        weekly_bars=len(weekly_rows),
        daily_rows_dropped=daily_dropped,
        weekly_rows_dropped=weekly_dropped,
        latest_daily_date=latest_daily,
        latest_weekly_date=latest_weekly,
        benchmark_aligned=benchmark_aligned,
        fundamentals_available=inputs.any_available,
        fundamentals_note=inputs.unavailable_reason,
    )
    flags = _flags(stats, plan, quality)
    headline, summary, strengths, weaknesses = _narrative(
        symbol, score, verdict_label, pillars, plan, flags
    )

    return SwingScoreReport(
        instrument_key=instrument_key,
        symbol=symbol,
        name=name or symbol,
        isin=isin,
        as_of_date=latest_daily,
        score=score,
        earned_points=round(earned, 2),
        available_points=round(available, 2),
        verdict=verdict_code,
        verdict_label=verdict_label,
        headline=headline,
        summary=summary,
        pillars=pillars,
        trade_plan=plan,
        key_stats=stats,
        flags=flags,
        strengths=strengths,
        weaknesses=weaknesses,
        data_quality=quality,
        config=dict(CONFIG),
    )


def _key_stats(
    daily: pd.DataFrame,
    weekly: pd.DataFrame,
    benchmark: pd.Series,
    d_ema: dict[int, pd.Series],
    w_ema: dict[int, pd.Series],
    w_sma30: pd.Series,
    d_rsi: pd.Series,
    w_rsi: pd.Series,
    d_atr: pd.Series,
    bb_width: pd.Series,
    d_pos: int,
    w_pos: int,
) -> KeyStats:
    """Every measurement the report shows outside the scoring itself."""
    if d_pos < 0:
        return KeyStats()

    close = _at(daily["close"], d_pos)
    previous_close = _at(daily["close"], d_pos - 1)
    ema20 = _at(d_ema[20], d_pos)
    ema200 = _at(d_ema[200], d_pos)
    ema200_prior = _at(d_ema[200], d_pos - 21)
    atr = _at(d_atr, d_pos)

    year = int(CONFIG["yearBars"])
    window_start = max(0, d_pos - year + 1)
    high_52_week = _finite(daily["high"].iloc[window_start : d_pos + 1].max())
    low_52_week = _finite(daily["low"].iloc[window_start : d_pos + 1].min())

    volume_bars = int(CONFIG["volumeAverageBars"])
    average_volume = (
        _finite(daily["volume"].iloc[d_pos - volume_bars : d_pos].mean())
        if d_pos >= volume_bars
        else None
    )
    turnover = None
    if d_pos >= volume_bars:
        window = daily.iloc[d_pos - volume_bars : d_pos]
        turnover = _finite((window["volume"] * window["close"]).mean())
    latest_volume = _at(daily["volume"], d_pos)

    resistance_bars = int(CONFIG["resistanceBars"])
    resistance = (
        _finite(daily["high"].iloc[d_pos - resistance_bars : d_pos].max())
        if d_pos >= resistance_bars
        else None
    )

    stock_248 = _return_pct(daily["close"], d_pos, int(CONFIG["comparisonBars"]))
    bench_248 = _return_pct(benchmark, d_pos, int(CONFIG["comparisonBars"]))
    stock_63 = _return_pct(daily["close"], d_pos, int(CONFIG["mediumTermRsBars"]))
    bench_63 = _return_pct(benchmark, d_pos, int(CONFIG["mediumTermRsBars"]))

    percentile = None
    if d_pos >= year - 1:
        distribution = bb_width.iloc[window_start : d_pos + 1].dropna()
        current_width = _at(bb_width, d_pos)
        if current_width is not None and len(distribution) >= 20:
            percentile = float((distribution <= current_width).mean() * 100.0)

    return KeyStats(
        close=close,
        previous_close=previous_close,
        change_pct=(
            (close / previous_close - 1.0) * 100.0
            if close is not None and _positive(previous_close)
            else None
        ),
        open=_at(daily["open"], d_pos),
        high=_at(daily["high"], d_pos),
        low=_at(daily["low"], d_pos),
        volume=latest_volume,
        average_volume20=average_volume,
        volume_ratio=(
            latest_volume / average_volume
            if latest_volume is not None and _positive(average_volume)
            else None
        ),
        average_turnover20=turnover,
        ema20=ema20,
        ema50=_at(d_ema[50], d_pos),
        ema200=ema200,
        ema200_slope_pct=(
            (ema200 / ema200_prior - 1.0) * 100.0
            if ema200 is not None and _positive(ema200_prior)
            else None
        ),
        weekly_ema20=_at(w_ema[20], w_pos),
        weekly_ema50=_at(w_ema[50], w_pos),
        weekly_sma30=_at(w_sma30, w_pos),
        rsi14=_at(d_rsi, d_pos),
        weekly_rsi14=_at(w_rsi, w_pos),
        atr14=atr,
        atr_pct=(atr / close * 100.0 if atr is not None and _positive(close) else None),
        high_52_week=high_52_week,
        low_52_week=low_52_week,
        from_52_week_high_pct=(
            (close / high_52_week - 1.0) * 100.0
            if close is not None and _positive(high_52_week)
            else None
        ),
        from_52_week_low_pct=(
            (close / low_52_week - 1.0) * 100.0
            if close is not None and _positive(low_52_week)
            else None
        ),
        resistance20=resistance,
        distance_to_resistance_pct=(
            (resistance / close - 1.0) * 100.0
            if resistance is not None and _positive(close)
            else None
        ),
        extension_from_ema20_pct=(
            (close / ema20 - 1.0) * 100.0 if close is not None and _positive(ema20) else None
        ),
        return_21_pct=_return_pct(daily["close"], d_pos, int(CONFIG["momentumRocBars"])),
        return_63_pct=stock_63,
        return_248_pct=stock_248,
        benchmark_return_248_pct=bench_248,
        alpha_248_pct=(
            stock_248 - bench_248 if stock_248 is not None and bench_248 is not None else None
        ),
        relative_strength_63_pct=(
            stock_63 - bench_63 if stock_63 is not None and bench_63 is not None else None
        ),
        chaikin_money_flow=_chaikin_money_flow(daily, d_pos, int(CONFIG["chaikinLength"])),
        up_down_volume_ratio=_up_down_volume_ratio(daily, d_pos, int(CONFIG["upDownVolumeBars"])),
        bollinger_width_pct=_at(bb_width, d_pos),
        bollinger_width_percentile=percentile,
    )
