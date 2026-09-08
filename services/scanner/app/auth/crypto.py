"""Symmetric encryption for Upstox access tokens at rest.

An Upstox access token is a bearer credential for a real brokerage account, so
it never touches the database in plaintext. We use Fernet (AES-128-CBC +
HMAC-SHA256) keyed by ``settings.token_encryption_key``.

If the key is missing or malformed we raise ``UPSTOX_NOT_CONFIGURED`` rather
than degrading to plaintext storage - a silent downgrade would be worse than an
outage.
"""

from __future__ import annotations

from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode

_KEY_HELP = (
    "Set TOKEN_ENCRYPTION_KEY to a Fernet key. Generate one with: "
    'python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"'
)


class TokenCipher:
    """Encrypt/decrypt short secrets with a Fernet key."""

    __slots__ = ("_fernet",)

    def __init__(self, key: str) -> None:
        if not isinstance(key, str) or not key.strip():
            raise AppError(
                f"Token encryption key is not configured. {_KEY_HELP}",
                code=ErrorCode.UPSTOX_NOT_CONFIGURED,
                status_code=500,
            )
        try:
            self._fernet = Fernet(key.strip().encode("utf-8"))
        except (ValueError, TypeError) as exc:
            raise AppError(
                f"Token encryption key is not a valid Fernet key. {_KEY_HELP}",
                code=ErrorCode.UPSTOX_NOT_CONFIGURED,
                status_code=500,
            ) from exc

    def __repr__(self) -> str:  # pragma: no cover - keeps keys out of tracebacks
        return "TokenCipher(configured=True)"

    def encrypt(self, plaintext: str) -> bytes:
        """Return the ciphertext for ``plaintext``."""
        if not isinstance(plaintext, str):
            raise AppError(
                "Only text can be encrypted.",
                code=ErrorCode.UPSTOX_NOT_CONFIGURED,
                status_code=500,
            )
        return self._fernet.encrypt(plaintext.encode("utf-8"))

    def decrypt(self, ciphertext: bytes) -> str:
        """Return the plaintext for ``ciphertext``.

        A wrong or rotated key raises ``UPSTOX_NOT_CONFIGURED``: the stored
        token is unreadable, which is a server configuration problem.
        """
        if isinstance(ciphertext, str):
            ciphertext = ciphertext.encode("utf-8")
        if not isinstance(ciphertext, bytes | bytearray | memoryview):
            raise AppError(
                "Stored token is not readable.",
                code=ErrorCode.UPSTOX_NOT_CONFIGURED,
                status_code=500,
            )
        try:
            return self._fernet.decrypt(bytes(ciphertext)).decode("utf-8")
        except (InvalidToken, ValueError, TypeError) as exc:
            raise AppError(
                "The stored Upstox token could not be decrypted with the configured key. "
                "Reconnect Upstox after restoring the original TOKEN_ENCRYPTION_KEY.",
                code=ErrorCode.UPSTOX_NOT_CONFIGURED,
                status_code=500,
            ) from exc


@lru_cache(maxsize=4)
def _cipher_for_key(key: str) -> TokenCipher:
    return TokenCipher(key)


def get_cipher() -> TokenCipher:
    """Return the process-wide cipher built from settings.

    Cached per key value, so rotating ``TOKEN_ENCRYPTION_KEY`` in tests (or a
    restart-free redeploy) is picked up once the settings cache is cleared.
    """
    return _cipher_for_key(get_settings().token_encryption_key)


def reset_cipher_cache() -> None:
    """Test helper - drop cached ciphers."""
    _cipher_for_key.cache_clear()


def generate_key() -> str:
    """Return a fresh Fernet key suitable for ``TOKEN_ENCRYPTION_KEY``."""
    return Fernet.generate_key().decode("utf-8")
