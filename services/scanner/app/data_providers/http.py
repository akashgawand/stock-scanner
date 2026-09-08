"""Resilient HTTP client shared by every outbound provider call.

The scanner talks to exactly one third party (Upstox) and it must survive the
usual internet weather: rate limits, 5xx blips and TCP timeouts. All of that
policy lives here so provider modules stay declarative.

Policy
------
* Explicit connect + read timeouts on every request.
* Retry ONLY 429/500/502/503/504 and transport timeouts / connection errors.
* Exponential backoff with FULL jitter, honouring ``Retry-After`` when sent.
* NEVER retry 400/401/403/404/422 - those are our bug, not their outage.
* Sleeping is injectable so tests never actually wait.

Security
--------
Nothing here ever logs a header, a body or a query string. Bearer tokens are
passed per-request by the caller and are redacted from any diagnostic output.
"""

from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from app.core.errors import AuthExpiredError, ErrorCode, ProviderError

logger = logging.getLogger(__name__)

#: Awaitable sleep function, injectable so tests run instantly.
Sleeper = Callable[[float], Awaitable[None]]
RateLimitHandler = Callable[[float | None], Awaitable[float | None]]

#: Statuses worth trying again - transient by definition.
RETRYABLE_STATUS: frozenset[int] = frozenset({429, 500, 502, 503, 504})

#: Statuses that will never succeed on retry - fail fast and loudly.
NON_RETRYABLE_STATUS: frozenset[int] = frozenset({400, 401, 403, 404, 422})

#: Header names whose values must never reach a log line.
SENSITIVE_HEADERS: frozenset[str] = frozenset(
    {"authorization", "proxy-authorization", "cookie", "set-cookie", "x-api-key", "api-key"}
)

REDACTED = "<redacted>"

#: Substrings that mark a 403 body as "your token died" rather than "we are down".
_AUTH_HINTS: tuple[str, ...] = (
    "token",
    "expired",
    "unauthor",
    "unauthenticated",
    "invalid_token",
    "forbidden for this user",
)


def redact_headers(headers: Any) -> dict[str, str]:
    """Return a log-safe copy of ``headers`` with credentials masked."""
    try:
        items = list(headers.items())
    except AttributeError:
        return {}
    return {
        str(key): (REDACTED if str(key).lower() in SENSITIVE_HEADERS else str(value))
        for key, value in items
    }


def safe_url(url: Any) -> str:
    """Return ``url`` without query string, fragment or userinfo.

    Query strings are dropped wholesale: a provider URL should never carry a
    secret, and stripping is cheaper than proving it does not.
    """
    text = str(url)
    for separator in ("?", "#"):
        text = text.split(separator, 1)[0]
    if "@" in text:
        scheme, _, remainder = text.partition("://")
        if remainder:
            text = f"{scheme}://{remainder.split('@', 1)[1]}"
    return text


def parse_retry_after(value: str | None, *, now: datetime | None = None) -> float | None:
    """Parse a ``Retry-After`` header into seconds.

    Accepts both documented forms - a delta in seconds and an HTTP-date.
    Returns ``None`` when the header is missing or unparseable.
    """
    if not value:
        return None
    text = value.strip()
    if not text:
        return None
    try:
        seconds = float(text)
    except ValueError:
        pass
    else:
        return max(0.0, seconds)
    try:
        when = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        return None
    if when is None:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    reference = now or datetime.now(UTC)
    return max(0.0, (when - reference).total_seconds())


def _provider_error_codes(response: httpx.Response) -> list[str]:
    """Extract Upstox ``errorCode`` values - never the message bodies."""
    try:
        payload = response.json()
    except Exception:  # any decode failure simply means "no codes to report"
        return []
    if not isinstance(payload, dict):
        return []
    errors = payload.get("errors")
    if not isinstance(errors, list):
        return []
    codes: list[str] = []
    for item in errors:
        if not isinstance(item, dict):
            continue
        code = item.get("errorCode") or item.get("error_code") or item.get("code")
        if code:
            codes.append(str(code)[:64])
    return codes[:5]


