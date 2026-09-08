"""Bollinger Bands over an EMA-distance histogram.

The scanner runs a separate 20-bar, 2-sigma band set on each *fast* distance
histogram (``distance_10``, ``distance_20``, ``distance_50``)::

    basis_N     = SMA(distance_N, 20)
    deviation_N = population stdev(distance_N, 20)     # ddof = 0
    upper_N     = basis_N + 2.0 * deviation_N
    lower_N     = basis_N - 2.0 * deviation_N

Two decisions are load-bearing and are asserted by the unit tests:

**Population, not sample, standard deviation.** Pine's ``ta.stdev`` divides the
sum of squared deviations by ``length``, not ``length - 1``; it is the biased
estimator. Using ``ddof=1`` (NumPy's and pandas' default for ``Series.std``)
widens every band by a factor of ``sqrt(20/19) ~= 1.0263`` and would silently
suppress marginal setups. The rolling statistics are computed two-pass over
explicit windows — the same arithmetic Pine's documented ``pine_stdev`` loop
performs — rather than through an online/streaming accumulator, so hand-computed
expectations match to full float64 precision.

**"Outside" is a state, not a crossover.** ``distance > upper`` or
``distance < lower`` is evaluated independently on every bar. It does not care
what the previous bar did, so a histogram that stays outside for five sessions is
outside on all five. Both comparisons are **strict**: a value sitting exactly on a
band is *inside*.

Bands need ``period`` valid observations; before that they are ``NaN``, and a
``NaN`` band makes both comparisons ``False`` (never outside).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view

__all__ = [
    "BollingerBands",
    "band_direction",
    "bollinger_bands",
    "outside_band",
]

#: Values ``band_direction`` may emit alongside ``None``.
UPPER = "UPPER"
LOWER = "LOWER"


@dataclass(frozen=True, slots=True)
class BollingerBands:
    """Basis, envelope and raw deviation for one histogram lane."""

    basis: pd.Series
    upper: pd.Series
    lower: pd.Series
    deviation: pd.Series


def _rolling_mean_and_population_std(
    values: np.ndarray, period: int
) -> tuple[np.ndarray, np.ndarray]:
    """Two-pass rolling mean and ddof=0 stdev, NaN until ``period`` observations."""
    size = values.shape[0]
    basis = np.full(size, np.nan, dtype="float64")
    deviation = np.full(size, np.nan, dtype="float64")
    if size < period:
        return basis, deviation

    windows = sliding_window_view(values, period)
    means = windows.mean(axis=1)
    squared = (windows - means[:, None]) ** 2
    stdevs = np.sqrt(squared.mean(axis=1))

    basis[period - 1 :] = means
    deviation[period - 1 :] = stdevs
    return basis, deviation


def bollinger_bands(series: pd.Series, period: int = 20, stddev: float = 2.0) -> BollingerBands:
    """20-bar / 2-sigma bands over ``series`` using population standard deviation."""
    if period < 2:
        raise ValueError("period must be >= 2")
    if stddev <= 0:
        raise ValueError("stddev must be > 0")

    index = series.index
    values = np.ascontiguousarray(series.to_numpy(dtype="float64", copy=True))
    basis_arr, deviation_arr = _rolling_mean_and_population_std(values, period)

    basis = pd.Series(basis_arr, index=index, dtype="float64")
    deviation = pd.Series(deviation_arr, index=index, dtype="float64")
    return BollingerBands(
        basis=basis,
        upper=basis + stddev * deviation,
        lower=basis - stddev * deviation,
        deviation=deviation,
    )


def _aligned(series: pd.Series, bands: BollingerBands) -> tuple[pd.Series, pd.Series]:
    upper = bands.upper
    lower = bands.lower
    if not series.index.equals(upper.index):
        upper = upper.reindex(series.index)
        lower = lower.reindex(series.index)
    return upper, lower


def outside_band(series: pd.Series, bands: BollingerBands) -> pd.Series:
    """``True`` where the value is strictly beyond either band.

    A bar exactly on a band, or any bar whose band is ``NaN``, is ``False``.
    """
    upper, lower = _aligned(series, bands)
    above = series > upper
    below = series < lower
    return (above | below).astype(bool)


def band_direction(series: pd.Series, bands: BollingerBands) -> pd.Series:
    """``"UPPER"`` / ``"LOWER"`` / ``None`` per bar, mirroring :func:`outside_band`."""
    upper, lower = _aligned(series, bands)
    result = pd.Series([None] * len(series), index=series.index, dtype=object)
    result[(series > upper).astype(bool)] = UPPER
    result[(series < lower).astype(bool)] = LOWER
    return result
