"""Scan calendar, data contract and calculation engine.

Import submodules directly (``from app.scans.engine import scan_symbol``) or use
the names re-exported here. Nothing under ``app.scans`` depends on the web,
database or provider layers.
"""

from __future__ import annotations

from app.scans.calendar import (
    is_session_complete,
    latest_completed_sessions,
    parse_finalization,
)
from app.scans.engine import build_indicator_frame, scan_symbol, scan_universe
from app.scans.types import (
    BandDirection,
    Candle,
    LaneMix,
    LaneValues,
    ScanWindow,
    SetupCandle,
    SymbolScanResult,
)

__all__ = [
    "BandDirection",
    "Candle",
    "LaneMix",
    "LaneValues",
    "ScanWindow",
    "SetupCandle",
    "SymbolScanResult",
    "build_indicator_frame",
    "is_session_complete",
    "latest_completed_sessions",
    "parse_finalization",
    "scan_symbol",
    "scan_universe",
]
