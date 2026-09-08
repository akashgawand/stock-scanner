"""Upstox OAuth routes: state handling, token storage and secret hygiene."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx
from app.auth.crypto import get_cipher
from app.core.config import reset_settings_cache
from app.db.models import OAuthState, UpstoxToken
from app.db.repositories import OAuthStateRepo, TokenRepo
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from tests.api.conftest import CLIENT_SECRET, WEB_ORIGIN

TOKEN_URL = "https://api.upstox.com/v2/login/authorization/token"
ACCESS_TOKEN = "upstox-access-token-abc123-SECRET"
AUTH_CODE = "authorization-code-xyz789"


def _store_token(session: Session, *, expires_in: timedelta) -> None:
    TokenRepo(session).save(
        provider="UPSTOX",
        access_token_encrypted=get_cipher().encrypt(ACCESS_TOKEN),
        expires_at=datetime.now(UTC) + expires_in,
        upstox_user_id="UP1234",
        token_type="Bearer",
        raw_metadata={"user_name": "Test User"},
    )
    session.commit()


# --------------------------------------------------------------------------- #
# status
# --------------------------------------------------------------------------- #
def test_status_reports_not_configured_without_credentials(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("UPSTOX_CLIENT_ID", "")
    monkeypatch.setenv("UPSTOX_CLIENT_SECRET", "")
    reset_settings_cache()

    body = client.get("/api/v1/auth/upstox/status").json()

    assert body["configured"] is False
    assert body["connected"] is False
    assert body["needsReconnect"] is False


def test_status_reports_configured_but_disconnected(client: TestClient) -> None:
    body = client.get("/api/v1/auth/upstox/status").json()

    assert body["configured"] is True
    assert body["connected"] is False
    assert body["needsReconnect"] is True
    assert body["expiresAt"] is None


def test_status_reports_a_live_connection(client: TestClient, db: Session) -> None:
    _store_token(db, expires_in=timedelta(hours=5))

    body = client.get("/api/v1/auth/upstox/status").json()

    assert body["connected"] is True
    assert body["needsReconnect"] is False
    assert body["upstoxUserId"] == "UP1234"
    assert body["expiresInSeconds"] > 0
    assert ACCESS_TOKEN not in client.get("/api/v1/auth/upstox/status").text


def test_status_reports_an_expired_connection(client: TestClient, db: Session) -> None:
    _store_token(db, expires_in=timedelta(hours=-1))

    body = client.get("/api/v1/auth/upstox/status").json()

    assert body["connected"] is False
    assert body["needsReconnect"] is True
    assert body["expiresInSeconds"] == 0


# --------------------------------------------------------------------------- #
# start
# --------------------------------------------------------------------------- #
def test_start_redirects_to_upstox_and_stores_a_state(client: TestClient, db: Session) -> None:
    response = client.get("/api/v1/auth/upstox/start", follow_redirects=False)

    assert response.status_code == 302
    location = response.headers["location"]
    assert location.startswith("https://api.upstox.com/v2/login/authorization/dialog?")
    assert "response_type=code" in location
    assert "client_id=test-client-id" in location
    assert CLIENT_SECRET not in location

    states = list(db.scalars(select(OAuthState)))
    assert len(states) == 1
    assert states[0].consumed_at is None
    assert states[0].state in location


# --------------------------------------------------------------------------- #
# callback
# --------------------------------------------------------------------------- #
def test_callback_rejects_an_unknown_state(client: TestClient) -> None:
    response = client.get(
        "/api/v1/auth/upstox/callback",
        params={"code": AUTH_CODE, "state": "never-issued"},
        follow_redirects=False,
    )

    assert response.status_code == 302
    assert response.headers["location"].startswith(WEB_ORIGIN)
    assert "upstox=error" in response.headers["location"]
    assert "code=UPSTOX_OAUTH_STATE_INVALID" in response.headers["location"]


def test_callback_rejects_an_expired_state(client: TestClient, db: Session) -> None:
    OAuthStateRepo(db).create("expired-state", ttl_seconds=-10)
    db.commit()

    response = client.get(
        "/api/v1/auth/upstox/callback",
        params={"code": AUTH_CODE, "state": "expired-state"},
        follow_redirects=False,
    )

    assert "code=UPSTOX_OAUTH_STATE_INVALID" in response.headers["location"]


@respx.mock
def test_callback_exchanges_the_code_and_stores_an_encrypted_token(
    client: TestClient, db: Session
) -> None:
    route = respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": ACCESS_TOKEN,
                "token_type": "Bearer",
                "user_id": "UP1234",
                "user_name": "Test User",
            },
        )
    )
    start = client.get("/api/v1/auth/upstox/start", follow_redirects=False)
    state = db.scalars(select(OAuthState)).one().state

    response = client.get(
        "/api/v1/auth/upstox/callback",
        params={"code": AUTH_CODE, "state": state},
        follow_redirects=False,
    )

    assert start.status_code == 302
    assert route.called
    assert response.status_code == 302
    assert response.headers["location"] == f"{WEB_ORIGIN}/?upstox=connected"

    # The token is stored, encrypted, and nothing leaked to the browser.
    stored = db.scalars(select(UpstoxToken)).one()
    assert ACCESS_TOKEN.encode() not in bytes(stored.access_token_encrypted)
    assert get_cipher().decrypt(stored.access_token_encrypted) == ACCESS_TOKEN
    assert ACCESS_TOKEN not in response.text
    assert ACCESS_TOKEN not in response.headers["location"]
    assert AUTH_CODE not in response.headers["location"]


@respx.mock
def test_callback_refuses_to_reuse_a_state(client: TestClient, db: Session) -> None:
    respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(200, json={"access_token": ACCESS_TOKEN, "user_id": "UP1"})
    )
    client.get("/api/v1/auth/upstox/start", follow_redirects=False)
    state = db.scalars(select(OAuthState)).one().state
    first = client.get(
        "/api/v1/auth/upstox/callback",
        params={"code": AUTH_CODE, "state": state},
        follow_redirects=False,
    )

    replay = client.get(
        "/api/v1/auth/upstox/callback",
        params={"code": AUTH_CODE, "state": state},
        follow_redirects=False,
    )

    assert "upstox=connected" in first.headers["location"]
    assert "code=UPSTOX_OAUTH_STATE_INVALID" in replay.headers["location"]


@respx.mock
def test_callback_reports_a_rejected_code_without_leaking_it(
    client: TestClient, db: Session
) -> None:
    respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(400, json={"errors": [{"errorCode": "UDAPI100057"}]})
    )
    client.get("/api/v1/auth/upstox/start", follow_redirects=False)
    state = db.scalars(select(OAuthState)).one().state

    response = client.get(
        "/api/v1/auth/upstox/callback",
        params={"code": AUTH_CODE, "state": state},
        follow_redirects=False,
    )

    assert "code=UPSTOX_OAUTH_FAILED" in response.headers["location"]
    assert AUTH_CODE not in response.headers["location"]


def test_callback_reports_a_provider_side_error(client: TestClient) -> None:
    response = client.get(
        "/api/v1/auth/upstox/callback",
        params={"error": "access_denied", "error_description": "user said no"},
        follow_redirects=False,
    )

    assert "code=UPSTOX_OAUTH_FAILED" in response.headers["location"]


@respx.mock
def test_oauth_flow_never_writes_a_secret_to_the_logs(
    client: TestClient, db: Session, caplog: pytest.LogCaptureFixture
) -> None:
    respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(200, json={"access_token": ACCESS_TOKEN, "user_id": "UP1"})
    )
    with caplog.at_level(logging.DEBUG):
        client.get("/api/v1/auth/upstox/start", follow_redirects=False)
        state = db.scalars(select(OAuthState)).one().state
        client.get(
            "/api/v1/auth/upstox/callback",
            params={"code": AUTH_CODE, "state": state},
            follow_redirects=False,
        )

    # Only the server's own log lines are inspected. ``httpx`` also logs, but in
    # this process that is the *test client* recording the URL it just called -
    # the browser's request, not something the service wrote down.
    logged = "\n".join(
        record.getMessage() for record in caplog.records if not record.name.startswith("httpx")
    )
    assert ACCESS_TOKEN not in logged
    assert AUTH_CODE not in logged
    assert CLIENT_SECRET not in logged
    assert state not in logged


# --------------------------------------------------------------------------- #
# disconnect
# --------------------------------------------------------------------------- #
def test_disconnect_clears_the_stored_token(client: TestClient, db: Session) -> None:
    _store_token(db, expires_in=timedelta(hours=5))

    response = client.delete("/api/v1/auth/upstox/connection")

    assert response.status_code == 204
    assert response.content == b""
    assert db.scalars(select(UpstoxToken)).first() is None
    assert client.get("/api/v1/auth/upstox/status").json()["connected"] is False


def test_disconnect_is_idempotent(client: TestClient) -> None:
    assert client.delete("/api/v1/auth/upstox/connection").status_code == 204
    assert client.delete("/api/v1/auth/upstox/connection").status_code == 204
