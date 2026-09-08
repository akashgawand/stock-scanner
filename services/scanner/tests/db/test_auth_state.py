"""TokenRepo and OAuthStateRepo behaviour."""

from __future__ import annotations

from datetime import timedelta

import pytest
from app.db.base import utcnow
from app.db.models import UpstoxToken
from app.db.repositories import OAuthStateRepo, TokenRepo
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

CIPHERTEXT = b"gAAAAABm-not-a-real-token-\x00\x01\x02"


def test_token_round_trips_encrypted_bytes(session: Session) -> None:
    repo = TokenRepo(session)
    expires = utcnow() + timedelta(hours=8)

    saved = repo.save(
        provider="UPSTOX",
        access_token_encrypted=CIPHERTEXT,
        expires_at=expires,
        upstox_user_id="UP1234",
        token_type="Bearer",
        raw_metadata={"scope": "read"},
    )
    session.expire_all()

    stored = repo.get()
    assert stored is not None
    assert stored.id == saved.id
    assert stored.access_token_encrypted == CIPHERTEXT
    assert isinstance(stored.access_token_encrypted, bytes)
    assert stored.upstox_user_id == "UP1234"
    assert stored.token_type == "Bearer"
    assert stored.raw_metadata == {"scope": "read"}
    assert stored.expires_at.tzinfo is not None
    assert abs((stored.expires_at - expires).total_seconds()) < 1
    assert stored.created_at.tzinfo is not None


def test_saving_again_replaces_the_single_row(session: Session) -> None:
    repo = TokenRepo(session)
    first = repo.save(
        provider="UPSTOX",
        access_token_encrypted=b"old",
        expires_at=utcnow() + timedelta(hours=1),
        upstox_user_id="UP1",
        token_type="Bearer",
        raw_metadata={},
    )
    second = repo.save(
        provider="UPSTOX",
        access_token_encrypted=b"new",
        expires_at=utcnow() + timedelta(hours=9),
        upstox_user_id="UP2",
        token_type=None,
        raw_metadata={"k": "v"},
    )

    assert second.id == first.id
    stored = repo.get()
    assert stored.access_token_encrypted == b"new"
    assert stored.upstox_user_id == "UP2"
    assert stored.token_type is None


def test_provider_is_unique(session: Session) -> None:
    TokenRepo(session).save(
        provider="UPSTOX",
        access_token_encrypted=b"x",
        expires_at=utcnow() + timedelta(hours=1),
        upstox_user_id=None,
        token_type=None,
        raw_metadata={},
    )
    session.add(
        UpstoxToken(
            provider="UPSTOX",
            access_token_encrypted=b"y",
            expires_at=utcnow() + timedelta(hours=1),
        )
    )
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_token_repr_does_not_leak_the_ciphertext(session: Session) -> None:
    token = TokenRepo(session).save(
        provider="UPSTOX",
        access_token_encrypted=b"super-secret-ciphertext",
        expires_at=utcnow() + timedelta(hours=1),
        upstox_user_id=None,
        token_type=None,
        raw_metadata={},
    )
    assert "super-secret-ciphertext" not in repr(token)


def test_delete_removes_the_token(session: Session) -> None:
    repo = TokenRepo(session)
    assert repo.get() is None
    assert repo.delete() is False

    repo.save(
        provider="UPSTOX",
        access_token_encrypted=CIPHERTEXT,
        expires_at=utcnow() + timedelta(hours=1),
        upstox_user_id=None,
        token_type=None,
        raw_metadata={},
    )
    assert repo.delete() is True
    assert repo.get() is None
    assert repo.delete() is False


def test_oauth_state_is_single_use(session: Session) -> None:
    repo = OAuthStateRepo(session)
    created = repo.create("state-abc", ttl_seconds=600, redirect_after="/dashboard")

    assert created.created_at.tzinfo is not None
    assert created.expires_at > created.created_at
    assert created.consumed_at is None

    consumed = repo.consume("state-abc")
    assert consumed is not None
    assert consumed.redirect_after == "/dashboard"
    assert consumed.consumed_at is not None

    assert repo.consume("state-abc") is None


def test_oauth_state_rejects_unknown_and_expired(session: Session) -> None:
    repo = OAuthStateRepo(session)
    assert repo.consume("never-issued") is None

    repo.create("stale", ttl_seconds=-5)
    assert repo.consume("stale") is None


def test_purge_expired_only_removes_lapsed_states(session: Session) -> None:
    repo = OAuthStateRepo(session)
    repo.create("live", ttl_seconds=600)
    repo.create("dead-1", ttl_seconds=-5)
    repo.create("dead-2", ttl_seconds=-60)

    assert repo.purge_expired() == 2
    assert repo.purge_expired() == 0
    assert repo.consume("live") is not None
