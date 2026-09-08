"""Engine/session plumbing: pooling, FK enforcement, transaction semantics."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime

import pytest
from app.core.config import get_settings, reset_settings_cache
from app.db.base import Base
from app.db.models import DailyCandle, Watchlist
from app.db.session import (
    build_engine,
    get_engine,
    get_session,
    get_sessionmaker,
    ping,
    reset_engine,
    session_scope,
)
from sqlalchemy import Engine, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool


@pytest.fixture()
def global_engine(tmp_path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Engine]:
    """Point the cached process-wide engine at a throwaway SQLite file."""
    url = f"sqlite+pysqlite:///{(tmp_path / 'app.sqlite3').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    reset_settings_cache()
    reset_engine()
    engine = get_engine()
    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        reset_engine()
        reset_settings_cache()


def test_memory_sqlite_uses_static_pool() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:")
    try:
        assert isinstance(engine.pool, StaticPool)
        assert engine.dialect.name == "sqlite"
    finally:
        engine.dispose()


def test_build_engine_merges_connect_args() -> None:
    engine = build_engine("sqlite+pysqlite:///:memory:", connect_args={"timeout": 7})
    try:
        assert engine.pool._dialect  # engine is usable
        with engine.connect() as conn:
            assert conn.exec_driver_sql("SELECT 1").scalar() == 1
    finally:
        engine.dispose()


def test_sqlite_enforces_foreign_keys(session: Session) -> None:
    """Without PRAGMA foreign_keys=ON this insert would silently succeed."""
    session.add(
        DailyCandle(
            instrument_key="NSE_EQ|GHOST",
            symbol="GHOST",
            session_date=date(2024, 1, 2),
            timestamp=datetime(2024, 1, 2, 10, tzinfo=UTC),
            open=1,
            high=2,
            low=0.5,
            close=1.5,
            volume=10,
            provider="UPSTOX",
            fetched_at=datetime.now(UTC),
        )
    )
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_ping_ok(session: Session) -> None:
    assert ping(session) is True


def test_ping_returns_false_when_database_is_unreachable(tmp_path) -> None:
    unreachable = f"sqlite+pysqlite:///{(tmp_path / 'missing' / 'db.sqlite3').as_posix()}"
    engine = build_engine(unreachable)
    try:
        with Session(engine) as broken:
            assert ping(broken) is False
    finally:
        engine.dispose()


def test_get_engine_is_cached_and_reset(global_engine: Engine) -> None:
    assert get_engine() is global_engine
    assert get_sessionmaker() is get_sessionmaker()
    reset_engine()
    assert get_engine() is not global_engine


def test_settings_database_url_drives_the_engine(global_engine: Engine) -> None:
    assert get_settings().database_url.startswith("sqlite+pysqlite:///")


def test_get_session_commits_on_success(global_engine: Engine) -> None:
    generator = get_session()
    db = next(generator)
    db.add(Watchlist(name="committed"))
    with pytest.raises(StopIteration):
        next(generator)

    with Session(global_engine) as check:
        assert check.scalar(select(func.count()).select_from(Watchlist)) == 1


def test_get_session_rolls_back_on_error(global_engine: Engine) -> None:
    generator = get_session()
    db = next(generator)
    db.add(Watchlist(name="doomed"))
    db.flush()
    with pytest.raises(RuntimeError):
        generator.throw(RuntimeError("boom"))

    with Session(global_engine) as check:
        assert check.scalar(select(func.count()).select_from(Watchlist)) == 0


def test_session_scope_commits_and_rolls_back(global_engine: Engine) -> None:
    with session_scope() as db:
        db.add(Watchlist(name="kept"))

    with pytest.raises(RuntimeError), session_scope() as db:
        db.add(Watchlist(name="dropped"))
        db.flush()
        raise RuntimeError("boom")

    with Session(global_engine) as check:
        names = list(check.scalars(select(Watchlist.name)))
    assert names == ["kept"]
