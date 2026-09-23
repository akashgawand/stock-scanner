"""SQLAlchemy ORM models — the scanner's persistent schema.

Design rules that apply to every table here:

* Timestamps use :class:`~app.db.base.UtcDateTime`, so every ``datetime`` that
  crosses this boundary is timezone-aware UTC on PostgreSQL *and* SQLite.
* JSON columns use :data:`~app.db.base.JSONType` (``JSONB`` on PostgreSQL).
* Money-precision numbers use ``Numeric``; the repositories normalise them to
  ``float`` on the way out so the scan engine never sees a ``Decimal``.
* Defaults are Python-side, never server-side, so the schema is identical on
  both backends and Alembic autogenerate stays quiet.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    Date,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, BigIntPk, JSONType, UtcDateTime, utcnow

__all__ = [
    "ACTIVE_SCAN_STATUSES",
    "DailyCandle",
    "FundamentalSnapshot",
    "Instrument",
    "OAuthState",
    "ProviderSyncState",
    "ScanResult",
    "ScanRun",
    "ScanStatus",
    "ScheduleConfig",
    "SyncRun",
    "SyncStatus",
    "UpstoxToken",
    "Watchlist",
    "WatchlistInstrument",
    "WeeklyCandle",
]


class ScanStatus(StrEnum):
    """Lifecycle of a scan run. Stored as a plain string column."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"


#: Statuses that mean "this run still owns the watchlist".
ACTIVE_SCAN_STATUSES: tuple[str, ...] = (ScanStatus.PENDING, ScanStatus.RUNNING)


