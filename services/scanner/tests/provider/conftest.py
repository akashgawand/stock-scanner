"""Shared fixtures for provider/auth tests.

Every test here is database-free: repositories are replaced with in-memory
fakes, and the only real boundary exercised is HTTP (mocked with respx).
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from app.auth import crypto as crypto_module
from app.auth import token_store as token_store_module
from app.core.config import Settings
from app.data_providers.http import ResilientClient
from cryptography.fernet import Fernet

#: A throwaway Fernet key - generated per test run, never a real credential.
TEST_ENCRYPTION_KEY = Fernet.generate_key().decode()

TEST_CLIENT_ID = "test-client-id"
TEST_CLIENT_SECRET = "test-client-secret-value"
TEST_REDIRECT_URI = "http://localhost:8000/api/v1/auth/upstox/callback"


@pytest.fixture
def settings() -> Settings:
    """Fully configured settings with fast, deterministic retry knobs."""
    return Settings(
        upstox_client_id=TEST_CLIENT_ID,
        upstox_client_secret=TEST_CLIENT_SECRET,
        upstox_redirect_uri=TEST_REDIRECT_URI,
        upstox_api_base="https://api.upstox.com",
        upstox_auth_base="https://api.upstox.com/v2/login/authorization/dialog",
        upstox_instruments_url=(
            "https://assets.upstox.com/market-quote/instruments/exchange/complete.json.gz"
        ),
        token_encryption_key=TEST_ENCRYPTION_KEY,
        oauth_state_ttl_seconds=600,
        http_timeout_seconds=5.0,
        http_connect_timeout_seconds=2.0,
        http_max_retries=2,
        http_backoff_base_seconds=0.01,
        http_backoff_max_seconds=0.05,
        candle_chunk_days=3650,
        upstox_historical_requests_per_minute=100_000,
    )


@pytest.fixture
def unconfigured_settings() -> Settings:
    """Settings with no Upstox credentials and no encryption key."""
    return Settings(
        upstox_client_id="",
        upstox_client_secret="",
        upstox_redirect_uri=TEST_REDIRECT_URI,
        token_encryption_key="",
    )


class RecordingSleeper:
    """Async sleep replacement that records the delays it was asked for."""

    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, delay: float) -> None:
        self.delays.append(delay)


@pytest.fixture
def sleeper() -> RecordingSleeper:
    return RecordingSleeper()


@pytest.fixture
def make_client(sleeper: RecordingSleeper):
    """Factory for a ResilientClient with deterministic jitter and no real sleeping."""

    def _factory(**overrides: Any) -> ResilientClient:
        params: dict[str, Any] = {
            "base_url": "https://api.upstox.com",
            "timeout": 5.0,
            "connect_timeout": 2.0,
            "max_retries": 2,
            "backoff_base": 0.5,
            "backoff_max": 4.0,
            "sleeper": sleeper,
            "rng": random.Random(1337),
        }
        params.update(overrides)
        return ResilientClient(**params)

    return _factory


# --------------------------------------------------------------------------
# Fakes for the repositories owned by the persistence agent
# --------------------------------------------------------------------------


@dataclass
class FakeTokenRow:
    """Stand-in for the ``UpstoxToken`` ORM row."""

    access_token_encrypted: bytes
    expires_at: datetime
    upstox_user_id: str | None = None
    token_type: str | None = None
    created_at: datetime | None = None


class FakeTokenRepo:
    """In-memory ``TokenRepo``."""

    def __init__(self) -> None:
        self.rows: dict[str, FakeTokenRow] = {}

    def save(
        self,
        *,
        provider: str,
        access_token_encrypted: bytes,
        expires_at: datetime,
        upstox_user_id: str | None,
        token_type: str | None,
        raw_metadata: dict[str, Any],
    ) -> FakeTokenRow:
        row = FakeTokenRow(
            access_token_encrypted=access_token_encrypted,
            expires_at=expires_at,
            upstox_user_id=upstox_user_id,
            token_type=token_type,
            created_at=datetime.now(UTC),
        )
        self.raw_metadata = dict(raw_metadata)
        self.rows[provider] = row
        return row

    def get(self, provider: str = "UPSTOX") -> FakeTokenRow | None:
        return self.rows.get(provider)

    def delete(self, provider: str = "UPSTOX") -> bool:
        return self.rows.pop(provider, None) is not None


@dataclass
class FakeStateRow:
    state: str
    expires_at: datetime
    redirect_after: str | None = None
    consumed: bool = False


class FakeStateRepo:
    """In-memory ``OAuthStateRepo`` with real TTL and single-use semantics."""

    def __init__(self, now: datetime | None = None) -> None:
        self.rows: dict[str, FakeStateRow] = {}
        self.now = now or datetime.now(UTC)

    def create(
        self, state: str, ttl_seconds: int, redirect_after: str | None = None
    ) -> FakeStateRow:
        row = FakeStateRow(
            state=state,
            expires_at=self.now + timedelta(seconds=ttl_seconds),
            redirect_after=redirect_after,
        )
        self.rows[state] = row
        return row

    def consume(self, state: str) -> FakeStateRow | None:
        row = self.rows.get(state)
        if row is None or row.consumed or row.expires_at <= self.now:
            return None
        row.consumed = True
        return row

    def purge_expired(self) -> int:
        stale = [k for k, v in self.rows.items() if v.expires_at <= self.now]
        for key in stale:
            del self.rows[key]
        return len(stale)


@pytest.fixture
def token_repo() -> FakeTokenRepo:
    return FakeTokenRepo()


@pytest.fixture
def state_repo() -> FakeStateRepo:
    return FakeStateRepo()


@pytest.fixture
def use_settings(monkeypatch: pytest.MonkeyPatch):
    """Point the auth modules' ``get_settings`` at a specific Settings object."""

    def _apply(target: Settings) -> Settings:
        monkeypatch.setattr(crypto_module, "get_settings", lambda: target)
        monkeypatch.setattr(token_store_module, "get_settings", lambda: target)
        crypto_module.reset_cipher_cache()
        return target

    yield _apply
    crypto_module.reset_cipher_cache()
