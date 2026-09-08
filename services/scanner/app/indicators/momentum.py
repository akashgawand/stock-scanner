"""TradingView-compatible Wilder RSI and ATR indicators."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

__all__ = ["average_true_range", "relative_strength_index", "wilder_rma"]


def wilder_rma(values: pd.Series, length: int) -> pd.Series:
    """Wilder's moving average, seeded by the first complete SMA window."""
    if length < 1:
        raise ValueError("length must be >= 1")

    data = values.to_numpy(dtype="float64", copy=True)
    output = np.full(len(data), np.nan, dtype="float64")
    alpha = 1.0 / length
    previous = math.nan

    for position in range(len(data)):
        current = data[position]
        if not math.isfinite(previous):
            if position + 1 < length:
                continue
            window = data[position - length + 1 : position + 1]
            if not np.isfinite(window).all():
                continue
            previous = float(window.mean())
        elif math.isfinite(current):
            previous = alpha * current + (1.0 - alpha) * previous
        else:
            previous = math.nan
        output[position] = previous

    return pd.Series(output, index=values.index, dtype="float64")


def relative_strength_index(closes: pd.Series, length: int = 14) -> pd.Series:
    """Wilder RSI, equivalent to TradingView ``ta.rsi(close, length)``."""
    changes = closes.astype("float64").diff()
    gains = changes.clip(lower=0)
    losses = -changes.clip(upper=0)
    average_gain = wilder_rma(gains, length)
    average_loss = wilder_rma(losses, length)

    result = 100.0 - 100.0 / (1.0 + average_gain / average_loss)
    result = result.mask((average_loss == 0) & (average_gain > 0), 100.0)
    result = result.mask((average_loss == 0) & (average_gain == 0), 50.0)
    return result.astype("float64")


def average_true_range(
    highs: pd.Series,
    lows: pd.Series,
    closes: pd.Series,
    length: int = 14,
) -> pd.Series:
    """Wilder ATR, equivalent to TradingView ``ta.atr(length)``."""
    previous_close = closes.astype("float64").shift(1)
    ranges = pd.concat(
        [
            highs.astype("float64") - lows.astype("float64"),
            (highs.astype("float64") - previous_close).abs(),
            (lows.astype("float64") - previous_close).abs(),
        ],
        axis=1,
    )
    true_range = ranges.max(axis=1, skipna=True)
    return wilder_rma(true_range, length)
