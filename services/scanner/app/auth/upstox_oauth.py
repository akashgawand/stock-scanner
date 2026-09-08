"""Upstox OAuth 2.0 authorization-code flow.

Verified against the current Upstox developer documentation (August 2026):

* Authorization dialog
  ``GET https://api.upstox.com/v2/login/authorization/dialog``
  with ``response_type=code``, ``client_id``, ``redirect_uri``, ``state``.
* Token exchange
  ``POST https://api.upstox.com/v2/login/authorization/token``
  ``application/x-www-form-urlencoded`` body of ``code``, ``client_id``,
  ``client_secret``, ``redirect_uri``, ``grant_type=authorization_code``.
* There is **no refresh token**. The docs state the access token "has a
  specific validity period that lasts until 3:30 AM the following day,
  regardless of the time it was generated", so ``next_token_expiry`` computes
  the next 03:30 IST boundary and the app surfaces an explicit reconnect state.

Security: the client secret only ever appears in a POST form body - never in a
URL, a log line, an exception message or a ``repr``.
"""

from __future__ import annotations

import logging
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from urllib.parse import urlencode

import httpx

from app.core.config import IST, Settings, get_settings
from app.core.errors import AppError, AuthExpiredError, ErrorCode, ProviderError, ValidationError
from app.data_providers.http import ResilientClient

logger = logging.getLogger(__name__)

#: Path of the token endpoint, appended to ``settings.upstox_api_base``.
TOKEN_PATH = "/v2/login/authorization/token"

#: Upstox access tokens die at this IST wall-clock time.
TOKEN_EXPIRY_HOUR = 3
TOKEN_EXPIRY_MINUTE = 30

#: Response keys that are credentials and must never be stored or logged.
_SECRET_RESPONSE_KEYS: frozenset[str] = frozenset(
    {"access_token", "extended_token", "refresh_token", "id_token", "client_secret"}
)

#: Non-secret response keys worth keeping for the "connected account" UI.
_SAFE_METADATA_KEYS: tuple[str, ...] = (
    "user_id",
    "user_name",
    "email",
    "user_type",
    "broker",
    "is_active",
    "poa",
    "exchanges",
    "products",
    "order_types",
    "token_type",
)


def new_state() -> str:
    """Return a cryptographically random OAuth ``state`` value."""
    return secrets.token_urlsafe(32)


def next_token_expiry(now_ist: datetime) -> datetime:
    """Return the next 03:30 IST boundary strictly after ``now_ist``, as UTC.

    A naive input is treated as IST wall-clock time. Exactly 03:30 rolls to the
    following day, because a token minted at the boundary is already stale.
    """
    moment = now_ist.replace(tzinfo=IST) if now_ist.tzinfo is None else now_ist.astimezone(IST)
    boundary = moment.replace(
        hour=TOKEN_EXPIRY_HOUR, minute=TOKEN_EXPIRY_MINUTE, second=0, microsecond=0
    )
    if boundary <= moment:
        boundary += timedelta(days=1)
    return boundary.astimezone(UTC)


def redact_token_payload(payload: Any) -> dict[str, Any]:
    """Strip credentials from an Upstox token response.

    Everything that is not an explicit credential is kept only when it is on
    the safe-metadata allowlist, so a future Upstox field cannot silently leak
    into the database or a log line.
    """
    if not isinstance(payload, dict):
        return {}
    safe: dict[str, Any] = {}
    for key in _SAFE_METADATA_KEYS:
        if key in payload and key not in _SECRET_RESPONSE_KEYS:
            value = payload[key]
            if isinstance(value, str | int | float | bool) or value is None:
                safe[key] = value
            elif isinstance(value, list):
                safe[key] = [str(item) for item in value[:50]]
    return safe


@dataclass(frozen=True, slots=True)
class UpstoxTokenResponse:
    """A successfully exchanged Upstox access token.

    ``access_token`` and ``raw`` are excluded from ``repr`` so an accidental
    ``print``/``log.info`` of this object cannot leak the credential.
    """

    access_token: str = field(repr=False)
    token_type: str | None
    expires_at: datetime
    upstox_user_id: str | None
    raw: dict[str, Any] = field(repr=False, default_factory=dict)


class OAuthStateRepoProtocol(Protocol):
    """Subset of ``app.db.repositories.OAuthStateRepo`` used here."""

    def create(self, state: str, ttl_seconds: int, redirect_after: str | None = None) -> Any: ...

    def consume(self, state: str) -> Any | None: ...


def issue_state(
    repo: OAuthStateRepoProtocol,
    *,
    ttl_seconds: int | None = None,
    redirect_after: str | None = None,
) -> str:
    """Mint a random state, persist it server-side with a short TTL, return it."""
    state = new_state()
    ttl = ttl_seconds if ttl_seconds is not None else get_settings().oauth_state_ttl_seconds
    repo.create(state, ttl, redirect_after)
    return state


