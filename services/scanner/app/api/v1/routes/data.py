"""Candle synchronisation and data-freshness routes.

``POST /data/sync`` refreshes candles for a watchlist (or an explicit key list)
plus the benchmark. It is incremental by default; ``{"full": true}`` asks for
the six-year backfill, which is a long operation and exists mainly for the first
run of a new universe.

``GET /data/status`` is the "can I trust a scan right now?" endpoint. It reports
the instrument master's age, the benchmark's newest session, the newest
*completed* session, and per-instrument coverage. ``currentSessionIncomplete``
is the important one: it says that today's candle exists but is still forming,
which is exactly the situation where a naive scanner would report a setup that
evaporates by the close.
"""

from __future__ import annotations

from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Response
from fastapi import status as http_status
from sqlalchemy.orm import Session

from app.api.deps import ProviderFactoryDep, SessionDep, SettingsDep
from app.api.rate_limit import sync_rate_limit
from app.api.v1.schemas import (
    DataStatusResponse,
    DataSyncAcceptedResponse,
    DataSyncRequest,
    DataSyncResponse,
    DataSyncRunOut,
    ErrorBody,
    InstrumentDataStatus,
)
from app.core.errors import ConflictError, NotFoundError
from app.data_providers.base import ProviderName
from app.db.repositories import CandleRepo, SyncRunRepo
from app.services.instrument_service import (
    instruments_refreshed_at,
    instruments_stale,
    resolve_universe_entries,
    resolved_benchmark_key,
)
from app.services.sync_service import (
    completed_session_window,
    request_sync_stop,
    run_sync_job_in_thread,
    sync_instruments,
)

router = APIRouter(prefix="/data", tags=["data"])

BACKGROUND_SYNC_THRESHOLD = 50


def _statuses(
    session: Session,
    instrument_keys: list[str],
    latest_completed: date | None,
    timeframe: str = "day",
) -> list[InstrumentDataStatus]:
    rows = CandleRepo(session, "week" if timeframe == "week" else "day").status(instrument_keys)
    return [
        InstrumentDataStatus(
            instrument_key=row.instrument_key,
            symbol=row.symbol,
            candle_count=row.candle_count,
            first_session=row.first_session,
            latest_session=row.latest_session,
            stale=(
                row.latest_session is None
                or (latest_completed is not None and row.latest_session < latest_completed)
            ),
        )
        for row in rows
    ]


@router.post(
    "/sync",
    response_model=None,
    dependencies=[Depends(sync_rate_limit)],
    summary="Fetch and upsert candles",
)
async def sync(
    payload: DataSyncRequest,
    session: SessionDep,
    settings: SettingsDep,
    provider_factory: ProviderFactoryDep,
    background_tasks: BackgroundTasks,
    response: Response,
) -> DataSyncResponse | DataSyncAcceptedResponse:
    """Refresh candles for the requested universe plus the benchmark."""
    entries, missing = resolve_universe_entries(
        session,
        watchlist_id=payload.watchlist_id,
        instrument_keys=payload.instrument_keys,
    )
    keys = [key for key, _symbol in entries]

    if len(keys) > BACKGROUND_SYNC_THRESHOLD:
        repo = SyncRunRepo(session)
        repo.reap_stale_runs(settings.sync_stale_timeout_minutes)
        active = repo.active(payload.watchlist_id)
        if active is not None:
            raise ConflictError(
                "A data sync is already running for this watchlist.",
                details={"syncId": str(active.id), "watchlistId": payload.watchlist_id},
            )
        run = repo.create(
            watchlist_id=payload.watchlist_id,
            instrument_keys=keys,
            full=payload.full,
            timeframe=payload.timeframe,
        )
        session.commit()
        background_tasks.add_task(run_sync_job_in_thread, run.id, provider_factory=provider_factory)
        response.status_code = http_status.HTTP_202_ACCEPTED
        return DataSyncAcceptedResponse(
            id=run.id,
            status="PENDING",
            poll_url=f"{settings.api_prefix}/data/sync/{run.id}",
        )

    provider = provider_factory(session)
    try:
        outcome = await sync_instruments(
            session,
            provider,
            keys,
            full=payload.full,
            settings=settings,
            timeframe=payload.timeframe,
        )
    finally:
        await provider.aclose()

    failures = [
        ErrorBody(code=failure.code, message=failure.message, details={"symbol": failure.symbol})
        for failure in outcome.failures
    ]
    failures.extend(
        ErrorBody(
            code="INSTRUMENT_NOT_FOUND",
            message=f"{key} is not in the instrument master; refresh instruments.",
            details={"instrumentKey": key},
        )
        for key in missing
    )
    return DataSyncResponse(
        timeframe=payload.timeframe,
        requested=outcome.requested + len(missing),
        synced=outcome.synced,
        failed=len(failures),
        candles_upserted=outcome.candles_upserted,
        benchmark_latest_session=outcome.benchmark_latest_session,
        latest_completed_session=outcome.latest_completed_session,
        failures=failures,
        instruments=_statuses(
            session,
            list(outcome.instrument_keys),
            outcome.latest_completed_session,
            payload.timeframe,
        ),
    )


