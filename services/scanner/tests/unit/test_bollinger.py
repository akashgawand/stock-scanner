"""Bollinger Bands: population stdev, strict inequalities, state not crossover."""

from __future__ import annotations

import math

import pandas as pd
import pytest
from app.indicators.bollinger import band_direction, bollinger_bands, outside_band

#: Textbook series: mean 5, population sd exactly 2, sample sd sqrt(32/7).
TEXTBOOK = [2.0, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0]


# --------------------------------------------------------------------------- #
# basis and deviation
# --------------------------------------------------------------------------- #
def test_basis_is_the_simple_moving_average() -> None:
    series = pd.Series(TEXTBOOK)
    bands = bollinger_bands(series, period=8, stddev=2.0)

    assert bands.basis.iloc[-1] == pytest.approx(5.0)


def test_deviation_is_population_ddof_zero() -> None:
    """sum of squared deviations = 32.

    population (ddof=0): sqrt(32/8) = 2.0        <- what Pine's ta.stdev does
    sample     (ddof=1): sqrt(32/7) = 2.13809... <- what pandas/NumPy default to
    """
    series = pd.Series(TEXTBOOK)
    bands = bollinger_bands(series, period=8, stddev=2.0)

    population = 2.0
    sample = math.sqrt(32.0 / 7.0)

    assert bands.deviation.iloc[-1] == pytest.approx(population, abs=1e-12)
    assert bands.deviation.iloc[-1] != pytest.approx(sample, abs=1e-6)
    assert series.std() == pytest.approx(sample)  # pandas default is the wrong one
    assert series.std(ddof=0) == pytest.approx(population)


def test_ddof_choice_moves_the_bands() -> None:
    """The sample estimator would widen every band by sqrt(20/19) - proof that
    picking the wrong one silently changes which candles qualify."""
    series = pd.Series(TEXTBOOK)
    bands = bollinger_bands(series, period=8, stddev=2.0)

    ddof0_upper = bands.upper.iloc[-1]
    ddof1_upper = 5.0 + 2.0 * math.sqrt(32.0 / 7.0)

    assert ddof0_upper == pytest.approx(9.0)
    assert ddof1_upper == pytest.approx(9.27618, abs=1e-5)
    assert ddof0_upper < ddof1_upper


def test_bands_are_basis_plus_minus_multiplier_times_deviation() -> None:
    series = pd.Series(TEXTBOOK)
    bands = bollinger_bands(series, period=8, stddev=2.0)

    assert bands.upper.iloc[-1] == pytest.approx(9.0)
    assert bands.lower.iloc[-1] == pytest.approx(1.0)

    tight = bollinger_bands(series, period=8, stddev=1.0)
    assert tight.upper.iloc[-1] == pytest.approx(7.0)
    assert tight.lower.iloc[-1] == pytest.approx(3.0)


# --------------------------------------------------------------------------- #
# warm-up
# --------------------------------------------------------------------------- #
def test_bands_are_nan_before_period_observations() -> None:
    series = pd.Series([float(v) for v in range(30)])
    bands = bollinger_bands(series, period=20, stddev=2.0)

    assert bands.basis.iloc[:19].isna().all()
    assert bands.upper.iloc[:19].isna().all()
    assert bands.lower.iloc[:19].isna().all()
    assert bands.basis.iloc[19:].notna().all()


def test_series_shorter_than_period_is_all_nan() -> None:
    bands = bollinger_bands(pd.Series([1.0, 2.0, 3.0]), period=20)
    assert bands.basis.isna().all()
    assert bands.deviation.isna().all()


def test_nan_inside_the_window_gives_nan_bands() -> None:
    values = [1.0, 2.0, float("nan"), 4.0, 5.0, 6.0, 7.0]
    bands = bollinger_bands(pd.Series(values), period=3)

    assert math.isnan(bands.basis.iloc[2])
    assert math.isnan(bands.basis.iloc[3])
    assert math.isnan(bands.basis.iloc[4])
    assert not math.isnan(bands.basis.iloc[5])


@pytest.mark.parametrize("period", [0, 1, -3])
def test_invalid_period_raises(period: int) -> None:
    with pytest.raises(ValueError, match="period must be >= 2"):
        bollinger_bands(pd.Series([1.0, 2.0]), period=period)


@pytest.mark.parametrize("stddev", [0.0, -1.0])
def test_invalid_stddev_raises(stddev: float) -> None:
    with pytest.raises(ValueError, match="stddev must be > 0"):
        bollinger_bands(pd.Series([1.0, 2.0]), period=2, stddev=stddev)


