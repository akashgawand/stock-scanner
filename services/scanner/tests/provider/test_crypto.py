"""Token encryption at rest."""

from __future__ import annotations

import pytest
from app.auth.crypto import TokenCipher, generate_key, get_cipher
from app.core.errors import AppError, ErrorCode
from cryptography.fernet import Fernet

SECRET = "upstox-access-token-value"


def test_round_trip():
    cipher = TokenCipher(generate_key())
    ciphertext = cipher.encrypt(SECRET)
    assert cipher.decrypt(ciphertext) == SECRET


def test_ciphertext_is_not_the_plaintext():
    cipher = TokenCipher(generate_key())
    ciphertext = cipher.encrypt(SECRET)
    assert isinstance(ciphertext, bytes)
    assert SECRET.encode() not in ciphertext
    assert ciphertext != SECRET.encode()


def test_same_plaintext_encrypts_differently_each_time():
    cipher = TokenCipher(generate_key())
    assert cipher.encrypt(SECRET) != cipher.encrypt(SECRET)


def test_wrong_key_cannot_decrypt():
    ciphertext = TokenCipher(generate_key()).encrypt(SECRET)
    other = TokenCipher(generate_key())
    with pytest.raises(AppError) as excinfo:
        other.decrypt(ciphertext)
    assert excinfo.value.code == ErrorCode.UPSTOX_NOT_CONFIGURED


def test_tampered_ciphertext_is_rejected():
    cipher = TokenCipher(generate_key())
    ciphertext = bytearray(cipher.encrypt(SECRET))
    ciphertext[-1] ^= 0xFF
    with pytest.raises(AppError):
        cipher.decrypt(bytes(ciphertext))


@pytest.mark.parametrize("key", ["", "   ", None])
def test_missing_key_raises_not_configured(key):
    with pytest.raises(AppError) as excinfo:
        TokenCipher(key)
    assert excinfo.value.code == ErrorCode.UPSTOX_NOT_CONFIGURED


def test_invalid_key_raises_not_configured():
    with pytest.raises(AppError) as excinfo:
        TokenCipher("this-is-not-a-fernet-key")
    assert excinfo.value.code == ErrorCode.UPSTOX_NOT_CONFIGURED


def test_generate_key_is_a_usable_fernet_key():
    key = generate_key()
    assert isinstance(key, str)
    Fernet(key.encode())


def test_repr_hides_key_material():
    cipher = TokenCipher(generate_key())
    assert repr(cipher) == "TokenCipher(configured=True)"


def test_get_cipher_uses_settings(use_settings, settings):
    use_settings(settings)
    cipher = get_cipher()
    assert cipher.decrypt(cipher.encrypt(SECRET)) == SECRET


def test_get_cipher_without_key_raises_not_configured(use_settings, unconfigured_settings):
    use_settings(unconfigured_settings)
    with pytest.raises(AppError) as excinfo:
        get_cipher()
    assert excinfo.value.code == ErrorCode.UPSTOX_NOT_CONFIGURED