class SyncStatus(StrEnum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


ACTIVE_SYNC_STATUSES: tuple[str, ...] = (SyncStatus.PENDING, SyncStatus.RUNNING)


# ---------------------------------------------------------------------------
# Instrument master
# ---------------------------------------------------------------------------


class Instrument(Base):
    """One row of the provider's instrument master (Upstox ``complete.json``)."""

    __tablename__ = "instruments"
    __table_args__ = (
        UniqueConstraint("instrument_key", name="uq_instruments_instrument_key"),
        Index("ix_instruments_symbol", "symbol"),
        Index("ix_instruments_isin", "isin"),
        Index("ix_instruments_symbol_exchange_active", "symbol", "exchange", "active"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(16), nullable=False)
    instrument_key: Mapped[str] = mapped_column(String(128), nullable=False)
    exchange: Mapped[str] = mapped_column(String(32), nullable=False)
    segment: Mapped[str] = mapped_column(String(32), nullable=False)
    symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    isin: Mapped[str | None] = mapped_column(String(32), nullable=True)
    instrument_type: Mapped[str] = mapped_column(String(32), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    raw_metadata: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    refreshed_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Instrument {self.instrument_key} {self.symbol}>"


# ---------------------------------------------------------------------------
# Market data
# ---------------------------------------------------------------------------


class DailyCandle(Base):
    """A completed daily OHLCV bar for one instrument on one NSE session."""

    __tablename__ = "daily_candles"
    __table_args__ = (
        UniqueConstraint(
            "instrument_key",
            "session_date",
            name="uq_daily_candles_instrument_key_session_date",
        ),
        Index("ix_daily_candles_instrument_key", "instrument_key"),
        Index("ix_daily_candles_instrument_key_session_date", "instrument_key", "session_date"),
    )

    id: Mapped[int] = mapped_column(BigIntPk, primary_key=True, autoincrement=True)
    instrument_key: Mapped[str] = mapped_column(
        String(128),
        ForeignKey(
            "instruments.instrument_key",
            ondelete="CASCADE",
            name="fk_daily_candles_instrument_key_instruments",
        ),
        nullable=False,
    )
    symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    session_date: Mapped[date] = mapped_column(Date, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    open: Mapped[Any] = mapped_column(Numeric(20, 6), nullable=False)
    high: Mapped[Any] = mapped_column(Numeric(20, 6), nullable=False)
    low: Mapped[Any] = mapped_column(Numeric(20, 6), nullable=False)
    close: Mapped[Any] = mapped_column(Numeric(20, 6), nullable=False)
    volume: Mapped[Any] = mapped_column(Numeric(24, 4), nullable=False, default=0)
    open_interest: Mapped[Any | None] = mapped_column(Numeric(24, 4), nullable=True)
    provider: Mapped[str] = mapped_column(String(16), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<DailyCandle {self.instrument_key} {self.session_date}>"


class WeeklyCandle(Base):
    """One Upstox weekly OHLCV bar, keyed by the provider's week-start date."""

    __tablename__ = "weekly_candles"
    __table_args__ = (
        UniqueConstraint(
            "instrument_key",
            "session_date",
            name="uq_weekly_candles_instrument_key_session_date",
        ),
        Index("ix_weekly_candles_instrument_key", "instrument_key"),
        Index("ix_weekly_candles_instrument_key_session_date", "instrument_key", "session_date"),
    )

    id: Mapped[int] = mapped_column(BigIntPk, primary_key=True, autoincrement=True)
    instrument_key: Mapped[str] = mapped_column(
        String(128),
        ForeignKey(
            "instruments.instrument_key",
            ondelete="CASCADE",
            name="fk_weekly_candles_instrument_key_instruments",
        ),
        nullable=False,
    )
    symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    session_date: Mapped[date] = mapped_column(Date, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    open: Mapped[Any] = mapped_column(Numeric(20, 6), nullable=False)
    high: Mapped[Any] = mapped_column(Numeric(20, 6), nullable=False)
    low: Mapped[Any] = mapped_column(Numeric(20, 6), nullable=False)
    close: Mapped[Any] = mapped_column(Numeric(20, 6), nullable=False)
    volume: Mapped[Any] = mapped_column(Numeric(24, 4), nullable=False, default=0)
    open_interest: Mapped[Any | None] = mapped_column(Numeric(24, 4), nullable=True)
    provider: Mapped[str] = mapped_column(String(16), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<WeeklyCandle {self.instrument_key} {self.session_date}>"


class FundamentalSnapshot(Base):
    """Reusable normalized company fundamentals keyed by ISIN."""

    __tablename__ = "fundamental_snapshots"

    isin: Mapped[str] = mapped_column(String(32), primary_key=True)
    income_statement: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    key_ratios: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, nullable=False, default=list)
    fetched_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)


# ---------------------------------------------------------------------------
# Watchlists
# ---------------------------------------------------------------------------


class Watchlist(Base):
    """A named set of instruments the user scans together."""

    __tablename__ = "watchlists"
    __table_args__ = (
        UniqueConstraint("name", name="uq_watchlists_name"),
        UniqueConstraint("preset_slug", name="uq_watchlists_preset_slug"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    preset_slug: Mapped[str | None] = mapped_column(String(160), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UtcDateTime, nullable=False, default=utcnow, onupdate=utcnow
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Watchlist {self.id} {self.name!r}>"


class WatchlistInstrument(Base):
    """Membership row linking a watchlist to one provider instrument key."""

    __tablename__ = "watchlist_instruments"
    __table_args__ = (
        UniqueConstraint(
            "watchlist_id",
            "instrument_key",
            name="uq_watchlist_instruments_watchlist_id_instrument_key",
        ),
        Index("ix_watchlist_instruments_watchlist_id", "watchlist_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    watchlist_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey(
            "watchlists.id",
            ondelete="CASCADE",
            name="fk_watchlist_instruments_watchlist_id_watchlists",
        ),
        nullable=False,
    )
    instrument_key: Mapped[str] = mapped_column(String(128), nullable=False)
    added_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<WatchlistInstrument wl={self.watchlist_id} {self.instrument_key}>"


# ---------------------------------------------------------------------------
# Scans
# ---------------------------------------------------------------------------


class SyncRun(Base):
    """One durable request to refresh a watchlist's candle data."""

    __tablename__ = "sync_runs"
    __table_args__ = (
        Index("ix_sync_runs_watchlist_id", "watchlist_id"),
        Index("ix_sync_runs_status_created_at", "status", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=SyncStatus.PENDING)
    watchlist_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey(
            "watchlists.id",
            ondelete="SET NULL",
            name="fk_sync_runs_watchlist_id_watchlists",
        ),
        nullable=True,
    )
    instrument_keys: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    full: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    timeframe: Mapped[str] = mapped_column(String(8), nullable=False, default="day")
    symbols_requested: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    symbols_synced: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    symbols_failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    candles_upserted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failures: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, nullable=False, default=list)
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    rate_limited_until: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)


class ScanRun(Base):
    """One execution of the purple-setup scan, with its parameter snapshot."""

    __tablename__ = "scan_runs"
    __table_args__ = (
        Index("ix_scan_runs_watchlist_id", "watchlist_id"),
        Index("ix_scan_runs_status_created_at", "status", "created_at"),
        Index("ix_scan_runs_watchlist_id_created_at", "watchlist_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=ScanStatus.PENDING)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    strategy_id: Mapped[str] = mapped_column(String(64), nullable=False, default="purple_setup")
    strategy_config: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    started_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)
    as_of_session: Mapped[date | None] = mapped_column(Date, nullable=True)
    sessions_checked: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    lookback_sessions: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    comparison_bars: Mapped[int] = mapped_column(Integer, nullable=False, default=248)
    bb_period: Mapped[int] = mapped_column(Integer, nullable=False, default=20)
    # ``asdecimal=False`` so the API layer can hand this straight to a float
    # field without a Decimal round-trip on PostgreSQL.
    bb_stddev: Mapped[float] = mapped_column(
        Numeric(6, 3, asdecimal=False), nullable=False, default=2.0
    )
    minimum_fast_lanes: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    symbols_requested: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    symbols_scanned: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    symbols_matched: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    watchlist_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey(
            "watchlists.id",
            ondelete="SET NULL",
            name="fk_scan_runs_watchlist_id_watchlists",
        ),
        nullable=True,
    )
    heartbeat_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<ScanRun {self.id} {self.status}>"


class ScanResult(Base):
    """Per-instrument verdict produced by one scan run."""

    __tablename__ = "scan_results"
    __table_args__ = (
        UniqueConstraint(
            "scan_run_id",
            "instrument_key",
            name="uq_scan_results_scan_run_id_instrument_key",
        ),
        Index("ix_scan_results_scan_run_id", "scan_run_id"),
        Index("ix_scan_results_scan_run_id_matched", "scan_run_id", "matched"),
    )

    id: Mapped[int] = mapped_column(BigIntPk, primary_key=True, autoincrement=True)
    scan_run_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "scan_runs.id",
            ondelete="CASCADE",
            name="fk_scan_results_scan_run_id_scan_runs",
        ),
        nullable=False,
    )
    instrument_key: Mapped[str] = mapped_column(String(128), nullable=False)
    symbol: Mapped[str] = mapped_column(String(64), nullable=False)
    matched: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    diagnostic_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    diagnostic_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    latest_data_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    calculation_payload: Mapped[dict[str, Any]] = mapped_column(
        JSONType, nullable=False, default=dict
    )
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<ScanResult {self.symbol} matched={self.matched}>"


# ---------------------------------------------------------------------------
# Provider auth
# ---------------------------------------------------------------------------


class UpstoxToken(Base):
    """Encrypted provider access token, one row per provider account.

    The token is only ever persisted as ciphertext. There is deliberately no
    ``__repr__`` that could leak the bytes into a log line or traceback.
    """

    __tablename__ = "upstox_tokens"
    __table_args__ = (UniqueConstraint("provider", name="uq_upstox_tokens_provider"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(16), nullable=False, default="UPSTOX")
    upstox_user_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    access_token_encrypted: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    token_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UtcDateTime, nullable=False, default=utcnow, onupdate=utcnow
    )
    raw_metadata: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)


class OAuthState(Base):
    """Single-use CSRF state for the Upstox authorization-code flow."""

    __tablename__ = "oauth_states"
    __table_args__ = (UniqueConstraint("state", name="uq_oauth_states_state"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    state: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    redirect_after: Mapped[str | None] = mapped_column(String(512), nullable=True)
    consumed_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)


# ---------------------------------------------------------------------------
# Scheduling & sync bookkeeping
# ---------------------------------------------------------------------------


class ScheduleConfig(Base):
    """Singleton row (``id == 1``) holding the daily scan schedule."""

    __tablename__ = "schedule_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    time_of_day: Mapped[str] = mapped_column(String(5), nullable=False, default="16:30")
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="Asia/Kolkata")
    strategy_id: Mapped[str] = mapped_column(String(64), nullable=False, default="purple_setup")
    watchlist_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey(
            "watchlists.id",
            ondelete="SET NULL",
            name="fk_schedule_config_watchlist_id_watchlists",
        ),
        nullable=True,
    )
    last_run_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    last_run_session: Mapped[date | None] = mapped_column(Date, nullable=True)
    last_run_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_run_error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        UtcDateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class ProviderSyncState(Base):
    """Small key/value store for sync bookkeeping (cursors, refresh stamps)."""

    __tablename__ = "provider_sync_state"
    __table_args__ = (UniqueConstraint("key", name="uq_provider_sync_state_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(128), nullable=False)
    value: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    updated_at: Mapped[datetime] = mapped_column(
        UtcDateTime, nullable=False, default=utcnow, onupdate=utcnow
    )