# --------------------------------------------------------------------------- #
# strict "outside" rule
# --------------------------------------------------------------------------- #
def test_exact_touch_of_upper_band_is_not_outside() -> None:
    """The textbook series ends on 9.0 and its upper band is exactly 9.0."""
    series = pd.Series(TEXTBOOK)
    bands = bollinger_bands(series, period=8, stddev=2.0)

    assert bands.upper.iloc[-1] == pytest.approx(9.0)
    assert series.iloc[-1] == 9.0
    assert bool(outside_band(series, bands).iloc[-1]) is False
    assert band_direction(series, bands).iloc[-1] is None


def test_exact_touch_of_lower_band_is_not_outside() -> None:
    """Mirror image: mean 13, population sd 2, lower band exactly 9.0."""
    series = pd.Series([16.0, 14.0, 14.0, 14.0, 13.0, 13.0, 11.0, 9.0])
    bands = bollinger_bands(series, period=8, stddev=2.0)

    assert bands.lower.iloc[-1] == pytest.approx(9.0)
    assert bool(outside_band(series, bands).iloc[-1]) is False
    assert band_direction(series, bands).iloc[-1] is None


def test_single_outlier_lands_exactly_on_the_band_for_period_five() -> None:
    """One outlier D among n-1 zeros gives upper = D*(1 + 2*sqrt(n-1))/n, which
    for n=5 is exactly D. Strict ">" therefore reports *inside*."""
    series = pd.Series([0.0, 0.0, 0.0, 0.0, 10.0])
    bands = bollinger_bands(series, period=5, stddev=2.0)

    assert bands.upper.iloc[-1] == pytest.approx(10.0, abs=1e-12)
    assert bool(outside_band(series, bands).iloc[-1]) is False


#: One outlier D among n-1 zeros puts the upper band at D*(1 + 2*sqrt(n-1))/n.
#: n=6 makes that 0.912*D, so the outlier clears it.
OUTLIER_UPPER_N6 = 10.0 * (1.0 + 2.0 * math.sqrt(5.0)) / 6.0


def test_strictly_beyond_the_band_is_outside() -> None:
    series = pd.Series([0.0, 0.0, 0.0, 0.0, 0.0, 10.0])
    bands = bollinger_bands(series, period=6, stddev=2.0)

    assert bands.upper.iloc[-1] == pytest.approx(OUTLIER_UPPER_N6, abs=1e-12)
    assert pytest.approx(9.120227, abs=1e-6) == OUTLIER_UPPER_N6
    assert series.iloc[-1] > bands.upper.iloc[-1]
    assert bool(outside_band(series, bands).iloc[-1]) is True
    assert band_direction(series, bands).iloc[-1] == "UPPER"


def test_strictly_below_the_lower_band_is_outside() -> None:
    series = pd.Series([0.0, 0.0, 0.0, 0.0, 0.0, -10.0])
    bands = bollinger_bands(series, period=6, stddev=2.0)

    assert bands.lower.iloc[-1] == pytest.approx(-OUTLIER_UPPER_N6, abs=1e-12)
    assert series.iloc[-1] < bands.lower.iloc[-1]
    assert bool(outside_band(series, bands).iloc[-1]) is True
    assert band_direction(series, bands).iloc[-1] == "LOWER"


def test_outside_is_a_state_not_a_crossover() -> None:
    """Three consecutive bars stay outside; none of them "crosses" from inside.

    values: twenty 0.0 then four 10.0
      idx 20: 19 zeros + one 10  -> upper 4.859   -> outside
      idx 21: 18 zeros + two 10s -> upper 7.0     -> outside
      idx 22: 17 zeros + 3x 10   -> upper 8.6413  -> outside
      idx 23: 16 zeros + 4x 10   -> upper 10.0    -> exact touch, inside
    """
    series = pd.Series([0.0] * 20 + [10.0] * 4)
    bands = bollinger_bands(series, period=20, stddev=2.0)
    flags = outside_band(series, bands)

    assert bool(flags.iloc[19]) is False
    assert bool(flags.iloc[20]) is True
    assert bool(flags.iloc[21]) is True
    assert bool(flags.iloc[22]) is True
    assert bands.upper.iloc[21] == pytest.approx(7.0)
    assert bands.upper.iloc[23] == pytest.approx(10.0)
    assert bool(flags.iloc[23]) is False


def test_nan_bands_are_never_outside() -> None:
    series = pd.Series([float(v) for v in range(30)])
    bands = bollinger_bands(series, period=20, stddev=2.0)
    flags = outside_band(series, bands)

    assert flags.dtype == bool
    assert not flags.iloc[:19].any()
    assert band_direction(series, bands).iloc[:19].isna().all()


def test_direction_series_is_object_dtype_with_none_gaps() -> None:
    series = pd.Series([0.0, 0.0, 0.0, 0.0, 0.0, 10.0])
    bands = bollinger_bands(series, period=6, stddev=2.0)
    directions = band_direction(series, bands)

    assert directions.dtype == object
    assert list(directions) == [None, None, None, None, None, "UPPER"]
