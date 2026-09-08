"""Percentage distance of price from an EMA — the scanner's histogram source.

For every EMA lane ``N`` the strategy plots::

    distance_N = ((close - EMA_N) / EMA_N) * 100

These are **real, unscaled percentages**. The original Pine indicator additionally
normalised each lane and soft-capped the extremes so that five histograms of very
different amplitudes could share one pane. Those are *drawing-only* transforms:
they change the picture, never the decision. They are deliberately absent here —
introducing them would silently change which candles qualify.

A zero EMA cannot produce a meaningful percentage, so it yields ``NaN`` rather
than an infinity that would later compare ``True`` against a band.
"""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np
import pandas as pd

__all__ = ["distance_column", "distance_frame", "distance_percent"]


def distance_column(length: int) -> str:
    """Canonical column name for the distance histogram of an EMA lane."""
    return f"distance_{int(length)}"


def distance_percent(close: pd.Series, ema: pd.Series) -> pd.Series:
    """``((close - ema) / ema) * 100`` with zero/non-finite EMAs mapped to NaN."""
    close_f = close.astype("float64")
    ema_f = ema.astype("float64")
    if not close_f.index.equals(ema_f.index):
        ema_f = ema_f.reindex(close_f.index)

    denominator = ema_f.where(np.isfinite(ema_f) & (ema_f != 0.0))
    distance = ((close_f - denominator) / denominator) * 100.0
    return distance.replace([np.inf, -np.inf], np.nan).astype("float64")


def distance_frame(closes: pd.Series, emas: pd.DataFrame, lengths: Iterable[int]) -> pd.DataFrame:
    """Distance histograms for several EMA lanes, one ``distance_{n}`` column each.

    ``emas`` must contain an ``ema_{n}`` column for every requested length.
    """
    frame = pd.DataFrame(index=closes.index)
    for raw in lengths:
        length = int(raw)
        source = f"ema_{length}"
        if source not in emas.columns:
            raise KeyError(f"missing EMA column {source!r} for distance lane {length}")
        frame[distance_column(length)] = distance_percent(closes, emas[source])
    return frame
