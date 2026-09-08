from __future__ import annotations

import pandas as pd
import pytest
from app.indicators.momentum import average_true_range, relative_strength_index


def test_rsi_reaches_100_for_a_persistent_gain() -> None:
    closes = pd.Series([float(value) for value in range(1, 20)])

    result = relative_strength_index(closes, 14)

    assert result.iloc[-1] == 100.0
    assert result.iloc[:14].isna().all()


def test_atr_uses_wilder_smoothing() -> None:
    highs = pd.Series([11.0, 13.0, 14.0, 15.0])
    lows = pd.Series([9.0, 10.0, 11.0, 12.0])
    closes = pd.Series([10.0, 12.0, 13.0, 14.0])

    result = average_true_range(highs, lows, closes, 3)

    assert result.iloc[2] == pytest.approx(8.0 / 3.0)
    assert result.iloc[3] == pytest.approx((8.0 / 3.0) * (2.0 / 3.0) + 1.0)
