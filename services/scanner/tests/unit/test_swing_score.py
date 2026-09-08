"""The always-scores swing analyser.

The property under test throughout is the one that makes this module different
from every scanner: it must **always** return a complete report. So the tests
push deliberately hostile input at it — no candles, eight candles, duplicated
sessions, a negative price — and assert a report comes back rather than an
exception.
"""

from __future__ import annotations

import math
from datetime import date, timedelta

from app.api.v1.schemas import SwingReportOut
from app.scans.swing_score import PILLAR_WEIGHTS, FundamentalInputs, analyze
from app.scans.types import Candle

TOTAL_WEIGHT = float(sum(PILLAR_WEIGHTS.values()))
TECHNICAL_WEIGHT = TOTAL_WEIGHT - float(PILLAR_WEIGHTS["FUNDAMENTALS"])

KEY = "NSE_EQ|TEST"
SYMBOL = "TESTCO"


def _sessions(count: int, end: date = date(2025, 6, 30)) -> list[date]:
    """``count`` weekday sessions ending on ``end``, oldest first."""
    days: list[date] = []
    cursor = end
    while len(days) < count:
        if cursor.weekday() < 5:
            days.append(cursor)
        cursor -= timedelta(days=1)
    return sorted(days)


def _series(
    days: list[date],
    *,
    start: float = 100.0,
    drift: float = 0.0015,
    wave: float = 0.01,
    period: int = 11,
    volume: float = 1_000_000.0,
) -> list[Candle]:
    """A closed-form price path: a linear drift plus a short sine wave.

    Deterministic on purpose — the same shape the fixture builders use — so a
    score asserted here does not move with a NumPy or platform change.
    """
    rows: list[Candle] = []
    for index, day in enumerate(days):
        close = start * (1 + drift * index) * (1 + wave * math.sin(2 * math.pi * index / period))
        opening = close * 0.995
        rows.append(
            Candle(
                session_date=day,
                open=opening,
                high=max(opening, close) * 1.004,
                low=min(opening, close) * 0.996,
                close=close,
                volume=volume * (1 + 0.2 * math.sin(index / 7)),
            )
        )
    return rows


def _weekly_from(daily: list[Candle]) -> list[Candle]:
    """Roll daily bars up into five-bar weeks."""
    weeks: list[Candle] = []
    for start in range(0, len(daily) - 4, 5):
        chunk = daily[start : start + 5]
        weeks.append(
            Candle(
                session_date=chunk[0].session_date,
                open=chunk[0].open,
                high=max(candle.high for candle in chunk),
                low=min(candle.low for candle in chunk),
                close=chunk[-1].close,
                volume=sum(candle.volume for candle in chunk),
            )
        )
    return weeks


def _full_fundamentals() -> FundamentalInputs:
    return FundamentalInputs(
        revenue_growth_pct=18.0,
        revenue_period="Q1FY26",
        net_profit_growth_pct=25.0,
        net_profit_period="Q1FY26",
        institutional_holding_pct=41.2,
        previous_institutional_holding_pct=39.9,
        institutional_period="Jun vs Mar",
        roe_pct=21.0,
        sector_roe_pct=15.0,
        roce_pct=24.0,
        sector_roce_pct=18.0,
    )


def _uptrend() -> tuple[list[Candle], list[Candle], list[Candle]]:
    days = _sessions(700)
    stock = _series(days, drift=0.0018)
    benchmark = _series(days, drift=0.0004, wave=0.004)
    return stock, _weekly_from(stock), benchmark


# --------------------------------------------------------------------------- #
# scoring
# --------------------------------------------------------------------------- #
def test_a_leading_uptrend_scores_far_above_a_thin_downtrend() -> None:
    days = _sessions(700)
    benchmark = _series(days, drift=0.0004, wave=0.004)
    strong = _series(days, drift=0.0018)
    weak = _series(days, start=300.0, drift=-0.0012, wave=0.02, volume=40_000)

    leader = analyze(KEY, SYMBOL, strong, _weekly_from(strong), benchmark)
    laggard = analyze(KEY, SYMBOL, weak, _weekly_from(weak), benchmark)

    assert leader.score > laggard.score + 30
    assert leader.verdict in {"HIGH_CONVICTION", "CONSTRUCTIVE"}
    assert laggard.verdict in {"WEAK", "AVOID"}
    # The laggard is still fully reported — that is the whole point.
    assert laggard.pillars
    assert laggard.key_stats.close is not None
    assert {flag.code for flag in laggard.flags} >= {"below_ema200", "thin_liquidity"}


def test_every_factor_stays_inside_its_own_budget() -> None:
    stock, weekly, benchmark = _uptrend()

    report = analyze(KEY, SYMBOL, stock, weekly, benchmark, fundamentals=_full_fundamentals())

    assert 0 <= report.score <= 100
    for pillar in report.pillars:
        assert pillar.max_points == float(PILLAR_WEIGHTS[pillar.key])
        assert 0.0 <= pillar.points <= pillar.max_points
        for factor in pillar.factors:
            assert 0.0 <= factor.points <= factor.max_points
            assert factor.note
            if not factor.available:
                assert factor.points == 0.0
                assert factor.verdict == "UNAVAILABLE"


def test_pillar_weights_sum_to_one_hundred() -> None:
    assert TOTAL_WEIGHT == 100.0


# --------------------------------------------------------------------------- #
# availability
# --------------------------------------------------------------------------- #
def test_missing_fundamentals_leave_the_denominator_instead_of_deflating_the_score() -> None:
    stock, weekly, benchmark = _uptrend()

    with_fundamentals = analyze(
        KEY, SYMBOL, stock, weekly, benchmark, fundamentals=_full_fundamentals()
    )
    without = analyze(KEY, SYMBOL, stock, weekly, benchmark)

    assert with_fundamentals.available_points == TOTAL_WEIGHT
    assert without.available_points == TECHNICAL_WEIGHT
    # Technical evidence is identical, so the two readings must stay close.
    # Without the rescale, dropping 15 unmeasurable points would cost ~12.
    assert abs(with_fundamentals.score - without.score) < 10
    assert "fundamentals_unavailable" in {flag.code for flag in without.flags}


