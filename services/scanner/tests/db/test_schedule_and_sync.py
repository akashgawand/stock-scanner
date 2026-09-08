"""ScheduleRepo and SyncStateRepo behaviour."""

from __future__ import annotations

from datetime import date

import pytest
from app.db.models import ProviderSyncState, ScheduleConfig
from app.db.repositories import ScheduleRepo, SyncStateRepo, WatchlistRepo
from sqlalchemy import func, select
from sqlalchemy.orm import Session


def test_get_creates_the_singleton_once(session: Session) -> None:
    repo = ScheduleRepo(session)
    assert session.scalar(select(func.count()).select_from(ScheduleConfig)) == 0

    config = repo.get()
    assert config.id == ScheduleRepo.SINGLETON_ID == 1
    assert config.enabled is False
    assert config.time_of_day == "16:30"
    assert config.timezone == "Asia/Kolkata"
    assert config.watchlist_id is None
    assert config.last_run_at is None
    assert config.updated_at.tzinfo is not None

    assert repo.get() is config
    assert session.scalar(select(func.count()).select_from(ScheduleConfig)) == 1


def test_update_patches_allowed_fields(session: Session) -> None:
    watchlist = WatchlistRepo(session).create("Momentum")
    repo = ScheduleRepo(session)

    config = repo.update(enabled=True, time_of_day="17:05", watchlist_id=watchlist.id)
    assert config.enabled is True
    assert config.time_of_day == "17:05"
    assert config.watchlist_id == watchlist.id

    session.expire_all()
    reloaded = repo.get()
    assert (reloaded.enabled, reloaded.time_of_day) == (True, "17:05")


def test_update_rejects_unknown_fields(session: Session) -> None:
    with pytest.raises(ValueError, match="Unsupported schedule fields"):
        ScheduleRepo(session).update(enabled=True, last_run_status="COMPLETED")


def test_record_run_stamps_the_outcome(session: Session) -> None:
    repo = ScheduleRepo(session)

    ok = repo.record_run(status="COMPLETED", session=date(2024, 5, 3), error_code=None)
    assert ok.last_run_status == "COMPLETED"
    assert ok.last_run_session == date(2024, 5, 3)
    assert ok.last_run_error_code is None
    assert ok.last_run_at is not None
    assert ok.last_run_at.tzinfo is not None

    failed = repo.record_run(status="FAILED", session=None, error_code="UPSTOX_AUTH_EXPIRED")
    assert failed.last_run_status == "FAILED"
    assert failed.last_run_session is None
    assert failed.last_run_error_code == "UPSTOX_AUTH_EXPIRED"
    assert session.scalar(select(func.count()).select_from(ScheduleConfig)) == 1


def test_deleting_the_watchlist_nulls_the_schedule_reference(session: Session) -> None:
    watchlists = WatchlistRepo(session)
    watchlist = watchlists.create("Momentum")
    repo = ScheduleRepo(session)
    repo.update(watchlist_id=watchlist.id)

    watchlists.delete(watchlist.id)
    session.expire_all()
    assert repo.get().watchlist_id is None


def test_sync_state_round_trip(session: Session) -> None:
    repo = SyncStateRepo(session)
    assert repo.get("instruments:UPSTOX") == {}

    repo.set("instruments:UPSTOX", {"refreshedAt": "2024-05-03T10:00:00Z", "total": 4213})
    assert repo.get("instruments:UPSTOX") == {
        "refreshedAt": "2024-05-03T10:00:00Z",
        "total": 4213,
    }

    repo.set("instruments:UPSTOX", {"total": 4300})
    assert repo.get("instruments:UPSTOX") == {"total": 4300}
    assert session.scalar(select(func.count()).select_from(ProviderSyncState)) == 1

    repo.set("candles:UPSTOX", {})
    assert repo.get("candles:UPSTOX") == {}
    assert session.scalar(select(func.count()).select_from(ProviderSyncState)) == 2


def test_sync_state_updates_the_timestamp(session: Session) -> None:
    repo = SyncStateRepo(session)
    repo.set("k", {"a": 1})
    first = session.scalars(select(ProviderSyncState)).one().updated_at
    assert first.tzinfo is not None

    repo.set("k", {"a": 2})
    session.expire_all()
    second = session.scalars(select(ProviderSyncState)).one().updated_at
    assert second >= first
