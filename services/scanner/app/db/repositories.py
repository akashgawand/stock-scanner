"""Repositories — the only place the rest of the app talks SQL.

Every method takes and returns plain Python values. In particular:

* All ``datetime`` values are timezone-aware UTC.
* Every ``Numeric`` column is normalised to ``float`` on the way out, because
  PostgreSQL hands back ``Decimal`` while SQLite hands back ``float`` and the
  scan engine must never have to care.
* Bulk writes are dialect-aware upserts (``ON CONFLICT DO UPDATE`` on both
  PostgreSQL and SQLite) chunked so a multi-year, multi-hundred-symbol
  backfill never builds one enormous statement.

Repositories flush but never commit — the caller's ``get_session`` /
``session_scope`` owns the transaction boundary.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any, Literal, Protocol, cast
from uuid import UUID, uuid4

from sqlalchemy import Table, and_, case, delete, func, insert, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.core.config import IST
from app.core.errors import ConflictError, ErrorCode, NotFoundError
from app.data_providers.instruments import EQUITY_INSTRUMENT_TYPES
from app.db.base import utcnow
from app.db.models import (
    ACTIVE_SCAN_STATUSES,
    ACTIVE_SYNC_STATUSES,
    DailyCandle,
    FundamentalSnapshot,
    Instrument,
    OAuthState,
    ProviderSyncState,
    ScanResult,
    ScanRun,
    ScanStatus,
    ScheduleConfig,
    SyncRun,
    SyncStatus,
    UpstoxToken,
    Watchlist,
    WatchlistInstrument,
    WeeklyCandle,
)
from app.scans.calendar import candle_finalization

__all__ = [
    "CandleRepo",
    "CandleRow",
    "FundamentalSnapshotRepo",
    "InstrumentDataStatusRow",
    "InstrumentRecordLike",
    "InstrumentRepo",
    "NormalizedCandleLike",
    "OAuthStateRepo",
    "ScanRepo",
    "ScanResultInput",
    "ScheduleRepo",
    "SyncRunRepo",
    "SyncStateRepo",
    "TokenRepo",
    "WatchlistRepo",
]


# ---------------------------------------------------------------------------
# Structural types
# ---------------------------------------------------------------------------


class InstrumentRecordLike(Protocol):
    """Shape of one instrument-master row (see ``data_providers.InstrumentRecord``)."""

    provider: str
    instrument_key: str
    exchange: str
    segment: str
    symbol: str
    name: str
    instrument_type: str
    isin: str | None
    active: bool
    raw_metadata: dict[str, Any]


class NormalizedCandleLike(Protocol):
    """Shape of one normalised daily candle (see ``data_providers.NormalizedCandle``)."""

    instrument_key: str
    symbol: str
    session_date: date
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    open_interest: float | None
    provider: str
    fetched_at: datetime


class FundamentalSnapshotRepo:
    """Persist and reuse normalized quarterly company data."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def fresh_many(
        self, isins: Sequence[str], *, max_age: timedelta
    ) -> dict[str, FundamentalSnapshot]:
        if not isins:
            return {}
        cutoff = utcnow() - max_age
        stmt = select(FundamentalSnapshot).where(
            FundamentalSnapshot.isin.in_(set(isins)),
            FundamentalSnapshot.fetched_at >= cutoff,
        )
        return {row.isin: row for row in self.session.scalars(stmt)}

    def upsert(
        self,
        isin: str,
        *,
        income_statement: dict[str, Any],
        key_ratios: list[dict[str, Any]],
    ) -> FundamentalSnapshot:
        normalized = isin.strip().upper()
        snapshot = self.session.get(FundamentalSnapshot, normalized)
        if snapshot is None:
            snapshot = FundamentalSnapshot(isin=normalized)
            self.session.add(snapshot)
        snapshot.income_statement = income_statement
        snapshot.key_ratios = key_ratios
        snapshot.fetched_at = utcnow()
        self.session.flush()
        return snapshot


@dataclass(frozen=True, slots=True)
class CandleRow:
    """A stored candle flattened to plain floats.

    Field names line up with ``app.scans.types.Candle`` so a row can be fed
    straight into the engine: ``Candle(**asdict(row))``.
    """

    session_date: date
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(frozen=True, slots=True)
class InstrumentDataStatusRow:
    """Coverage summary for one instrument, feeding ``InstrumentDataStatus``."""

    instrument_key: str
    symbol: str
    candle_count: int
    first_session: date | None
    latest_session: date | None


@dataclass(frozen=True, slots=True)
class ScanResultInput:
    """One engine verdict, ready to be persisted as a ``scan_results`` row."""

    instrument_key: str
    symbol: str
    matched: bool
    diagnostic_code: str | None = None
    diagnostic_message: str | None = None
    latest_data_date: date | None = None
    calculation_payload: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

#: PostgreSQL tops out at 65535 bind parameters per statement; stay well under.
_MAX_BIND_PARAMS = 20_000
#: Default rows per bulk-upsert statement.
_DEFAULT_CHUNK = 1000
#: Rows per ``IN (...)`` predicate.
_IN_CHUNK = 500

#: Exchange / segment / type values that count as "NSE cash equity or index".
#:
#: The equity half is derived from the ingest filter rather than restated, so a
#: series the sync accepts can never be one that symbol resolution silently
#: drops. See :data:`app.data_providers.instruments.EQUITY_INSTRUMENT_TYPES`.
NSE_EXCHANGES: tuple[str, ...] = ("NSE", "NSE_EQ", "NSE_INDEX")
NSE_SEGMENTS: tuple[str, ...] = ("NSE_EQ", "NSE_INDEX")
EQUITY_TYPES: tuple[str, ...] = tuple(sorted(EQUITY_INSTRUMENT_TYPES))
EQUITY_INDEX_TYPES: tuple[str, ...] = (*EQUITY_TYPES, "INDEX")

#: Core tables used by the bulk-upsert helpers. ``Model.__table__`` is declared
#: as ``FromClause``, so it is narrowed once here instead of at every call site.
_INSTRUMENTS: Table = cast(Table, Instrument.__table__)
_DAILY_CANDLES: Table = cast(Table, DailyCandle.__table__)
_WEEKLY_CANDLES: Table = cast(Table, WeeklyCandle.__table__)
_SCAN_RESULTS: Table = cast(Table, ScanResult.__table__)
_PROVIDER_SYNC_STATE: Table = cast(Table, ProviderSyncState.__table__)


