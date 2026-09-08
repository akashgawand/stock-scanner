"""Fixtures for the API integration tests.

Design rules for everything in this package:

* **The database is real.** A throwaway SQLite file per test, created from the
  same ``Base.metadata`` the migrations produce, with the process-wide engine
  pointed at it so background tasks and the scheduler (which open their own
  sessions) see the same data as the request that started them.
* **The engine is real.** Nothing mocks :mod:`app.scans.engine` or the
  indicators. A test that asserts a match asserts that the actual arithmetic
  produced it - otherwise the test proves only that the mock was called.
* **Only the network is faked.** Either at the HTTP boundary with ``respx``, or
  by injecting a :class:`FakeProvider` through the ``get_provider_factory``
  dependency, which is exactly the seam production uses to build a provider.
"""

from __future__ import annotations

import gzip
import json
from collections.abc import Iterator, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from app.api.deps import get_provider_factory
from app.api.rate_limit import reset_rate_limits
from app.auth.crypto import reset_cipher_cache
from app.core.config import reset_settings_cache
from app.data_providers.base import (
    CompanyIncome,
    InstrumentRecord,
    KeyRatio,
    MarketDataProvider,
    NormalizedCandle,
    ProviderName,
    ShareHolding,
)
from app.db import session as session_module
from app.db.base import Base
from app.db.repositories import CandleRepo, InstrumentRepo, SyncStateRepo
from app.db.session import build_engine, get_session
from app.main import create_app
from app.scans.types import Candle
from app.services.instrument_service import (
    BENCHMARK_KEY_FIELD,
    BENCHMARK_SYMBOL_FIELD,
    instrument_state_key,
)
from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from tests.fixtures import builders

#: A throwaway Fernet key, generated per run. Never a real credential.
TEST_ENCRYPTION_KEY = Fernet.generate_key().decode()

WEB_ORIGIN = "http://localhost:3000"
UNKNOWN_ORIGIN = "http://evil.example.com"
CLIENT_ID = "test-client-id"
CLIENT_SECRET = "test-client-secret-value"
REDIRECT_URI = "http://localhost:8000/api/v1/auth/upstox/callback"
INSTRUMENTS_URL = "https://assets.upstox.com/market-quote/instruments/exchange/complete.json.gz"

BENCHMARK_KEY = "NSE_INDEX|Nifty 50"
BENCHMARK_SYMBOL = "NIFTY 50"


# --------------------------------------------------------------------------- #
# environment / database
# --------------------------------------------------------------------------- #
@pytest.fixture(autouse=True)
def api_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    """Configure the process for one API test and undo it afterwards."""
    env = {
        "DATABASE_URL": f"sqlite+pysqlite:///{(tmp_path / 'api.sqlite3').as_posix()}",
        "TOKEN_ENCRYPTION_KEY": TEST_ENCRYPTION_KEY,
        "WEB_ORIGIN": WEB_ORIGIN,
        "ENVIRONMENT": "test",
        "LOG_LEVEL": "WARNING",
        "UPSTOX_CLIENT_ID": CLIENT_ID,
        "UPSTOX_CLIENT_SECRET": CLIENT_SECRET,
        "UPSTOX_REDIRECT_URI": REDIRECT_URI,
        "UPSTOX_INSTRUMENTS_URL": INSTRUMENTS_URL,
        "SCHEDULE_ENABLED": "false",
        "HTTP_MAX_RETRIES": "0",
        "HTTP_BACKOFF_BASE_SECONDS": "0.01",
        "HTTP_BACKOFF_MAX_SECONDS": "0.02",
        "BENCHMARK_INSTRUMENT_KEY": BENCHMARK_KEY,
        "BENCHMARK_SYMBOL": BENCHMARK_SYMBOL,
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    reset_settings_cache()
    reset_cipher_cache()
    reset_rate_limits()
    yield
    reset_settings_cache()
    reset_cipher_cache()
    reset_rate_limits()


@pytest.fixture()
def engine(api_env: None, tmp_path: Path) -> Iterator[Engine]:
    """A file-backed SQLite database, installed as the process-wide engine."""
    eng = build_engine(f"sqlite+pysqlite:///{(tmp_path / 'api.sqlite3').as_posix()}")
    Base.metadata.create_all(eng)
    factory = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False, class_=Session)
    session_module._engine = eng
    session_module._session_factory = factory
    try:
        yield eng
    finally:
        session_module._engine = None
        session_module._session_factory = None
        eng.dispose()


