"""Engine and session plumbing.

The engine is built lazily from :func:`app.core.config.get_settings` and cached
process-wide. Tests call :func:`reset_engine` to drop the cache.

SQLite gets special handling so the test suite behaves like PostgreSQL:

* ``check_same_thread=False`` — FastAPI runs sync endpoints on a threadpool.
* ``StaticPool`` for ``:memory:`` — otherwise every connection sees a fresh,
  empty database.
* ``PRAGMA foreign_keys=ON`` — SQLite ignores foreign keys by default, which
  would silently hide the ``ON DELETE CASCADE`` behaviour we rely on.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings

__all__ = [
    "build_engine",
    "get_engine",
    "get_session",
    "get_sessionmaker",
    "ping",
    "reset_engine",
    "session_scope",
]

logger = logging.getLogger(__name__)

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None

#: SQLite in-memory database names — these need ``StaticPool`` to survive.
_MEMORY_DATABASES = {None, "", ":memory:"}


def _install_sqlite_pragmas(engine: Engine) -> None:
    """Turn on foreign key enforcement for every new SQLite connection."""

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection: Any, connection_record: Any) -> None:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
        finally:
            cursor.close()


def build_engine(database_url: str | None = None, **kwargs: Any) -> Engine:
    """Create a new :class:`~sqlalchemy.engine.Engine`.

    ``database_url`` defaults to ``Settings.database_url``. Extra keyword
    arguments are passed through to ``create_engine`` and win over the defaults
    chosen here (``connect_args`` is merged rather than replaced).
    """
    url: URL = make_url(database_url or get_settings().database_url)
    is_sqlite = url.get_backend_name() == "sqlite"

    options: dict[str, Any] = {"pool_pre_ping": True}
    connect_args: dict[str, Any] = {}

    if is_sqlite:
        connect_args["check_same_thread"] = False
        if url.database in _MEMORY_DATABASES:
            options["poolclass"] = StaticPool
    else:
        options["pool_size"] = 5
        options["max_overflow"] = 10
        options["pool_recycle"] = 1800

    connect_args.update(kwargs.pop("connect_args", {}) or {})
    options.update(kwargs)
    if connect_args:
        options["connect_args"] = connect_args

    engine = create_engine(url, **options)
    if engine.dialect.name == "sqlite":
        _install_sqlite_pragmas(engine)
    return engine


def get_engine() -> Engine:
    """Return the cached process-wide engine, building it on first use."""
    global _engine
    if _engine is None:
        _engine = build_engine()
    return _engine


def get_sessionmaker() -> sessionmaker[Session]:
    """Return the cached session factory bound to :func:`get_engine`."""
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(
            bind=get_engine(),
            autoflush=False,
            expire_on_commit=False,
            class_=Session,
        )
    return _session_factory


def get_session() -> Iterator[Session]:
    """FastAPI dependency: yields a session, commits on success, rolls back on
    error and always closes."""
    session = get_sessionmaker()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    """Context manager for background jobs and scripts.

    Same transaction semantics as :func:`get_session`.
    """
    session = get_sessionmaker()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def reset_engine() -> None:
    """Dispose the cached engine and session factory (test helper)."""
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None


def ping(session: Session) -> bool:
    """``SELECT 1`` health probe. Returns ``False`` instead of raising."""
    try:
        session.execute(text("SELECT 1"))
    except SQLAlchemyError:
        logger.warning("database ping failed", exc_info=True)
        try:
            session.rollback()
        except SQLAlchemyError:  # pragma: no cover - connection already dead
            logger.debug("rollback after failed ping also failed", exc_info=True)
        return False
    return True
