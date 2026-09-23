"""Candle sync and data-freshness routes."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from app.core.config import IST
from app.core.errors import ErrorCode, ProviderError
from app.db.repositories import SyncRunRepo
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.api.conftest import (
    BENCHMARK_KEY,
    BENCHMARK_RECORD,
    BENCHMARK_SYMBOL,
    FakeProvider,
    benchmark_series,
    instrument_record,
    quiet_stock,
    seed_benchmark_state,
    seed_candles,
    seed_instruments,
    to_normalized,
    trading_dates,
)

ACME_KEY = "NSE_EQ|ACME"
BETA_KEY = "NSE_EQ|BETA"


def _seed_universe(db: Session, *, bars: int = 40) -> list[date]:
    """Two equities plus the benchmark, each with a short stored history."""
    seed_instruments(db, [instrument_record("ACME"), instrument_record("BETA"), BENCHMARK_RECORD])
    seed_benchmark_state(db)
    dates = trading_dates(bars)
    seed_candles(db, ACME_KEY, "ACME", quiet_stock(dates))
    seed_candles(db, BETA_KEY, "BETA", quiet_stock(dates))
    seed_candles(db, BENCHMARK_KEY, BENCHMARK_SYMBOL, benchmark_series(dates))
    return dates


def _create_watchlist(client: TestClient) -> int:
    body = client.post(
        "/api/v1/watchlists", json={"name": "Core", "symbols": ["ACME", "BETA"]}
    ).json()
    return int(body["id"])


# --------------------------------------------------------------------------- #
# sync
# --------------------------------------------------------------------------- #
def test_sync_refreshes_the_watchlist_and_the_benchmark(
    client: TestClient, db: Session, fake_provider: FakeProvider
) -> None:
    dates = _seed_universe(db)
    watchlist_id = _create_watchlist(client)
    extra = dates[-1] + timedelta(days=3)
    fake_provider.candles = {
        ACME_KEY: to_normalized(ACME_KEY, "ACME", quiet_stock([*dates, extra])[-2:]),
    }

    body = client.post("/api/v1/data/sync", json={"watchlistId": watchlist_id}).json()

    assert body["requested"] == 3  # ACME, BETA and the benchmark
    assert body["synced"] == 3
    assert body["failed"] == 0
    assert body["candlesUpserted"] == 1
    assert body["benchmarkLatestSession"] == dates[-1].isoformat()
    assert body["latestCompletedSession"] == dates[-1].isoformat()
    assert {item["instrumentKey"] for item in body["instruments"]} == {
        ACME_KEY,
        BETA_KEY,
        BENCHMARK_KEY,
    }
    assert {call[0] for call in fake_provider.candle_calls} == {
        ACME_KEY,
        BETA_KEY,
        BENCHMARK_KEY,
    }


def test_sync_is_incremental_by_default(
    client: TestClient, db: Session, fake_provider: FakeProvider
) -> None:
    dates = _seed_universe(db)
    watchlist_id = _create_watchlist(client)

    client.post("/api/v1/data/sync", json={"watchlistId": watchlist_id})

    windows = {key: (start, end) for key, start, end in fake_provider.candle_calls}
    start, _end = windows[ACME_KEY]
    assert start == dates[-1] + timedelta(days=1)


def test_finalized_daily_sync_batches_benchmark_then_universe(
    client: TestClient,
    db: Session,
    fake_provider: FakeProvider,
    monkeypatch,
) -> None:
    previous = date(2026, 9, 16)
    today = date(2026, 9, 17)
    finalized = datetime(2026, 9, 17, 17, 0, tzinfo=IST)
    seed_instruments(db, [instrument_record("ACME"), instrument_record("BETA"), BENCHMARK_RECORD])
    seed_benchmark_state(db)
    seed_candles(db, ACME_KEY, "ACME", quiet_stock([previous]))
    seed_candles(db, BETA_KEY, "BETA", quiet_stock([previous]))
    seed_candles(db, BENCHMARK_KEY, BENCHMARK_SYMBOL, benchmark_series([previous]))
    watchlist_id = _create_watchlist(client)
    fake_provider.candles = {
        ACME_KEY: to_normalized(ACME_KEY, "ACME", quiet_stock([today])),
        BETA_KEY: to_normalized(BETA_KEY, "BETA", quiet_stock([today])),
        BENCHMARK_KEY: to_normalized(BENCHMARK_KEY, BENCHMARK_SYMBOL, benchmark_series([today])),
    }
    monkeypatch.setattr("app.services.sync_service._now_ist", lambda now: finalized)

    batch_sizes: list[int] = []
    original = fake_provider.fetch_daily_candles_many

    async def recording_batch(requests, *, max_concurrency):
        batch_sizes.append(len(requests))
        return await original(requests, max_concurrency=max_concurrency)

    fake_provider.daily_candle_batch_size = 500
    fake_provider.fetch_daily_candles_many = recording_batch

    body = client.post("/api/v1/data/sync", json={"watchlistId": watchlist_id}).json()

    assert body["failed"] == 0
    assert body["candlesUpserted"] == 3
    assert body["latestCompletedSession"] == today.isoformat()
    assert batch_sizes == [1, 2]


def test_sync_before_finalization_keeps_the_historical_path(
    client: TestClient,
    db: Session,
    fake_provider: FakeProvider,
    monkeypatch,
) -> None:
    previous = date(2026, 9, 16)
    today = date(2026, 9, 17)
    morning = datetime(2026, 9, 17, 11, 0, tzinfo=IST)
    seed_instruments(db, [instrument_record("ACME"), BENCHMARK_RECORD])
    seed_benchmark_state(db)
    seed_candles(db, ACME_KEY, "ACME", quiet_stock([previous]))
    seed_candles(db, BENCHMARK_KEY, BENCHMARK_SYMBOL, benchmark_series([previous]))
    watchlist = client.post(
        "/api/v1/watchlists", json={"name": "Morning", "symbols": ["ACME"]}
    ).json()
    fake_provider.candles = {
        ACME_KEY: to_normalized(ACME_KEY, "ACME", quiet_stock([today])),
        BENCHMARK_KEY: to_normalized(BENCHMARK_KEY, BENCHMARK_SYMBOL, benchmark_series([today])),
    }
    monkeypatch.setattr("app.services.sync_service._now_ist", lambda now: morning)

    batch_sizes: list[int] = []
    original = fake_provider.fetch_daily_candles_many

    async def recording_batch(requests, *, max_concurrency):
        batch_sizes.append(len(requests))
        return await original(requests, max_concurrency=max_concurrency)

    fake_provider.daily_candle_batch_size = 500
    fake_provider.fetch_daily_candles_many = recording_batch

    body = client.post("/api/v1/data/sync", json={"watchlistId": watchlist["id"]}).json()

    assert body["failed"] == 0
    assert body["latestCompletedSession"] == previous.isoformat()
    assert batch_sizes == []
    assert {call[0] for call in fake_provider.candle_calls} == {ACME_KEY, BENCHMARK_KEY}


def test_second_watchlist_reuses_candles_synced_by_the_first(
    client: TestClient, db: Session, fake_provider: FakeProvider, monkeypatch
) -> None:
    today = datetime.now(IST).date()
    seed_instruments(db, [instrument_record("ACME"), instrument_record("BETA"), BENCHMARK_RECORD])
    seed_benchmark_state(db)
    fake_provider.candles = {
        ACME_KEY: to_normalized(ACME_KEY, "ACME", quiet_stock([today])),
        BENCHMARK_KEY: to_normalized(BENCHMARK_KEY, BENCHMARK_SYMBOL, benchmark_series([today])),
    }
    # This scenario concerns finalized cached bars. A morning snapshot of
    # today's candle must be re-fetched, and is covered separately.
    from dataclasses import replace

    finalized = datetime.combine(today, datetime.min.time(), tzinfo=IST) + timedelta(hours=17)
    monkeypatch.setattr("app.services.sync_service._now_ist", lambda now: finalized)
    fake_provider.candles = {
        key: [replace(c, fetched_at=finalized) for c in rows]
        for key, rows in fake_provider.candles.items()
    }
    first = client.post("/api/v1/watchlists", json={"name": "First", "symbols": ["ACME"]}).json()
    second = client.post(
        "/api/v1/watchlists", json={"name": "Second", "symbols": ["ACME", "BETA"]}
    ).json()

    client.post("/api/v1/data/sync", json={"watchlistId": first["id"]})
    fake_provider.candle_calls.clear()
    body = client.post("/api/v1/data/sync", json={"watchlistId": second["id"]}).json()

    assert {call[0] for call in fake_provider.candle_calls} == {BETA_KEY}
    assert body["synced"] == 3  # ACME and Nifty are cached; only BETA is fetched.


def test_full_sync_asks_for_the_multi_year_backfill(
    client: TestClient, db: Session, fake_provider: FakeProvider
) -> None:
    _seed_universe(db)
    watchlist_id = _create_watchlist(client)

    client.post("/api/v1/data/sync", json={"watchlistId": watchlist_id, "full": True})

    windows = {key: (start, end) for key, start, end in fake_provider.candle_calls}
    start, end = windows[ACME_KEY]
    assert (end - start).days > 5 * 365


def test_sync_captures_one_symbols_failure_without_losing_the_others(
    client: TestClient, db: Session, fake_provider: FakeProvider
) -> None:
    _seed_universe(db)
    watchlist_id = _create_watchlist(client)
    fake_provider.failures = {
        BETA_KEY: ProviderError(
            "Upstox was unavailable.", code=ErrorCode.PROVIDER_UNAVAILABLE, retryable=True
        )
    }

    body = client.post("/api/v1/data/sync", json={"watchlistId": watchlist_id}).json()

    assert body["synced"] == 2
    assert body["failed"] == 1
    assert body["failures"][0]["code"] == "PROVIDER_UNAVAILABLE"
    assert body["failures"][0]["details"]["symbol"] == "BETA"


def test_sync_reports_instrument_keys_that_are_not_in_the_master(
    client: TestClient, db: Session
) -> None:
    _seed_universe(db)

    body = client.post("/api/v1/data/sync", json={"instrumentKeys": ["NSE_EQ|GHOST"]}).json()

    assert any(item["code"] == "INSTRUMENT_NOT_FOUND" for item in body["failures"])


def test_large_sync_is_accepted_as_a_background_job(client: TestClient, db: Session) -> None:
    symbols = [f"STOCK{index:03d}" for index in range(51)]
    seed_instruments(db, [*(instrument_record(symbol) for symbol in symbols), BENCHMARK_RECORD])
    seed_benchmark_state(db)
    watchlist = client.post("/api/v1/watchlists", json={"name": "Large", "symbols": symbols}).json()

    accepted = client.post("/api/v1/data/sync", json={"watchlistId": watchlist["id"]})

    assert accepted.status_code == 202
    body = accepted.json()
    assert body["status"] == "PENDING"
    completed = client.get(f"/api/v1/data/sync/{body['id']}").json()
    assert completed["status"] in {"COMPLETED", "PARTIAL"}
    assert completed["requested"] == 51


def test_active_sync_endpoint_returns_the_persisted_job(client: TestClient, db: Session) -> None:
    seed_instruments(db, [instrument_record("ACME")])
    watchlist = client.post(
        "/api/v1/watchlists", json={"name": "Activity", "symbols": ["ACME"]}
    ).json()
    run = SyncRunRepo(db).create(
        watchlist_id=watchlist["id"], instrument_keys=[ACME_KEY], full=False
    )
    db.commit()

    response = client.get("/api/v1/data/sync/active", params={"watchlistId": watchlist["id"]})

    assert response.status_code == 200
    assert response.json()["id"] == str(run.id)
    assert response.json()["status"] == "PENDING"


def test_active_sync_reaps_a_job_with_no_heartbeat(client: TestClient, db: Session) -> None:
    seed_instruments(db, [instrument_record("ACME")])
    watchlist = client.post(
        "/api/v1/watchlists", json={"name": "Stale activity", "symbols": ["ACME"]}
    ).json()
    run = SyncRunRepo(db).create(
        watchlist_id=watchlist["id"], instrument_keys=[ACME_KEY], full=False
    )
    run.created_at = datetime.now(UTC) - timedelta(minutes=11)
    db.commit()

    response = client.get("/api/v1/data/sync/active", params={"watchlistId": watchlist["id"]})

    assert response.status_code == 404
    db.refresh(run)
    assert run.status == "FAILED"
    assert run.error_summary == "Data sync abandoned: no heartbeat for over 10 minutes."


def test_stop_sync_cancels_the_persisted_job(client: TestClient, db: Session) -> None:
    seed_instruments(db, [instrument_record("ACME")])
    run = SyncRunRepo(db).create(watchlist_id=None, instrument_keys=[ACME_KEY], full=False)
    db.commit()

    response = client.delete(f"/api/v1/data/sync/{run.id}")

    assert response.status_code == 200
    assert response.json()["status"] == "CANCELLED"
    db.refresh(run)
    assert run.status == "CANCELLED"
    assert run.error_summary == "Stopped manually. Stored candles remain available."


# --------------------------------------------------------------------------- #
# status
# --------------------------------------------------------------------------- #
def test_data_status_reports_coverage_and_the_completed_session(
    client: TestClient, db: Session
) -> None:
    dates = _seed_universe(db)
    watchlist_id = _create_watchlist(client)

    body = client.get("/api/v1/data/status", params={"watchlistId": watchlist_id}).json()

    assert body["provider"] == "UPSTOX"
    assert body["benchmarkInstrumentKey"] == BENCHMARK_KEY
    assert body["benchmarkLatestSession"] == dates[-1].isoformat()
    assert body["latestCompletedSession"] == dates[-1].isoformat()
    assert body["currentSessionIncomplete"] is False
    assert body["marketCloseFinalization"] == "16:00"
    assert body["timezone"] == "Asia/Kolkata"
    assert body["instrumentsStale"] is False
    coverage = {item["instrumentKey"]: item for item in body["instruments"]}
    assert coverage[ACME_KEY]["candleCount"] == len(dates)
    assert coverage[ACME_KEY]["stale"] is False


def test_data_status_flags_an_instrument_that_never_synced(client: TestClient, db: Session) -> None:
    _seed_universe(db)
    seed_instruments(db, [instrument_record("GAMMA")])
    watchlist = client.post(
        "/api/v1/watchlists", json={"name": "Wide", "symbols": ["ACME", "GAMMA"]}
    ).json()

    body = client.get("/api/v1/data/status", params={"watchlistId": watchlist["id"]}).json()

    coverage = {item["instrumentKey"]: item for item in body["instruments"]}
    assert coverage["NSE_EQ|GAMMA"]["candleCount"] == 0
    assert coverage["NSE_EQ|GAMMA"]["stale"] is True


# --------------------------------------------------------------------------- #
# auth failures on a route that needs Upstox
# --------------------------------------------------------------------------- #
def test_sync_without_a_connection_says_so(raw_client: TestClient, db: Session) -> None:
    _seed_universe(db)

    response = raw_client.post("/api/v1/data/sync", json={})

    assert response.status_code == 401
    body = response.json()
    assert body["error"]["code"] == "UPSTOX_NOT_CONNECTED"
    assert body["error"]["message"]


def test_sync_with_an_expired_token_says_so(raw_client: TestClient, db: Session) -> None:
    from datetime import UTC, datetime
    from datetime import timedelta as delta

    from app.auth.crypto import get_cipher
    from app.db.repositories import TokenRepo

    _seed_universe(db)
    TokenRepo(db).save(
        provider="UPSTOX",
        access_token_encrypted=get_cipher().encrypt("stale-token"),
        expires_at=datetime.now(UTC) - delta(hours=2),
        upstox_user_id="UP1",
        token_type="Bearer",
        raw_metadata={},
    )
    db.commit()

    response = raw_client.post("/api/v1/data/sync", json={})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UPSTOX_AUTH_EXPIRED"


# --------------------------------------------------------------------------- #
# rate limiting
# --------------------------------------------------------------------------- #
def test_sync_is_rate_limited_with_a_retry_after_header(client: TestClient, db: Session) -> None:
    _seed_universe(db)

    statuses = [client.post("/api/v1/data/sync", json={}).status_code for _ in range(7)]
    limited = client.post("/api/v1/data/sync", json={})

    assert statuses.count(200) == 6, statuses
    assert limited.status_code == 429
    body = limited.json()
    assert body["error"]["code"] == "RATE_LIMITED"
    assert body["error"]["details"]["limitPerMinute"] == 6
    assert int(limited.headers["retry-after"]) >= 1