def test_partial_fundamentals_score_only_what_upstox_published() -> None:
    stock, weekly, benchmark = _uptrend()
    partial = FundamentalInputs(
        revenue_growth_pct=22.0,
        revenue_period="Q1FY26",
        unavailable_reason="holdings: 404",
    )

    report = analyze(KEY, SYMBOL, stock, weekly, benchmark, fundamentals=partial)

    fundamentals = next(pillar for pillar in report.pillars if pillar.key == "FUNDAMENTALS")
    available = [factor for factor in fundamentals.factors if factor.available]
    assert [factor.key for factor in available] == ["revenue_growth"]
    assert fundamentals.available
    assert report.data_quality.fundamentals_available


def test_short_history_reports_unmeasured_factors_rather_than_failing() -> None:
    days = _sessions(40)
    stock = _series(days)

    report = analyze(KEY, SYMBOL, stock, [], _series(days, drift=0.0004))

    assert report.available_points < TECHNICAL_WEIGHT
    codes = {flag.code for flag in report.flags}
    assert {"short_history", "short_weekly_history"} <= codes
    relative = next(pillar for pillar in report.pillars if pillar.key == "RELATIVE_STRENGTH")
    assert not relative.available
    assert all(not factor.available for factor in relative.factors)
    # A 40-bar window is not a year, so the 52-week warning must stay quiet.
    assert "near_52w_low" not in codes


def test_no_candles_at_all_still_returns_a_report() -> None:
    report = analyze(KEY, SYMBOL, [], [], [])

    assert report.score == 0
    assert report.available_points == 0.0
    assert report.as_of_date is None
    assert not report.trade_plan.viable
    assert {"no_stop", "no_benchmark"} <= {flag.code for flag in report.flags}
    assert report.summary


# --------------------------------------------------------------------------- #
# data hygiene
# --------------------------------------------------------------------------- #
def test_duplicate_and_unusable_rows_are_dropped_and_counted() -> None:
    stock, weekly, benchmark = _uptrend()
    dirty = [
        *stock,
        stock[-1],  # an exact duplicate session
        Candle(stock[-1].session_date + timedelta(days=1), 10.0, 10.0, 10.0, -5.0, 100.0),
    ]

    report = analyze(KEY, SYMBOL, dirty, weekly, benchmark)

    assert report.data_quality.daily_rows_dropped == 2
    assert report.data_quality.daily_bars == len(stock)
    assert report.as_of_date == stock[-1].session_date
    assert "data_rows_dropped" in {flag.code for flag in report.flags}


# --------------------------------------------------------------------------- #
# trade plan
# --------------------------------------------------------------------------- #
def test_a_viable_plan_orders_stop_below_entry_below_targets() -> None:
    stock, weekly, benchmark = _uptrend()
    from dataclasses import replace

    # Break above resistance to leave genuine room for the planned target.
    entry = max(c.high for c in stock[-51:-1]) + 0.1
    stock[-1] = replace(stock[-1], close=entry, high=max(entry, stock[-1].high))

    plan = analyze(KEY, SYMBOL, stock, weekly, benchmark).trade_plan

    assert plan.viable
    assert plan.entry is not None and plan.stop_loss is not None
    assert plan.stop_loss < plan.entry
    assert plan.target1 is not None and plan.target2 is not None
    assert plan.entry < plan.target2
    assert plan.risk_pct is not None and plan.risk_pct > 0
    assert plan.entry_semantics == "planned_at_latest_completed_close"


def test_risk_reward_is_scored_not_only_reported() -> None:
    stock, weekly, benchmark = _uptrend()

    report = analyze(KEY, SYMBOL, stock, weekly, benchmark)

    volatility = next(pillar for pillar in report.pillars if pillar.key == "VOLATILITY")
    factor = next(item for item in volatility.factors if item.key == "planned_risk_reward")
    assert factor.available
    assert factor.value == report.trade_plan.risk_reward


# --------------------------------------------------------------------------- #
# narrative and contract
# --------------------------------------------------------------------------- #
def test_strengths_and_weaknesses_are_drawn_from_measured_factors() -> None:
    stock, weekly, benchmark = _uptrend()

    report = analyze(KEY, SYMBOL, stock, weekly, benchmark, fundamentals=_full_fundamentals())

    notes = {factor.note for factor in report.factors if factor.available}
    assert report.strengths
    assert set(report.strengths) <= notes
    assert set(report.weaknesses) <= notes
    assert report.symbol in report.headline
    assert str(report.score) in report.headline


def test_report_satisfies_the_public_api_contract() -> None:
    stock, weekly, benchmark = _uptrend()

    report = analyze(
        KEY,
        SYMBOL,
        stock,
        weekly,
        benchmark,
        name="Test Company Limited",
        isin="INE000A01001",
        fundamentals=_full_fundamentals(),
    )

    out = SwingReportOut.model_validate(report)

    assert out.symbol == SYMBOL
    assert out.isin == "INE000A01001"
    assert len(out.pillars) == len(PILLAR_WEIGHTS)
    assert out.config["comparisonBars"] == 248
    payload = out.model_dump(by_alias=True)
    assert payload["keyStats"]["close"] is not None
    assert payload["tradePlan"]["entrySemantics"] == "planned_at_latest_completed_close"
    assert payload["dataQuality"]["dailyBars"] == len(stock)
