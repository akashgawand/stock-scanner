"""Candle synchronisation: fetch from the provider, upsert into PostgreSQL.

Four rules shape this module.

**Incremental by default.** An ordinary sync fetches only dates after each
instrument's newest stored candle. Candle history is global, so overlapping
watchlists reuse the same rows without making duplicate provider calls. A
six-year backfill happens only on ``full=True`` or when an instrument has no
stored data at all.

**The benchmark is always in the set.** Nifty 50 supplies the alpha comparison
*and* the market calendar, so syncing a watchlist without it would leave the
scanner unable to tell which sessions are complete.

**One symbol's bad day is not the run's bad day.** Every per-symbol failure is
captured as a :class:`SyncFailure` and reported; the other symbols still sync.
A failure is never swallowed - it comes back in :attr:`SyncOutcome.failures`
and becomes a scan diagnostic.

**Network work is concurrent or provider-batched; database work is not.**
Historical calls run under an :class:`asyncio.Semaphore` bounded by
``PROVIDER_MAX_CONCURRENCY``. Finalized daily increments may use a provider's
native multi-instrument endpoint. The SQLAlchemy ``Session`` is *not* task-safe,
so fetched rows are bulk-upserted sequentially on the one session.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from threading import Event, Lock
from typing import Literal, cast
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import IST, Settings, get_settings
from app.core.errors import AppError, ConflictError, ErrorCode
from app.data_providers.base import DailyCandleRequest, MarketDataProvider, NormalizedCandle
from app.data_providers.upstox import UpstoxProvider
from app.db.repositories import CandleRepo, InstrumentRepo, NormalizedCandleLike, SyncRunRepo
from app.db.session import session_scope
from app.scans.calendar import (
    candle_finalization,
    latest_completed_sessions,
    latest_completed_weekly_sessions,
    parse_finalization,
)
from app.services.instrument_service import require_benchmark_key

__all__ = [
    "SyncFailure",
    "SyncOutcome",
    "benchmark_sessions",
    "build_upstox_provider",
    "completed_session_window",
    "request_sync_stop",
    "run_sync_job",
    "run_sync_job_in_thread",
    "sync_instruments",
]

logger = logging.getLogger(__name__)

#: Rows handed to one ``upsert_many`` call. The repository chunks again for the
#: dialect's bind-parameter ceiling; this only bounds peak memory.
UPSERT_BATCH = 2000

_SYNC_CANCEL_EVENTS: dict[UUID, Event] = {}
_SYNC_CANCEL_LOCK = Lock()


def request_sync_stop(sync_id: UUID) -> None:
    """Interrupt queued provider requests for a live in-process sync."""
    with _SYNC_CANCEL_LOCK:
        event = _SYNC_CANCEL_EVENTS.get(sync_id)
    if event is not None:
        event.set()


def _register_sync_stop(sync_id: UUID) -> Event:
    event = Event()
    with _SYNC_CANCEL_LOCK:
        _SYNC_CANCEL_EVENTS[sync_id] = event
    return event


def _unregister_sync_stop(sync_id: UUID) -> None:
    with _SYNC_CANCEL_LOCK:
        _SYNC_CANCEL_EVENTS.pop(sync_id, None)


@dataclass(frozen=True, slots=True)
class SyncFailure:
    """One symbol that could not be refreshed, and why."""

    instrument_key: str
    symbol: str
    code: str
    message: str


@dataclass(frozen=True, slots=True)
class SyncOutcome:
    """What one sync run did."""

    requested: int
    synced: int
    failed: int
    candles_upserted: int
    benchmark_instrument_key: str
    instrument_keys: tuple[str, ...] = field(default_factory=tuple)
    benchmark_latest_session: date | None = None
    latest_completed_session: date | None = None
    failures: tuple[SyncFailure, ...] = field(default_factory=tuple)

    @property
    def failed_keys(self) -> frozenset[str]:
        return frozenset(failure.instrument_key for failure in self.failures)


def build_upstox_provider(
    session: Session,
    *,
    require_token: bool = True,
    settings: Settings | None = None,
) -> MarketDataProvider:
    """Build an Upstox provider from the stored access token.

    ``require_token=False`` is for the instrument master, which Upstox serves
    from a public URL and which must therefore work *before* the user has
    connected. Candle endpoints always need the token, and asking for one while
    disconnected raises ``UPSTOX_NOT_CONNECTED`` / ``UPSTOX_AUTH_EXPIRED``
    rather than an unexplained 401 from Upstox.
    """
    from app.auth.token_store import TokenStore  # local import: avoids an import cycle

    config = settings or get_settings()
    store = TokenStore(session)
    token = store.get_access_token() if require_token else store.try_get_access_token()
    return UpstoxProvider(access_token=token, settings=config)


def _now_ist(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now(IST)
    return now.replace(tzinfo=IST) if now.tzinfo is None else now.astimezone(IST)


def _backfill_start(to_date: date, years: int) -> date:
    """Start date for a full backfill, without tripping over 29 February."""
    try:
        return to_date.replace(year=to_date.year - max(1, years))
    except ValueError:  # 29 Feb in a non-leap target year
        return to_date.replace(year=to_date.year - max(1, years), day=28)


def _failure_from(exc: Exception, instrument_key: str, symbol: str) -> SyncFailure:
    """Turn any fetch failure into a reportable, secret-free record."""
    if isinstance(exc, AppError):
        return SyncFailure(
            instrument_key=instrument_key,
            symbol=symbol,
            code=str(exc.code),
            message=f"{symbol}: {exc.message}",
        )
    logger.exception("Unexpected failure fetching candles for %s", instrument_key)
    return SyncFailure(
        instrument_key=instrument_key,
        symbol=symbol,
        code=str(ErrorCode.PROVIDER_UNAVAILABLE),
        message=f"{symbol}: the market data provider could not be reached.",
    )


async def sync_instruments(
    session: Session,
    provider: MarketDataProvider,
    instrument_keys: Sequence[str],
    *,
    full: bool = False,
    now: datetime | None = None,
    settings: Settings | None = None,
    progress: Callable[[int, int, int], None] | None = None,
    timeframe: Literal["day", "week"] = "day",
) -> SyncOutcome:
    """Refresh one candle timeframe for ``instrument_keys`` plus the benchmark."""
    config = settings or get_settings()
    moment = _now_ist(now)
    to_date = moment.date()

    benchmark_key = require_benchmark_key(session, config)
    wanted = list(dict.fromkeys([benchmark_key, *(k for k in instrument_keys if k)]))

    instruments = {row.instrument_key: row for row in InstrumentRepo(session).get_many(wanted)}
    candle_repo = CandleRepo(session, timeframe)
    latest_stored = candle_repo.latest_snapshots(wanted)
    finalization = parse_finalization(config.market_close_finalization_hhmm)

    historical_plans: list[tuple[str, str, date, date]] = []
    incremental_plans: list[tuple[str, str, date, date]] = []
    failures: list[SyncFailure] = []
    cached = 0
    for key in wanted:
        instrument = instruments.get(key)
        if instrument is None:
            failures.append(
                SyncFailure(
                    instrument_key=key,
                    symbol=key,
                    code=str(ErrorCode.INSTRUMENT_NOT_FOUND),
                    message=f"{key} is not in the instrument master; refresh instruments.",
                )
            )
            continue
        snapshot = latest_stored.get(key)
        needs_history = full or snapshot is None
        if needs_history:
            from_date = _backfill_start(to_date, config.backfill_years)
        else:
            assert snapshot is not None
            stored, fetched_at = snapshot
            boundary = candle_finalization(stored, timeframe, finalization)
            # Daily snapshots fetched before completion must be corrected. Weekly
            # refreshes always overlap the most recent provider week.
            from_date = (
                stored
                if timeframe == "week" or fetched_at < boundary or moment < boundary
                else stored + timedelta(days=1)
            )
            if from_date > to_date:
                cached += 1
                continue
        plan = (key, instrument.symbol, from_date, to_date)
        (historical_plans if needs_history or timeframe == "week" else incremental_plans).append(
            plan
        )

    upserted = 0
    synced = cached
    batch_size = max(1, config.provider_max_concurrency)

    def store(
        fetched: Sequence[tuple[str, str, list[NormalizedCandle], SyncFailure | None]],
    ) -> None:
        nonlocal synced, upserted
        candles_to_store: list[NormalizedCandle] = []
        for key, symbol, candles, failure in fetched:
            if failure is not None:
                failures.append(failure)
                continue
            synced += 1
            candles_to_store.extend(candles)
            logger.info("Synced %d candles for %s (%s)", len(candles), symbol, key)
        for candle_start in range(0, len(candles_to_store), UPSERT_BATCH):
            batch = cast(
                "Sequence[NormalizedCandleLike]",
                candles_to_store[candle_start : candle_start + UPSERT_BATCH],
            )
            upserted += candle_repo.upsert_many(batch)

    def checkpoint() -> None:
        if progress is not None:
            progress(synced, len(failures), upserted)

    async def fetch_historical(plans: Sequence[tuple[str, str, date, date]]) -> None:
        for start in range(0, len(plans), batch_size):
            store(
                await _fetch_all(
                    provider,
                    plans[start : start + batch_size],
                    batch_size,
                    timeframe=timeframe,
                )
            )
            checkpoint()

    async def fetch_daily_snapshots(plans: Sequence[tuple[str, str, date, date]]) -> None:
        provider_batch = max(1, int(provider.daily_candle_batch_size))
        for start in range(0, len(plans), provider_batch):
            current = plans[start : start + provider_batch]
            fetched = await _fetch_daily_many(
                provider,
                current,
                batch_size,
            )
            missing_keys = {
                key
                for key, _symbol, candles, failure in fetched
                if provider_batch > 1 and failure is None and not candles
            }
            store([item for item in fetched if item[0] not in missing_keys])
            checkpoint()
            if missing_keys:
                await fetch_historical([plan for plan in current if plan[0] in missing_keys])

    today_finalized = moment >= candle_finalization(to_date, "day", finalization)
    if timeframe != "day" or full or not today_finalized:
        await fetch_historical([*historical_plans, *incremental_plans])
    else:
        benchmark_plan = next(
            (plan for plan in (*historical_plans, *incremental_plans) if plan[0] == benchmark_key),
            None,
        )
        if benchmark_plan is not None:
            benchmark_needs_history = benchmark_plan in historical_plans
            historical_plans = [plan for plan in historical_plans if plan[0] != benchmark_key]
            incremental_plans = [plan for plan in incremental_plans if plan[0] != benchmark_key]
            # The quote endpoint exposes only the current and previous daily
            # sessions. A benchmark gap spanning more than two calendar dates
            # must use history first so it can establish the complete calendar.
            if benchmark_needs_history or (benchmark_plan[3] - benchmark_plan[2]).days > 1:
                await fetch_historical([benchmark_plan])
            else:
                benchmark_fetch = await _fetch_daily_many(provider, [benchmark_plan], batch_size)
                # An empty quote cannot distinguish a market holiday from an
                # omitted index quote. Confirm it with the authoritative
                # historical endpoint before using the benchmark as calendar.
                if (
                    provider.daily_candle_batch_size > 1
                    and benchmark_fetch[0][3] is None
                    and not benchmark_fetch[0][2]
                ):
                    benchmark_fetch = await _fetch_all(
                        provider,
                        [benchmark_plan],
                        batch_size,
                        timeframe="day",
                    )
                store(benchmark_fetch)
                checkpoint()

        benchmark_failed = any(failure.instrument_key == benchmark_key for failure in failures)
        sessions = candle_repo.load_sessions(benchmark_key)
        completed_sessions = latest_completed_sessions(
            sessions,
            now_ist=moment,
            count=len(sessions),
            finalization=finalization,
        )
        completed_set = set(completed_sessions)
        snapshot_plans: list[tuple[str, str, date, date]] = []
        catchup_plans: list[tuple[str, str, date, date]] = []
        for plan in incremental_plans:
            expected = [day for day in completed_set if plan[2] <= day <= plan[3]]
            if benchmark_failed or len(expected) > 2:
                catchup_plans.append(plan)
            elif expected:
                snapshot_plans.append(plan)
            else:
                synced += 1
        checkpoint()
        await fetch_daily_snapshots(snapshot_plans)
        await fetch_historical([*historical_plans, *catchup_plans])
    session.flush()

    sessions = candle_repo.load_sessions(benchmark_key)
    completed = (
        latest_completed_weekly_sessions if timeframe == "week" else latest_completed_sessions
    )
    window = completed(
        sessions,
        now_ist=moment,
        count=1,
        finalization=parse_finalization(config.market_close_finalization_hhmm),
    )
    return SyncOutcome(
        requested=len(wanted),
        synced=synced,
        failed=len(failures),
        candles_upserted=upserted,
        benchmark_instrument_key=benchmark_key,
        instrument_keys=tuple(wanted),
        benchmark_latest_session=sessions[-1] if sessions else None,
        latest_completed_session=window[0] if window else None,
        failures=tuple(failures),
    )


async def _fetch_all(
    provider: MarketDataProvider,
    plans: Sequence[tuple[str, str, date, date]],
    max_concurrency: int,
    *,
    timeframe: Literal["day", "week"] = "day",
) -> list[tuple[str, str, list[NormalizedCandle], SyncFailure | None]]:
    """Fetch every plan concurrently, capturing failures per symbol."""
    if not plans:
        return []
    semaphore = asyncio.Semaphore(max(1, int(max_concurrency)))

    async def one(
        key: str, symbol: str, from_date: date, to_date: date
    ) -> tuple[str, str, list[NormalizedCandle], SyncFailure | None]:
        async with semaphore:
            try:
                fetch = (
                    provider.fetch_weekly_candles
                    if timeframe == "week"
                    else provider.fetch_daily_candles
                )
                candles = await fetch(key, symbol, from_date, to_date)
            except Exception as exc:  # captured, never fatal for the whole run
                return key, symbol, [], _failure_from(exc, key, symbol)
            return key, symbol, list(candles), None

    return list(await asyncio.gather(*(one(*plan) for plan in plans)))


async def _fetch_daily_many(
    provider: MarketDataProvider,
    plans: Sequence[tuple[str, str, date, date]],
    max_concurrency: int,
) -> list[tuple[str, str, list[NormalizedCandle], SyncFailure | None]]:
    """Use a provider's bulk daily path while keeping the sync result contract."""
    requests = [
        DailyCandleRequest(
            instrument_key=key,
            symbol=symbol,
            from_date=from_date,
            to_date=to_date,
        )
        for key, symbol, from_date, to_date in plans
    ]
    try:
        results = await provider.fetch_daily_candles_many(
            requests,
            max_concurrency=max_concurrency,
        )
    except Exception as exc:
        return [
            (key, symbol, [], _failure_from(exc, key, symbol))
            for key, symbol, _from_date, _to_date in plans
        ]
    return [
        (
            result.instrument_key,
            result.symbol,
            list(result.candles),
            _failure_from(result.error, result.instrument_key, result.symbol)
            if result.error is not None
            else None,
        )
        for result in results
    ]


