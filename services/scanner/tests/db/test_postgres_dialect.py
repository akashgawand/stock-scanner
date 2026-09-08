"""PostgreSQL rendering guards.

The suite runs on SQLite so it needs no server, which means the PostgreSQL
code paths would otherwise only be exercised in CI. These tests compile the
DDL and the upsert statements against the PostgreSQL dialect *without
connecting*, so a portability regression fails locally and immediately.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from app.db.base import Base
from app.db.models import DailyCandle, Instrument, ScanResult, ScanRun
from app.db.repositories import (
    _DAILY_CANDLES,
    _INSTRUMENTS,
    _SCAN_RESULTS,
    _conflict_upsert_stmt,
)
from sqlalchemy import select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.schema import CreateIndex, CreateTable

PG = postgresql.dialect()
LITE = sqlite.dialect()


def _ddl(table) -> str:
    return str(CreateTable(table).compile(dialect=PG))


@pytest.mark.parametrize("table", list(Base.metadata.sorted_tables), ids=lambda t: t.name)
def test_every_table_compiles_on_both_dialects(table) -> None:
    assert str(CreateTable(table).compile(dialect=PG))
    assert str(CreateTable(table).compile(dialect=LITE))
    for index in table.indexes:
        assert str(CreateIndex(index).compile(dialect=PG))
        assert str(CreateIndex(index).compile(dialect=LITE))


def test_json_columns_render_as_jsonb_on_postgres() -> None:
    assert "raw_metadata JSONB" in _ddl(Instrument.__table__)
    assert "sessions_checked JSONB" in _ddl(ScanRun.__table__)
    assert "calculation_payload JSONB" in _ddl(ScanResult.__table__)
    # ...and as portable JSON on SQLite.
    assert "raw_metadata JSON" in str(CreateTable(Instrument.__table__).compile(dialect=LITE))


def test_uuid_and_bigint_render_natively_on_postgres() -> None:
    runs = _ddl(ScanRun.__table__)
    assert "id UUID NOT NULL" in runs

    results = _ddl(ScanResult.__table__)
    assert "id BIGSERIAL NOT NULL" in results
    assert "scan_run_id UUID NOT NULL" in results
    assert "id BIGSERIAL NOT NULL" in _ddl(DailyCandle.__table__)


def test_sqlite_uses_plain_integer_primary_keys() -> None:
    """SQLite only auto-increments a column declared exactly ``INTEGER``."""
    candles = str(CreateTable(DailyCandle.__table__).compile(dialect=LITE))
    assert "id INTEGER NOT NULL" in candles
    assert "BIGINT" not in candles


def test_timestamps_are_timezone_aware_on_postgres() -> None:
    assert "refreshed_at TIMESTAMP WITH TIME ZONE NOT NULL" in _ddl(Instrument.__table__)


def test_price_precision_is_preserved() -> None:
    candles = _ddl(DailyCandle.__table__)
    assert "close NUMERIC(20, 6) NOT NULL" in candles
    assert "volume NUMERIC(24, 4) NOT NULL" in candles


def test_cascade_rules_are_in_the_ddl() -> None:
    assert "ON DELETE CASCADE" in _ddl(DailyCandle.__table__)
    assert "ON DELETE CASCADE" in _ddl(ScanResult.__table__)
    assert "ON DELETE SET NULL" in _ddl(ScanRun.__table__)


def test_no_server_side_defaults_anywhere() -> None:
    """Server defaults would drift between the two backends."""
    for table in Base.metadata.sorted_tables:
        for column in table.columns:
            assert column.server_default is None, f"{table.name}.{column.name}"


def test_candle_upsert_renders_on_conflict_do_update_on_postgres() -> None:
    row = {
        "instrument_key": "NSE_EQ|TCS",
        "symbol": "TCS",
        "session_date": date(2024, 5, 3),
        "timestamp": datetime(2024, 5, 3, 10, tzinfo=UTC),
        "open": 1.0,
        "high": 2.0,
        "low": 0.5,
        "close": 1.5,
        "volume": 100.0,
        "open_interest": None,
        "provider": "UPSTOX",
        "fetched_at": datetime(2024, 5, 3, 12, tzinfo=UTC),
    }
    stmt = _conflict_upsert_stmt(
        "postgresql",
        _DAILY_CANDLES,
        [row],
        ("instrument_key", "session_date"),
        ("close", "volume"),
    )
    sql = str(stmt.compile(dialect=PG))
    assert "INSERT INTO daily_candles" in sql
    assert "ON CONFLICT (instrument_key, session_date) DO UPDATE" in sql
    assert "excluded.close" in sql
    assert "excluded.volume" in sql


def test_instrument_and_result_upserts_render_on_postgres() -> None:
    instruments = _conflict_upsert_stmt(
        "postgresql",
        _INSTRUMENTS,
        [
            {
                "provider": "UPSTOX",
                "instrument_key": "NSE_EQ|TCS",
                "exchange": "NSE",
                "segment": "NSE_EQ",
                "symbol": "TCS",
                "name": "TCS Ltd",
                "isin": None,
                "instrument_type": "EQ",
                "active": True,
                "raw_metadata": {},
                "refreshed_at": datetime.now(UTC),
            }
        ],
        ("instrument_key",),
        ("name", "active"),
    )
    assert "ON CONFLICT (instrument_key) DO UPDATE" in str(instruments.compile(dialect=PG))

    results = _conflict_upsert_stmt(
        "postgresql",
        _SCAN_RESULTS,
        [
            {
                "scan_run_id": uuid4(),
                "instrument_key": "NSE_EQ|TCS",
                "symbol": "TCS",
                "matched": True,
                "diagnostic_code": None,
                "diagnostic_message": None,
                "latest_data_date": None,
                "calculation_payload": {},
                "created_at": datetime.now(UTC),
            }
        ],
        ("scan_run_id", "instrument_key"),
        ("matched",),
    )
    assert "ON CONFLICT (scan_run_id, instrument_key) DO UPDATE" in str(results.compile(dialect=PG))


def test_row_lock_clause_renders_on_postgres() -> None:
    """``has_active_run`` and the scan transitions rely on SELECT ... FOR UPDATE."""
    stmt = select(ScanRun).where(ScanRun.status == "RUNNING").with_for_update()
    assert "FOR UPDATE" in str(stmt.compile(dialect=PG))
