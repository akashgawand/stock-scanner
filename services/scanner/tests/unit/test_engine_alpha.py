"""248-bar outperformance versus Nifty 50, and the date alignment behind it."""

from __future__ import annotations

from datetime import date

import pytest
from app.core.config import ScannerSettings
from app.core.errors import ErrorCode
from app.scans.engine import scan_symbol
from app.scans.types import Candle

from tests.fixtures import builders

ANCHOR_OFFSET = 248


@pytest.fixture
def stock(dates: list[date]) -> list[Candle]:
    """A stock whose newest session satisfies every rule except, possibly, alpha."""
    return builders.stock_candles(
        dates=dates, shocks={-1: builders.SHOCK_THREE_LANES}, bearish_at=(-1,)
    )


def newest(result) -> dict:
    return result.payload["sessions"][0]


# --------------------------------------------------------------------------- #
# the alpha rule itself
# --------------------------------------------------------------------------- #
def test_positive_alpha_qualifies(
    stock: list[Candle], nifty: list[Candle], window: list[date], settings: ScannerSettings
) -> None:
    result = scan_symbol("NSE_EQ|T", "T", stock, nifty, window, settings)
    setup = result.setups[0]

    assert result.matched is True
    assert setup.alpha > 0.0
    assert setup.alpha == pytest.approx(setup.stock_return - setup.nifty_return)


def test_exactly_zero_alpha_is_rejected(
    dates: list[date], stock: list[Candle], window: list[date], settings: ScannerSettings
) -> None:
    """A benchmark identical to the stock produces bit-identical returns."""
    twin = builders.make_candles(dates, [candle.close for candle in stock])

    result = scan_symbol("NSE_EQ|T", "T", stock, twin, window, settings)
    session = newest(result)

    assert session["alpha"] == 0.0
    assert session["stockReturn"] == session["niftyReturn"]
    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.NO_MATCH)
    assert "not positive" in session["reason"]


def test_zero_alpha_qualifies_when_the_rule_is_switched_off(
    dates: list[date], stock: list[Candle], window: list[date]
) -> None:
    twin = builders.make_candles(dates, [candle.close for candle in stock])
    relaxed = ScannerSettings(require_positive_alpha=False)

    result = scan_symbol("NSE_EQ|T", "T", stock, twin, window, relaxed)

    assert result.matched is True
    assert result.setups[0].alpha == 0.0


def test_negative_alpha_is_rejected(
    dates: list[date], stock: list[Candle], window: list[date], settings: ScannerSettings
) -> None:
    faster_index = builders.benchmark_candles(dates, drift=0.0040)

    result = scan_symbol("NSE_EQ|T", "T", stock, faster_index, window, settings)
    session = newest(result)

    assert session["niftyReturn"] > session["stockReturn"]
    assert session["alpha"] < 0.0
    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.NO_MATCH)


def test_returns_are_percentages_of_the_anchor_close(
    stock: list[Candle], nifty: list[Candle], window: list[date], settings: ScannerSettings
) -> None:
    setup = scan_symbol("NSE_EQ|T", "T", stock, nifty, window, settings).setups[0]

    expected = ((setup.close - setup.stock_anchor_close) / setup.stock_anchor_close) * 100.0
    assert setup.stock_return == pytest.approx(expected)

    expected_nifty = (
        (setup.nifty_close - setup.nifty_anchor_close) / setup.nifty_anchor_close
    ) * 100.0
    assert setup.nifty_return == pytest.approx(expected_nifty)


# --------------------------------------------------------------------------- #
# anchoring: 248 STOCK bars, both series on the same calendar dates
# --------------------------------------------------------------------------- #
def test_anchor_is_248_stock_bars_back_on_the_stock_calendar(
    dates: list[date],
    stock: list[Candle],
    nifty: list[Candle],
    window: list[date],
    settings: ScannerSettings,
) -> None:
    setup = scan_symbol("NSE_EQ|T", "T", stock, nifty, window, settings).setups[0]

    assert setup.date == dates[-1]
    assert setup.comparison_anchor_date == dates[-1 - ANCHOR_OFFSET]
    assert setup.stock_anchor_close == stock[-1 - ANCHOR_OFFSET].close


def test_stock_and_nifty_use_the_same_start_and_end_dates(
    dates: list[date],
    stock: list[Candle],
    nifty: list[Candle],
    window: list[date],
    settings: ScannerSettings,
) -> None:
    setup = scan_symbol("NSE_EQ|T", "T", stock, nifty, window, settings).setups[0]
    by_date = {candle.session_date: candle.close for candle in nifty}

    assert setup.nifty_close == by_date[setup.date]
    assert setup.nifty_anchor_close == by_date[setup.comparison_anchor_date]


def test_missing_nifty_sessions_are_forward_filled(
    dates: list[date],
    stock: list[Candle],
    window: list[date],
    settings: ScannerSettings,
) -> None:
    """The index did not print on the anchor date; the previous close carries."""
    anchor_date = dates[-1 - ANCHOR_OFFSET]
    full = builders.benchmark_candles(dates)
    previous_close = next(c.close for c in full if c.session_date == dates[-2 - ANCHOR_OFFSET])
    gapped = [candle for candle in full if candle.session_date != anchor_date]

    result = scan_symbol("NSE_EQ|T", "T", stock, gapped, window, settings)
    setup = result.setups[0]

    assert result.matched is True
    assert setup.comparison_anchor_date == anchor_date
    assert setup.nifty_anchor_close == previous_close