async def run_sync_job(sync_id: UUID, *, provider_factory=None) -> None:
    """Run a queued sync in its own transaction after the HTTP response closes."""
    cancelled = _register_sync_stop(sync_id)
    try:
        with session_scope() as session:
            repo = SyncRunRepo(session)
            existing = repo.get(sync_id)
            if existing is None or existing.status == "CANCELLED":
                return
            run = repo.mark_running(sync_id)
            provider = (provider_factory or build_upstox_provider)(session)

            configure_cancel = getattr(provider, "set_cancel_event", None)
            if callable(configure_cancel):
                configure_cancel(cancelled)

            async def on_rate_limited(until: datetime) -> None:
                with session_scope() as callback_session:
                    SyncRunRepo(callback_session).rate_limited(sync_id, until)

            configure_rate_limit = getattr(provider, "set_rate_limit_handler", None)
            if callable(configure_rate_limit):
                configure_rate_limit(on_rate_limited)

            def checkpoint(synced: int, failed: int, candles: int) -> None:
                repo.progress(sync_id, synced=synced, failed=failed, candles=candles)
                session.commit()
                session.refresh(run)
                if cancelled.is_set() or run.status == "CANCELLED":
                    raise asyncio.CancelledError

            try:
                outcome = await sync_instruments(
                    session,
                    provider,
                    run.instrument_keys,
                    full=run.full,
                    progress=checkpoint,
                    timeframe=cast("Literal['day', 'week']", run.timeframe),
                )
            finally:
                await provider.aclose()
            session.refresh(run)
            if cancelled.is_set() or run.status == "CANCELLED":
                return
            repo.complete(
                sync_id,
                synced=outcome.synced,
                failed=outcome.failed,
                candles=outcome.candles_upserted,
                failures=[
                    {"code": failure.code, "message": failure.message, "symbol": failure.symbol}
                    for failure in outcome.failures
                ],
            )
    except asyncio.CancelledError:
        if cancelled.is_set():
            logger.info("Background sync %s stopped manually", sync_id)
            return
        raise
    except Exception:
        logger.exception("Background sync %s failed", sync_id)
        try:
            with session_scope() as session:
                failed_run = SyncRunRepo(session).get(sync_id)
                if failed_run is not None and failed_run.status in {"PENDING", "RUNNING"}:
                    SyncRunRepo(session).fail(sync_id, "The data sync stopped unexpectedly.")
        except Exception:
            logger.exception("Could not mark background sync %s as failed", sync_id)
    finally:
        _unregister_sync_stop(sync_id)


