"""SMA-seeded exponential moving average used by the scanner.

The seed is the mean of the first ``length`` observations; earlier output is
NaN. Subsequent values use alpha = 2 / (length + 1). After a NaN, the
implementation re-seeds from the next complete trailing window.

``tradingview_ema`` is the existing public name. Local reference tests establish
this recurrence, not external TradingView parity. Keep the model stable until
an export with matching input prices, history start, timeframe and Pine version
establishes the required behavior; see docs/PARITY.md. On clean input this
model differs from pandas' first-observation-seeded ``ewm(adjust=False)``.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

import numpy as np
import pandas as pd

__all__ = ["ema_column", "ema_frame", "tradingview_ema"]


def ema_column(length: int) -> str:
    """Canonical column name for an EMA of ``length`` bars."""
    return f"ema_{int(length)}"


def _as_float_array(values: Sequence[float] | pd.Series) -> tuple[np.ndarray, pd.Index]:
    """Return a contiguous float64 copy of ``values`` plus the index to emit."""
    if isinstance(values, pd.Series):
        index = values.index
        data = values.to_numpy(dtype="float64", copy=True)
    else:
        data = np.asarray(list(values), dtype="float64")
        index = pd.RangeIndex(len(data))
    return np.ascontiguousarray(data), index


def tradingview_ema(values: Sequence[float] | pd.Series, length: int) -> pd.Series:
    """EMA using the project's SMA seed, not pandas' first-observation seed.

    Parameters
    ----------
    values:
        Source series (daily closes for this scanner). A ``pd.Series`` keeps its
        index; a plain sequence gets a ``RangeIndex``.
    length:
        EMA period, must be >= 1.

    Returns
    -------
    pd.Series
        ``float64`` series the same length as the input. The first
        ``length - 1`` entries are ``NaN``; entry ``length - 1`` is the simple
        mean of the first ``length`` observations; later entries follow the
        smoothing recurrence.
    """
    if length < 1:
        raise ValueError("length must be >= 1")

    data, index = _as_float_array(values)
    out = np.full(data.shape[0], np.nan, dtype="float64")
    n = data.shape[0]
    if n == 0 or n < length:
        return pd.Series(out, index=index, dtype="float64")

    alpha = 2.0 / (length + 1.0)
    one_minus_alpha = 1.0 - alpha
    prev = np.nan

    for j in range(length - 1, n):
        if np.isnan(prev):
            # Seed (or re-seed after a gap) from the trailing simple moving average.
            window = data[j - length + 1 : j + 1]
            seed = float(window.mean())
            out[j] = seed
            prev = seed
        else:
            current = data[j]
            value = alpha * current + one_minus_alpha * prev
            out[j] = value
            prev = value

    return pd.Series(out, index=index, dtype="float64")


def ema_frame(closes: pd.Series, lengths: Iterable[int]) -> pd.DataFrame:
    """EMAs for several lengths at once, one column per length.

    Columns are named ``ema_{length}`` and the frame shares ``closes``' index.
    """
    ordered = [int(n) for n in lengths]
    frame = pd.DataFrame(index=closes.index)
    for length in ordered:
        frame[ema_column(length)] = tradingview_ema(closes, length)
    return frame
