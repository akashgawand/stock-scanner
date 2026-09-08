"""Scan routes: run one, read one, upload a CSV to scan instead.

Two things here are load-bearing.

**200 vs 202.** A small universe is scanned inline and answered with the
finished ``ScanOut``. Anything over
:data:`~app.services.scan_service.LARGE_UNIVERSE_THRESHOLD` symbols is answered
``202`` with a ``pollUrl``, because fetching and evaluating hundreds of symbols
takes longer than any browser (or proxy) will hold a connection open. The
background job opens its own session and always drives the run to a terminal
state.

**Route order.** ``/scans/latest`` is declared *before* ``/scans/{scan_id}``.
Declared the other way round, ``latest`` would be swallowed by the path
parameter and answered with a validation error about a malformed UUID.

The CSV upload is read in bounded chunks and rejected the moment it crosses
``CSV_MAX_BYTES`` - an unbounded ``await file.read()`` would let one request
decide how much memory this process uses. The filename is sanitised and used
only in messages; it never becomes a path.
"""

from __future__ import annotations

import logging
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Query, Response, UploadFile
from fastapi import status as http_status

from app.api.deps import ProviderFactoryDep, SessionDep, SettingsDep
from app.api.rate_limit import csv_rate_limit, scan_rate_limit
from app.api.v1.schemas import (
    ScanAcceptedResponse,
    ScanCreateRequest,
    ScanListItem,
    ScanListResponse,
    ScanOut,
)
from app.core.errors import ErrorCode, NotFoundError, ValidationError
from app.data_providers.csv_provider import sanitize_filename
from app.db.repositories import ScanRepo, WatchlistRepo
from app.scans.strategies import get_strategy
from app.services.scan_service import (
    LARGE_UNIVERSE_THRESHOLD,
    ScanOverrides,
    ScanRequest,
    build_scan_out,
    execute_scan,
    plan_scan,
    run_csv_scan,
    run_scan_job_in_thread,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/scans", tags=["scans"])

#: Bytes pulled from the upload stream at a time.
UPLOAD_CHUNK = 1024 * 1024

#: Newest runs returned by ``GET /scans``.
DEFAULT_HISTORY_LIMIT = 50


def _overrides(payload: ScanCreateRequest) -> ScanOverrides:
    return ScanOverrides(
        lookback_sessions=payload.lookback_sessions,
        comparison_bars=payload.comparison_bars,
        bb_period=payload.bb_period,
        bb_std_dev=payload.bb_std_dev,
        minimum_fast_lanes=payload.minimum_fast_lanes,
        fast_ema=payload.fast_ema,
        slow_ema=payload.slow_ema,
        cross_direction=payload.cross_direction,
        rally_minimum_score=payload.rally_minimum_score,
        rally_stage=payload.rally_stage,
    )


@router.post(
    "",
    response_model=None,
    dependencies=[Depends(scan_rate_limit)],
    summary="Run a scan (200 inline, or 202 with a poll URL)",
    responses={
        200: {"model": ScanOut, "description": "The finished scan."},
        202: {"model": ScanAcceptedResponse, "description": "Accepted; poll for the result."},
    },
)
async def create_scan(
    payload: ScanCreateRequest,
    session: SessionDep,
    settings: SettingsDep,
    provider_factory: ProviderFactoryDep,
    background_tasks: BackgroundTasks,
    response: Response,
) -> ScanOut | ScanAcceptedResponse:
    """Start a scan, inline for a small universe and backgrounded for a large one."""
    request = ScanRequest(
        watchlist_id=payload.watchlist_id,
        instrument_keys=tuple(payload.instrument_keys),
        sync=payload.sync,
        strategy_id=payload.strategy_id,
        overrides=_overrides(payload),
        timeframe=payload.timeframe,
    )
    run, requested = plan_scan(session, request, settings=settings)

    if requested > LARGE_UNIVERSE_THRESHOLD:
        # Commit the PENDING row now: the background job runs in its own
        # session and must be able to see the run it is asked to execute.
        session.commit()
        background_tasks.add_task(
            run_scan_job_in_thread, run.id, request, provider_factory=provider_factory
        )
        response.status_code = http_status.HTTP_202_ACCEPTED
        logger.info("Scan %s accepted for background execution (%d symbols)", run.id, requested)
        return ScanAcceptedResponse(
            id=run.id,
            status=str(run.status),
            poll_url=f"{settings.api_prefix}/scans/{run.id}",
        )

    return await execute_scan(
        session, run.id, request, provider_factory=provider_factory, settings=settings
    )


@router.get("", response_model=ScanListResponse, summary="Scan history")
def list_scans(
    session: SessionDep,
    limit: int = Query(default=DEFAULT_HISTORY_LIMIT, ge=1, le=200),
    watchlist_id: int | None = Query(default=None, alias="watchlistId"),
) -> ScanListResponse:
    """Newest runs first, with their summary counts."""
    runs = ScanRepo(session).list_runs(limit=limit, watchlist_id=watchlist_id)
    repo = WatchlistRepo(session)
    names: dict[int, str] = {}
    items: list[ScanListItem] = []
    for run in runs:
        name: str | None = None
        if run.watchlist_id is not None:
            if run.watchlist_id not in names:
                watchlist = repo.get(run.watchlist_id)
                if watchlist is not None:
                    names[run.watchlist_id] = watchlist.name
            name = names.get(run.watchlist_id)
        items.append(
            ScanListItem(
                id=run.id,
                status=run.status,
                source=run.source,
                started_at=run.started_at,
                completed_at=run.completed_at,
                as_of_session=run.as_of_session,
                symbols_requested=run.symbols_requested,
                symbols_scanned=run.symbols_scanned,
                symbols_matched=run.symbols_matched,
                watchlist_id=run.watchlist_id,
                watchlist_name=name,
                strategy_id=run.strategy_id,
                strategy_name=get_strategy(run.strategy_id).name,
            )
        )
    return ScanListResponse(scans=items)


# Declared before ``/{scan_id}`` on purpose - see the module docstring.
@router.get("/latest", response_model=ScanOut, summary="The most recent scan")
def latest_scan(
    session: SessionDep,
    settings: SettingsDep,
    watchlist_id: int | None = Query(default=None, alias="watchlistId"),
) -> ScanOut:
    run = ScanRepo(session).latest_run(watchlist_id=watchlist_id)
    if run is None:
        raise NotFoundError("No scan has been run yet.")
    return build_scan_out(session, run.id, settings=settings)


@router.post(
    "/csv",
    response_model=ScanOut,
    dependencies=[Depends(csv_rate_limit)],
    summary="Scan an uploaded CSV instead of Upstox data",
)
async def create_csv_scan(
    session: SessionDep,
    settings: SettingsDep,
    file: UploadFile = File(..., description="date,symbol,open,high,low,close,volume"),
    benchmark_symbol: str = Form(..., alias="benchmarkSymbol"),
    strategy_id: str = Form(default="purple_setup", alias="strategyId"),
    lookback_sessions: int | None = Form(default=None, alias="lookbackSessions", ge=1, le=30),
    comparison_bars: int | None = Form(default=None, alias="comparisonBars", ge=2, le=2000),
    bb_period: int | None = Form(default=None, alias="bbPeriod", ge=2, le=500),
    bb_std_dev: float | None = Form(default=None, alias="bbStdDev", gt=0, le=10),
    minimum_fast_lanes: int | None = Form(default=None, alias="minimumFastLanes", ge=1, le=3),
    fast_ema: int | None = Form(default=None, alias="fastEma", ge=2, le=999),
    slow_ema: int | None = Form(default=None, alias="slowEma", ge=3, le=1000),
    cross_direction: str | None = Form(default=None, alias="crossDirection"),
    rally_minimum_score: int | None = Form(default=None, alias="rallyMinimumScore", ge=0, le=100),
    rally_stage: str | None = Form(default=None, alias="rallyStage"),
    timeframe: str | None = Form(default=None, alias="timeframe"),
) -> ScanOut:
    """Parse an uploaded CSV and run the identical engine over it."""
    payload = await _read_upload(file, settings.csv_max_bytes)
    return run_csv_scan(
        session,
        payload,
        sanitize_filename(file.filename or "upload.csv"),
        benchmark_symbol,
        ScanOverrides(
            lookback_sessions=lookback_sessions,
            comparison_bars=comparison_bars,
            bb_period=bb_period,
            bb_std_dev=bb_std_dev,
            minimum_fast_lanes=minimum_fast_lanes,
            fast_ema=fast_ema,
            slow_ema=slow_ema,
            cross_direction=cross_direction,
            rally_minimum_score=rally_minimum_score,
            rally_stage=rally_stage,
        ),
        strategy_id=strategy_id,
        timeframe=timeframe,
        settings=settings,
    )


@router.get("/{scan_id}", response_model=ScanOut, summary="Read one scan")
def get_scan(scan_id: UUID, session: SessionDep, settings: SettingsDep) -> ScanOut:
    run = ScanRepo(session).get_run(scan_id)
    if run is None:
        raise NotFoundError(f"Scan {scan_id} does not exist.", details={"scanId": str(scan_id)})
    return build_scan_out(session, run.id, settings=settings)


async def _read_upload(file: UploadFile, max_bytes: int) -> bytes:
    """Read an upload in bounded chunks, refusing anything over the cap.

    The size limit is enforced *while* reading rather than afterwards, so a
    hostile 2 GB upload is rejected after one megabyte instead of after it has
    been buffered.
    """
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(UPLOAD_CHUNK)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise ValidationError(
                f"The uploaded file is larger than the {max_bytes:,} byte limit.",
                code=ErrorCode.CSV_TOO_LARGE,
                status_code=413,
                details={"maxBytes": max_bytes},
            )
        chunks.append(chunk)
    await file.close()
    if total == 0:
        raise ValidationError("The uploaded CSV is empty.", code=ErrorCode.CSV_INVALID)
    return b"".join(chunks)
