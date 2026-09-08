"""Distance-from-EMA histograms: real, unscaled percentages."""

from __future__ import annotations

import math

import pandas as pd
import pytest
from app.indicators.distance import distance_frame, distance_percent
from app.indicators.ema import ema_frame


def test_distance_percent_basic_values() -> None:
    close = pd.Series([110.0, 90.0, 100.0, 250.0])
    ema = pd.Series([100.0, 100.0, 100.0, 200.0])

    result = distance_percent(close, ema)

    assert result.iloc[0] == pytest.approx(10.0)
    assert result.iloc[1] == pytest.approx(-10.0)
    assert result.iloc[2] == pytest.approx(0.0)
    assert result.iloc[3] == pytest.approx(25.0)


def test_distance_is_not_normalised_or_soft_capped() -> None:
    """A 300% gap reports 300.0 — the Pine indicator's drawing-only lane
    normalisation and soft cap must never leak into the decision path."""
    close = pd.Series([400.0])
    ema = pd.Series([100.0])

    assert distance_percent(close, ema).iloc[0] == pytest.approx(300.0)


def test_zero_ema_yields_nan_not_infinity() -> None:
    close = pd.Series([100.0, 100.0])
    ema = pd.Series([0.0, 50.0])

    result = distance_percent(close, ema)

    assert math.isnan(result.iloc[0])
    assert result.iloc[1] == pytest.approx(100.0)


def test_nan_ema_yields_nan() -> None:
    close = pd.Series([100.0, 100.0])
    ema = pd.Series([float("nan"), 50.0])

    result = distance_percent(close, ema)

    assert math.isnan(result.iloc[0])
    assert result.iloc[1] == pytest.approx(100.0)


def test_distance_frame_columns_and_index(fixture_stock: list) -> None:
    closes = pd.Series(
        [candle.close for candle in fixture_stock],
        index=pd.Index([candle.session_date for candle in fixture_stock]),
        dtype="float64",
    )
    lengths = (10, 20, 50, 200, 800)
    emas = ema_frame(closes, lengths)

    frame = distance_frame(closes, emas, lengths)

    assert list(frame.columns) == [f"distance_{n}" for n in lengths]
    assert frame.index.equals(closes.index)
    for length in lengths:
        expected = distance_percent(closes, emas[f"ema_{length}"])
        pd.testing.assert_series_equal(
            frame[f"distance_{length}"],
            expected.rename(f"distance_{length}"),
        )


def test_distance_frame_rejects_missing_ema_column() -> None:
    closes = pd.Series([1.0, 2.0, 3.0])
    emas = ema_frame(closes, [2])

    with pytest.raises(KeyError, match="ema_5"):
        distance_frame(closes, emas, [2, 5])


def test_warm_up_of_ema_propagates_to_distance() -> None:
    closes = pd.Series([10.0, 11.0, 12.0, 13.0])
    emas = ema_frame(closes, [3])

    frame = distance_frame(closes, emas, [3])

    assert frame["distance_3"].iloc[:2].isna().all()
    assert frame["distance_3"].iloc[2] == pytest.approx((12.0 - 11.0) / 11.0 * 100.0)
