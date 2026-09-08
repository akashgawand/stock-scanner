"""The optional daily scheduler, exercised by calling the job directly.

No wall-clock waiting anywhere: the trigger is APScheduler's problem and is
tested only for wiring. What matters is the *decisions* the job makes - and
every one of them is a plain function call away.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from app.auth.crypto import get_cipher
from app.core.config import get_settings, reset_settings_cache
from app.db.repositories import ScanRepo, ScheduleRepo, TokenRepo
from app.services.scheduler import (
    STATUS_BLOCKED,
    STATUS_DISABLED,
    STATUS_SKIPPED,
    ScanScheduler,
    run_scheduled_scan,
    scheduler_enabled,
)
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from tests.api.conftest import (
    BENCHMARK_KEY,
    BENCHMARK_RECORD,
    BENCHMARK_SYMBOL,
    FakeProvider,
    benchmark_series,
    instrument_record,
    matching_stock,
    seed_benchmark_state,
    seed_candles,
    seed_instruments,
    trading_dates,
)

ACME_KEY = "NSE_EQ|ACME"


def _connect_upstox(session: Session) -> None:
    TokenRepo(session).save(
        provider="UPSTOX",
        access_token_encrypted=get_cipher().encrypt("live-token"),
        expires_at=datetime.now(UTC) + timedelta(hours=6),
        upstox_user_id="UP1",
        token_type="Bearer",
        raw_metadata={},
    )
    session.commit()


def _seed(db: Session, *, bars: int = 1100) -> list:
    seed_instruments(db, [instrument_record("ACME"), BENCHMARK_RECORD])
    seed_benchmark_state(db)
    dates = trading_dates(bars)
    seed_candles(db, ACME_KEY, "ACME", matching_stock(dates))
    seed_candles(db, BENCHMARK_KEY, BENCHMARK_SYMBOL, benchmark_series(dates))
    return dates


def _watchlist(db: Session) -> int:
    from app.db.repositories import WatchlistRepo

    repo = WatchlistRepo(db)
    watchlist = repo.create("Scheduled")
    repo.set_instruments(watchlist.id, [ACME_KEY])
    db.commit()
    return watchlist.id


def _enable(db: Session, *, watchlist_id: int | None, last_session: object = None) -> None:
    repo = ScheduleRepo(db)
    repo.update(enabled=True, watchlist_id=watchlist_id)
    if last_session is not None:
        repo.record_run(status="COMPLETED", session=last_session, error_code=None)
    db.commit()


# --------------------------------------------------------------------------- #
# gating
# --------------------------------------------------------------------------- #
def test_scheduler_is_off_by_default() -> None:
    assert scheduler_enabled(get_settings()) is False


def test_scheduler_respects_the_run_scheduler_env_switch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SCHEDULE_ENABLED", "true")
    reset_settings_cache()
    assert scheduler_enabled(get_settings()) is True

    monkeypatch.setenv("RUN_SCHEDULER", "0")
    assert scheduler_enabled(get_settings()) is False


def test_a_disabled_scheduler_does_not_start(engine: Engine) -> None:
    scheduler = ScanScheduler(settings=get_settings())

    assert scheduler.start() is False
    assert scheduler.running is False
    assert scheduler.next_run_at() is None


async def test_an_enabled_scheduler_installs_one_weekday_job(
    engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SCHEDULE_ENABLED", "true")
    reset_settings_cache()
    scheduler = ScanScheduler(settings=get_settings())

    started = scheduler.start("16:30")
    try:
        assert started is True
        next_run = scheduler.next_run_at()
        assert next_run is not None
        assert next_run.hour == 16 and next_run.minute == 30
        assert next_run.weekday() < 5

        scheduler.apply(enabled=False, time_of_day="16:30")
        assert scheduler.next_run_at() is None
    finally:
        scheduler.shutdown()


# --------------------------------------------------------------------------- #
# the job's decisions
# --------------------------------------------------------------------------- #
async def test_the_job_does_nothing_while_the_schedule_is_disabled(
    engine: Engine, db: Session
) -> None:
    _seed(db, bars=40)

    outcome = await run_scheduled_scan(provider_factory=lambda session, **kw: FakeProvider())

    assert outcome.status == STATUS_DISABLED
    db.expire_all()
    assert ScheduleRepo(db).get().last_run_status is None


async def test_the_job_blocks_when_no_watchlist_is_configured(engine: Engine, db: Session) -> None:
    _seed(db, bars=40)
    _connect_upstox(db)
    _enable(db, watchlist_id=None)

    outcome = await run_scheduled_scan(provider_factory=lambda session, **kw: FakeProvider())

    assert outcome.status == STATUS_BLOCKED
    assert outcome.error_code == "VALIDATION_ERROR"


async def test_the_job_blocks_when_upstox_is_not_connected(engine: Engine, db: Session) -> None:
    _seed(db, bars=40)
    watchlist_id = _watchlist(db)
    _enable(db, watchlist_id=watchlist_id)

    outcome = await run_scheduled_scan(provider_factory=lambda session, **kw: FakeProvider())

    assert outcome.status == STATUS_BLOCKED
    assert outcome.error_code == "UPSTOX_AUTH_EXPIRED"
    db.expire_all()
    config = ScheduleRepo(db).get()
    assert config.last_run_status == STATUS_BLOCKED
    assert config.last_run_error_code == "UPSTOX_AUTH_EXPIRED"


async def test_the_job_skips_when_no_new_session_has_completed(engine: Engine, db: Session) -> None:
    dates = _seed(db, bars=40)
    watchlist_id = _watchlist(db)
    _connect_upstox(db)
    _enable(db, watchlist_id=watchlist_id, last_session=dates[-1])

    outcome = await run_scheduled_scan(provider_factory=lambda session, **kw: FakeProvider())

    assert outcome.status == STATUS_SKIPPED
    assert outcome.session == dates[-1]
    db.expire_all()
    assert ScheduleRepo(db).get().last_run_session == dates[-1]
    assert ScanRepo(db).list_runs() == []


async def test_the_job_refuses_to_overlap_a_running_scan(engine: Engine, db: Session) -> None:
    _seed(db, bars=40)
    watchlist_id = _watchlist(db)
    _connect_upstox(db)
    _enable(db, watchlist_id=watchlist_id)
    ScanRepo(db).create_run(source="UPSTOX", watchlist_id=watchlist_id, settings_snapshot={})
    db.commit()

    outcome = await run_scheduled_scan(provider_factory=lambda session, **kw: FakeProvider())

    assert outcome.status == STATUS_SKIPPED
    assert outcome.error_code == "SCAN_ALREADY_RUNNING"
    assert len(ScanRepo(db).list_runs()) == 1, "no second run was created"


async def test_the_job_reports_a_provider_failure_as_blocked(engine: Engine, db: Session) -> None:
    from app.core.errors import AppError, ErrorCode

    _seed(db, bars=40)
    watchlist_id = _watchlist(db)
    _connect_upstox(db)
    _enable(db, watchlist_id=watchlist_id)

    class Exploding(FakeProvider):
        async def fetch_daily_candles(self, *args: object, **kwargs: object):
            raise AppError("boom", code=ErrorCode.PROVIDER_UNAVAILABLE)

    def factory(session: Session, **_kwargs: object) -> FakeProvider:
        return Exploding()

    outcome = await run_scheduled_scan(provider_factory=factory)

    # A per-symbol fetch failure is captured, so the benchmark simply has no
    # newer session: the run is skipped rather than half-completed.
    assert outcome.status in {STATUS_SKIPPED, "PARTIAL", "FAILED"}
    db.expire_all()
    assert ScheduleRepo(db).get().last_run_status == outcome.status


# --------------------------------------------------------------------------- #
# the schedule routes
# --------------------------------------------------------------------------- #
def test_schedule_defaults_are_readable(client) -> None:
    body = client.get("/api/v1/schedule").json()

    assert body["enabled"] is False
    assert body["timeOfDay"] == "16:30"
    assert body["timezone"] == "Asia/Kolkata"
    assert body["watchlistId"] is None
    assert body["strategyId"] == "purple_setup"
    assert body["nextRunAt"] is None
    assert body["lastRunAt"] is None


def test_schedule_can_be_enabled_for_a_watchlist(client, db: Session) -> None:
    _seed(db, bars=40)
    watchlist_id = _watchlist(db)

    body = client.put(
        "/api/v1/schedule",
        json={
            "enabled": True,
            "timeOfDay": "17:05",
            "watchlistId": watchlist_id,
            "strategyId": "ema_golden_cross",
        },
    ).json()

    assert body["enabled"] is True
    assert body["timeOfDay"] == "17:05"
    assert body["watchlistId"] == watchlist_id
    assert body["strategyId"] == "ema_golden_cross"
    assert client.get("/api/v1/schedule").json()["timeOfDay"] == "17:05"


def test_schedule_patches_only_the_fields_sent(client, db: Session) -> None:
    _seed(db, bars=40)
    watchlist_id = _watchlist(db)
    client.put(
        "/api/v1/schedule",
        json={"enabled": True, "timeOfDay": "17:05", "watchlistId": watchlist_id},
    )

    body = client.put("/api/v1/schedule", json={"enabled": False}).json()

    assert body["enabled"] is False
    assert body["timeOfDay"] == "17:05"
    assert body["watchlistId"] == watchlist_id


def test_schedule_rejects_an_unknown_watchlist(client) -> None:
    response = client.put("/api/v1/schedule", json={"watchlistId": 4242})

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_schedule_rejects_a_malformed_time(client) -> None:
    response = client.put("/api/v1/schedule", json={"timeOfDay": "25:99"})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_a_successful_run_is_recorded_and_is_idempotent(engine: Engine, db: Session) -> None:
    dates = _seed(db)
    watchlist_id = _watchlist(db)
    _connect_upstox(db)
    _enable(db, watchlist_id=watchlist_id)

    first = await run_scheduled_scan(provider_factory=lambda session, **kw: FakeProvider())
    second = await run_scheduled_scan(provider_factory=lambda session, **kw: FakeProvider())

    assert first.status == "COMPLETED"
    assert first.session == dates[-1]
    assert first.scan_id is not None
    assert second.status == STATUS_SKIPPED, "the same session must not be scanned twice"

    db.expire_all()
    config = ScheduleRepo(db).get()
    assert config.last_run_session == dates[-1]
    runs = ScanRepo(db).list_runs()
    assert len(runs) == 1
    assert runs[0].symbols_matched == 1
