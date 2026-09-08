"""Pure indicator maths for the purple-setup scanner.

Nothing here imports FastAPI, SQLAlchemy, httpx or any data provider — the
functions take and return pandas objects only, so they are equally usable from
the API, from a CSV fixture and from a unit test.
"""

from __future__ import annotations

from app.indicators.bollinger import (
    BollingerBands,
    band_direction,
    bollinger_bands,
    outside_band,
)
from app.indicators.distance import distance_column, distance_frame, distance_percent
from app.indicators.ema import ema_column, ema_frame, tradingview_ema

__all__ = [
    "BollingerBands",
    "band_direction",
    "bollinger_bands",
    "distance_column",
    "distance_frame",
    "distance_percent",
    "ema_column",
    "ema_frame",
    "outside_band",
    "tradingview_ema",
]
