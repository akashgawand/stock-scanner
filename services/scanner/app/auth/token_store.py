"""Storage and lifecycle for the single Upstox access token.

The scanner is a single-account tool: one Upstox connection, one token row.
This module owns the "is it usable?" question so every caller gets the same
answer, and so the UI can show *Connect* vs *Reconnect* instead of an
unexplained 401.

The token is encrypted with Fernet before it reaches the database and is only
ever decrypted in-process, on demand.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from app.auth.crypto import get_cipher
from app.core.config import get_settings
from app.core.errors import AuthExpiredError, NotConnectedError

logger = logging.getLogger(__name__)

PROVIDER = "UPSTOX"


def _as_utc(value: datetime | None) -> datetime | None:
    """Coerce a stored datetime to UTC-aware; naive values are assumed UTC."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class TokenStatus:
    """Everything the UI needs to render the Upstox connection banner."""

    connected: bool
    configured: bool
    expires_at: datetime | None
    expires_in_seconds: int | None
    needs_reconnect: bool
    upstox_user_id: str | None
    connected_at: datetime | None


class TokenRepoProtocol(Protocol):
    """Subset of ``app.db.repositories.TokenRepo`` used here."""

    def save(
        self,
        *,
        provider: str,
        access_token_encrypted: bytes,
        expires_at: datetime,
        upstox_user_id: str | None,
        token_type: str | None,
        raw_metadata: dict[str, Any],
    ) -> Any: ...

    def get(self, provider: str = PROVIDER) -> Any | None: ...

    def delete(self, provider: str = PROVIDER) -> bool: ...


class TokenStore:
    """Read/write the Upstox token, encrypting it at rest."""

    def __init__(self, session: Any, *, repo: TokenRepoProtocol | None = None) -> None:
        """``session`` is a SQLAlchemy session.

        ``repo`` is an injection seam: tests pass a fake repository so this
        module can be exercised without a database.
        """
        self._session = session
        if repo is not None:
            self._repo: TokenRepoProtocol = repo
        else:
            from app.db.repositories import TokenRepo  # local import: avoids import cycles

            self._repo = TokenRepo(session)

    def __repr__(self) -> str:  # pragma: no cover - never expose token material
        return "TokenStore(provider='UPSTOX')"

    # -- Writes ---------------------------------------------------------------

    def save_token(
        self,
        *,
        access_token: str,
        expires_at: datetime,
        upstox_user_id: str | None,
        token_type: str | None,
        raw_metadata: dict[str, Any],
    ) -> None:
        """Encrypt and persist a freshly obtained access token."""
        if not access_token or not access_token.strip():
            raise NotConnectedError("Upstox did not provide an access token to store.")
        expiry = _as_utc(expires_at)
        if expiry is None:
            raise NotConnectedError("Upstox token expiry is missing; refusing to store it.")
        encrypted = get_cipher().encrypt(access_token.strip())
        self._repo.save(
            provider=PROVIDER,
            access_token_encrypted=encrypted,
            expires_at=expiry,
            upstox_user_id=upstox_user_id,
            token_type=token_type,
            raw_metadata=dict(raw_metadata or {}),
        )
        logger.info(
            "Stored Upstox token; expires_at=%s user_present=%s",
            expiry.isoformat(),
            bool(upstox_user_id),
        )

    def disconnect(self) -> bool:
        """Delete the stored token. Returns True when a row was removed."""
        removed = bool(self._repo.delete(PROVIDER))
        logger.info("Upstox disconnect requested; removed=%s", removed)
        return removed

    # -- Reads ----------------------------------------------------------------

    def get_access_token(self) -> str:
        """Return the decrypted access token.

        Raises ``NotConnectedError`` when Upstox was never connected and
        ``AuthExpiredError`` once the 03:30 IST boundary has passed.
        """
        row = self._repo.get(PROVIDER)
        if row is None:
            raise NotConnectedError()
        expires_at = _as_utc(getattr(row, "expires_at", None))
        if expires_at is None or expires_at <= datetime.now(UTC):
            raise AuthExpiredError()
        return get_cipher().decrypt(row.access_token_encrypted)

    def try_get_access_token(self) -> str | None:
        """Return the access token, or ``None`` when unusable."""
        try:
            return self.get_access_token()
        except (NotConnectedError, AuthExpiredError):
            return None

    def is_configured(self) -> bool:
        """True when the server has the credentials needed to connect at all."""
        settings = get_settings()
        return bool(
            settings.upstox_client_id.strip()
            and settings.upstox_client_secret.strip()
            and settings.upstox_redirect_uri.strip()
            and settings.token_encryption_key.strip()
        )

    def status(self, now: datetime | None = None) -> TokenStatus:
        """Describe the connection for the UI.

        ``needs_reconnect`` is True whenever the server *could* connect but has
        no usable token - that is, credentials are configured and the token is
        missing or expired.
        """
        moment = _as_utc(now) or datetime.now(UTC)
        configured = self.is_configured()
        row = self._repo.get(PROVIDER)
        if row is None:
            return TokenStatus(
                connected=False,
                configured=configured,
                expires_at=None,
                expires_in_seconds=None,
                needs_reconnect=configured,
                upstox_user_id=None,
                connected_at=None,
            )

        expires_at = _as_utc(getattr(row, "expires_at", None))
        connected = expires_at is not None and expires_at > moment
        expires_in = (
            max(0, int((expires_at - moment).total_seconds())) if expires_at is not None else None
        )
        return TokenStatus(
            connected=connected,
            configured=configured,
            expires_at=expires_at,
            expires_in_seconds=expires_in,
            needs_reconnect=configured and not connected,
            upstox_user_id=getattr(row, "upstox_user_id", None),
            connected_at=_as_utc(getattr(row, "created_at", None)),
        )
