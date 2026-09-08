from __future__ import annotations

import math
from datetime import date, timedelta

import pytest
from app.core.config import ScannerSettings
from app.core.errors import ErrorCode
from app.scans.rally import MIN_WEEKLY_BARS, _benchmark_series, scan_symbol
from app.scans.types import Candle, SymbolScanResult

WEEKS = 90
PEAK = 62
DATES = [date(2023, 1, 6) + timedelta(weeks=position) for position in range(WEEKS)]


def _base_series() -> list[Candle]:
    """A prior advance, a peak that sets resistance, then a 27-week quiet base.

    The base has to *oscillate*. A monotonic ramp pegs weekly RSI near 100 and
    trips the momentum gate, which would make every test here a test of the
    fixture rather than of the strategy.
    """
    candles: list[Candle] = []
    for position, session_date in enumerate(DATES):
        if position < PEAK:
            close, span, volume = 200.0 + 4.35 * position, 20.0, 1_200_000.0
        elif position == PEAK:
            close, span, volume = 470.0, 50.0, 1_600_000.0
        else:
            offset = position - PEAK
            close = 441.0 + 1.6 * offset + 9.0 * math.sin(offset * 1.1)
            span = 22.0 - 0.55 * offset
            volume = 1_100_000.0 - 22_000.0 * offset
        candles.append(
            Candle(session_date, close - 1.0, close + span / 2, close - span / 2, close, volume)
        )
    return candles


def _with_last_bar(close: float, volume: float, high: float) -> list[Candle]:
    """The fixture with its final week replaced, which is what picks the case."""
    candles = _base_series()
    candles[-1] = Candle(
        DATES[-1], close - 4.0, high, min(candles[-1].low, close - 6.0), close, volume
    )
    return candles


def _flat_benchmark() -> list[Candle]:
    """Barely moves, so the stock is genuinely outperforming it."""
    return [
        Candle(session_date, 100.0, 101.0, 99.0, 100.0 + position * 0.15, 0.0)
        for position, session_date in enumerate(DATES)
    ]


def _scan(
    candles: list[Candle],
    *,
    benchmark: list[Candle] | None = None,
    settings: ScannerSettings | None = None,
) -> SymbolScanResult:
    return scan_symbol(
        "NSE_EQ|RALLY",
        "RALLY",
        candles,
        _benchmark_series(benchmark if benchmark is not None else _flat_benchmark()),
        [DATES[-1]],
        settings or ScannerSettings(),
    )


def _vetoes(result: SymbolScanResult) -> list[str]:
    return list(result.payload["evaluations"][-1]["vetoes"])


EARLY = (484.0, 500_000.0, 488.0)
BREAKOUT = (503.0, 2_400_000.0, 506.0)


def test_a_quiet_base_under_resistance_is_reported_early() -> None:
    result = _scan(_with_last_bar(*EARLY))

    assert result.matched
    setup = result.setups[0]
    assert setup.verdict == "RALLY_SETUP_EARLY"
    assert setup.band == "WATCH_BEFORE_BREAKOUT"
    assert setup.score == 69
    assert setup.base_weeks == 27
    assert setup.higher_lows is True


def test_the_score_is_exactly_the_sum_of_its_buckets() -> None:
    setup = _scan(_with_last_bar(*EARLY)).setups[0]

    assert set(setup.score_breakdown) == {
        "base",
        "trend",
        "relativeStrength",
        "breakout",
        "entryQuality",
    }
    assert sum(setup.score_breakdown.values()) == setup.score


def test_a_break_above_resistance_on_expanded_volume_confirms() -> None:
    result = _scan(_with_last_bar(*BREAKOUT))

    assert result.matched
    setup = result.setups[0]
    assert setup.verdict == "RALLY_BREAKOUT_CONFIRMED"
    assert setup.band == "STRONG_RALLY_CANDIDATE"
    assert setup.score == 84
    assert setup.volume_ratio > 3.0
    assert setup.extension_atr <= 1.5


def test_the_plan_is_ordered_and_carries_the_trailing_rule() -> None:
    setup = _scan(_with_last_bar(*BREAKOUT)).setups[0]

    assert setup.stop_loss < setup.entry < setup.partial_target
    # The stop hangs off the recent pivot, so risk stays tradeable rather than
    # spanning the whole base.
    assert setup.risk_pct < 12.0
    assert setup.partial_exit_pct == 50.0
    assert setup.trail_reference == setup.ema_trail
    assert setup.as_dict()["trailSemantics"] == "trail_remainder_below_weekly_ema10"


def test_a_breakout_without_volume_expansion_is_rejected() -> None:
    # Same break, but on roughly the 20-week average rather than 1.8x it.
    result = _scan(_with_last_bar(503.0, 700_000.0, 506.0))

    assert not result.matched
    assert "breakout_volume_too_low" in _vetoes(result)


def test_a_breakout_too_far_above_resistance_is_rejected() -> None:
    result = _scan(_with_last_bar(560.0, 2_400_000.0, 565.0))

    assert not result.matched
    assert "entry_too_extended" in _vetoes(result)


def test_a_stock_lagging_the_benchmark_is_rejected() -> None:
    racing_benchmark = [
        Candle(session_date, 100.0, 101.0, 99.0, 100.0 * (1.03**position), 0.0)
        for position, session_date in enumerate(DATES)
    ]

    result = _scan(_with_last_bar(*BREAKOUT), benchmark=racing_benchmark)

    assert not result.matched
    assert "not_outperforming_benchmark" in _vetoes(result)


def test_short_history_is_a_diagnostic_not_a_non_match() -> None:
    result = _scan(_with_last_bar(*BREAKOUT)[-(MIN_WEEKLY_BARS - 1) :])

    assert not result.matched
    assert result.diagnostic_code == str(ErrorCode.INSUFFICIENT_WEEKLY_HISTORY)


def test_no_candles_reports_missing_weekly_data() -> None:
    result = _scan([])

    assert not result.matched
    assert result.diagnostic_code == str(ErrorCode.NO_WEEKLY_DATA)


@pytest.mark.parametrize(
    ("stage", "last_bar"),
    [("confirmed", EARLY), ("early", BREAKOUT)],
)
def test_the_stage_filter_excludes_the_other_verdict(
    stage: str, last_bar: tuple[float, float, float]
) -> None:
    result = _scan(_with_last_bar(*last_bar), settings=ScannerSettings(rally_stage=stage))

    assert not result.matched
    assert "stage_filtered_out" in _vetoes(result)


def test_scoring_below_the_minimum_is_a_clean_non_match() -> None:
    # The early fixture scores 70.
    result = _scan(_with_last_bar(*EARLY), settings=ScannerSettings(rally_minimum_score=80))

    assert not result.matched
    assert "score_below_minimum" in _vetoes(result)
    assert result.diagnostic_code == str(ErrorCode.NO_MATCH)


def test_an_early_setup_is_never_banded_explosive() -> None:
    """The top band is reserved for a break that actually happened.

    An early candidate can reach 87 points on paper, which would otherwise land
    it in the 85-100 band without having proved anything.
    """
    result = _scan(_with_last_bar(*EARLY), settings=ScannerSettings(rally_minimum_score=0))

    setup = result.setups[0]
    assert setup.verdict == "RALLY_SETUP_EARLY"
    assert setup.band != "EXPLOSIVE_RALLY_CANDIDATE"