def test_nifty_is_never_back_filled_so_an_early_anchor_fails(
    dates: list[date],
    stock: list[Candle],
    window: list[date],
    settings: ScannerSettings,
) -> None:
    late_start = builders.benchmark_candles(dates)[-200:]

    result = scan_symbol("NSE_EQ|T", "T", stock, late_start, window, settings)
    session = newest(result)

    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.MISSING_BENCHMARK_ALIGNMENT)
    assert session["benchmarkAligned"] is False
    assert session["niftyAnchorClose"] is None
    assert session["alpha"] is None
    assert session["failureCode"] == str(ErrorCode.MISSING_BENCHMARK_ALIGNMENT)


def test_empty_benchmark_fails_alignment(
    stock: list[Candle], window: list[date], settings: ScannerSettings
) -> None:
    result = scan_symbol("NSE_EQ|T", "T", stock, [], window, settings)

    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.MISSING_BENCHMARK_ALIGNMENT)


def test_unusable_benchmark_close_is_dropped_then_forward_filled(
    dates: list[date],
    stock: list[Candle],
    window: list[date],
    settings: ScannerSettings,
) -> None:
    anchor_date = dates[-1 - ANCHOR_OFFSET]
    full = builders.benchmark_candles(dates)
    previous_close = next(c.close for c in full if c.session_date == dates[-2 - ANCHOR_OFFSET])
    poisoned = [
        Candle(
            session_date=candle.session_date,
            open=candle.open,
            high=candle.high,
            low=candle.low,
            close=0.0 if candle.session_date == anchor_date else candle.close,
            volume=candle.volume,
        )
        for candle in full
    ]

    setup = scan_symbol("NSE_EQ|T", "T", stock, poisoned, window, settings).setups[0]

    assert setup.nifty_anchor_close == previous_close


def test_duplicate_benchmark_rows_are_deduplicated_not_rejected(
    dates: list[date],
    stock: list[Candle],
    nifty: list[Candle],
    window: list[date],
    settings: ScannerSettings,
) -> None:
    """The scanned symbol rejects duplicates; the shared index must not."""
    noisy = [*nifty, nifty[10], nifty[500]]

    clean_result = scan_symbol("NSE_EQ|T", "T", stock, nifty, window, settings)
    noisy_result = scan_symbol("NSE_EQ|T", "T", stock, noisy, window, settings)

    assert noisy_result.matched is True
    assert noisy_result.setups[0].alpha == clean_result.setups[0].alpha


def test_unsorted_benchmark_rows_are_sorted_first(
    dates: list[date],
    stock: list[Candle],
    nifty: list[Candle],
    window: list[date],
    settings: ScannerSettings,
) -> None:
    shuffled = list(reversed(nifty))

    ordered_result = scan_symbol("NSE_EQ|T", "T", stock, nifty, window, settings)
    shuffled_result = scan_symbol("NSE_EQ|T", "T", stock, shuffled, window, settings)

    assert shuffled_result.setups[0].alpha == ordered_result.setups[0].alpha


# --------------------------------------------------------------------------- #
# not enough bars to look back
# --------------------------------------------------------------------------- #
def test_insufficient_history_for_the_comparison_window() -> None:
    session_dates = builders.trading_dates(900)
    candles = builders.stock_candles(
        dates=session_dates, shocks={-1: builders.SHOCK_THREE_LANES}, bearish_at=(-1,)
    )
    benchmark = builders.benchmark_candles(session_dates)
    far_lookback = ScannerSettings(comparison_bars=1000)

    result = scan_symbol("NSE_EQ|T", "T", candles, benchmark, [session_dates[-1]], far_lookback)
    session = newest(result)

    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.INSUFFICIENT_HISTORY_COMPARISON)
    assert session["comparisonAvailable"] is False
    assert session["comparisonAnchorDate"] is None
    assert session["failureCode"] == str(ErrorCode.INSUFFICIENT_HISTORY_COMPARISON)


def test_a_suspended_stock_anchors_on_bars_not_calendar_days(
    settings: ScannerSettings,
) -> None:
    """A three-month trading halt shifts the anchor's calendar date, never its
    bar count: the comparison is always 248 *stock bars* back."""
    calendar = builders.trading_dates(1300)
    traded = [*calendar[:1000], *calendar[1100:]]  # 100-session suspension
    candles = builders.stock_candles(
        dates=traded, shocks={-1: builders.SHOCK_THREE_LANES}, bearish_at=(-1,)
    )
    benchmark = builders.benchmark_candles(calendar)

    result = scan_symbol("NSE_EQ|S", "S", candles, benchmark, [traded[-1]], settings)
    setup = result.setups[0]

    assert result.matched is True
    assert setup.comparison_anchor_date == traded[-1 - ANCHOR_OFFSET]
    assert (setup.date - setup.comparison_anchor_date).days > 365
