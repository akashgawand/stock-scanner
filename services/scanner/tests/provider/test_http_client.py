"""ResilientClient retry / no-retry / rate-limit policy."""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest
import respx
from app.core.errors import AuthExpiredError, ErrorCode, ProviderError
from app.data_providers.http import ResilientClient, parse_retry_after, redact_headers, safe_url

URL = "https://api.upstox.com/ping"


# --------------------------------------------------------------------------
# Retryable failures
# --------------------------------------------------------------------------


async def test_429_then_200_succeeds(make_client, sleeper):
    client = make_client()
    with respx.mock:
        route = respx.get(URL).mock(
            side_effect=[
                httpx.Response(429),
                httpx.Response(200, json={"ok": True}),
            ]
        )
        payload = await client.request_json("GET", "/ping")

    assert payload == {"ok": True}
    assert route.call_count == 2
    assert len(sleeper.delays) == 1


async def test_retry_after_seconds_is_honoured(make_client, sleeper):
    client = make_client(backoff_max=10.0)
    with respx.mock:
        respx.get(URL).mock(
            side_effect=[
                httpx.Response(429, headers={"Retry-After": "3"}),
                httpx.Response(200, json={"ok": True}),
            ]
        )
        await client.request_json("GET", "/ping")

    assert sleeper.delays == [3.0]


async def test_rate_limit_owner_can_extend_the_retry_delay(make_client, sleeper):
    calls: list[float | None] = []

    async def protect_account(retry_after: float | None) -> float:
        calls.append(retry_after)
        return 1_800.0

    client = make_client(rate_limit_handler=protect_account)
    with respx.mock:
        respx.get(URL).mock(
            side_effect=[
                httpx.Response(429, headers={"Retry-After": "20"}),
                httpx.Response(200, json={"ok": True}),
            ]
        )
        await client.request_json("GET", "/ping")

    assert calls == [20.0]
    assert sleeper.delays == [1_800.0]


async def test_retry_after_is_capped_at_backoff_max(make_client, sleeper):
    client = make_client(backoff_max=4.0)
    with respx.mock:
        respx.get(URL).mock(
            side_effect=[
                httpx.Response(503, headers={"Retry-After": "900"}),
                httpx.Response(200, json={"ok": True}),
            ]
        )
        await client.request_json("GET", "/ping")

    assert sleeper.delays == [4.0]


async def test_retry_after_http_date_is_honoured(make_client, sleeper):
    when = datetime.now(UTC) + timedelta(seconds=2)
    client = make_client(backoff_max=30.0)
    with respx.mock:
        respx.get(URL).mock(
            side_effect=[
                httpx.Response(429, headers={"Retry-After": format_datetime(when)}),
                httpx.Response(200, json={"ok": True}),
            ]
        )
        await client.request_json("GET", "/ping")

    assert len(sleeper.delays) == 1
    assert 0.0 < sleeper.delays[0] <= 3.0


@pytest.mark.parametrize("status", [500, 502, 503, 504])
async def test_server_errors_are_retried(make_client, status):
    client = make_client()
    with respx.mock:
        route = respx.get(URL).mock(
            side_effect=[httpx.Response(status), httpx.Response(200, json={"ok": True})]
        )
        assert await client.request_json("GET", "/ping") == {"ok": True}
    assert route.call_count == 2


async def test_timeout_is_retried(make_client):
    client = make_client()
    with respx.mock:
        route = respx.get(URL).mock(
            side_effect=[
                httpx.ConnectTimeout("connect timed out"),
                httpx.ReadTimeout("read timed out"),
                httpx.Response(200, json={"ok": True}),
            ]
        )
        assert await client.request_json("GET", "/ping") == {"ok": True}
    assert route.call_count == 3


async def test_connection_error_is_retried(make_client):
    client = make_client()
    with respx.mock:
        route = respx.get(URL).mock(
            side_effect=[httpx.ConnectError("refused"), httpx.Response(200, json={"ok": True})]
        )
        assert await client.request_json("GET", "/ping") == {"ok": True}
    assert route.call_count == 2


# --------------------------------------------------------------------------
# Exhaustion
# --------------------------------------------------------------------------


async def test_429_exhausted_raises_rate_limited(make_client, sleeper):
    client = make_client(max_retries=2)
    with respx.mock:
        route = respx.get(URL).mock(return_value=httpx.Response(429, headers={"Retry-After": "1"}))
        with pytest.raises(ProviderError) as excinfo:
            await client.request_json("GET", "/ping")

    assert excinfo.value.code == ErrorCode.PROVIDER_RATE_LIMITED
    assert excinfo.value.retryable is True
    assert excinfo.value.retry_after == 1.0
    assert route.call_count == 3  # 1 attempt + 2 retries
    assert len(sleeper.delays) == 2


async def test_500_exhausted_raises_unavailable(make_client):
    client = make_client(max_retries=1)
    with respx.mock:
        route = respx.get(URL).mock(return_value=httpx.Response(500))
        with pytest.raises(ProviderError) as excinfo:
            await client.request_json("GET", "/ping")

    assert excinfo.value.code == ErrorCode.PROVIDER_UNAVAILABLE
    assert excinfo.value.retryable is True
    assert route.call_count == 2


async def test_timeout_exhausted_raises_unavailable(make_client):
    client = make_client(max_retries=1)
    with respx.mock:
        route = respx.get(URL).mock(side_effect=httpx.ReadTimeout("boom"))
        with pytest.raises(ProviderError) as excinfo:
            await client.request_json("GET", "/ping")

    assert excinfo.value.code == ErrorCode.PROVIDER_UNAVAILABLE
    assert excinfo.value.details["transport_error"] == "ReadTimeout"
    assert route.call_count == 2