def run_sync_job_in_thread(sync_id: UUID, *, provider_factory=None) -> None:
    """Run one long-lived sync away from FastAPI's request event loop."""
    asyncio.run(run_sync_job(sync_id, provider_factory=provider_factory))


def benchmark_sessions(
    session: Session, benchmark_key: str, timeframe: Literal["day", "week"] = "day"
) -> list[date]:
    """Every stored benchmark session date, ascending - the market calendar."""
    return CandleRepo(session, timeframe).load_sessions(benchmark_key)


def completed_session_window(
    session: Session,
    benchmark_key: str,
    *,
    count: int,
    now: datetime | None = None,
    settings: Settings | None = None,
    timeframe: Literal["day", "week"] = "day",
) -> tuple[date, ...]:
    """The newest ``count`` completed benchmark sessions, newest first.

    "Completed" is decided in IST against ``MARKET_CLOSE_FINALIZATION_HHMM``, so
    an in-progress session is never scanned, and the server's own calendar is
    never trusted to know whether the exchange was open.
    """
    config = settings or get_settings()
    sessions = CandleRepo(session, timeframe).load_sessions(
        benchmark_key,
        completed_at=_now_ist(now),
        finalization=parse_finalization(config.market_close_finalization_hhmm),
    )
    if timeframe == "week":
        return latest_completed_weekly_sessions(
            sessions,
            now_ist=_now_ist(now),
            count=count,
            finalization=parse_finalization(config.market_close_finalization_hhmm),
        )
    return latest_completed_sessions(
        sessions,
        now_ist=_now_ist(now),
        count=count,
        finalization=parse_finalization(config.market_close_finalization_hhmm),
    )