def consume_state(repo: OAuthStateRepoProtocol, state: str | None) -> Any:
    """Validate and burn a state value.

    ``OAuthStateRepo.consume`` is single-use and TTL-aware, so unknown, expired
    and already-consumed states all arrive here as ``None``.
    """
    if not state or not state.strip():
        raise AppError(
            "The Upstox login response did not include a state value.",
            code=ErrorCode.UPSTOX_OAUTH_STATE_INVALID,
            status_code=400,
        )
    record = repo.consume(state.strip())
    if record is None:
        raise AppError(
            "This Upstox login attempt is unknown, expired or already used. Start again.",
            code=ErrorCode.UPSTOX_OAUTH_STATE_INVALID,
            status_code=400,
        )
    return record


class UpstoxOAuth:
    """Builds the authorization URL and exchanges the callback code."""

    def __init__(
        self,
        settings: Settings | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._client = ResilientClient(
            base_url=self._settings.upstox_api_base,
            timeout=self._settings.http_timeout_seconds,
            connect_timeout=self._settings.http_connect_timeout_seconds,
            max_retries=self._settings.http_max_retries,
            backoff_base=self._settings.http_backoff_base_seconds,
            backoff_max=self._settings.http_backoff_max_seconds,
            headers={"Accept": "application/json"},
            client=client,
        )

    def __repr__(self) -> str:  # pragma: no cover - never expose credentials
        return f"UpstoxOAuth(configured={self.is_configured()})"

    def is_configured(self) -> bool:
        """True when client id, secret and redirect URI are all present."""
        s = self._settings
        return bool(
            s.upstox_client_id.strip()
            and s.upstox_client_secret.strip()
            and s.upstox_redirect_uri.strip()
        )

    def _require_configured(self) -> None:
        if not self.is_configured():
            raise AppError(
                "Upstox is not configured. Set UPSTOX_CLIENT_ID, UPSTOX_CLIENT_SECRET "
                "and UPSTOX_REDIRECT_URI on the server.",
                code=ErrorCode.UPSTOX_NOT_CONFIGURED,
                status_code=500,
            )

    def build_authorization_url(self, state: str) -> str:
        """Return the Upstox login dialog URL for this ``state``.

        Only public values go in the query string: the client *secret* is never
        part of a URL.
        """
        self._require_configured()
        if not state or not state.strip():
            raise ValidationError("An OAuth state value is required.")
        query = urlencode(
            {
                "client_id": self._settings.upstox_client_id.strip(),
                "redirect_uri": self._settings.upstox_redirect_uri.strip(),
                "response_type": "code",
                "state": state.strip(),
            }
        )
        base = self._settings.upstox_auth_base.strip()
        separator = "&" if "?" in base else "?"
        return f"{base}{separator}{query}"

    async def exchange_code(self, code: str) -> UpstoxTokenResponse:
        """Exchange the callback ``code`` for an access token."""
        self._require_configured()
        if not code or not code.strip():
            raise AppError(
                "Upstox did not return an authorization code.",
                code=ErrorCode.UPSTOX_OAUTH_FAILED,
                status_code=400,
            )

        form = {
            "code": code.strip(),
            "client_id": self._settings.upstox_client_id.strip(),
            "client_secret": self._settings.upstox_client_secret.strip(),
            "redirect_uri": self._settings.upstox_redirect_uri.strip(),
            "grant_type": "authorization_code",
        }
        try:
            payload = await self._client.request_json(
                "POST",
                TOKEN_PATH,
                headers={
                    "Accept": "application/json",
                    "Content-Type": "application/x-www-form-urlencoded",
                },
                data=form,
            )
        except AuthExpiredError as exc:
            raise AppError(
                "Upstox rejected the authorization code or the app credentials.",
                code=ErrorCode.UPSTOX_OAUTH_FAILED,
                status_code=400,
                details=dict(exc.details),
            ) from exc
        except ProviderError as exc:
            if exc.retryable:
                raise
            raise AppError(
                "Upstox rejected the authorization request.",
                code=ErrorCode.UPSTOX_OAUTH_FAILED,
                status_code=400,
                details=dict(exc.details),
            ) from exc

        return self._parse_token_payload(payload)

    def _parse_token_payload(self, payload: Any) -> UpstoxTokenResponse:
        if not isinstance(payload, dict):
            raise AppError(
                "Upstox returned an unexpected token response.",
                code=ErrorCode.UPSTOX_OAUTH_FAILED,
                status_code=400,
            )
        access_token = payload.get("access_token")
        if not isinstance(access_token, str) or not access_token.strip():
            raise AppError(
                "Upstox did not return an access token.",
                code=ErrorCode.UPSTOX_OAUTH_FAILED,
                status_code=400,
            )

        token_type = payload.get("token_type")
        user_id = payload.get("user_id") or payload.get("userId")
        expires_at = next_token_expiry(datetime.now(IST))
        logger.info(
            "Upstox token exchanged; expires_at=%s user_present=%s",
            expires_at.isoformat(),
            bool(user_id),
        )
        return UpstoxTokenResponse(
            access_token=access_token.strip(),
            token_type=str(token_type) if token_type else None,
            expires_at=expires_at,
            upstox_user_id=str(user_id) if user_id else None,
            raw=redact_token_payload(payload),
        )

    async def aclose(self) -> None:
        """Release the underlying HTTP transport."""
        await self._client.aclose()