@pytest.fixture()
def db(engine: Engine) -> Iterator[Session]:
    """A session for arranging test data. Commit before calling the API."""
    with Session(engine, expire_on_commit=False) as session:
        yield session


# --------------------------------------------------------------------------- #
# fake market data provider
# --------------------------------------------------------------------------- #
class FakeProvider(MarketDataProvider):
    """An in-memory :class:`MarketDataProvider`.

    ``failures`` maps an instrument key to the exception raised for it, which is
    how a "one symbol's fetch failed" scenario is set up without any HTTP.
    """

    name = ProviderName.UPSTOX

    def __init__(
        self,
        *,
        instruments: Sequence[InstrumentRecord] = (),
        candles: dict[str, list[NormalizedCandle]] | None = None,
        failures: dict[str, Exception] | None = None,
    ) -> None:
        self.instruments = list(instruments)
        self.candles = candles or {}
        self.failures = failures or {}
        self.instrument_calls = 0
        self.candle_calls: list[tuple[str, date, date]] = []
        self.income_statements: dict[str, CompanyIncome] = {}
        self.share_holdings: dict[str, tuple[ShareHolding, ...]] = {}
        self.key_ratios: dict[str, tuple[KeyRatio, ...]] = {}
        self.fundamental_calls: list[tuple[str, str]] = []
        self.fundamental_failure: Exception | None = None
        self.closed = 0

    async def fetch_instruments(self) -> list[InstrumentRecord]:
        self.instrument_calls += 1
        return list(self.instruments)

    async def fetch_daily_candles(
        self, instrument_key: str, symbol: str, from_date: date, to_date: date
    ) -> list[NormalizedCandle]:
        self.candle_calls.append((instrument_key, from_date, to_date))
        failure = self.failures.get(instrument_key)
        if failure is not None:
            raise failure
        return [
            candle
            for candle in self.candles.get(instrument_key, [])
            if from_date <= candle.session_date <= to_date
        ]

    async def fetch_income_statement(self, isin: str) -> CompanyIncome:
        self.fundamental_calls.append(("income", isin))
        if self.fundamental_failure is not None:
            raise self.fundamental_failure
        return self.income_statements[isin]

    async def fetch_share_holdings(self, isin: str) -> tuple[ShareHolding, ...]:
        self.fundamental_calls.append(("holdings", isin))
        return self.share_holdings[isin]

    async def fetch_key_ratios(self, isin: str) -> tuple[KeyRatio, ...]:
        self.fundamental_calls.append(("ratios", isin))
        return self.key_ratios[isin]

    async def aclose(self) -> None:
        self.closed += 1


@pytest.fixture()
def fake_provider() -> FakeProvider:
    return FakeProvider()


# --------------------------------------------------------------------------- #
# application / client
# --------------------------------------------------------------------------- #
def _session_dependency(factory: sessionmaker[Session]):
    def dependency() -> Iterator[Session]:
        session = factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    return dependency


@pytest.fixture()
def app(engine: Engine) -> FastAPI:
    """An application instance bound to the test database."""
    application = create_app()
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, class_=Session)
    application.dependency_overrides[get_session] = _session_dependency(factory)
    return application


@pytest.fixture()
def raw_client(app: FastAPI) -> Iterator[TestClient]:
    """A client with the *real* provider factory (pair it with ``respx``)."""
    with TestClient(app) as client:
        yield client


@pytest.fixture()
def client(app: FastAPI, fake_provider: FakeProvider) -> Iterator[TestClient]:
    """A client whose provider is the in-memory fake."""
    app.dependency_overrides[get_provider_factory] = lambda: (
        lambda session, **kwargs: fake_provider
    )
    with TestClient(app) as test_client:
        yield test_client


