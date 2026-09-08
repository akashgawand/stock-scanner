"""Upstox OAuth: authorization URL, token exchange, state, expiry boundary."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import respx
from app.auth.upstox_oauth import (
    TOKEN_PATH,
    UpstoxOAuth,
    consume_state,
    issue_state,
    new_state,
    next_token_expiry,
    redact_token_payload,
)
from app.core.config import IST
from app.core.errors import AppError, ErrorCode, ProviderError

from tests.provider.conftest import TEST_CLIENT_ID, TEST_CLIENT_SECRET, TEST_REDIRECT_URI

TOKEN_URL = f"https://api.upstox.com{TOKEN_PATH}"

TOKEN_RESPONSE = {
    "email": "trader@example.com",
    "exchanges": ["NSE", "BSE"],
    "products": ["D", "I"],
    "broker": "UPSTOX",
    "user_id": "AB1234",
    "user_name": "Test Trader",
    "order_types": ["MARKET", "LIMIT"],
    "user_type": "individual",
    "poa": False,
    "is_active": True,
    "access_token": "super-secret-access-token",
    "extended_token": "super-secret-extended-token",
}


# --------------------------------------------------------------------------
# Authorization URL
# --------------------------------------------------------------------------


def test_build_authorization_url_contains_every_required_parameter(settings):
    oauth = UpstoxOAuth(settings=settings)
    url = oauth.build_authorization_url("state-123")
    parsed = urlparse(url)
    query = parse_qs(parsed.query)

    assert parsed.scheme == "https"
    assert parsed.netloc == "api.upstox.com"
    assert parsed.path == "/v2/login/authorization/dialog"
    assert query["client_id"] == [TEST_CLIENT_ID]
    assert query["redirect_uri"] == [TEST_REDIRECT_URI]
    assert query["response_type"] == ["code"]
    assert query["state"] == ["state-123"]


def test_build_authorization_url_percent_encodes_the_redirect(settings):
    oauth = UpstoxOAuth(settings=settings)
    url = oauth.build_authorization_url("a b/c&d=e")
    assert "http%3A%2F%2Flocalhost%3A8000" in url
    assert "state=a+b%2Fc%26d%3De" in url
    assert parse_qs(urlparse(url).query)["state"] == ["a b/c&d=e"]


def test_build_authorization_url_never_contains_the_client_secret(settings):
    oauth = UpstoxOAuth(settings=settings)
    assert TEST_CLIENT_SECRET not in oauth.build_authorization_url(new_state())


def test_build_authorization_url_requires_configuration(unconfigured_settings):
    oauth = UpstoxOAuth(settings=unconfigured_settings)
    with pytest.raises(AppError) as excinfo:
        oauth.build_authorization_url("state")
    assert excinfo.value.code == ErrorCode.UPSTOX_NOT_CONFIGURED


def test_new_state_is_random_and_long():
    states = {new_state() for _ in range(50)}
    assert len(states) == 50
    assert all(len(state) >= 40 for state in states)


# --------------------------------------------------------------------------
# Token exchange
# --------------------------------------------------------------------------


async def test_exchange_code_posts_form_encoded_body(settings):
    oauth = UpstoxOAuth(settings=settings)
    with respx.mock:
        route = respx.post(TOKEN_URL).mock(return_value=httpx.Response(200, json=TOKEN_RESPONSE))
        token = await oauth.exchange_code("auth-code-42")
    await oauth.aclose()

    request = route.calls[0].request
    assert request.headers["content-type"] == "application/x-www-form-urlencoded"
    assert request.headers["accept"] == "application/json"

    body = parse_qs(request.content.decode())
    assert body["code"] == ["auth-code-42"]
    assert body["client_id"] == [TEST_CLIENT_ID]
    assert body["client_secret"] == [TEST_CLIENT_SECRET]
    assert body["redirect_uri"] == [TEST_REDIRECT_URI]
    assert body["grant_type"] == ["authorization_code"]

    assert token.access_token == "super-secret-access-token"
    assert token.upstox_user_id == "AB1234"


async def test_exchange_code_never_puts_secrets_in_the_url(settings):
    oauth = UpstoxOAuth(settings=settings)
    with respx.mock:
        route = respx.post(TOKEN_URL).mock(return_value=httpx.Response(200, json=TOKEN_RESPONSE))
        await oauth.exchange_code("auth-code-42")
    await oauth.aclose()

    url = str(route.calls[0].request.url)
    assert url == TOKEN_URL
    assert TEST_CLIENT_SECRET not in url
    assert "auth-code-42" not in url
    assert urlparse(url).query == ""


async def test_exchange_code_expiry_is_the_next_0330_ist_in_utc(settings):
    oauth = UpstoxOAuth(settings=settings)
    with respx.mock:
        respx.post(TOKEN_URL).mock(return_value=httpx.Response(200, json=TOKEN_RESPONSE))
        token = await oauth.exchange_code("code")
    await oauth.aclose()

    assert token.expires_at.tzinfo is not None
    assert token.expires_at.utcoffset() == timedelta(0)
    ist = token.expires_at.astimezone(IST)
    assert (ist.hour, ist.minute) == (3, 30)
    assert token.expires_at > datetime.now(UTC)


async def test_exchange_code_redacts_credentials_from_raw_metadata(settings):
    oauth = UpstoxOAuth(settings=settings)
    with respx.mock:
        respx.post(TOKEN_URL).mock(return_value=httpx.Response(200, json=TOKEN_RESPONSE))
        token = await oauth.exchange_code("code")
    await oauth.aclose()

    assert "access_token" not in token.raw
    assert "extended_token" not in token.raw
    assert "super-secret" not in str(token.raw)
    assert token.raw["user_id"] == "AB1234"
    assert token.raw["broker"] == "UPSTOX"


async def test_token_repr_hides_the_access_token(settings):
    oauth = UpstoxOAuth(settings=settings)
    with respx.mock:
        respx.post(TOKEN_URL).mock(return_value=httpx.Response(200, json=TOKEN_RESPONSE))
        token = await oauth.exchange_code("code")
    await oauth.aclose()

    assert "super-secret-access-token" not in repr(token)
    assert "super-secret-access-token" not in repr(oauth)


async def test_exchange_code_rejects_a_response_without_a_token(settings):
    oauth = UpstoxOAuth(settings=settings)
    with respx.mock:
        respx.post(TOKEN_URL).mock(return_value=httpx.Response(200, json={"user_id": "AB1234"}))
        with pytest.raises(AppError) as excinfo:
            await oauth.exchange_code("code")
    await oauth.aclose()
    assert excinfo.value.code == ErrorCode.UPSTOX_OAUTH_FAILED


async def test_exchange_code_maps_a_400_to_oauth_failed(settings):
    oauth = UpstoxOAuth(settings=settings)
    with respx.mock:
        route = respx.post(TOKEN_URL).mock(
            return_value=httpx.Response(
                400, json={"errors": [{"errorCode": "UDAPI100057", "message": "Invalid code"}]}
            )
        )
        with pytest.raises(AppError) as excinfo:
            await oauth.exchange_code("bad-code")
    await oauth.aclose()

    assert excinfo.value.code == ErrorCode.UPSTOX_OAUTH_FAILED
    assert route.call_count == 1


async def test_exchange_code_maps_a_401_to_oauth_failed(settings):
    oauth = UpstoxOAuth(settings=settings)
    with respx.mock:
        respx.post(TOKEN_URL).mock(return_value=httpx.Response(401, json={"errors": []}))
        with pytest.raises(AppError) as excinfo:
            await oauth.exchange_code("bad-code")
    await oauth.aclose()
    assert excinfo.value.code == ErrorCode.UPSTOX_OAUTH_FAILED


async def test_exchange_code_propagates_a_retryable_provider_error(settings):
    oauth = UpstoxOAuth(settings=settings)
    with respx.mock:
        respx.post(TOKEN_URL).mock(return_value=httpx.Response(503))
        with pytest.raises(ProviderError) as excinfo:
            await oauth.exchange_code("code")
    await oauth.aclose()
    assert excinfo.value.retryable is True


async def test_exchange_code_requires_a_code(settings):
    oauth = UpstoxOAuth(settings=settings)
    with pytest.raises(AppError) as excinfo:
        await oauth.exchange_code("  ")
    await oauth.aclose()
    assert excinfo.value.code == ErrorCode.UPSTOX_OAUTH_FAILED


def test_redact_token_payload_drops_unknown_and_secret_keys():
    safe = redact_token_payload({**TOKEN_RESPONSE, "future_secret_field": "leak-me"})
    assert "future_secret_field" not in safe
    assert "access_token" not in safe
    assert safe["email"] == "trader@example.com"


# --------------------------------------------------------------------------
# OAuth state: single-use, TTL bound
# --------------------------------------------------------------------------


def test_issue_state_persists_a_random_state(state_repo, settings):
    state = issue_state(state_repo, ttl_seconds=settings.oauth_state_ttl_seconds)
    assert state in state_repo.rows
    assert consume_state(state_repo, state).state == state


def test_unknown_state_is_rejected(state_repo):
    with pytest.raises(AppError) as excinfo:
        consume_state(state_repo, "never-issued")
    assert excinfo.value.code == ErrorCode.UPSTOX_OAUTH_STATE_INVALID


@pytest.mark.parametrize("state", [None, "", "   "])
def test_missing_state_is_rejected(state_repo, state):
    with pytest.raises(AppError) as excinfo:
        consume_state(state_repo, state)
    assert excinfo.value.code == ErrorCode.UPSTOX_OAUTH_STATE_INVALID


def test_expired_state_is_rejected(state_repo):
    state = issue_state(state_repo, ttl_seconds=600)
    state_repo.now += timedelta(seconds=601)
    with pytest.raises(AppError) as excinfo:
        consume_state(state_repo, state)
    assert excinfo.value.code == ErrorCode.UPSTOX_OAUTH_STATE_INVALID


def test_state_is_single_use(state_repo):
    state = issue_state(state_repo, ttl_seconds=600)
    consume_state(state_repo, state)
    with pytest.raises(AppError) as excinfo:
        consume_state(state_repo, state)
    assert excinfo.value.code == ErrorCode.UPSTOX_OAUTH_STATE_INVALID


# --------------------------------------------------------------------------
# next_token_expiry
# --------------------------------------------------------------------------


def test_expiry_before_0330_is_today(settings):
    now = datetime(2026, 3, 10, 1, 15, tzinfo=IST)
    expiry = next_token_expiry(now)
    assert expiry.astimezone(IST) == datetime(2026, 3, 10, 3, 30, tzinfo=IST)


def test_expiry_after_0330_is_tomorrow():
    now = datetime(2026, 3, 10, 9, 45, tzinfo=IST)
    expiry = next_token_expiry(now)
    assert expiry.astimezone(IST) == datetime(2026, 3, 11, 3, 30, tzinfo=IST)


def test_expiry_exactly_at_0330_rolls_to_the_next_day():
    now = datetime(2026, 3, 10, 3, 30, tzinfo=IST)
    expiry = next_token_expiry(now)
    assert expiry.astimezone(IST) == datetime(2026, 3, 11, 3, 30, tzinfo=IST)


def test_expiry_one_second_before_0330_is_today():
    now = datetime(2026, 3, 10, 3, 29, 59, tzinfo=IST)
    assert next_token_expiry(now).astimezone(IST) == datetime(2026, 3, 10, 3, 30, tzinfo=IST)


def test_expiry_is_utc_aware():
    expiry = next_token_expiry(datetime(2026, 3, 10, 20, 0, tzinfo=IST))
    assert expiry.tzinfo is not None
    assert expiry.utcoffset() == timedelta(0)
    assert expiry == datetime(2026, 3, 10, 22, 0, tzinfo=UTC)


def test_expiry_accepts_a_utc_input():
    # 2026-03-10T20:00Z is 2026-03-11T01:30 IST, so the boundary is later that day.
    expiry = next_token_expiry(datetime(2026, 3, 10, 20, 0, tzinfo=UTC))
    assert expiry.astimezone(IST) == datetime(2026, 3, 11, 3, 30, tzinfo=IST)


def test_expiry_treats_a_naive_input_as_ist():
    assert next_token_expiry(datetime(2026, 3, 10, 1, 0)) == datetime(
        2026, 3, 10, 3, 30, tzinfo=IST
    ).astimezone(UTC)
