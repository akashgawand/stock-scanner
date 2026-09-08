"""Persistence layer: declarative base, ORM models, session plumbing, repositories.

Import from here rather than reaching into the submodules::

    from app.db import CandleRepo, get_session, session_scope
"""

from __future__ import annotations

from app.db.base import Base, JSONType, UtcDateTime, metadata_obj, utcnow
from app.db.models import (
    ACTIVE_SCAN_STATUSES,
    DailyCandle,
    Instrument,
    OAuthState,
    ProviderSyncState,
    ScanResult,
    ScanRun,
    ScanStatus,
    ScheduleConfig,
    UpstoxToken,
    Watchlist,
    WatchlistInstrument,
    WeeklyCandle,
)
from app.db.repositories import (
    CandleRepo,
    CandleRow,
    InstrumentDataStatusRow,
    InstrumentRecordLike,
    InstrumentRepo,
    NormalizedCandleLike,
    OAuthStateRepo,
    ScanRepo,
    ScanResultInput,
    ScheduleRepo,
    SyncStateRepo,
    TokenRepo,
    WatchlistRepo,
)
from app.db.session import (
    build_engine,
    get_engine,
    get_session,
    get_sessionmaker,
    ping,
    reset_engine,
    session_scope,
)

__all__ = [
    "ACTIVE_SCAN_STATUSES",
    "Base",
    "CandleRepo",
    "CandleRow",
    "DailyCandle",
    "Instrument",
    "InstrumentDataStatusRow",
    "InstrumentRecordLike",
    "InstrumentRepo",
    "JSONType",
    "NormalizedCandleLike",
    "OAuthState",
    "OAuthStateRepo",
    "ProviderSyncState",
    "ScanRepo",
    "ScanResult",
    "ScanResultInput",
    "ScanRun",
    "ScanStatus",
    "ScheduleConfig",
    "ScheduleRepo",
    "SyncStateRepo",
    "TokenRepo",
    "UpstoxToken",
    "UtcDateTime",
    "Watchlist",
    "WatchlistInstrument",
    "WatchlistRepo",
    "WeeklyCandle",
    "build_engine",
    "get_engine",
    "get_session",
    "get_sessionmaker",
    "metadata_obj",
    "ping",
    "reset_engine",
    "session_scope",
    "utcnow",
]
