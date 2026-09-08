"""Proof that credentials never reach a log line, a URL or an error payload.

These tests drive the real code paths (success, retry, auth failure, exhaustion)
with logging captured at DEBUG, then assert the secrets are nowhere to be found.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
import respx
from app.auth.token_store import TokenStore
from app.auth.upstox_oauth import UpstoxOAuth
from app.core.errors import AppError, AuthExpiredError, ProviderError
from app.data_providers.upstox import UpstoxProvider

from tests.provider.conftest import TEST_CLIENT_SECRET

ACCESS_TOKEN = "eyJhbGciOi-DO-NOT-LEAK-THIS-TOKEN"
AUTH_CODE = "authorization-code-DO-NOT-LEAK"
CANDLE_ROUTE = "https://api.upstox.com/v3/historical-candle/"
TOKEN_URL = "https://api.upstox.com/v2/login/authorization/token"


@pytest.fixture(autouse=True)
def capture_everything(caplog):
    caplog.set_level(logging.DEBUG)
    return caplog


def assert_clean(caplog, *secrets: str) -> None:
    for secret in secrets:
        assert secret not in caplog.text


async def test_successful_fetch_never_logs_the_token(settings, caplog):
    upstox = UpstoxProvider(access_token=ACCESS_TOKEN, settings=settings)
    with respx.mock:
        respx.get(url__startswith=CANDLE_ROUTE).mock(
            return_value=httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": {
                        "candles": [["2024-03-06T00:00:00+05:30", 99.0, 101.0, 98.0, 100.0, 10.0]]
                    },
                },
            )
        )
        candles = await upstox.fetch_daily_candles(
            "NSE_EQ|INE848E01016", "NHPC", date(2024, 3, 1), date(2024, 3, 8)
        )
    await upstox.aclose()

    assert len(candles) == 1
    assert_clean(caplog, ACCESS_TOKEN)


async def test_retry_path_never_logs_the_token(settings, caplog):
    upstox = UpstoxProvider(access_token=ACCESS_TOKEN, settings=settings)
    with respx.mock:
        respx.get(url__startswith=CANDLE_ROUTE).mock(return_value=httpx.Response(503))
        with pytest.raises(ProviderError) as excinfo:
            await upstox.fetch_daily_candles(
                "NSE_EQ|INE848E01016", "NHPC", date(2024, 3, 1), date(2024, 3, 8)
            )
    await upstox.aclose()

    # The retry warnings fired, and none of them carried the credential.
    assert "Retrying GET" in caplog.text
    assert_clean(caplog, ACCESS_TOKEN)
    assert ACCESS_TOKEN not in str(excinfo.value)
    assert ACCESS_TOKEN not in str(excinfo.value.details)
    assert ACCESS_TOKEN not in str(excinfo.value.to_payload())


async def test_auth_failure_never_echoes_the_token(settings, caplog):
    upstox = UpstoxProvider(access_token=ACCESS_TOKEN, settings=settings)
    with respx.mock:
        respx.get(url__startswith=CANDLE_ROUTE).mock(
            return_value=httpx.Response(
                401, json={"errors": [{"errorCode": "UDAPI100050", "message": "Invalid token"}]}
            )
        )
        with pytest.raises(AuthExpiredError) as excinfo:
            await upstox.fetch_daily_candles(
                "NSE_EQ|INE848E01016", "NHPC", date(2024, 3, 1), date(2024, 3, 8)
            )
    await upstox.aclose()

    assert_clean(caplog, ACCESS_TOKEN)
    assert ACCESS_TOKEN not in str(excinfo.value.to_payload())


async def test_oauth_exchange_never_logs_the_secret_or_the_code(settings, caplog):
    oauth = UpstoxOAuth(settings=settings)
    with respx.mock:
        route = respx.post(TOKEN_URL).mock(
            side_effect=[
                httpx.Response(503),
                httpx.Response(
                    200,
                    json={
                        "access_token": ACCESS_TOKEN,
                        "user_id": "AB1234",
                        "email": "trader@example.com",
                    },
                ),
            ]
        )
        token = await oauth.exchange_code(AUTH_CODE)
    await oauth.aclose()

    assert token.access_token == ACCESS_TOKEN
    assert_clean(caplog, ACCESS_TOKEN, TEST_CLIENT_SECRET, AUTH_CODE)
    for call in route.calls:
        url = str(call.request.url)
        assert TEST_CLIENT_SECRET not in url
        assert AUTH_CODE not in url
        assert ACCESS_TOKEN not in url


async def test_oauth_failure_never_logs_the_secret(settings, caplog):
    oauth = UpstoxOAuth(settings=settings)
    with respx.mock:
        respx.post(TOKEN_URL).mock(return_value=httpx.Response(400, json={"errors": []}))
        with pytest.raises(AppError) as excinfo:
            await oauth.exchange_code(AUTH_CODE)
    await oauth.aclose()

    assert_clean(caplog, TEST_CLIENT_SECRET, AUTH_CODE)
    assert TEST_CLIENT_SECRET not in str(excinfo.value.to_payload())


def test_token_store_never_logs_the_token(use_settings, settings, token_repo, caplog):
    use_settings(settings)
    store = TokenStore(session=None, repo=token_repo)
    store.save_token(
        access_token=ACCESS_TOKEN,
        expires_at=datetime.now(UTC) + timedelta(hours=5),
        upstox_user_id="AB1234",
        token_type="Bearer",
        raw_metadata={"broker": "UPSTOX"},
    )
    assert store.get_access_token() == ACCESS_TOKEN
    store.status()
    store.disconnect()

    assert "Stored Upstox token" in caplog.text
    assert_clean(caplog, ACCESS_TOKEN)