# --------------------------------------------------------------------------- #
# seeding helpers
# --------------------------------------------------------------------------- #
def instrument_record(
    symbol: str,
    *,
    instrument_key: str | None = None,
    segment: str = "NSE_EQ",
    instrument_type: str = "EQ",
    name: str | None = None,
    isin: str | None = None,
) -> InstrumentRecord:
    return InstrumentRecord(
        provider=ProviderName.UPSTOX.value,
        instrument_key=instrument_key or f"NSE_EQ|{symbol}",
        exchange="NSE",
        segment=segment,
        symbol=symbol,
        name=name or f"{symbol} Limited",
        instrument_type=instrument_type,
        isin=isin,
        active=True,
        raw_metadata={},
    )


BENCHMARK_RECORD = instrument_record(
    BENCHMARK_SYMBOL,
    instrument_key=BENCHMARK_KEY,
    segment="NSE_INDEX",
    instrument_type="INDEX",
    name="Nifty 50",
)


def seed_instruments(session: Session, records: Sequence[InstrumentRecord]) -> None:
    """Store instrument-master rows and commit."""
    InstrumentRepo(session).upsert_many(list(records))
    session.commit()


def seed_benchmark_state(session: Session, instrument_key: str = BENCHMARK_KEY) -> None:
    """Record the resolved benchmark exactly as a real refresh would."""
    SyncStateRepo(session).set(
        instrument_state_key(),
        {
            BENCHMARK_KEY_FIELD: instrument_key,
            BENCHMARK_SYMBOL_FIELD: BENCHMARK_SYMBOL,
            "refreshedAt": datetime.now(UTC).isoformat(),
        },
    )
    session.commit()


def to_normalized(
    instrument_key: str, symbol: str, candles: Sequence[Candle]
) -> list[NormalizedCandle]:
    fetched_at = datetime.now(UTC)
    return [
        NormalizedCandle(
            instrument_key=instrument_key,
            symbol=symbol,
            session_date=candle.session_date,
            timestamp=datetime.combine(candle.session_date, datetime.min.time(), tzinfo=UTC),
            open=candle.open,
            high=candle.high,
            low=candle.low,
            close=candle.close,
            volume=candle.volume,
            open_interest=None,
            provider=ProviderName.UPSTOX.value,
            fetched_at=fetched_at,
        )
        for candle in candles
    ]


def seed_candles(
    session: Session, instrument_key: str, symbol: str, candles: Sequence[Candle]
) -> None:
    """Store daily candles for one instrument and commit."""
    CandleRepo(session).upsert_many(to_normalized(instrument_key, symbol, candles))
    session.commit()


def candles_csv(series: dict[str, Sequence[Candle]]) -> bytes:
    """Render candle series as the upload format: date,symbol,o,h,l,c,volume."""
    lines = ["date,symbol,open,high,low,close,volume"]
    for symbol, candles in series.items():
        for candle in candles:
            lines.append(
                f"{candle.session_date.isoformat()},{symbol},"
                f"{candle.open:.4f},{candle.high:.4f},{candle.low:.4f},"
                f"{candle.close:.4f},{candle.volume:.0f}"
            )
    return ("\n".join(lines) + "\n").encode("utf-8")


def gzipped_master(records: Sequence[dict[str, Any]]) -> bytes:
    """Serialise an instrument master the way Upstox publishes it."""
    return gzip.compress(json.dumps(list(records)).encode("utf-8"))


# --------------------------------------------------------------------------- #
# deterministic candle series
# --------------------------------------------------------------------------- #
DEFAULT_BARS = builders.DEFAULT_BARS


def trading_dates(count: int = DEFAULT_BARS) -> list[date]:
    """Weekday sessions ending on the builders' fixed date (always in the past)."""
    return builders.trading_dates(count)


def matching_stock(dates: Sequence[date]) -> list[Candle]:
    """A stock whose newest session is a qualifying bearish purple setup."""
    return builders.stock_candles(
        dates=list(dates), shocks={-1: builders.SHOCK_THREE_LANES}, bearish_at=(-1,)
    )


def quiet_stock(dates: Sequence[date]) -> list[Candle]:
    """A stock with no qualifying setup anywhere in the window."""
    return builders.stock_candles(dates=list(dates))


def benchmark_series(dates: Sequence[date], *, drift: float = 0.0) -> list[Candle]:
    return builders.benchmark_candles(list(dates), drift=drift)