@router.get("/sync/active", response_model=DataSyncRunOut, summary="Read the active data sync")
def active_sync(
    session: SessionDep,
    settings: SettingsDep,
    watchlist_id: int | None = Query(default=None, alias="watchlistId"),
) -> DataSyncRunOut:
    repo = SyncRunRepo(session)
    if repo.reap_stale_runs(settings.sync_stale_timeout_minutes):
        session.commit()
    run = repo.current(watchlist_id)
    if run is None:
        raise NotFoundError("No data sync is running for this watchlist.")
    return DataSyncRunOut(
        id=run.id,
        status=run.status,
        requested=run.symbols_requested,
        synced=run.symbols_synced,
        failed=run.symbols_failed,
        candles_upserted=run.candles_upserted,
        timeframe=run.timeframe,
        failures=[
            ErrorBody(
                code=item["code"],
                message=item["message"],
                details={"symbol": item["symbol"]},
            )
            for item in run.failures
        ],
        error_summary=run.error_summary,
        created_at=run.created_at,
        started_at=run.started_at,
        completed_at=run.completed_at,
        rate_limited_until=run.rate_limited_until,
    )


@router.get("/sync/{sync_id}", response_model=DataSyncRunOut, summary="Read a data sync job")
def get_sync(sync_id: UUID, session: SessionDep) -> DataSyncRunOut:
    run = SyncRunRepo(session).get(sync_id)
    if run is None:
        raise NotFoundError(f"Data sync {sync_id} does not exist.")
    return DataSyncRunOut(
        id=run.id,
        status=run.status,
        requested=run.symbols_requested,
        synced=run.symbols_synced,
        failed=run.symbols_failed,
        candles_upserted=run.candles_upserted,
        timeframe=run.timeframe,
        failures=[
            ErrorBody(
                code=item["code"],
                message=item["message"],
                details={"symbol": item["symbol"]},
            )
            for item in run.failures
        ],
        error_summary=run.error_summary,
        created_at=run.created_at,
        started_at=run.started_at,
        completed_at=run.completed_at,
        rate_limited_until=run.rate_limited_until,
    )


@router.delete("/sync/{sync_id}", response_model=DataSyncRunOut, summary="Stop a data sync")
def cancel_sync(sync_id: UUID, session: SessionDep) -> DataSyncRunOut:
    run = SyncRunRepo(session).cancel(sync_id)
    request_sync_stop(sync_id)
    return DataSyncRunOut(
        id=run.id,
        status=run.status,
        requested=run.symbols_requested,
        synced=run.symbols_synced,
        failed=run.symbols_failed,
        candles_upserted=run.candles_upserted,
        timeframe=run.timeframe,
        failures=[],
        error_summary=run.error_summary,
        created_at=run.created_at,
        started_at=run.started_at,
        completed_at=run.completed_at,
        rate_limited_until=run.rate_limited_until,
    )


@router.get("/status", response_model=DataStatusResponse, summary="Data freshness")
def status(
    session: SessionDep,
    settings: SettingsDep,
    watchlist_id: int | None = Query(default=None, alias="watchlistId"),
    timeframe: Literal["day", "week"] = Query(default="day"),
) -> DataStatusResponse:
    """Report how current the stored data is, and which session it covers."""
    benchmark_key = resolved_benchmark_key(session, settings)
    entries, _missing = resolve_universe_entries(session, watchlist_id=watchlist_id)
    keys = [key for key, _symbol in entries]
    if benchmark_key and benchmark_key not in keys:
        keys.append(benchmark_key)

    latest_completed = None
    benchmark_latest = None
    if benchmark_key:
        window = completed_session_window(
            session, benchmark_key, count=1, settings=settings, timeframe=timeframe
        )
        latest_completed = window[0] if window else None
        benchmark_latest = CandleRepo(session, timeframe).latest_session(benchmark_key)

    current_incomplete = bool(benchmark_latest is not None and benchmark_latest != latest_completed)

    return DataStatusResponse(
        timeframe=timeframe,
        provider=ProviderName.UPSTOX.value,
        instruments_refreshed_at=instruments_refreshed_at(session),
        instruments_stale=instruments_stale(session, latest_completed_session=latest_completed),
        benchmark_instrument_key=benchmark_key,
        benchmark_latest_session=benchmark_latest,
        latest_completed_session=latest_completed,
        current_session_incomplete=current_incomplete,
        market_close_finalization=settings.market_close_finalization_hhmm,
        timezone="Asia/Kolkata",
        instruments=_statuses(session, keys, latest_completed, timeframe),
    )