def require_idle_sync(session: Session, timeframes: Sequence[str]) -> None:
    active = SyncRunRepo(session).current_timeframes(timeframes)
    if active is not None:
        raise ConflictError(
            "Candle sync is still running. Wait for it to finish before scanning or analysing.",
            code=ErrorCode.DATA_NOT_READY,
            details={"syncId": str(active.id), "timeframe": active.timeframe},
        )


def require_current_benchmark(
    session: Session,
    benchmark_key: str,
    timeframe: Literal["day", "week"],
    settings: Settings,
    now: datetime | None = None,
) -> None:
    """Detect a stale calendar anchor using newer finalized stored market candles.

    This cannot certify freshness when *all* cached instruments are stale. Their
    explicit as-of dates remain authoritative; a sync is needed to refresh them.
    """
    moment = _now_ist(now)
    finalization = parse_finalization(settings.market_close_finalization_hhmm)
    repo = CandleRepo(session, timeframe)
    observed = repo.latest_finalized_session(moment, finalization)
    benchmark = repo.load_sessions(benchmark_key, completed_at=moment, finalization=finalization)
    if observed is not None and benchmark and benchmark[-1] < observed:
        raise AppError(
            "The benchmark is behind finalized market data. Sync it before scanning or analysing.",
            code=ErrorCode.DATA_NOT_READY,
            details={
                "timeframe": timeframe,
                "expectedSession": observed.isoformat(),
                "benchmarkSession": benchmark[-1].isoformat() if benchmark else None,
            },
        )
