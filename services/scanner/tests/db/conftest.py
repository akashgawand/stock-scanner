"""Shared fixtures for the persistence-layer tests.

Everything runs against an in-memory SQLite database with ``PRAGMA
foreign_keys=ON`` (applied by ``build_engine``), so cascade behaviour matches
PostgreSQL without needing a server.

The provider payload stand-ins below are deliberately local: they satisfy the
``InstrumentRecordLike`` / ``NormalizedCandleLike`` protocols structurally, so
these tests stay hermetic and never break when the provider package changes.
"""

from __future__ import annotations

import warnings
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from app.db.base import Base
from app.db.session import build_engine
from sqlalchemy import Engine
from sqlalchemy.exc import SAWarning
from sqlalchemy.orm import Session


@dataclass(frozen=True, slots=True)
class FakeInstrumentRecord:
    provider: str
    instrument_key: str
    exchange: str
    segment: str
    symbol: str
    name: str
    instrument_type: str
    isin: str | None = None
    active: bool = True
    raw_metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class FakeCandle:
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


@pytest.fixture(autouse=True)
def _quiet_sqlite_decimal_warning() -> Iterator[None]:
    """SQLite has no native DECIMAL; SQLAlchemy warns once per Numeric type."""
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message=r".*does \*not\* support Decimal objects natively.*",
            category=SAWarning,
        )
        yield


@pytest.fixture()
def engine() -> Iterator[Engine]:
    eng = build_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(eng)
    try:
        yield eng
    finally:
        eng.dispose()


@pytest.fixture()
def session(engine: Engine) -> Iterator[Session]:
    with Session(engine, expire_on_commit=False) as db:
        yield db


# ---------------------------------------------------------------------------
# Builders
# ---------------------------------------------------------------------------


def instrument_record(
    symbol: str,
    *,
    instrument_key: str | None = None,
    provider: str = "UPSTOX",
    exchange: str = "NSE",
    segment: str = "NSE_EQ",
    name: str | None = None,
    instrument_type: str = "EQ",
    isin: str | None = None,
    active: bool = True,
    raw_metadata: dict[str, Any] | None = None,
) -> FakeInstrumentRecord:
    return FakeInstrumentRecord(
        provider=provider,
        instrument_key=instrument_key or f"NSE_EQ|{symbol}",
        exchange=exchange,
        segment=segment,
        symbol=symbol,
        name=name or f"{symbol} Limited",
        instrument_type=instrument_type,
        isin=isin,
        active=active,
        raw_metadata=raw_metadata or {},
    )


def candle(
    instrument_key: str,
    session_date: date,
    *,
    symbol: str = "ACME",
    close: float = 100.0,
    open_: float | None = None,
    high: float | None = None,
    low: float | None = None,
    volume: float = 1000.0,
    open_interest: float | None = None,
    provider: str = "UPSTOX",
) -> FakeCandle:
    return FakeCandle(
        instrument_key=instrument_key,
        symbol=symbol,
        session_date=session_date,
        timestamp=datetime.combine(session_date, datetime.min.time(), tzinfo=UTC)
        + timedelta(hours=10),
        open=open_ if open_ is not None else close - 1.0,
        high=high if high is not None else close + 2.0,
        low=low if low is not None else close - 3.0,
        close=close,
        volume=volume,
        open_interest=open_interest,
        provider=provider,
        fetched_at=datetime.now(UTC),
    )