async def test_zero_retries_makes_exactly_one_attempt(make_client, sleeper):
    client = make_client(max_retries=0)
    with respx.mock:
        route = respx.get(URL).mock(return_value=httpx.Response(503))
        with pytest.raises(ProviderError):
            await client.request_json("GET", "/ping")

    assert route.call_count == 1
    assert sleeper.delays == []


# --------------------------------------------------------------------------
# Never retried
# --------------------------------------------------------------------------


@pytest.mark.parametrize("status", [400, 404, 422])
async def test_client_errors_are_not_retried(make_client, sleeper, status):
    client = make_client()
    with respx.mock:
        route = respx.get(URL).mock(return_value=httpx.Response(status, json={"errors": []}))
        with pytest.raises(ProviderError) as excinfo:
            await client.request_json("GET", "/ping")

    assert excinfo.value.code == ErrorCode.PROVIDER_BAD_RESPONSE
    assert excinfo.value.retryable is False
    assert route.call_count == 1
    assert sleeper.delays == []


async def test_401_raises_auth_expired_without_retry(make_client, sleeper):
    client = make_client()
    with respx.mock:
        route = respx.get(URL).mock(
            return_value=httpx.Response(
                401, json={"errors": [{"errorCode": "UDAPI100050", "message": "Invalid token"}]}
            )
        )
        with pytest.raises(AuthExpiredError) as excinfo:
            await client.request_json("GET", "/ping")

    assert excinfo.value.code == ErrorCode.UPSTOX_AUTH_EXPIRED
    assert excinfo.value.details["provider_error_codes"] == ["UDAPI100050"]
    assert route.call_count == 1
    assert sleeper.delays == []


async def test_403_with_token_body_maps_to_auth_expired(make_client):
    client = make_client()
    with respx.mock:
        respx.get(URL).mock(
            return_value=httpx.Response(
                403, json={"errors": [{"errorCode": "UDAPI100050", "message": "token expired"}]}
            )
        )
        with pytest.raises(ProviderError) as excinfo:
            await client.request_json("GET", "/ping")

    assert excinfo.value.code == ErrorCode.UPSTOX_AUTH_EXPIRED
    assert excinfo.value.retryable is False


async def test_403_without_token_hint_maps_to_unavailable(make_client):
    client = make_client()
    with respx.mock:
        respx.get(URL).mock(return_value=httpx.Response(403, text="blocked by policy"))
        with pytest.raises(ProviderError) as excinfo:
            await client.request_json("GET", "/ping")

    assert excinfo.value.code == ErrorCode.PROVIDER_UNAVAILABLE


async def test_malformed_json_raises_bad_response(make_client):
    client = make_client()
    with respx.mock:
        respx.get(URL).mock(return_value=httpx.Response(200, text="<html>not json</html>"))
        with pytest.raises(ProviderError) as excinfo:
            await client.request_json("GET", "/ping")

    assert excinfo.value.code == ErrorCode.PROVIDER_BAD_RESPONSE


# --------------------------------------------------------------------------
# Mechanics
# --------------------------------------------------------------------------


async def test_request_bytes_returns_raw_body(make_client):
    client = make_client()
    with respx.mock:
        respx.get(URL).mock(return_value=httpx.Response(200, content=b"\x1f\x8bpayload"))
        assert await client.request_bytes("GET", "/ping") == b"\x1f\x8bpayload"


async def test_absolute_url_bypasses_base_url(make_client):
    client = make_client()
    with respx.mock:
        route = respx.get("https://assets.upstox.com/file.gz").mock(
            return_value=httpx.Response(200, content=b"data")
        )
        await client.request_bytes("GET", "https://assets.upstox.com/file.gz")
    assert route.call_count == 1


async def test_default_headers_are_sent_and_can_be_overridden(make_client):
    client = make_client(headers={"Accept": "application/json", "X-App": "scanner"})
    with respx.mock:
        route = respx.get(URL).mock(return_value=httpx.Response(200, json={}))
        await client.request_json("GET", "/ping", headers={"X-App": "override"})

    request = route.calls[0].request
    assert request.headers["accept"] == "application/json"
    assert request.headers["x-app"] == "override"


async def test_owned_client_is_closed(make_client):
    client = make_client()
    await client.aclose()
    assert client._client.is_closed is True


async def test_injected_client_is_not_closed():
    async with httpx.AsyncClient() as injected:
        client = ResilientClient(
            timeout=1.0,
            connect_timeout=1.0,
            max_retries=0,
            backoff_base=0.1,
            backoff_max=1.0,
            client=injected,
        )
        await client.aclose()
        assert injected.is_closed is False


def test_full_jitter_stays_within_the_cap():
    client = ResilientClient(
        timeout=1.0,
        connect_timeout=1.0,
        max_retries=5,
        backoff_base=0.5,
        backoff_max=4.0,
        rng=random.Random(11),
    )
    for attempt in range(6):
        ceiling = min(4.0, 0.5 * (2**attempt))
        for _ in range(50):
            assert 0.0 <= client._backoff_delay(attempt) <= ceiling


def test_parse_retry_after_variants():
    assert parse_retry_after(None) is None
    assert parse_retry_after("") is None
    assert parse_retry_after("not-a-date") is None
    assert parse_retry_after("2.5") == 2.5
    assert parse_retry_after("-5") == 0.0


def test_redact_headers_masks_credentials():
    redacted = redact_headers({"Authorization": "Bearer super-secret", "Accept": "json"})
    assert redacted["Authorization"] == "<redacted>"
    assert "super-secret" not in str(redacted)
    assert redacted["Accept"] == "json"


def test_safe_url_strips_query_and_userinfo():
    assert safe_url("https://x.test/a?token=abc#frag") == "https://x.test/a"
    assert safe_url("https://user:pass@x.test/a") == "https://x.test/a"