def _to_float(value: Any, default: float = 0.0) -> float:
    """Normalise ``Decimal`` / ``int`` / ``str`` / ``None`` to ``float``."""
    if value is None:
        return default
    if type(value) is float:
        return value
    return float(value)


def _chunks(seq: Sequence[Any], size: int) -> Iterator[Sequence[Any]]:
    for start in range(0, len(seq), size):
        yield seq[start : start + size]


def _safe_chunk_size(column_count: int, requested: int = _DEFAULT_CHUNK) -> int:
    if column_count <= 0:
        return requested
    return max(1, min(requested, _MAX_BIND_PARAMS // column_count))


def _like_escape(value: str) -> str:
    """Escape LIKE wildcards so user input cannot turn into a pattern."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _dialect_name(session: Session) -> str:
    bind = session.get_bind()
    return bind.dialect.name


def _portable_upsert(
    session: Session,
    table: Table,
    rows: Sequence[dict[str, Any]],
    index_elements: Sequence[str],
    update_columns: Sequence[str],
) -> int:
    """Update-then-insert fallback for dialects without ``ON CONFLICT``."""
    for row in rows:
        predicate = and_(*[table.c[name] == row[name] for name in index_elements])
        values = {name: row[name] for name in update_columns}
        result = session.execute(update(table).where(predicate).values(**values))
        if not result.rowcount:
            session.execute(insert(table).values(**row))
    return len(rows)


def _conflict_upsert_stmt(
    dialect: str,
    table: Table,
    values: list[dict[str, Any]],
    index_elements: Sequence[str],
    update_columns: Sequence[str],
) -> Any:
    """Build ``INSERT ... ON CONFLICT DO UPDATE`` for PostgreSQL or SQLite.

    The two dialects expose the same construct through different ``Insert``
    classes, so the statement is built dynamically rather than branching twice.
    """
    inserter: Any = pg_insert if dialect == "postgresql" else sqlite_insert
    stmt = inserter(table).values(values)
    return stmt.on_conflict_do_update(
        index_elements=list(index_elements),
        set_={name: getattr(stmt.excluded, name) for name in update_columns},
    )


def _upsert(
    session: Session,
    table: Table,
    rows: Sequence[dict[str, Any]],
    *,
    index_elements: Sequence[str],
    update_columns: Sequence[str],
    chunk_size: int = _DEFAULT_CHUNK,
) -> int:
    """Chunked, dialect-aware ``INSERT ... ON CONFLICT DO UPDATE``.

    Returns the number of rows written (inserted **or** updated).
    """
    if not rows:
        return 0
    dialect = _dialect_name(session)
    size = _safe_chunk_size(len(rows[0]), chunk_size)
    written = 0
    for chunk in _chunks(rows, size):
        if dialect in {"postgresql", "sqlite"}:
            session.execute(
                _conflict_upsert_stmt(dialect, table, list(chunk), index_elements, update_columns)
            )
        else:  # pragma: no cover - only PostgreSQL and SQLite are supported
            _portable_upsert(session, table, chunk, index_elements, update_columns)
        written += len(chunk)
    return written


def _dedupe(rows: Iterable[dict[str, Any]], key_columns: Sequence[str]) -> list[dict[str, Any]]:
    """Collapse rows sharing a conflict key, keeping the last one.

    ``ON CONFLICT DO UPDATE`` refuses to touch the same row twice inside one
    statement, so duplicates must be resolved before the statement is built.
    """
    collected: dict[tuple[Any, ...], dict[str, Any]] = {}
    for row in rows:
        collected[tuple(row[name] for name in key_columns)] = row
    return list(collected.values())


# ---------------------------------------------------------------------------
# Instruments
# ---------------------------------------------------------------------------


class InstrumentRepo:
    """Reads and writes the provider instrument master."""

    _UPDATE_COLUMNS = (
        "provider",
        "exchange",
        "segment",
        "symbol",
        "name",
        "isin",
        "instrument_type",
        "active",
        "raw_metadata",
        "refreshed_at",
    )

    def __init__(self, session: Session) -> None:
        self.session = session

    def upsert_many(self, records: Sequence[InstrumentRecordLike]) -> int:
        """Insert or refresh instrument rows. Returns the number written."""
        if not records:
            return 0
        now = utcnow()
        rows = [
            {
                "provider": record.provider,
                "instrument_key": record.instrument_key,
                "exchange": record.exchange,
                "segment": record.segment,
                "symbol": record.symbol,
                "name": record.name,
                "isin": getattr(record, "isin", None),
                "instrument_type": record.instrument_type,
                "active": bool(getattr(record, "active", True)),
                "raw_metadata": dict(getattr(record, "raw_metadata", None) or {}),
                "refreshed_at": now,
            }
            for record in records
        ]
        return _upsert(
            self.session,
            _INSTRUMENTS,
            _dedupe(rows, ("instrument_key",)),
            index_elements=("instrument_key",),
            update_columns=self._UPDATE_COLUMNS,
        )

    def get(self, instrument_key: str) -> Instrument | None:
        stmt = select(Instrument).where(Instrument.instrument_key == instrument_key)
        return self.session.scalars(stmt).first()

    def get_many(self, instrument_keys: Sequence[str]) -> list[Instrument]:
        """Fetch instruments, preserving the order of ``instrument_keys``."""
        if not instrument_keys:
            return []
        found: dict[str, Instrument] = {}
        for chunk in _chunks(list(instrument_keys), _IN_CHUNK):
            stmt = select(Instrument).where(Instrument.instrument_key.in_(list(chunk)))
            for instrument in self.session.scalars(stmt):
                found[instrument.instrument_key] = instrument
        seen: set[str] = set()
        ordered: list[Instrument] = []
        for key in instrument_keys:
            if key in seen:
                continue
            seen.add(key)
            match = found.get(key)
            if match is not None:
                ordered.append(match)
        return ordered

    def search(self, query: str, limit: int = 20, active_only: bool = True) -> list[Instrument]:
        """Fuzzy lookup over symbol / name / instrument key / ISIN.

        Exact symbol matches rank first, then symbol prefixes, then name
        prefixes, then anything else that contains the query.
        """
        needle = query.strip()
        if not needle:
            return []
        lowered = needle.lower()
        escaped = _like_escape(lowered)
        contains = f"%{escaped}%"
        prefix = f"{escaped}%"

        symbol = func.lower(Instrument.symbol)
        name = func.lower(Instrument.name)

        stmt = select(Instrument).where(
            or_(
                symbol.like(contains, escape="\\"),
                name.like(contains, escape="\\"),
                func.lower(Instrument.instrument_key).like(contains, escape="\\"),
                func.lower(Instrument.isin) == lowered,
            )
        )
        if active_only:
            stmt = stmt.where(Instrument.active.is_(True))

        rank = case(
            (symbol == lowered, 0),
            (symbol.like(prefix, escape="\\"), 1),
            (name.like(prefix, escape="\\"), 2),
            else_=3,
        )
        stmt = stmt.order_by(rank, Instrument.symbol, Instrument.instrument_key).limit(limit)
        return list(self.session.scalars(stmt))

    def resolve_symbol(self, symbol: str) -> list[Instrument]:
        """Active NSE cash-equity / index instruments with this exact symbol.

        Equities sort before indices so an ambiguous ticker resolves to the
        tradable instrument first.
        """
        needle = symbol.strip().upper()
        if not needle:
            return []
        instrument_type = func.upper(Instrument.instrument_type)
        stmt = (
            select(Instrument)
            .where(
                Instrument.active.is_(True),
                func.upper(Instrument.symbol) == needle,
                or_(
                    func.upper(Instrument.exchange).in_(NSE_EXCHANGES),
                    func.upper(Instrument.segment).in_(NSE_SEGMENTS),
                ),
                instrument_type.in_(EQUITY_INDEX_TYPES),
            )
            .order_by(
                case((instrument_type == "INDEX", 1), else_=0),
                Instrument.instrument_key,
            )
        )
        return list(self.session.scalars(stmt))

    def active_nse_equity_keys(self) -> list[str]:
        """Return active NSE cash-equity keys in a stable order."""
        stmt = (
            select(Instrument.instrument_key)
            .where(
                Instrument.active.is_(True),
                func.upper(Instrument.segment) == "NSE_EQ",
                func.upper(Instrument.instrument_type).in_(EQUITY_TYPES),
            )
            .order_by(Instrument.symbol, Instrument.instrument_key)
        )
        return list(self.session.scalars(stmt))

    def active_nse_equities(self) -> list[Instrument]:
        """Return active NSE share-series rows for authoritative preset mapping."""
        stmt = (
            select(Instrument)
            .where(
                Instrument.active.is_(True),
                func.upper(Instrument.segment) == "NSE_EQ",
                func.upper(Instrument.instrument_type).in_(EQUITY_TYPES),
            )
            .order_by(Instrument.symbol, Instrument.instrument_key)
        )
        return list(self.session.scalars(stmt))

    def deactivate_missing(self, provider: str, seen_keys: set[str]) -> int:
        """Flag every active instrument of ``provider`` that the latest master
        no longer lists. Returns the number deactivated."""
        stmt = select(Instrument.instrument_key).where(
            Instrument.provider == provider, Instrument.active.is_(True)
        )
        existing = set(self.session.scalars(stmt))
        missing = sorted(existing - set(seen_keys))
        if not missing:
            return 0
        affected = 0
        for chunk in _chunks(missing, _IN_CHUNK):
            result = self.session.execute(
                update(Instrument)
                .where(Instrument.instrument_key.in_(list(chunk)))
                .values(active=False)
                .execution_options(synchronize_session=False)
            )
            affected += result.rowcount or 0
        self.session.flush()
        return affected

    def refreshed_at(self, provider: str) -> datetime | None:
        """When this provider's master was last written, or ``None``."""
        stmt = select(func.max(Instrument.refreshed_at)).where(Instrument.provider == provider)
        return self.session.scalar(stmt)

    def count(self, provider: str | None = None) -> int:
        stmt = select(func.count()).select_from(Instrument)
        if provider is not None:
            stmt = stmt.where(Instrument.provider == provider)
        return int(self.session.scalar(stmt) or 0)


# ---------------------------------------------------------------------------
# Candles
# ---------------------------------------------------------------------------


class CandleRepo:
    """Reads and writes one stored OHLCV timeframe."""

    _UPDATE_COLUMNS = (
        "symbol",
        "timestamp",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "open_interest",
        "provider",
        "fetched_at",
    )

    def __init__(self, session: Session, timeframe: Literal["day", "week"] = "day") -> None:
        self.session = session
        self.timeframe = timeframe
        self._model = DailyCandle if timeframe == "day" else WeeklyCandle
        self._table = _DAILY_CANDLES if timeframe == "day" else _WEEKLY_CANDLES

    def upsert_many(self, candles: Sequence[NormalizedCandleLike]) -> int:
        """Insert or correct candles, keyed on ``(instrument_key, session_date)``.

        Re-fetching an overlap window therefore *corrects* previously stored
        bars instead of duplicating them.
        """
        if not candles:
            return 0
        rows = [
            {
                "instrument_key": candle.instrument_key,
                "symbol": candle.symbol,
                "session_date": candle.session_date,
                "timestamp": candle.timestamp,
                "open": candle.open,
                "high": candle.high,
                "low": candle.low,
                "close": candle.close,
                "volume": candle.volume,
                "open_interest": getattr(candle, "open_interest", None),
                "provider": candle.provider,
                "fetched_at": candle.fetched_at,
            }
            for candle in candles
        ]
        return _upsert(
            self.session,
            self._table,
            _dedupe(rows, ("instrument_key", "session_date")),
            index_elements=("instrument_key", "session_date"),
            update_columns=self._UPDATE_COLUMNS,
        )

    def latest_session(self, instrument_key: str) -> date | None:
        stmt = select(func.max(self._model.session_date)).where(
            self._model.instrument_key == instrument_key
        )
        return self.session.scalar(stmt)

    def latest_sessions(self, instrument_keys: Sequence[str]) -> dict[str, date]:
        """Newest stored session per instrument. Missing keys are absent."""
        if not instrument_keys:
            return {}
        result: dict[str, date] = {}
        for chunk in _chunks(list(instrument_keys), _IN_CHUNK):
            stmt = (
                select(self._model.instrument_key, func.max(self._model.session_date))
                .where(self._model.instrument_key.in_(list(chunk)))
                .group_by(self._model.instrument_key)
            )
            for key, latest in self.session.execute(stmt):
                if latest is not None:
                    result[key] = latest
        return result

    def latest_snapshots(self, instrument_keys: Sequence[str]) -> dict[str, tuple[date, datetime]]:
        """Latest bar and its fetch time, for incremental refresh planning."""
        result = {}
        for chunk in _chunks(list(instrument_keys), _IN_CHUNK):
            latest = (
                select(
                    self._model.instrument_key.label("key"),
                    func.max(self._model.session_date).label("day"),
                )
                .where(self._model.instrument_key.in_(chunk))
                .group_by(self._model.instrument_key)
                .subquery()
            )
            rows = self.session.execute(
                select(
                    self._model.instrument_key, self._model.session_date, self._model.fetched_at
                ).join(
                    latest,
                    and_(
                        self._model.instrument_key == latest.c.key,
                        self._model.session_date == latest.c.day,
                    ),
                )
            )
            result.update({key: (day, fetched_at) for key, day, fetched_at in rows})
        return result

    def first_session(self, instrument_key: str) -> date | None:
        stmt = select(func.min(self._model.session_date)).where(
            self._model.instrument_key == instrument_key
        )
        return self.session.scalar(stmt)

    def count_for(self, instrument_key: str) -> int:
        stmt = (
            select(func.count())
            .select_from(self._model)
            .where(self._model.instrument_key == instrument_key)
        )
        return int(self.session.scalar(stmt) or 0)

    def counts_for(self, instrument_keys: Sequence[str]) -> dict[str, int]:
        """Stored candle count per instrument; every requested key is present."""
        if not instrument_keys:
            return {}
        counts = dict.fromkeys(instrument_keys, 0)
        for chunk in _chunks(list(instrument_keys), _IN_CHUNK):
            stmt = (
                select(self._model.instrument_key, func.count())
                .where(self._model.instrument_key.in_(list(chunk)))
                .group_by(self._model.instrument_key)
            )
            for key, total in self.session.execute(stmt):
                counts[key] = int(total)
        return counts

    def load_candles(
        self,
        instrument_key: str,
        limit: int | None = None,
        *,
        completed_at: datetime | None = None,
        finalization: time = time(16),
        through: date | None = None,
    ) -> list[CandleRow]:
        """Return candles ascending by ``session_date``.

        With ``limit`` set, the **most recent** ``limit`` candles are returned,
        still in ascending order — that is what the indicators need.
        """
        columns = (
            self._model.session_date,
            self._model.open,
            self._model.high,
            self._model.low,
            self._model.close,
            self._model.volume,
            self._model.fetched_at,
        )
        stmt = select(*columns).where(self._model.instrument_key == instrument_key)
        if through is not None:
            stmt = stmt.where(self._model.session_date <= through)
        if completed_at is not None:
            moment = (
                completed_at.replace(tzinfo=IST)
                if completed_at.tzinfo is None
                else completed_at.astimezone(IST)
            )
            stmt = stmt.where(self._model.session_date <= moment.date())
        if limit is None or completed_at is not None:
            rows = self.session.execute(stmt.order_by(self._model.session_date.asc())).all()
        else:
            if limit <= 0:
                return []
            rows = self.session.execute(
                stmt.order_by(self._model.session_date.desc()).limit(limit)
            ).all()
            rows = list(reversed(rows))
        if completed_at is not None:
            # Filter before limiting: a provisional tail must not displace valid history.
            rows = [
                row
                for row in rows
                if (
                    (boundary := candle_finalization(row[0], self.timeframe, finalization))
                    <= moment
                    and row[6] >= boundary
                )
            ]
            if limit is not None:
                rows = rows[-limit:] if limit > 0 else []
        return [
            CandleRow(
                session_date=row[0],
                open=_to_float(row[1]),
                high=_to_float(row[2]),
                low=_to_float(row[3]),
                close=_to_float(row[4]),
                volume=_to_float(row[5]),
            )
            for row in rows
        ]

    def load_sessions(
        self,
        instrument_key: str,
        *,
        completed_at: datetime | None = None,
        finalization: time = time(16),
    ) -> list[date]:
        """Every stored session date, ascending."""
        if completed_at is not None:
            return [
                row.session_date
                for row in self.load_candles(
                    instrument_key, completed_at=completed_at, finalization=finalization
                )
            ]
        stmt = (
            select(self._model.session_date)
            .where(self._model.instrument_key == instrument_key)
            .order_by(self._model.session_date.asc())
        )
        return list(self.session.scalars(stmt))

    def latest_finalized_session(self, moment: datetime, finalization: time) -> date | None:
        """Newest finalized market date observed in this stored timeframe."""
        now = moment.replace(tzinfo=IST) if moment.tzinfo is None else moment.astimezone(IST)
        days = self.session.scalars(
            select(self._model.session_date)
            .where(self._model.session_date <= now.date())
            .distinct()
            .order_by(self._model.session_date.desc())
        )
        for day in days:
            boundary = candle_finalization(day, self.timeframe, finalization)
            if (
                boundary <= now
                and self.session.scalar(
                    select(self._model.id)
                    .where(self._model.session_date == day, self._model.fetched_at >= boundary)
                    .limit(1)
                )
                is not None
            ):
                return day
        return None

    def status(self, instrument_keys: Sequence[str]) -> list[InstrumentDataStatusRow]:
        """Coverage summary per instrument, in the requested order.

        Instruments with no stored candles are included with a zero count.
        """
        if not instrument_keys:
            return []
        ordered_keys = list(dict.fromkeys(instrument_keys))

        symbols: dict[str, str] = {}
        aggregates: dict[str, tuple[int, date | None, date | None]] = {}
        for chunk in _chunks(ordered_keys, _IN_CHUNK):
            keys = list(chunk)
            for key, symbol in self.session.execute(
                select(Instrument.instrument_key, Instrument.symbol).where(
                    Instrument.instrument_key.in_(keys)
                )
            ):
                symbols[key] = symbol
            stmt = (
                select(
                    self._model.instrument_key,
                    func.count(),
                    func.min(self._model.session_date),
                    func.max(self._model.session_date),
                    func.min(self._model.symbol),
                )
                .where(self._model.instrument_key.in_(keys))
                .group_by(self._model.instrument_key)
            )
            for key, total, first, latest, candle_symbol in self.session.execute(stmt):
                aggregates[key] = (int(total), first, latest)
                symbols.setdefault(key, candle_symbol)

        rows: list[InstrumentDataStatusRow] = []
        for key in ordered_keys:
            total, first, latest = aggregates.get(key, (0, None, None))
            rows.append(
                InstrumentDataStatusRow(
                    instrument_key=key,
                    symbol=symbols.get(key, key),
                    candle_count=total,
                    first_session=first,
                    latest_session=latest,
                )
            )
        return rows


# ---------------------------------------------------------------------------
# Watchlists
# ---------------------------------------------------------------------------


class WatchlistRepo:
    """Named instrument sets."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def create(self, name: str, *, preset_slug: str | None = None) -> Watchlist:
        now = utcnow()
        watchlist = Watchlist(
            name=name,
            preset_slug=preset_slug,
            created_at=now,
            updated_at=now,
        )
        self.session.add(watchlist)
        self.session.flush()
        return watchlist

    def get(self, watchlist_id: int) -> Watchlist | None:
        return self.session.get(Watchlist, watchlist_id)

    def get_by_name(self, name: str) -> Watchlist | None:
        stmt = select(Watchlist).where(Watchlist.name == name)
        return self.session.scalars(stmt).first()

    def get_by_preset_slug(self, preset_slug: str) -> Watchlist | None:
        stmt = select(Watchlist).where(Watchlist.preset_slug == preset_slug)
        return self.session.scalars(stmt).first()

    def list_all(self) -> list[Watchlist]:
        stmt = select(Watchlist).order_by(Watchlist.name, Watchlist.id)
        return list(self.session.scalars(stmt))

    def list_summaries(self) -> list[tuple[Watchlist, int]]:
        stmt = (
            select(Watchlist, func.count(WatchlistInstrument.id))
            .outerjoin(
                WatchlistInstrument,
                WatchlistInstrument.watchlist_id == Watchlist.id,
            )
            .group_by(Watchlist.id)
            .order_by(Watchlist.name, Watchlist.id)
        )
        return [(watchlist, int(count)) for watchlist, count in self.session.execute(stmt)]

    def delete(self, watchlist_id: int) -> bool:
        watchlist = self.session.get(Watchlist, watchlist_id)
        if watchlist is None:
            return False
        self.session.delete(watchlist)
        self.session.flush()
        return True

    def set_instruments(self, watchlist_id: int, instrument_keys: Sequence[str]) -> int:
        """Replace the membership set. Returns the resulting member count."""
        self._require(watchlist_id)
        keys = list(dict.fromkeys(k for k in instrument_keys if k))
        self.session.execute(
            delete(WatchlistInstrument)
            .where(WatchlistInstrument.watchlist_id == watchlist_id)
            .execution_options(synchronize_session=False)
        )
        now = utcnow()
        if keys:
            self.session.execute(
                insert(WatchlistInstrument),
                [
                    {"watchlist_id": watchlist_id, "instrument_key": key, "added_at": now}
                    for key in keys
                ],
            )
        self.touch(watchlist_id)
        return len(keys)

    def add_instruments(self, watchlist_id: int, instrument_keys: Sequence[str]) -> int:
        """Add members, ignoring ones already present. Returns how many were new."""
        self._require(watchlist_id)
        keys = list(dict.fromkeys(k for k in instrument_keys if k))
        if not keys:
            return 0
        existing = set(self.instrument_keys(watchlist_id))
        fresh = [key for key in keys if key not in existing]
        if not fresh:
            return 0
        now = utcnow()
        self.session.execute(
            insert(WatchlistInstrument),
            [
                {"watchlist_id": watchlist_id, "instrument_key": key, "added_at": now}
                for key in fresh
            ],
        )
        self.touch(watchlist_id)
        return len(fresh)

    def instrument_keys(self, watchlist_id: int) -> list[str]:
        stmt = (
            select(WatchlistInstrument.instrument_key)
            .where(WatchlistInstrument.watchlist_id == watchlist_id)
            .order_by(WatchlistInstrument.id)
        )
        return list(self.session.scalars(stmt))

    def instruments(self, watchlist_id: int) -> list[Instrument]:
        """Resolved instrument rows for this watchlist, ordered by symbol.

        Keys with no matching instrument-master row are simply absent.
        """
        stmt = (
            select(Instrument)
            .join(
                WatchlistInstrument,
                WatchlistInstrument.instrument_key == Instrument.instrument_key,
            )
            .where(WatchlistInstrument.watchlist_id == watchlist_id)
            .order_by(Instrument.symbol, Instrument.instrument_key)
        )
        return list(self.session.scalars(stmt))

    def touch(self, watchlist_id: int) -> None:
        """Bump ``updated_at``. A vanished watchlist is silently ignored."""
        watchlist = self.session.get(Watchlist, watchlist_id)
        if watchlist is None:
            return
        watchlist.updated_at = utcnow()
        self.session.flush()

    def _require(self, watchlist_id: int) -> Watchlist:
        watchlist = self.session.get(Watchlist, watchlist_id)
        if watchlist is None:
            raise NotFoundError(
                f"Watchlist {watchlist_id} does not exist.",
                code=ErrorCode.NOT_FOUND,
                details={"watchlistId": watchlist_id},
            )
        return watchlist


# ---------------------------------------------------------------------------
# Scans
# ---------------------------------------------------------------------------


def _snapshot_value(snapshot: dict[str, Any], names: Sequence[str], default: Any) -> Any:
    for name in names:
        if name in snapshot and snapshot[name] is not None:
            return snapshot[name]
    return default


class SyncRunRepo:
    """Lifecycle persistence for background candle synchronisations."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def create(
        self,
        *,
        watchlist_id: int | None,
        instrument_keys: Sequence[str],
        full: bool,
        timeframe: Literal["day", "week"] = "day",
    ) -> SyncRun:
        run = SyncRun(
            watchlist_id=watchlist_id,
            instrument_keys=list(dict.fromkeys(instrument_keys)),
            full=full,
            timeframe=timeframe,
            symbols_requested=len(set(instrument_keys)),
        )
        self.session.add(run)
        self.session.flush()
        return run

    def get(self, sync_id: UUID) -> SyncRun | None:
        return self.session.get(SyncRun, sync_id)

    def current_timeframes(self, timeframes: Sequence[str]) -> SyncRun | None:
        """Syncs share the benchmark, even across different watchlists."""
        return self.session.scalars(
            select(SyncRun)
            .where(SyncRun.status.in_(ACTIVE_SYNC_STATUSES), SyncRun.timeframe.in_(timeframes))
            .limit(1)
        ).first()

    def active(self, watchlist_id: int | None) -> SyncRun | None:
        stmt = select(SyncRun).where(SyncRun.status.in_(ACTIVE_SYNC_STATUSES))
        stmt = stmt.where(
            SyncRun.watchlist_id.is_(None)
            if watchlist_id is None
            else SyncRun.watchlist_id == watchlist_id
        )
        if _dialect_name(self.session) == "postgresql":
            stmt = stmt.with_for_update()
        return self.session.scalars(stmt.order_by(SyncRun.created_at.desc())).first()

    def current(self, watchlist_id: int | None) -> SyncRun | None:
        """Read an active sync without locking; used by the activity UI."""
        stmt = select(SyncRun).where(SyncRun.status.in_(ACTIVE_SYNC_STATUSES))
        stmt = stmt.where(
            SyncRun.watchlist_id.is_(None)
            if watchlist_id is None
            else SyncRun.watchlist_id == watchlist_id
        )
        return self.session.scalars(stmt.order_by(SyncRun.created_at.desc())).first()

    def reap_stale_runs(self, older_than_minutes: int) -> int:
        """Fail syncs whose worker disappeared. Returns the number reaped."""
        cutoff = utcnow() - timedelta(minutes=older_than_minutes)
        liveness = func.coalesce(
            SyncRun.rate_limited_until,
            SyncRun.heartbeat_at,
            SyncRun.started_at,
            SyncRun.created_at,
        )
        stmt = select(SyncRun).where(
            SyncRun.status.in_(ACTIVE_SYNC_STATUSES),
            liveness < cutoff,
        )
        if _dialect_name(self.session) == "postgresql":
            stmt = stmt.with_for_update()
        stale = list(self.session.scalars(stmt))
        now = utcnow()
        for run in stale:
            run.status = SyncStatus.FAILED
            run.completed_at = now
            run.error_summary = run.error_summary or (
                "Data sync abandoned because the application restarted."
                if older_than_minutes == 0
                else f"Data sync abandoned: no heartbeat for over {older_than_minutes} minutes."
            )
        self.session.flush()
        return len(stale)

    def mark_running(self, sync_id: UUID) -> SyncRun:
        run = self._required(sync_id)
        if run.status not in ACTIVE_SYNC_STATUSES:
            raise ConflictError("This data sync has already finished.")
        now = utcnow()
        run.status = SyncStatus.RUNNING
        run.started_at = run.started_at or now
        run.heartbeat_at = now
        self.session.flush()
        return run

    def complete(
        self,
        sync_id: UUID,
        *,
        synced: int,
        failed: int,
        candles: int,
        failures: list[dict[str, Any]],
    ) -> None:
        run = self._required(sync_id)
        now = utcnow()
        run.status = SyncStatus.PARTIAL if failed else SyncStatus.COMPLETED
        run.symbols_synced = synced
        run.symbols_failed = failed
        run.candles_upserted = candles
        run.failures = failures
        run.rate_limited_until = None
        run.completed_at = now
        run.heartbeat_at = now
        run.started_at = run.started_at or now
        self.session.flush()

    def progress(self, sync_id: UUID, *, synced: int, failed: int, candles: int) -> None:
        run = self._required(sync_id)
        run.symbols_synced = synced
        run.symbols_failed = failed
        run.candles_upserted = candles
        run.heartbeat_at = utcnow()
        run.rate_limited_until = None
        self.session.flush()

    def rate_limited(self, sync_id: UUID, until: datetime) -> None:
        run = self._required(sync_id)
        if run.status in ACTIVE_SYNC_STATUSES:
            run.rate_limited_until = max(run.rate_limited_until or until, until)
            run.heartbeat_at = utcnow()
            self.session.flush()

    def fail(self, sync_id: UUID, summary: str) -> None:
        run = self._required(sync_id)
        now = utcnow()
        run.status = SyncStatus.FAILED
        run.error_summary = summary
        run.rate_limited_until = None
        run.completed_at = now
        run.heartbeat_at = now
        run.started_at = run.started_at or now
        self.session.flush()

    def cancel(self, sync_id: UUID) -> SyncRun:
        run = self._required(sync_id)
        if run.status not in ACTIVE_SYNC_STATUSES:
            raise ConflictError("This data sync has already finished.")
        now = utcnow()
        run.status = SyncStatus.CANCELLED
        run.error_summary = "Stopped manually. Stored candles remain available."
        run.completed_at = now
        run.heartbeat_at = now
        run.rate_limited_until = None
        self.session.flush()
        return run

    def _required(self, sync_id: UUID) -> SyncRun:
        run = self.get(sync_id)
        if run is None:
            raise NotFoundError(f"Sync {sync_id} does not exist.")
        return run


class ScanRepo:
    """Scan run lifecycle and per-instrument results."""

    _RESULT_UPDATE_COLUMNS = (
        "symbol",
        "matched",
        "diagnostic_code",
        "diagnostic_message",
        "latest_data_date",
        "calculation_payload",
    )

    def __init__(self, session: Session) -> None:
        self.session = session

    # --- lifecycle --------------------------------------------------------

    def create_run(
        self,
        *,
        source: str,
        watchlist_id: int | None,
        settings_snapshot: dict[str, Any],
        strategy_id: str = "purple_setup",
        strategy_config: dict[str, Any] | None = None,
    ) -> ScanRun:
        """Create a ``PENDING`` run capturing the parameters it will use.

        ``settings_snapshot`` accepts snake_case or camelCase keys so callers
        can pass either the ``ScannerSettings`` dump or the API request body.
        """
        snapshot = settings_snapshot or {}
        run = ScanRun(
            id=uuid4(),
            status=ScanStatus.PENDING,
            source=source,
            strategy_id=strategy_id,
            strategy_config=dict(strategy_config or {}),
            created_at=utcnow(),
            sessions_checked=[],
            lookback_sessions=int(
                _snapshot_value(snapshot, ("lookback_sessions", "lookbackSessions"), 3)
            ),
            comparison_bars=int(
                _snapshot_value(snapshot, ("comparison_bars", "comparisonBars"), 248)
            ),
            bb_period=int(_snapshot_value(snapshot, ("bb_period", "bbPeriod"), 20)),
            bb_stddev=float(
                _snapshot_value(snapshot, ("bb_stddev", "bb_std_dev", "bbStdDev"), 2.0)
            ),
            minimum_fast_lanes=int(
                _snapshot_value(snapshot, ("minimum_fast_lanes", "minimumFastLanes"), 2)
            ),
            symbols_requested=int(
                _snapshot_value(snapshot, ("symbols_requested", "symbolsRequested", "requested"), 0)
            ),
            watchlist_id=watchlist_id,
        )
        self.session.add(run)
        self.session.flush()
        return run

    def get_run(self, scan_id: UUID) -> ScanRun | None:
        return self.session.get(ScanRun, scan_id)

    def list_runs(self, limit: int = 50, watchlist_id: int | None = None) -> list[ScanRun]:
        """Newest runs first. ``watchlist_id=None`` means *all* watchlists."""
        stmt = select(ScanRun).order_by(ScanRun.created_at.desc(), ScanRun.id.desc()).limit(limit)
        if watchlist_id is not None:
            stmt = stmt.where(ScanRun.watchlist_id == watchlist_id)
        return list(self.session.scalars(stmt))

    def latest_run(self, watchlist_id: int | None = None) -> ScanRun | None:
        runs = self.list_runs(limit=1, watchlist_id=watchlist_id)
        return runs[0] if runs else None

    def mark_running(self, scan_id: UUID) -> None:
        run = self._locked(scan_id)
        now = utcnow()
        run.status = ScanStatus.RUNNING
        if run.started_at is None:
            run.started_at = now
        run.heartbeat_at = now
        self.session.flush()

    def heartbeat(self, scan_id: UUID) -> None:
        """Refresh the liveness stamp. A vanished run is silently ignored.

        Deliberately lock-free: this runs on a timer inside a long scan and
        must never queue behind the row locks the transitions take.
        """
        run = self.session.get(ScanRun, scan_id)
        if run is None:
            return
        run.heartbeat_at = utcnow()
        self.session.flush()

    def complete_run(
        self,
        scan_id: UUID,
        *,
        status: str,
        as_of_session: date | None,
        sessions_checked: Sequence[date],
        scanned: int,
        matched: int,
        error_summary: str | None = None,
    ) -> None:
        terminal = ScanStatus(status)
        run = self._locked(scan_id)
        now = utcnow()
        run.status = terminal
        run.completed_at = now
        run.heartbeat_at = now
        run.as_of_session = as_of_session
        run.sessions_checked = [day.isoformat() for day in sessions_checked]
        run.symbols_scanned = int(scanned)
        run.symbols_matched = int(matched)
        run.error_summary = error_summary
        if run.started_at is None:
            run.started_at = now
        self.session.flush()

    def fail_run(self, scan_id: UUID, error_summary: str) -> None:
        run = self._locked(scan_id)
        now = utcnow()
        run.status = ScanStatus.FAILED
        run.completed_at = now
        run.heartbeat_at = now
        run.error_summary = error_summary
        self.session.flush()

    def has_active_run(self, watchlist_id: int | None) -> ScanRun | None:
        """Return the ``PENDING``/``RUNNING`` run owning this watchlist.

        ``watchlist_id=None`` targets ad-hoc runs (``watchlist_id IS NULL``),
        which is the slot an instrument-key scan competes for.
        """
        stmt = select(ScanRun).where(ScanRun.status.in_(ACTIVE_SCAN_STATUSES))
        if watchlist_id is None:
            stmt = stmt.where(ScanRun.watchlist_id.is_(None))
        else:
            stmt = stmt.where(ScanRun.watchlist_id == watchlist_id)
        stmt = stmt.order_by(ScanRun.created_at.desc(), ScanRun.id.desc())
        if _dialect_name(self.session) == "postgresql":
            stmt = stmt.with_for_update()
        return self.session.scalars(stmt).first()

    def reap_stale_runs(self, older_than_minutes: int) -> int:
        """Fail runs whose heartbeat stopped. Returns how many were reaped."""
        cutoff = utcnow() - timedelta(minutes=older_than_minutes)
        liveness = func.coalesce(ScanRun.heartbeat_at, ScanRun.started_at, ScanRun.created_at)
        stmt = select(ScanRun).where(
            ScanRun.status.in_(ACTIVE_SCAN_STATUSES),
            liveness < cutoff,
        )
        if _dialect_name(self.session) == "postgresql":
            stmt = stmt.with_for_update()
        stale = list(self.session.scalars(stmt))
        now = utcnow()
        for run in stale:
            run.status = ScanStatus.FAILED
            run.completed_at = now
            run.error_summary = run.error_summary or (
                "Scan abandoned because the application restarted."
                if older_than_minutes == 0
                else f"Scan abandoned: no heartbeat for over {older_than_minutes} minutes."
            )
        self.session.flush()
        return len(stale)

    # --- results ----------------------------------------------------------

    def save_results(self, scan_id: UUID, results: Sequence[ScanResultInput]) -> int:
        """Upsert per-instrument verdicts. Returns the number written."""
        if not results:
            return 0
        now = utcnow()
        rows = [
            {
                "scan_run_id": scan_id,
                "instrument_key": item.instrument_key,
                "symbol": item.symbol,
                "matched": bool(item.matched),
                "diagnostic_code": item.diagnostic_code,
                "diagnostic_message": item.diagnostic_message,
                "latest_data_date": item.latest_data_date,
                "calculation_payload": dict(item.calculation_payload or {}),
                "created_at": now,
            }
            for item in results
        ]
        return _upsert(
            self.session,
            _SCAN_RESULTS,
            _dedupe(rows, ("scan_run_id", "instrument_key")),
            index_elements=("scan_run_id", "instrument_key"),
            update_columns=self._RESULT_UPDATE_COLUMNS,
        )

    def results_for(self, scan_id: UUID, matched: bool | None = None) -> list[ScanResult]:
        stmt = select(ScanResult).where(ScanResult.scan_run_id == scan_id)
        if matched is not None:
            stmt = stmt.where(ScanResult.matched.is_(matched))
        stmt = stmt.order_by(ScanResult.symbol, ScanResult.instrument_key)
        return list(self.session.scalars(stmt))

    # --- internals --------------------------------------------------------

    def _locked(self, scan_id: UUID) -> ScanRun:
        """Load a run for update, taking a row lock where the dialect has one."""
        stmt = select(ScanRun).where(ScanRun.id == scan_id)
        if _dialect_name(self.session) == "postgresql":
            stmt = stmt.with_for_update()
        run = self.session.scalars(stmt).first()
        if run is None:
            raise NotFoundError(
                f"Scan {scan_id} does not exist.",
                code=ErrorCode.NOT_FOUND,
                details={"scanId": str(scan_id)},
            )
        return run


# ---------------------------------------------------------------------------
# Provider auth
# ---------------------------------------------------------------------------


class TokenRepo:
    """Encrypted provider tokens. Plaintext never reaches this layer."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def save(
        self,
        *,
        provider: str,
        access_token_encrypted: bytes,
        expires_at: datetime,
        upstox_user_id: str | None,
        token_type: str | None,
        raw_metadata: dict[str, Any],
    ) -> UpstoxToken:
        """Insert or replace the stored token for ``provider``."""
        now = utcnow()
        token = self.get(provider)
        if token is None:
            token = UpstoxToken(provider=provider, created_at=now)
            self.session.add(token)
        token.access_token_encrypted = access_token_encrypted
        token.expires_at = expires_at
        token.upstox_user_id = upstox_user_id
        token.token_type = token_type
        token.raw_metadata = dict(raw_metadata or {})
        token.updated_at = now
        self.session.flush()
        return token

    def get(self, provider: str = "UPSTOX") -> UpstoxToken | None:
        stmt = select(UpstoxToken).where(UpstoxToken.provider == provider)
        return self.session.scalars(stmt).first()

    def delete(self, provider: str = "UPSTOX") -> bool:
        token = self.get(provider)
        if token is None:
            return False
        self.session.delete(token)
        self.session.flush()
        return True


class OAuthStateRepo:
    """Single-use CSRF states for the provider OAuth handshake."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def create(self, state: str, ttl_seconds: int, redirect_after: str | None = None) -> OAuthState:
        now = utcnow()
        row = OAuthState(
            state=state,
            created_at=now,
            expires_at=now + timedelta(seconds=ttl_seconds),
            redirect_after=redirect_after,
        )
        self.session.add(row)
        self.session.flush()
        return row

    def consume(self, state: str) -> OAuthState | None:
        """Burn a state. Returns ``None`` if unknown, expired or already used."""
        stmt = select(OAuthState).where(OAuthState.state == state)
        if _dialect_name(self.session) == "postgresql":
            stmt = stmt.with_for_update()
        row = self.session.scalars(stmt).first()
        if row is None or row.consumed_at is not None:
            return None
        now = utcnow()
        if row.expires_at <= now:
            return None
        row.consumed_at = now
        self.session.flush()
        return row

    def purge_expired(self) -> int:
        """Delete states past their TTL. Returns how many rows went away."""
        result = self.session.execute(
            delete(OAuthState)
            .where(OAuthState.expires_at < utcnow())
            .execution_options(synchronize_session=False)
        )
        self.session.flush()
        return result.rowcount or 0


# ---------------------------------------------------------------------------
# Scheduling & sync bookkeeping
# ---------------------------------------------------------------------------


class ScheduleRepo:
    """The singleton daily-scan schedule row."""

    SINGLETON_ID = 1
    _UPDATABLE = frozenset({"enabled", "time_of_day", "timezone", "watchlist_id", "strategy_id"})

    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self) -> ScheduleConfig:
        """Return the schedule, creating it with defaults on first call."""
        config = self.session.get(ScheduleConfig, self.SINGLETON_ID)
        if config is None:
            config = ScheduleConfig(
                id=self.SINGLETON_ID,
                enabled=False,
                time_of_day="16:30",
                timezone="Asia/Kolkata",
                strategy_id="purple_setup",
                updated_at=utcnow(),
            )
            self.session.add(config)
            self.session.flush()
        return config

    def update(self, **fields: Any) -> ScheduleConfig:
        """Patch ``enabled`` / ``time_of_day`` / ``timezone`` / ``watchlist_id``."""
        unknown = set(fields) - self._UPDATABLE
        if unknown:
            raise ValueError(f"Unsupported schedule fields: {sorted(unknown)}")
        config = self.get()
        for name, value in fields.items():
            setattr(config, name, value)
        config.updated_at = utcnow()
        self.session.flush()
        return config

    def record_run(
        self, *, status: str, session: date | None, error_code: str | None
    ) -> ScheduleConfig:
        """Stamp the outcome of the most recent scheduled trigger."""
        config = self.get()
        config.last_run_at = utcnow()
        config.last_run_status = status
        config.last_run_session = session
        config.last_run_error_code = error_code
        config.updated_at = utcnow()
        self.session.flush()
        return config


class SyncStateRepo:
    """Small JSON key/value store for sync cursors and bookkeeping."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, key: str) -> dict[str, Any]:
        """Return the stored payload, or ``{}`` when the key is unknown."""
        stmt = select(ProviderSyncState.value).where(ProviderSyncState.key == key)
        value = self.session.scalar(stmt)
        return dict(value) if isinstance(value, dict) else {}

    def set(self, key: str, value: dict[str, Any]) -> None:
        _upsert(
            self.session,
            _PROVIDER_SYNC_STATE,
            [{"key": key, "value": dict(value or {}), "updated_at": utcnow()}],
            index_elements=("key",),
            update_columns=("value", "updated_at"),
        )
        self.session.flush()