def _looks_like_auth_failure(response: httpx.Response) -> bool:
    """Heuristic for 403 bodies - is this an expired token or an outage?

    The body is inspected but never logged or attached to the exception.
    """
    try:
        text = response.text[:2000].lower()
    except Exception:  # a body we cannot read is not an auth hint
        return False
    return any(hint in text for hint in _AUTH_HINTS)


class ResilientClient:
    """A thin, retrying wrapper over ``httpx.AsyncClient``."""

    def __init__(
        self,
        *,
        base_url: str = "",
        timeout: float,
        connect_timeout: float,
        max_retries: int,
        backoff_base: float,
        backoff_max: float,
        headers: dict[str, str] | None = None,
        client: httpx.AsyncClient | None = None,
        sleeper: Sleeper | None = None,
        rng: random.Random | None = None,
        rate_limit_handler: RateLimitHandler | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = float(timeout)
        self.connect_timeout = float(connect_timeout)
        self.max_retries = max(0, int(max_retries))
        self.backoff_base = max(0.0, float(backoff_base))
        self.backoff_max = max(0.0, float(backoff_max))
        self._default_headers = dict(headers or {})
        self._sleep: Sleeper = sleeper or asyncio.sleep
        self._rng = rng if rng is not None else random.Random()
        self._rate_limit_handler = rate_limit_handler
        if client is not None:
            self._client = client
            self._owns_client = False
        else:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(self.timeout, connect=self.connect_timeout),
                follow_redirects=True,
            )
            self._owns_client = True

    def __repr__(self) -> str:  # pragma: no cover - diagnostics only
        return (
            f"ResilientClient(base_url={self.base_url!r}, max_retries={self.max_retries}, "
            f"headers={sorted(self._default_headers)!r})"
        )

    # -- URL / header plumbing ------------------------------------------------

    def build_url(self, url: str) -> str:
        """Join ``url`` onto ``base_url`` unless it is already absolute."""
        if url.startswith(("http://", "https://")):
            return url
        if not self.base_url:
            return url
        return f"{self.base_url}/{url.lstrip('/')}"

    def _merge_headers(self, headers: dict[str, str] | None) -> dict[str, str]:
        merged = dict(self._default_headers)
        if headers:
            merged.update(headers)
        return merged

    def set_rate_limit_handler(self, handler: RateLimitHandler | None) -> None:
        """Set the owner callback invoked before retrying an HTTP 429."""
        self._rate_limit_handler = handler

    # -- Retry policy ---------------------------------------------------------

    def _backoff_delay(self, attempt: int) -> float:
        """Full jitter: ``uniform(0, min(cap, base * 2 ** attempt))``."""
        ceiling = min(self.backoff_max, self.backoff_base * (2**attempt))
        if ceiling <= 0:
            return 0.0
        return self._rng.uniform(0.0, ceiling)

    def _delay_for(self, attempt: int, retry_after: float | None) -> float:
        if retry_after is not None:
            return min(retry_after, self.backoff_max)
        return self._backoff_delay(attempt)

    def _raise_for_status(self, response: httpx.Response, url: str) -> None:
        """Map a non-retryable status onto the right application error."""
        status = response.status_code
        codes = _provider_error_codes(response)
        details: dict[str, Any] = {"status": status, "url": safe_url(url)}
        if codes:
            details["provider_error_codes"] = codes

        if status == 401:
            raise AuthExpiredError(
                "Upstox rejected the access token. Reconnect Upstox.",
                details=details,
            )
        if status == 403:
            if _looks_like_auth_failure(response):
                raise ProviderError(
                    "Upstox refused the request with the current token. Reconnect Upstox.",
                    code=ErrorCode.UPSTOX_AUTH_EXPIRED,
                    status_code=401,
                    details=details,
                    retryable=False,
                )
            raise ProviderError(
                "Upstox forbade this request.",
                code=ErrorCode.PROVIDER_UNAVAILABLE,
                details=details,
                retryable=False,
            )
        if 400 <= status < 500:
            raise ProviderError(
                f"Upstox rejected the request with HTTP {status}.",
                code=ErrorCode.PROVIDER_BAD_RESPONSE,
                details=details,
                retryable=False,
            )
        raise ProviderError(
            f"Upstox returned HTTP {status}.",
            code=ErrorCode.PROVIDER_UNAVAILABLE,
            details=details,
            retryable=False,
        )

    def _exhausted_error(
        self,
        *,
        status: int | None,
        url: str,
        attempts: int,
        retry_after: float | None,
        transport_error: str | None,
    ) -> ProviderError:
        details: dict[str, Any] = {"url": safe_url(url), "attempts": attempts}
        if status is not None:
            details["status"] = status
        if transport_error:
            details["transport_error"] = transport_error
        if status == 429:
            return ProviderError(
                "Upstox rate-limited the request and retries were exhausted.",
                code=ErrorCode.PROVIDER_RATE_LIMITED,
                status_code=429,
                details=details,
                retryable=True,
                retry_after=retry_after,
            )
        return ProviderError(
            "Upstox was unavailable and retries were exhausted.",
            code=ErrorCode.PROVIDER_UNAVAILABLE,
            details=details,
            retryable=True,
            retry_after=retry_after,
        )

    # -- Request execution ----------------------------------------------------

    async def _send(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
        json: Any | None = None,
        data: Any | None = None,
    ) -> httpx.Response:
        full_url = self.build_url(url)
        merged_headers = self._merge_headers(headers)
        timeout = httpx.Timeout(self.timeout, connect=self.connect_timeout)
        attempt = 0

        while True:
            status: int | None = None
            transport_error: str | None = None
            retry_after: float | None = None
            try:
                response = await self._client.request(
                    method,
                    full_url,
                    headers=merged_headers or None,
                    params=params,
                    json=json,
                    data=data,
                    timeout=timeout,
                )
            except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError) as exc:
                transport_error = type(exc).__name__
            except httpx.HTTPError as exc:
                raise ProviderError(
                    "Upstox request could not be sent.",
                    code=ErrorCode.PROVIDER_UNAVAILABLE,
                    details={"url": safe_url(full_url), "transport_error": type(exc).__name__},
                    retryable=False,
                ) from exc
            else:
                status = response.status_code
                if status < 400:
                    return response
                if status not in RETRYABLE_STATUS:
                    self._raise_for_status(response, full_url)
                retry_after = parse_retry_after(response.headers.get("retry-after"))

            if attempt >= self.max_retries:
                raise self._exhausted_error(
                    status=status,
                    url=full_url,
                    attempts=attempt + 1,
                    retry_after=retry_after,
                    transport_error=transport_error,
                )

            owner_delay = 0.0
            if status == 429 and self._rate_limit_handler is not None:
                try:
                    owner_delay = float(await self._rate_limit_handler(retry_after) or 0.0)
                except Exception:
                    logger.exception("Rate-limit handler failed for %s", safe_url(full_url))
            delay = max(self._delay_for(attempt, retry_after), owner_delay)
            logger.warning(
                "Retrying %s %s after %s (attempt %d/%d) in %.2fs",
                method.upper(),
                safe_url(full_url),
                f"HTTP {status}" if status is not None else transport_error,
                attempt + 1,
                self.max_retries,
                delay,
            )
            await self._sleep(delay)
            attempt += 1

    async def request_json(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
        json: Any | None = None,
        data: Any | None = None,
    ) -> Any:
        """Perform a request and decode the JSON body."""
        response = await self._send(
            method, url, headers=headers, params=params, json=json, data=data
        )
        try:
            return response.json()
        except ValueError as exc:
            raise ProviderError(
                "Upstox returned a body that is not valid JSON.",
                code=ErrorCode.PROVIDER_BAD_RESPONSE,
                details={"url": safe_url(response.request.url), "status": response.status_code},
                retryable=False,
            ) from exc

    async def request_bytes(self, method: str, url: str, **kw: Any) -> bytes:
        """Perform a request and return the raw body."""
        response = await self._send(method, url, **kw)
        return response.content

    async def aclose(self) -> None:
        """Close the underlying transport if this client owns it."""
        if self._owns_client:
            await self._client.aclose()
