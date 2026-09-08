"""TradingView ``ta.ema`` parity.

The reference implementation in this file is written from the TradingView docs as
a plain Python loop — no NumPy, no pandas, no shared helper with
``app.indicators.ema`` — so agreement between the two is real evidence rather
than a tautology.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest
from app.indicators.ema import ema_frame, tradingview_ema

ALL_LENGTHS = (10, 20, 50, 200, 800)


def naive_pine_ema(values: list[float], length: int) -> list[float]:
    """Independent transcription of TradingView's documented ``pine_ema``.

    ``sum := na(sum[1]) ? ta.sma(src, length) : alpha * src + (1 - alpha) * sum[1]``
    """
    alpha = 2.0 / (length + 1.0)
    out: list[float] = [float("nan")] * len(values)
    if len(values) < length:
        return out

    previous = float("nan")
    for j in range(length - 1, len(values)):
        if math.isnan(previous):
            window = values[j - length + 1 : j + 1]
            previous = sum(window) / length
        else:
            previous = alpha * values[j] + (1.0 - alpha) * previous
        out[j] = previous
    return out


# --------------------------------------------------------------------------- #
# hand-computed golden cases
# --------------------------------------------------------------------------- #
def test_golden_length_three_is_exact() -> None:
    """length=3 gives alpha=0.5, so every step is exactly representable.

    seed  = mean(10, 11, 12)      = 11.0
    ema_3 = 0.5*13 + 0.5*11.0     = 12.0
    ema_4 = 0.5*14 + 0.5*12.0     = 13.0
    """
    result = tradingview_ema([10.0, 11.0, 12.0, 13.0, 14.0], 3)

    assert math.isnan(result.iloc[0])
    assert math.isnan(result.iloc[1])
    assert result.iloc[2] == 11.0
    assert result.iloc[3] == 12.0
    assert result.iloc[4] == 13.0


def test_golden_length_four_hand_computed() -> None:
    """alpha = 2/5 = 0.4.

    seed  = mean(2, 4, 6, 8)      = 5.0
    ema_4 = 0.4*10 + 0.6*5.0      = 7.0
    ema_5 = 0.4*12 + 0.6*7.0      = 9.0
    """
    result = tradingview_ema([2.0, 4.0, 6.0, 8.0, 10.0, 12.0], 4)

    assert result.iloc[3] == pytest.approx(5.0, abs=1e-12)
    assert result.iloc[4] == pytest.approx(7.0, abs=1e-12)
    assert result.iloc[5] == pytest.approx(9.0, abs=1e-12)


def test_length_one_is_the_series_itself() -> None:
    """alpha = 1, seed = the first value: the EMA degenerates to the source."""
    values = [3.0, 9.0, 4.0, 7.0]
    result = tradingview_ema(values, 1)
    assert list(result) == values


# --------------------------------------------------------------------------- #
# seeding and warm-up
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("length", ALL_LENGTHS)
def test_seed_bar_equals_simple_mean_of_first_window(fixture_stock: list, length: int) -> None:
    closes = [candle.close for candle in fixture_stock]
    result = tradingview_ema(closes, length)

    expected_seed = sum(closes[:length]) / length
    assert result.iloc[length - 1] == pytest.approx(expected_seed, rel=1e-15)


@pytest.mark.parametrize("length", ALL_LENGTHS)
def test_warm_up_bars_are_nan(fixture_stock: list, length: int) -> None:
    closes = [candle.close for candle in fixture_stock]
    result = tradingview_ema(closes, length)

    assert result.iloc[: length - 1].isna().all()
    assert result.iloc[length - 1 :].notna().all()


def test_series_shorter_than_length_is_all_nan() -> None:
    result = tradingview_ema([1.0, 2.0, 3.0], 10)
    assert len(result) == 3
    assert result.isna().all()


def test_empty_series_is_empty() -> None:
    assert len(tradingview_ema([], 10)) == 0


@pytest.mark.parametrize("length", [0, -1])
def test_invalid_length_raises(length: int) -> None:
    with pytest.raises(ValueError, match="length must be >= 1"):
        tradingview_ema([1.0, 2.0], length)


# --------------------------------------------------------------------------- #
# agreement with the independent reference
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("length", ALL_LENGTHS)
def test_matches_independent_naive_reference(fixture_stock: list, length: int) -> None:
    closes = [candle.close for candle in fixture_stock]
    expected = naive_pine_ema(closes, length)
    actual = tradingview_ema(closes, length)

    assert len(expected) == len(actual) == len(closes)
    for index, (want, got) in enumerate(zip(expected, actual, strict=True)):
        if math.isnan(want):
            assert math.isnan(got), f"bar {index} should be NaN"
        else:
            assert got == pytest.approx(want, rel=1e-12), f"bar {index}"


def test_matches_reference_on_short_fixture(ema_reference_closes: list[float]) -> None:
    for length in (5, 10, 20):
        expected = naive_pine_ema(ema_reference_closes, length)
        actual = tradingview_ema(ema_reference_closes, length)
        for want, got in zip(expected, actual, strict=True):
            if math.isnan(want):
                assert math.isnan(got)
            else:
                assert got == pytest.approx(want, rel=1e-12)


# --------------------------------------------------------------------------- #
# the whole reason this module exists
# --------------------------------------------------------------------------- #
def test_pandas_ewm_seeding_disagrees_on_a_hand_checked_case() -> None:
    """pandas seeds with the first value; Pine seeds with the first SMA.

    ewm(span=3, adjust=False): 10, 10.5, 11.25, 12.125, 13.0625
    tradingview_ema(len=3):    nan, nan, 11.0, 12.0, 13.0
    """
    values = [10.0, 11.0, 12.0, 13.0, 14.0]
    pine = tradingview_ema(values, 3)
    ewm = pd.Series(values).ewm(span=3, adjust=False).mean()

    assert ewm.iloc[0] == 10.0
    assert not math.isnan(ewm.iloc[1])
    assert math.isnan(pine.iloc[1])
    assert ewm.iloc[4] == pytest.approx(13.0625)
    assert pine.iloc[4] == 13.0
    assert ewm.iloc[4] != pine.iloc[4]


@pytest.mark.parametrize("length", ALL_LENGTHS)
def test_pandas_ewm_disagrees_around_the_seed(fixture_stock: list, length: int) -> None:
    """pandas emits a value on bar 0 and its seed bar is materially different."""
    closes = pd.Series([candle.close for candle in fixture_stock], dtype="float64")
    pine = tradingview_ema(closes, length)
    ewm = closes.ewm(span=length, adjust=False).mean()

    assert not math.isnan(ewm.iloc[0])
    assert math.isnan(pine.iloc[0])
    assert pine.iloc[length - 1] != ewm.iloc[length - 1]
    assert pine.iloc[length] != ewm.iloc[length]


@pytest.mark.parametrize("length", [200, 800])
def test_pandas_ewm_error_survives_to_the_newest_bar_on_slow_lanes(
    fixture_stock: list, length: int
) -> None:
    """The seeding error decays like (1 - alpha)^n.

    Fast lanes wash it out long before the newest bar, but the slow lanes - the
    ones the strategy leans on for its long-term filter - never do: 1100 bars is
    simply not enough for EMA 200 or EMA 800 to forget how it started.
    """
    closes = pd.Series([candle.close for candle in fixture_stock], dtype="float64")
    pine = tradingview_ema(closes, length)
    ewm = closes.ewm(span=length, adjust=False).mean()

    assert pine.iloc[-1] != ewm.iloc[-1]


# --------------------------------------------------------------------------- #
# NaN handling and plumbing
# --------------------------------------------------------------------------- #
def test_nan_poisons_then_pine_reseeds() -> None:
    """Pine's ``na(sum[1])`` guard re-seeds from the trailing SMA after a gap."""
    values = [1.0, 2.0, 3.0, float("nan"), 5.0, 6.0, 7.0, 8.0, 9.0, 10.0]
    result = tradingview_ema(values, 3)

    assert result.iloc[2] == 2.0  # seed = mean(1, 2, 3)
    assert math.isnan(result.iloc[3])  # NaN source poisons the recurrence
    assert math.isnan(result.iloc[4])  # trailing window still contains the NaN
    assert math.isnan(result.iloc[5])
    assert result.iloc[6] == 6.0  # re-seed = mean(5, 6, 7)
    assert result.iloc[7] == 7.0
    assert result.iloc[9] == 9.0


def test_preserves_series_index() -> None:
    index = pd.Index(["a", "b", "c", "d"], name="label")
    series = pd.Series([1.0, 2.0, 3.0, 4.0], index=index)
    result = tradingview_ema(series, 2)

    assert result.index.equals(index)
    assert result.dtype == np.float64


def test_does_not_mutate_input() -> None:
    values = pd.Series([1.0, 2.0, 3.0, 4.0])
    before = values.copy()
    tradingview_ema(values, 2)
    pd.testing.assert_series_equal(values, before)


def test_ema_frame_columns_and_values(fixture_stock: list) -> None:
    closes = pd.Series([candle.close for candle in fixture_stock], dtype="float64")
    frame = ema_frame(closes, ALL_LENGTHS)

    assert list(frame.columns) == [f"ema_{n}" for n in ALL_LENGTHS]
    assert frame.index.equals(closes.index)
    for length in ALL_LENGTHS:
        pd.testing.assert_series_equal(
            frame[f"ema_{length}"],
            tradingview_ema(closes, length).rename(f"ema_{length}"),
        )
