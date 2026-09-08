"""Token lifecycle: encryption at rest, connection status, reconnect signalling."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from app.auth.token_store import TokenStore
from app.core.errors import AuthExpiredError, NotConnectedError

TOKEN = "upstox-access-token"


def _store(token_repo) -> TokenStore:
    return TokenStore(session=None, repo=token_repo)


def _save(store: TokenStore, *, expires_in: timedelta = timedelta(hours=6), token: str = TOKEN):
    store.save_token(
        access_token=token,
        expires_at=datetime.now(UTC) + expires_in,
        upstox_user_id="AB1234",
        token_type="Bearer",
        raw_metadata={"broker": "UPSTOX"},
    )


# --------------------------------------------------------------------------
# Storage
# --------------------------------------------------------------------------


def test_saved_token_is_encrypted_at_rest(use_settings, settings, token_repo):
    use_settings(settings)
    store = _store(token_repo)
    _save(store)

    stored = token_repo.get("UPSTOX").access_token_encrypted
    assert isinstance(stored, bytes)
    assert TOKEN.encode() not in stored
    assert store.get_access_token() == TOKEN


def test_saving_without_an_encryption_key_raises_rather_than_storing_plaintext(
    use_settings, unconfigured_settings, token_repo
):
    use_settings(unconfigured_settings)
    store = _store(token_repo)
    with pytest.raises(Exception) as excinfo:
        _save(store)
    assert "UPSTOX_NOT_CONFIGURED" in str(excinfo.value.code)
    assert token_repo.rows == {}


def test_repr_does_not_expose_the_token(use_settings, settings, token_repo):
    use_settings(settings)
    store = _store(token_repo)
    _save(store)
    assert TOKEN not in repr(store)


# --------------------------------------------------------------------------
# Reads
# --------------------------------------------------------------------------


def test_get_access_token_without_a_row_raises_not_connected(use_settings, settings, token_repo):
    use_settings(settings)
    with pytest.raises(NotConnectedError):
        _store(token_repo).get_access_token()


def test_get_access_token_after_expiry_raises_auth_expired(use_settings, settings, token_repo):
    use_settings(settings)
    store = _store(token_repo)
    _save(store, expires_in=timedelta(seconds=-1))
    with pytest.raises(AuthExpiredError):
        store.get_access_token()


def test_try_get_access_token_returns_none_when_unusable(use_settings, settings, token_repo):
    use_settings(settings)
    store = _store(token_repo)
    assert store.try_get_access_token() is None
    _save(store, expires_in=timedelta(seconds=-1))
    assert store.try_get_access_token() is None
    _save(store)
    assert store.try_get_access_token() == TOKEN


def test_naive_expiry_from_the_database_is_treated_as_utc(use_settings, settings, token_repo):
    use_settings(settings)
    store = _store(token_repo)
    _save(store)
    row = token_repo.get("UPSTOX")
    row.expires_at = (datetime.now(UTC) + timedelta(hours=2)).replace(tzinfo=None)
    assert store.get_access_token() == TOKEN
    assert store.status().expires_at.tzinfo is not None


# --------------------------------------------------------------------------
# Status
# --------------------------------------------------------------------------


def test_status_not_configured(use_settings, unconfigured_settings, token_repo):
    use_settings(unconfigured_settings)
    status = _store(token_repo).status()
    assert status.configured is False
    assert status.connected is False
    assert status.needs_reconnect is False
    assert status.expires_at is None
    assert status.expires_in_seconds is None


def test_status_configured_but_never_connected(use_settings, settings, token_repo):
    use_settings(settings)
    status = _store(token_repo).status()
    assert status.configured is True
    assert status.connected is False
    assert status.needs_reconnect is True
    assert status.upstox_user_id is None
    assert status.connected_at is None


def test_status_connected(use_settings, settings, token_repo):
    use_settings(settings)
    store = _store(token_repo)
    _save(store, expires_in=timedelta(hours=6))
    status = store.status()

    assert status.connected is True
    assert status.configured is True
    assert status.needs_reconnect is False
    assert status.upstox_user_id == "AB1234"
    assert status.connected_at is not None
    assert 6 * 3600 - 5 <= status.expires_in_seconds <= 6 * 3600


def test_status_expiring_soon_is_still_connected(use_settings, settings, token_repo):
    use_settings(settings)
    store = _store(token_repo)
    _save(store, expires_in=timedelta(minutes=4))
    status = store.status()

    assert status.connected is True
    assert status.needs_reconnect is False
    assert 0 < status.expires_in_seconds <= 4 * 60


def test_status_expired_needs_reconnect(use_settings, settings, token_repo):
    use_settings(settings)
    store = _store(token_repo)
    _save(store, expires_in=timedelta(hours=-1))
    status = store.status()

    assert status.connected is False
    assert status.needs_reconnect is True
    assert status.expires_in_seconds == 0
    assert status.expires_at is not None


def test_status_accepts_an_explicit_now(use_settings, settings, token_repo):
    use_settings(settings)
    store = _store(token_repo)
    _save(store, expires_in=timedelta(hours=6))

    future = datetime.now(UTC) + timedelta(hours=7)
    assert store.status(now=future).connected is False
    assert store.status(now=future).needs_reconnect is True


# --------------------------------------------------------------------------
# Disconnect
# --------------------------------------------------------------------------


def test_disconnect_removes_the_token(use_settings, settings, token_repo):
    use_settings(settings)
    store = _store(token_repo)
    _save(store)

    assert store.disconnect() is True
    assert store.disconnect() is False
    assert store.status().connected is False
