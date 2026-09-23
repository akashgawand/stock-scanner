"""Scan orchestration: universe -> data -> engine -> stored verdicts.

This module is the only place that knows how a scan is *run*. The decision
itself belongs to :mod:`app.scans.engine`, which is pure; everything here is
plumbing around it - and there is exactly **one** calculation path, so an
Upstox scan and a CSV scan cannot drift apart.

Points worth knowing before changing anything:

* **Full history, never truncated.** The TradingView EMA recurrence is seeded
  once at the start of a series and then propagates forever, so feeding the
  engine "the last 900 bars" silently produces different EMA 200 / EMA 800
  values than feeding it everything. Every instrument's complete stored history
  is loaded. The memory saved by truncating is not worth a wrong answer.
* **The window comes from the benchmark.** Nifty 50's stored session dates are
  the market calendar, and only *completed* sessions are scanned - see
  :mod:`app.scans.calendar`.
* **One active scan per watchlist.** ``ScanRepo.has_active_run`` is consulted
  before a run is created and takes a row lock on PostgreSQL, so two clicks a
  millisecond apart produce one scan and one ``409 SCAN_ALREADY_RUNNING``.
* **Nothing is reported as a success unless it was one.** A symbol that failed
  to sync, or has no usable history, keeps the run out of ``COMPLETED``: the
  status becomes ``PARTIAL``, or ``FAILED`` when nothing could be evaluated.
* **Every verdict is persisted with its arithmetic.** ``calculation_payload``
  carries each evaluated session, every lane's distance/basis/bands, both
  returns and the anchor date - never just a boolean - so a match can be
  audited months later without re-running anything.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from sqlalchemy.orm import Session

from app.api.v1.schemas import (
    AmcSetupOut,
    BreakoutSetupOut,
    DiagnosticOut,
    EmaClusterCrossSetupOut,
    EmaCrossoverSetupOut,
    EmaPullbackSetupOut,
    FundamentalEvidenceOut,
    FundamentalGrowthSetupOut,
    GapUpMomentumSetupOut,
    GoldenCrossSetupOut,
    LaneOut,
    MatchOut,
    MomentumLeaderSetupOut,
    RallySetupOut,
    RelativeStrengthBreakoutSetupOut,
    ScanOut,
    ScanSettingsOut,
    ScanSummary,
    SetupOut,
    SwingConfluenceSetupOut,
    TrendlineTouchOut,
    WeeklyTrendlineBreakoutSetupOut,
)
from app.core.config import IST, ScannerSettings, Settings, get_settings
from app.core.errors import (
    AppError,
    ConflictError,
    ErrorCode,
    ProviderError,
    ValidationError,
    diagnostic_message,
)
from app.data_providers.base import (
    CompanyIncome,
    FundamentalHistoryPoint,
    KeyRatio,
    MarketDataProvider,
    ProviderName,
)
from app.data_providers.csv_provider import csv_instrument_key, parse_candles_csv
from app.data_providers.instruments import normalize_symbol
from app.db.models import FundamentalSnapshot, ScanRun, ScanStatus
from app.db.repositories import (
    CandleRepo,
    FundamentalSnapshotRepo,
    InstrumentRepo,
    ScanRepo,
    ScanResultInput,
    WatchlistRepo,
)
from app.db.session import session_scope
from app.scans import amc, fundamental_growth
from app.scans.calendar import (
    latest_completed_sessions,
    latest_completed_weekly_sessions,
    parse_finalization,
)
from app.scans.fundamentals import (
    FundamentalsUnavailable,
    evaluate_law,
    evaluate_minervini,
)
from app.scans.strategies import StrategyDefinition, get_strategy, resolve_timeframe
from app.scans.types import Candle, StrategyId, SymbolScanResult
from app.services.instrument_service import require_benchmark_key, resolve_universe_entries
from app.services.sync_service import (
    SyncFailure,
    build_upstox_provider,
    completed_session_window,
    require_current_benchmark,
    require_idle_sync,
    sync_instruments,
)

__all__ = [
    "LARGE_UNIVERSE_THRESHOLD",
    "ProviderFactory",
    "ScanOverrides",
    "ScanRequest",
    "build_scan_out",
    "execute_scan",
    "plan_scan",
    "reap_stale_runs",
    "run_csv_scan",
    "run_scan",
    "run_scan_job",
    "run_scan_job_in_thread",
]

logger = logging.getLogger(__name__)

#: Universes larger than this are run in the background and polled, because a
#: browser (and every proxy between it and here) will time out long before a
#: few hundred symbols have been fetched and evaluated.
LARGE_UNIVERSE_THRESHOLD = 25

#: Symbols evaluated between liveness stamps during a long run.
HEARTBEAT_EVERY = 25

#: Builds a provider for one unit of work. The seam exists so a test can inject
#: a fake provider without patching the module.
ProviderFactory = Callable[..., MarketDataProvider]

#: Diagnostics that mean "the engine reached a verdict on the merits".
#: Everything else means the symbol could not be evaluated at all.
_EVALUATED_CODES: frozenset[str | None] = frozenset({None, str(ErrorCode.NO_MATCH)})


def _was_evaluated(code: str | None) -> bool:
    return code in _EVALUATED_CODES


# --------------------------------------------------------------------------- #
# request shapes
# --------------------------------------------------------------------------- #
@dataclass(frozen=True, slots=True)
class ScanOverrides:
    """Per-request strategy overrides. ``None`` means "use the default"."""

    lookback_sessions: int | None = None
    comparison_bars: int | None = None
    bb_period: int | None = None
    bb_std_dev: float | None = None
    minimum_fast_lanes: int | None = None
    fast_ema: int | None = None
    slow_ema: int | None = None
    cross_direction: str | None = None
    rally_minimum_score: int | None = None
    rally_stage: str | None = None

    def apply(self, base: ScannerSettings) -> ScannerSettings:
        """Return ``base`` with the supplied overrides applied."""
        update: dict[str, Any] = {}
        if self.lookback_sessions is not None:
            update["lookback_sessions"] = int(self.lookback_sessions)
        if self.comparison_bars is not None:
            update["comparison_bars"] = int(self.comparison_bars)
        if self.bb_period is not None:
            update["bb_period"] = int(self.bb_period)
        if self.bb_std_dev is not None:
            update["bb_stddev"] = float(self.bb_std_dev)
        if self.minimum_fast_lanes is not None:
            update["minimum_fast_lanes"] = int(self.minimum_fast_lanes)
        if self.fast_ema is not None:
            update["golden_cross_fast_ema"] = int(self.fast_ema)
        if self.slow_ema is not None:
            update["golden_cross_slow_ema"] = int(self.slow_ema)
        if self.cross_direction is not None:
            if self.cross_direction not in ("above", "below"):
                raise ValidationError(
                    "Cross direction must be 'above' or 'below'.",
                    details={"crossDirection": self.cross_direction},
                )
            update["ema_crossover_direction"] = self.cross_direction
        if self.rally_minimum_score is not None:
            update["rally_minimum_score"] = int(self.rally_minimum_score)
        if self.rally_stage is not None:
            if self.rally_stage not in ("any", "early", "confirmed"):
                raise ValidationError(
                    "Rally stage must be 'any', 'early' or 'confirmed'.",
                    details={"rallyStage": self.rally_stage},
                )
            update["rally_stage"] = self.rally_stage
        fast_ema = int(update.get("golden_cross_fast_ema", base.golden_cross_fast_ema))
        slow_ema = int(update.get("golden_cross_slow_ema", base.golden_cross_slow_ema))
        if fast_ema >= slow_ema:
            raise ValidationError(
                "The fast average length must be lower than the slow average length.",
                details={"fastEma": fast_ema, "slowEma": slow_ema},
            )
        return type(base).model_validate({**base.model_dump(), **update}) if update else base


@dataclass(frozen=True, slots=True)
class ScanRequest:
    """Everything a scan needs, in a form that survives into a background job."""

    watchlist_id: int | None = None
    instrument_keys: tuple[str, ...] = field(default_factory=tuple)
    sync: bool = True
    strategy_id: str = str(StrategyId.PURPLE_SETUP)
    overrides: ScanOverrides = field(default_factory=ScanOverrides)
    #: ``None`` means "whatever the strategy is defined on".
    timeframe: str | None = None


# --------------------------------------------------------------------------- #
# lifecycle
# --------------------------------------------------------------------------- #
def reap_stale_runs(session: Session, older_than_minutes: int) -> int:
    """Fail runs whose heartbeat stopped, so they stop blocking new scans."""
    reaped = ScanRepo(session).reap_stale_runs(older_than_minutes)
    if reaped:
        logger.warning("Reaped %d abandoned scan run(s)", reaped)
    return reaped


def _scanner_for(run: ScanRun, base: ScannerSettings) -> ScannerSettings:
    """Rebuild the strategy parameters a run was created with.

    The run row - not the current configuration - is the authority, so a scan
    re-read after someone changed a setting still reports what it actually did.
    """
    strategy_config = dict(run.strategy_config or {})
    return type(base).model_validate(
        {
            **base.model_dump(),
            "lookback_sessions": int(run.lookback_sessions),
            "comparison_bars": int(run.comparison_bars),
            "bb_period": int(run.bb_period),
            "bb_stddev": float(run.bb_stddev),
            "minimum_fast_lanes": int(run.minimum_fast_lanes),
            "golden_cross_fast_ema": int(
                strategy_config.get("fastEma", base.golden_cross_fast_ema)
            ),
            "golden_cross_slow_ema": int(
                strategy_config.get("slowEma", base.golden_cross_slow_ema)
            ),
            "ema_crossover_direction": str(
                strategy_config.get("crossDirection", base.ema_crossover_direction)
            ),
            "rally_minimum_score": int(
                strategy_config.get("minimumScore", base.rally_minimum_score)
            ),
            "rally_stage": str(strategy_config.get("stage", base.rally_stage)),
        }
    )


def _run_timeframe(run: ScanRun, strategy: StrategyDefinition) -> Literal["day", "week"]:
    """The timeframe this run was created with.

    Read from the stored ``strategy_config`` rather than recomputed, so a scan
    keeps reporting the candles it actually evaluated.
    """
    return resolve_timeframe(strategy, (run.strategy_config or {}).get("timeframe"))


def _strategy_config(
    strategy: StrategyDefinition,
    scanner: ScannerSettings,
    *,
    timeframe: str | None = None,
) -> dict[str, Any]:
    """The parameters this run is pinned to, stored on the run row.

    Anything a later read of the scan must reproduce belongs here - the run
    row, not the current configuration, is what ``build_scan_out`` trusts.
    """
    config = dict(strategy.config)
    if strategy.id is StrategyId.EMA_GOLDEN_CROSS:
        config.update(
            fastEma=scanner.golden_cross_fast_ema,
            slowEma=scanner.golden_cross_slow_ema,
        )
    elif strategy.id is StrategyId.EMA_CROSSOVER:
        config.update(
            fastEma=scanner.crossover_fast_length,
            slowEma=scanner.crossover_slow_length,
            crossDirection=scanner.ema_crossover_direction,
            timeframe=resolve_timeframe(strategy, timeframe),
        )
    elif strategy.id is StrategyId.WEEKLY_RALLY_SETUP:
        config.update(minimumScore=scanner.rally_minimum_score, stage=scanner.rally_stage)
    return config


def plan_scan(
    session: Session,
    request: ScanRequest,
    *,
    settings: Settings | None = None,
) -> tuple[ScanRun, int]:
    """Resolve the universe, take the per-watchlist lock and create the run.

    Returns the ``PENDING`` run and the number of symbols requested. Raises
    ``409 SCAN_ALREADY_RUNNING`` when this watchlist already owns an active run;
    on PostgreSQL the check holds a row lock until this transaction commits, so
    two concurrent requests cannot both pass it.
    """
    config = settings or get_settings()
    entries, missing = resolve_universe_entries(
        session, watchlist_id=request.watchlist_id, instrument_keys=request.instrument_keys
    )
    requested = len(entries) + len(missing)
    if requested == 0:
        raise ValidationError(
            "The scan has no symbols. Add instruments to the watchlist, or send "
            "instrumentKeys, before scanning.",
            details={"watchlistId": request.watchlist_id},
        )

    repo = ScanRepo(session)
    active = repo.has_active_run(request.watchlist_id)
    if active is not None:
        raise ConflictError(
            diagnostic_message(ErrorCode.SCAN_ALREADY_RUNNING),
            code=ErrorCode.SCAN_ALREADY_RUNNING,
            details={"scanId": str(active.id), "watchlistId": request.watchlist_id},
        )

    strategy = get_strategy(request.strategy_id)
    # Rejected here rather than inside the background job: an impossible
    # timeframe should fail the request, not a run the caller has to poll.
    resolve_timeframe(strategy, request.timeframe)
    scanner = request.overrides.apply(config.scanner)
    if strategy.lookback_sessions is not None and not (
        strategy.id is StrategyId.RELATIVE_STRENGTH_BREAKOUT
        and request.overrides.lookback_sessions is not None
    ):
        scanner = scanner.model_copy(update={"lookback_sessions": strategy.lookback_sessions})
    run = repo.create_run(
        source=ProviderName.UPSTOX.value,
        watchlist_id=request.watchlist_id,
        strategy_id=str(strategy.id),
        strategy_config=_strategy_config(strategy, scanner, timeframe=request.timeframe),
        settings_snapshot={
            "lookback_sessions": scanner.lookback_sessions,
            "comparison_bars": scanner.comparison_bars,
            "bb_period": scanner.bb_period,
            "bb_stddev": scanner.bb_stddev,
            "minimum_fast_lanes": scanner.minimum_fast_lanes,
            "symbols_requested": requested,
        },
    )
    logger.info(
        "Created scan %s for watchlist=%s over %d symbol(s)",
        run.id,
        request.watchlist_id,
        requested,
    )
    return run, requested


# --------------------------------------------------------------------------- #
# execution
# --------------------------------------------------------------------------- #
async def execute_scan(
    session: Session,
    scan_id: UUID,
    request: ScanRequest,
    *,
    provider_factory: ProviderFactory | None = None,
    now: datetime | None = None,
    settings: Settings | None = None,
) -> ScanOut:
    """Run an already-created scan to completion and return its result."""
    config = settings or get_settings()
    repo = ScanRepo(session)
    run = repo.get_run(scan_id)
    if run is None:  # pragma: no cover - callers always pass a run they created
        raise ValidationError(f"Scan {scan_id} does not exist.", code=ErrorCode.NOT_FOUND)

    try:
        return await _execute(
            session, run, request, provider_factory=provider_factory, now=now, settings=config
        )
    except AppError as exc:
        _fail_quietly(session, scan_id, exc.message)
        raise
    except Exception:
        _fail_quietly(session, scan_id, "The scan stopped with an unexpected internal error.")
        raise


def _fail_quietly(session: Session, scan_id: UUID, summary: str) -> None:
    """Mark a run FAILED, never masking the original exception with a new one."""
    try:
        ScanRepo(session).fail_run(scan_id, summary)
        session.commit()
    except Exception:  # pragma: no cover - the original error matters more
        logger.exception("Could not mark scan %s as failed", scan_id)


async def _execute(
    session: Session,
    run: ScanRun,
    request: ScanRequest,
    *,
    provider_factory: ProviderFactory | None,
    now: datetime | None,
    settings: Settings,
) -> ScanOut:
    repo = ScanRepo(session)
    scanner = _scanner_for(run, settings.scanner)
    strategy = get_strategy(run.strategy_id)
    timeframe = _run_timeframe(run, strategy)
    repo.mark_running(run.id)

    entries, missing = resolve_universe_entries(
        session, watchlist_id=request.watchlist_id, instrument_keys=request.instrument_keys
    )
    requested = len(entries) + len(missing)

    require_idle_sync(
        session,
        [timeframe, *([strategy.secondary_timeframe] if strategy.secondary_timeframe else [])],
    )
    sync_failures: list[SyncFailure] = []
    if request.sync:
        for sync_timeframe in (timeframe, strategy.secondary_timeframe):
            if sync_timeframe is None:
                continue
            sync_failures.extend(
                await _sync_universe(
                    session,
                    [key for key, _symbol in entries],
                    provider_factory=provider_factory,
                    now=now,
                    settings=settings,
                    timeframe=sync_timeframe,
                )
            )
        repo.heartbeat(run.id)

    benchmark_key = require_benchmark_key(session, settings)
    moment = now or datetime.now(IST)
    moment = moment.replace(tzinfo=IST) if moment.tzinfo is None else moment.astimezone(IST)
    finalization = parse_finalization(settings.market_close_finalization_hhmm)
    require_current_benchmark(session, benchmark_key, timeframe, settings, moment)
    if strategy.secondary_timeframe is not None:
        require_current_benchmark(
            session, benchmark_key, strategy.secondary_timeframe, settings, moment
        )
    candle_repo = CandleRepo(session, timeframe)
    benchmark_candles = _as_candles(
        candle_repo.load_candles(benchmark_key, completed_at=moment, finalization=finalization)
    )
    window = completed_session_window(
        session,
        benchmark_key,
        count=scanner.lookback_sessions,
        now=moment,
        settings=settings,
        timeframe=timeframe,
    )
    secondary_moment = (
        min(moment, datetime.combine(window[0], finalization, tzinfo=IST))
        if timeframe == "day" and window
        else moment
    )
    secondary_repo = (
        CandleRepo(session, strategy.secondary_timeframe)
        if strategy.secondary_timeframe is not None
        else None
    )
    secondary_window = (
        completed_session_window(
            session,
            benchmark_key,
            count=scanner.lookback_sessions,
            now=secondary_moment,
            settings=settings,
            timeframe=strategy.secondary_timeframe,
        )
        if strategy.secondary_timeframe is not None
        else ()
    )

    if not benchmark_candles or not window or (secondary_repo is not None and not secondary_window):
        summary = (
            f"No completed market session is available from the benchmark "
            f"({benchmark_key}). Sync data before scanning."
        )
        repo.complete_run(
            run.id,
            status=ScanStatus.FAILED,
            as_of_session=None,
            sessions_checked=(),
            scanned=0,
            matched=0,
            error_summary=summary,
        )
        _persist_unresolved(repo, run.id, missing)
        return build_scan_out(session, run.id, settings=settings)

    failed_sync = {failure.instrument_key: failure for failure in sync_failures}
    excluded_equities: set[str] = set()
    if strategy.id in (
        StrategyId.RELATIVE_STRENGTH_BREAKOUT,
        StrategyId.MOMENTUM_LEADERS,
        StrategyId.ALPHA_MOMENTUM_COMPOUNDER,
        StrategyId.FUNDAMENTAL_GROWTH,
        StrategyId.GAP_UP_MOMENTUM,
    ):
        # INE company ISINs exclude INF fund units; reject unknown classifications.
        excluded_equities = {
            instrument.instrument_key
            for instrument in InstrumentRepo(session).get_many([key for key, _ in entries])
            if not (
                instrument.active
                and instrument.segment == "NSE_EQ"
                and instrument.instrument_type == "EQ"
                and (instrument.isin or "").upper().startswith("INE")
            )
        }
    items: list[tuple[str, str, Sequence[Candle]]] = []
    secondary_items: list[tuple[str, str, Sequence[Candle]]] = []
    for index, (key, symbol) in enumerate(entries, start=1):
        items.append(
            (
                key,
                symbol,
                _as_candles(
                    candle_repo.load_candles(
                        key,
                        limit=strategy.history_limit,
                        completed_at=moment,
                        finalization=finalization,
                        through=window[0],
                    )
                ),
            )
        )
        if secondary_repo is not None:
            secondary_items.append(
                (
                    key,
                    symbol,
                    _as_candles(
                        secondary_repo.load_candles(
                            key,
                            limit=strategy.secondary_history_limit,
                            completed_at=secondary_moment,
                            finalization=finalization,
                            through=secondary_window[0],
                        )
                    ),
                )
            )
        if index % HEARTBEAT_EVERY == 0:
            repo.heartbeat(run.id)

    ranking_items = (
        [
            (key, symbol, bars)
            for key, symbol, bars in items
            if key not in excluded_equities and key not in failed_sync
        ]
        if strategy.whole_universe
        else items
    )
    industry_by_key = (
        _industry_memberships(session, [item[0] for item in ranking_items])
        if strategy.id is StrategyId.ALPHA_MOMENTUM_COMPOUNDER
        else {}
    )
    results = _scan_in_chunks(
        ranking_items,
        benchmark_candles,
        window,
        scanner,
        strategy,
        repo,
        run.id,
        secondary_items=secondary_items,
        secondary_window=secondary_window,
        industry_by_key=industry_by_key,
    )
    ranked_keys = {item[0] for item in ranking_items}
    results.extend(
        SymbolScanResult(
            instrument_key=key,
            symbol=symbol,
            matched=False,
            diagnostic_code=str(ErrorCode.NO_MATCH)
            if key in excluded_equities
            else str(ErrorCode.DATA_NOT_READY),
            diagnostic_message="Requires an active NSE EQ company share with an INE ISIN."
            if key in excluded_equities
            else "Candle sync failed; excluded from ranking.",
        )
        for key, symbol, _ in items
        if key not in ranked_keys
    )
    primary_latest = {
        key: candles[-1].session_date if candles else None for key, _symbol, candles in items
    }
    secondary_latest = {
        key: candles[-1].session_date if candles else None
        for key, _symbol, candles in secondary_items
    }
    results = [
        replace(
            result,
            matched=False,
            setups=(),
            diagnostic_code=str(ErrorCode.DATA_NOT_READY),
            diagnostic_message="Finalized candles are unavailable or sync failed. Refresh data.",
            payload={**result.payload, "vetoes": ["stale_or_failed_data"]},
        )
        if (
            result.instrument_key in failed_sync
            or (
                primary_latest.get(result.instrument_key) is not None
                and primary_latest[result.instrument_key] != window[0]
            )
            or (
                secondary_window
                and secondary_latest.get(result.instrument_key) is not None
                and secondary_latest[result.instrument_key] != secondary_window[0]
            )
        )
        else result
        for result in results
    ]
    if strategy.fundamental_playbook is not None:
        # Fundamental HTTP work can be long-running. Release candle/run writes so
        # each newly fetched snapshot can commit independently and survive a later
        # provider failure or process interruption.
        session.commit()
        results = await _apply_fundamental_filter(
            session,
            results,
            strategy.fundamental_playbook,
            provider_factory=provider_factory,
            settings=settings,
        )

    rows: list[ScanResultInput] = []
    for result in results:
        payload = dict(result.payload)
        payload["setups"] = [setup.as_dict() for setup in result.setups]
        payload["window"] = [day.isoformat() for day in window]
        failure = failed_sync.get(result.instrument_key)
        if failure is not None:
            payload["syncFailure"] = {"code": failure.code, "message": failure.message}
        rows.append(
            ScanResultInput(
                instrument_key=result.instrument_key,
                symbol=result.symbol,
                matched=result.matched,
                diagnostic_code=result.diagnostic_code,
                diagnostic_message=result.diagnostic_message,
                latest_data_date=result.latest_data_date,
                calculation_payload=payload,
            )
        )
    repo.save_results(run.id, rows)
    _persist_unresolved(repo, run.id, missing)

    scanned = sum(
        1
        for result in results
        if _was_evaluated(result.diagnostic_code) and result.instrument_key not in failed_sync
    )
    matched = sum(1 for result in results if result.matched)
    status = _resolve_status(requested=requested, scanned=scanned)
    error_summary = _error_summary(
        requested=requested,
        scanned=scanned,
        results=results,
        sync_failures=sync_failures,
        missing=missing,
    )
    repo.complete_run(
        run.id,
        status=status,
        as_of_session=window[0],
        sessions_checked=window,
        scanned=scanned,
        matched=matched,
        error_summary=error_summary,
    )
    logger.info(
        "Scan %s finished: status=%s requested=%d scanned=%d matched=%d",
        run.id,
        status,
        requested,
        scanned,
        matched,
    )
    return build_scan_out(session, run.id, settings=settings)


async def _sync_universe(
    session: Session,
    instrument_keys: Sequence[str],
    *,
    provider_factory: ProviderFactory | None,
    now: datetime | None,
    settings: Settings,
    timeframe: Literal["day", "week"] = "day",
) -> list[SyncFailure]:
    """Refresh the universe's candles, returning per-symbol failures."""
    factory = provider_factory or build_upstox_provider
    provider = factory(session)
    try:
        outcome = await sync_instruments(
            session,
            provider,
            instrument_keys,
            now=now,
            settings=settings,
            timeframe=timeframe,
        )
    finally:
        await provider.aclose()
    if outcome.failures:
        logger.warning("Sync finished with %d failure(s)", len(outcome.failures))
    return list(outcome.failures)


def _scan_in_chunks(
    items: Sequence[tuple[str, str, Sequence[Candle]]],
    benchmark_candles: Sequence[Candle],
    window: Sequence[date],
    scanner: ScannerSettings,
    strategy: StrategyDefinition,
    repo: ScanRepo,
    scan_id: UUID,
    *,
    secondary_items: Sequence[tuple[str, str, Sequence[Candle]]] = (),
    secondary_window: Sequence[date] = (),
    industry_by_key: dict[str, str] | None = None,
) -> list[SymbolScanResult]:
    """Run the engine, stamping liveness between batches.

    The heartbeat happens *between* engine calls rather than from a concurrent
    task, because a SQLAlchemy ``Session`` may only be touched by one caller at
    a time.
    """
    results: list[SymbolScanResult] = []
    secondary_by_key = {item[0]: item for item in secondary_items}
    if strategy.whole_universe:
        repo.heartbeat(scan_id)
        results = (
            amc.scan_universe(items, benchmark_candles, window, scanner, industry_by_key or {})
            if strategy.id is StrategyId.ALPHA_MOMENTUM_COMPOUNDER
            else strategy.evaluator(items, benchmark_candles, window, scanner)
        )
        repo.heartbeat(scan_id)
        return results
    for start in range(0, len(items), HEARTBEAT_EVERY):
        batch = items[start : start + HEARTBEAT_EVERY]
        if strategy.combined_evaluator is not None:
            secondary_batch = [
                secondary_by_key.get(key, (key, symbol, ())) for key, symbol, _candles in batch
            ]
            results.extend(
                strategy.combined_evaluator(
                    batch, secondary_batch, window, secondary_window, scanner
                )
            )
        else:
            results.extend(strategy.evaluator(batch, benchmark_candles, window, scanner))
        repo.heartbeat(scan_id)
    return results


async def _apply_fundamental_filter(
    session: Session,
    results: Sequence[SymbolScanResult],
    playbook: Literal["minervini", "law", "amc", "fundamental_growth"],
    *,
    provider_factory: ProviderFactory | None,
    settings: Settings,
) -> list[SymbolScanResult]:
    if playbook == "minervini":
        results = [
            replace(
                result,
                matched=False,
                setups=(),
                diagnostic_code=str(ErrorCode.NO_MATCH),
                diagnostic_message="The VCP playbook requires volatility contraction.",
                payload={**result.payload, "vetoes": ["volatility_contraction_required"]},
            )
            if result.matched and "VCP_CONTRACTION" not in result.payload.get("frameworks", [])
            else result
            for result in results
        ]
    candidates = [result for result in results if result.matched]
    if not candidates:
        return list(results)

    instruments = {
        item.instrument_key: item
        for item in InstrumentRepo(session).get_many(
            [candidate.instrument_key for candidate in candidates]
        )
    }
    cached: dict[str, tuple[CompanyIncome, tuple[KeyRatio, ...]]] = {}
    if playbook == "fundamental_growth":
        isins = [
            instrument.isin.strip().upper()
            for candidate in candidates
            if (instrument := instruments.get(candidate.instrument_key)) and instrument.isin
        ]
        snapshots = FundamentalSnapshotRepo(session).fresh_many(
            isins,
            max_age=timedelta(hours=settings.fundamental_cache_ttl_hours),
        )
        cached = {
            isin: decoded
            for isin, snapshot in snapshots.items()
            if (decoded := _decode_fundamental_snapshot(snapshot)) is not None
        }
        session.commit()
    factory = provider_factory or build_upstox_provider
    needs_provider = playbook != "fundamental_growth" or any(
        instrument.isin.strip().upper() not in cached
        for candidate in candidates
        if (instrument := instruments.get(candidate.instrument_key)) and instrument.isin
    )
    provider = factory(session, settings=settings) if needs_provider else None
    semaphore = asyncio.Semaphore(settings.provider_max_concurrency)

    async def evaluate(result: SymbolScanResult) -> SymbolScanResult:
        instrument = instruments.get(result.instrument_key)
        isin = instrument.isin.strip().upper() if instrument and instrument.isin else ""
        if not isin:
            return _fundamentals_unavailable(result, "The instrument master has no ISIN.")
        try:
            if playbook == "fundamental_growth" and isin in cached:
                income, ratios = cached[isin]
                return fundamental_growth.apply_fundamentals(result, income, ratios)
            async with semaphore:
                assert provider is not None
                if playbook == "minervini":
                    income, holdings = await asyncio.gather(
                        provider.fetch_income_statement(isin),
                        provider.fetch_share_holdings(isin),
                    )
                    evidence = evaluate_minervini(isin, income, holdings, datetime.now(UTC))
                elif playbook == "law":
                    income, ratios = await asyncio.gather(
                        provider.fetch_income_statement(isin),
                        provider.fetch_key_ratios(isin),
                    )
                    evidence = evaluate_law(isin, income, ratios, datetime.now(UTC))
                elif playbook == "amc":
                    income = await provider.fetch_income_statement(isin)
                    return amc.apply_earnings(result, income)
                else:
                    income, ratios = await asyncio.gather(
                        provider.fetch_income_statement(isin),
                        provider.fetch_key_ratios(isin),
                    )
                    with session_scope() as cache_session:
                        FundamentalSnapshotRepo(cache_session).upsert(
                            isin,
                            income_statement=_encode_income(income),
                            key_ratios=[asdict(ratio) for ratio in ratios],
                        )
                    return fundamental_growth.apply_fundamentals(result, income, ratios)
        except FundamentalsUnavailable as exc:
            return _fundamentals_unavailable(result, str(exc))
        except ProviderError as exc:
            if exc.code is ErrorCode.UPSTOX_AUTH_EXPIRED:
                raise
            return _fundamentals_unavailable(result, exc.message)

        payload = {**result.payload, "fundamentals": evidence.as_dict()}
        if evidence.passed:
            return replace(result, payload=payload)
        return replace(
            result,
            matched=False,
            setups=(),
            diagnostic_code=str(ErrorCode.NO_MATCH),
            diagnostic_message=evidence.failure_message(),
            payload=payload,
        )

    try:
        enriched = await asyncio.gather(*(evaluate(candidate) for candidate in candidates))
    finally:
        if provider is not None:
            await provider.aclose()
    by_key = {item.instrument_key: item for item in enriched}
    return [by_key.get(result.instrument_key, result) for result in results]


def _encode_income(income: CompanyIncome) -> dict[str, Any]:
    return {
        "revenue": [asdict(point) for point in income.revenue],
        "net_profit": [asdict(point) for point in income.net_profit],
    }


def _decode_fundamental_snapshot(
    snapshot: FundamentalSnapshot,
) -> tuple[CompanyIncome, tuple[KeyRatio, ...]] | None:
    try:
        income = CompanyIncome(
            revenue=tuple(
                FundamentalHistoryPoint(**point) for point in snapshot.income_statement["revenue"]
            ),
            net_profit=tuple(
                FundamentalHistoryPoint(**point)
                for point in snapshot.income_statement["net_profit"]
            ),
        )
        ratios = tuple(KeyRatio(**ratio) for ratio in snapshot.key_ratios)
    except (KeyError, TypeError, ValueError):
        return None
    return income, ratios


def _industry_memberships(session: Session, instrument_keys: Sequence[str]) -> dict[str, str]:
    """Classify requested equities using the installed industry presets."""
    wanted = set(instrument_keys)
    memberships: dict[str, str] = {}
    repo = WatchlistRepo(session)
    for watchlist in repo.list_all():
        if not (watchlist.preset_slug or "").startswith("industry-"):
            continue
        industry = watchlist.name.removeprefix("Industry: ").split(" (", 1)[0]
        for key in repo.instrument_keys(watchlist.id):
            if key in wanted:
                memberships[key] = industry
    return memberships


def _fundamentals_unavailable(result: SymbolScanResult, reason: str) -> SymbolScanResult:
    return replace(
        result,
        matched=False,
        setups=(),
        diagnostic_code=str(ErrorCode.FUNDAMENTALS_UNAVAILABLE),
        diagnostic_message=f"Upstox fundamentals are unavailable: {reason}",
        payload={**result.payload, "fundamentalsUnavailable": reason},
    )


def _persist_unresolved(repo: ScanRepo, scan_id: UUID, missing: Sequence[str]) -> None:
    """Record requested instrument keys that are not in the master."""
    if not missing:
        return
    repo.save_results(
        scan_id,
        [
            ScanResultInput(
                instrument_key=key,
                symbol=key,
                matched=False,
                diagnostic_code=str(ErrorCode.INSTRUMENT_NOT_FOUND),
                diagnostic_message=diagnostic_message(ErrorCode.INSTRUMENT_NOT_FOUND),
                latest_data_date=None,
                calculation_payload={"requestedInstrumentKey": key},
            )
            for key in missing
        ],
    )


def _resolve_status(*, requested: int, scanned: int) -> str:
    if scanned == 0:
        return str(ScanStatus.FAILED)
    if scanned < requested:
        return str(ScanStatus.PARTIAL)
    return str(ScanStatus.COMPLETED)


def _error_summary(
    *,
    requested: int,
    scanned: int,
    results: Sequence[SymbolScanResult],
    sync_failures: Sequence[SyncFailure],
    missing: Sequence[str],
) -> str | None:
    """One sentence naming what went wrong, or ``None`` when nothing did."""
    if scanned >= requested:
        return None
    parts: list[str] = []
    if sync_failures:
        codes = sorted({failure.code for failure in sync_failures})
        parts.append(f"{len(sync_failures)} symbol(s) failed to sync ({', '.join(codes[:3])})")
    if missing:
        parts.append(f"{len(missing)} instrument key(s) are not in the instrument master")
    unusable = sorted(
        {
            result.diagnostic_code
            for result in results
            if result.diagnostic_code and not _was_evaluated(result.diagnostic_code)
        }
    )
    if unusable:
        parts.append(f"{len(unusable)} data problem(s): {', '.join(unusable[:3])}")
    detail = "; ".join(parts) if parts else "some symbols could not be evaluated"
    return f"{scanned} of {requested} symbol(s) were scanned - {detail}."


# --------------------------------------------------------------------------- #
# entry points
# --------------------------------------------------------------------------- #
async def run_scan(
    session: Session,
    *,
    watchlist_id: int | None = None,
    instrument_keys: Sequence[str] = (),
    sync: bool = True,
    strategy_id: str = str(StrategyId.PURPLE_SETUP),
    overrides: ScanOverrides | None = None,
    provider_factory: ProviderFactory | None = None,
    now: datetime | None = None,
    settings: Settings | None = None,
) -> ScanOut:
    """Create and run one scan inline, returning the finished result."""
    request = ScanRequest(
        watchlist_id=watchlist_id,
        instrument_keys=tuple(instrument_keys),
        sync=sync,
        strategy_id=strategy_id,
        overrides=overrides or ScanOverrides(),
    )
    run, _requested = plan_scan(session, request, settings=settings)
    return await execute_scan(
        session,
        run.id,
        request,
        provider_factory=provider_factory,
        now=now,
        settings=settings,
    )


async def run_scan_job(
    scan_id: UUID,
    request: ScanRequest,
    *,
    provider_factory: ProviderFactory | None = None,
    now: datetime | None = None,
) -> None:
    """Background worker for a large universe.

    Opens its own session - the request's session is already closed by the time
    a background task runs - and guarantees the run reaches a terminal state
    even if something unforeseen happens, so it cannot block later scans.
    """
    try:
        with session_scope() as session:
            await execute_scan(
                session, scan_id, request, provider_factory=provider_factory, now=now
            )
    except Exception:
        logger.exception("Background scan %s failed", scan_id)
        try:
            with session_scope() as session:
                run = ScanRepo(session).get_run(scan_id)
                if run is not None and run.status in (ScanStatus.PENDING, ScanStatus.RUNNING):
                    ScanRepo(session).fail_run(
                        scan_id, "The scan stopped with an unexpected internal error."
                    )
        except Exception:  # pragma: no cover - nothing left to try
            logger.exception("Could not mark background scan %s as failed", scan_id)


def run_scan_job_in_thread(
    scan_id: UUID,
    request: ScanRequest,
    *,
    provider_factory: ProviderFactory | None = None,
) -> None:
    """Run one large scan away from FastAPI's request event loop."""
    asyncio.run(run_scan_job(scan_id, request, provider_factory=provider_factory))


def run_csv_scan(
    session: Session,
    upload_bytes: bytes,
    filename: str | None,
    benchmark_symbol: str,
    overrides: ScanOverrides | None = None,
    strategy_id: str = str(StrategyId.PURPLE_SETUP),
    *,
    timeframe: str | None = None,
    now: datetime | None = None,
    settings: Settings | None = None,
) -> ScanOut:
    """Scan an uploaded CSV with the same engine and the same window logic.

    The CSV's own benchmark series supplies the market calendar, exactly as
    Nifty 50 does for an Upstox scan. Nothing here re-implements the strategy -
    it calls :func:`app.scans.engine.scan_universe` like every other path.

    Deliberately **not** taking the ``has_active_run`` lock: that lock exists to
    stop two scans fighting over one watchlist's stored candles and provider
    quota. A CSV scan writes no candles and calls no provider - it reads a file
    the user just uploaded - so two uploads are genuinely independent, and
    blocking one behind the other would be a surprise with no benefit.
    """
    config = settings or get_settings()
    strategy = get_strategy(strategy_id)
    if not strategy.supports_csv:
        requirement = (
            "live Upstox fundamentals"
            if strategy.requires_fundamentals
            else "stored instrument data"
        )
        raise ValidationError(
            f"{strategy.name} requires {requirement} and cannot run from CSV.",
            code=ErrorCode.CSV_INVALID,
        )
    if strategy.combined_evaluator is not None:
        raise ValidationError(
            "Swing Confluence requires stored daily and weekly candles and cannot run from "
            "a single-timeframe CSV upload.",
            code=ErrorCode.CSV_INVALID,
        )
    effective_timeframe = resolve_timeframe(strategy, timeframe)
    scanner = (overrides or ScanOverrides()).apply(config.scanner)
    if strategy.lookback_sessions is not None:
        scanner = scanner.model_copy(update={"lookback_sessions": strategy.lookback_sessions})
    parsed = parse_candles_csv(
        upload_bytes,
        filename=filename,
        max_bytes=config.csv_max_bytes,
        max_rows=config.csv_max_rows,
    )

    wanted = normalize_symbol(benchmark_symbol)
    if not wanted:
        raise ValidationError(
            "A benchmark symbol is required so the scan has an index to compare against.",
            code=ErrorCode.CSV_INVALID,
        )
    benchmark_rows = parsed.candles_by_symbol.get(wanted)
    if not benchmark_rows:
        available = ", ".join(parsed.symbols[:10]) or "none"
        raise ValidationError(
            f"The uploaded file has no rows for the benchmark symbol '{wanted}'. "
            f"Symbols found: {available}.",
            code=ErrorCode.CSV_INVALID,
            details={"benchmarkSymbol": wanted, "symbols": parsed.symbols[:50]},
        )

    repo = ScanRepo(session)
    symbols = [symbol for symbol in parsed.symbols if symbol != wanted]
    run = repo.create_run(
        source=ProviderName.CSV.value,
        watchlist_id=None,
        strategy_id=str(strategy.id),
        strategy_config=_strategy_config(strategy, scanner, timeframe=timeframe),
        settings_snapshot={
            "lookback_sessions": scanner.lookback_sessions,
            "comparison_bars": scanner.comparison_bars,
            "bb_period": scanner.bb_period,
            "bb_stddev": scanner.bb_stddev,
            "minimum_fast_lanes": scanner.minimum_fast_lanes,
            "symbols_requested": len(symbols),
        },
    )
    repo.mark_running(run.id)

    benchmark_candles = [_candle_from_normalized(row) for row in benchmark_rows]
    moment = now or datetime.now(IST)
    completion = (
        latest_completed_weekly_sessions
        if effective_timeframe == "week"
        else latest_completed_sessions
    )
    window = completion(
        [candle.session_date for candle in benchmark_candles],
        now_ist=moment,
        count=scanner.lookback_sessions,
        finalization=parse_finalization(config.market_close_finalization_hhmm),
    )
    if not window:
        repo.complete_run(
            run.id,
            status=ScanStatus.FAILED,
            as_of_session=None,
            sessions_checked=(),
            scanned=0,
            matched=0,
            error_summary=(
                f"The benchmark '{wanted}' has no completed session in the uploaded file."
            ),
        )
        return build_scan_out(session, run.id, settings=config)

    items: list[tuple[str, str, Sequence[Candle]]] = [
        (
            csv_instrument_key(symbol),
            symbol,
            [_candle_from_normalized(row) for row in parsed.candles_by_symbol[symbol]],
        )
        for symbol in symbols
    ]
    results = _scan_in_chunks(items, benchmark_candles, window, scanner, strategy, repo, run.id)

    repo.save_results(
        run.id,
        [
            ScanResultInput(
                instrument_key=result.instrument_key,
                symbol=result.symbol,
                matched=result.matched,
                diagnostic_code=result.diagnostic_code,
                diagnostic_message=result.diagnostic_message,
                latest_data_date=result.latest_data_date,
                calculation_payload={
                    **result.payload,
                    "setups": [setup.as_dict() for setup in result.setups],
                    "source": ProviderName.CSV.value,
                    "benchmarkSymbol": wanted,
                    "uploadWarnings": parsed.warnings[:10],
                },
            )
            for result in results
        ],
    )

    scanned = sum(1 for result in results if _was_evaluated(result.diagnostic_code))
    matched = sum(1 for result in results if result.matched)
    repo.complete_run(
        run.id,
        status=_resolve_status(requested=len(items), scanned=scanned),
        as_of_session=window[0],
        sessions_checked=window,
        scanned=scanned,
        matched=matched,
        error_summary=_error_summary(
            requested=len(items),
            scanned=scanned,
            results=results,
            sync_failures=(),
            missing=(),
        ),
    )
    logger.info(
        "CSV scan %s finished: %d symbol(s), %d matched, benchmark=%s",
        run.id,
        len(items),
        matched,
        wanted,
    )
    return build_scan_out(session, run.id, settings=config)


# --------------------------------------------------------------------------- #
# response building
# --------------------------------------------------------------------------- #
def _as_candles(rows: Sequence[Any]) -> list[Candle]:
    """Convert stored ``CandleRow`` values into engine ``Candle`` values."""
    return [
        Candle(
            session_date=row.session_date,
            open=row.open,
            high=row.high,
            low=row.low,
            close=row.close,
            volume=row.volume,
        )
        for row in rows
    ]


def _candle_from_normalized(row: Any) -> Candle:
    return Candle(
        session_date=row.session_date,
        open=row.open,
        high=row.high,
        low=row.low,
        close=row.close,
        volume=row.volume,
    )


def _lane_out(payload: dict[str, Any]) -> LaneOut:
    return LaneOut(
        ema=int(payload["ema"]),
        direction=payload.get("direction"),
        distance=float(payload["distance"]),
        basis=float(payload["basis"]),
        upper_band=float(payload["upperBand"]),
        lower_band=float(payload["lowerBand"]),
        outside=bool(payload["outside"]),
    )


def _setup_out(payload: dict[str, Any]) -> SetupOut:
    """Rebuild one setup from its stored audit trail."""
    lanes = [_lane_out(lane) for lane in payload.get("lanes", [])]
    return SetupOut(
        date=date.fromisoformat(payload["date"]),
        open=float(payload["open"]),
        high=float(payload["high"]),
        low=float(payload["low"]),
        close=float(payload["close"]),
        bearish=bool(payload["bearish"]),
        fast_count=int(payload["fastCount"]),
        lane_mix=payload["laneMix"],
        lanes=lanes,
        outside_lanes=[lane for lane in lanes if lane.outside],
        ema200_distance=float(payload["ema200Distance"]),
        ema800_distance=float(payload["ema800Distance"]),
        stock_return=float(payload["stockReturn"]),
        nifty_return=float(payload["niftyReturn"]),
        alpha=float(payload["alpha"]),
        comparison_anchor_date=date.fromisoformat(payload["comparisonAnchorDate"]),
    )


def _stored_number(payload: dict[str, Any], *keys: str) -> float:
    for key in keys:
        value = payload.get(key)
        if value is not None:
            return float(value)
    raise ValueError(f"Stored setup is missing {keys[0]}")


def _golden_cross_setup_out(payload: dict[str, Any]) -> GoldenCrossSetupOut:
    return GoldenCrossSetupOut(
        date=date.fromisoformat(payload["date"]),
        close=float(payload["close"]),
        fast_ema_value=_stored_number(payload, "fastEmaValue", "ema50"),
        slow_ema_value=_stored_number(payload, "slowEmaValue", "ema200"),
        previous_date=date.fromisoformat(payload["previousDate"]),
        previous_fast_ema_value=_stored_number(payload, "previousFastEmaValue", "previousEma50"),
        previous_slow_ema_value=_stored_number(payload, "previousSlowEmaValue", "previousEma200"),
    )


def _ema_crossover_setup_out(payload: dict[str, Any]) -> EmaCrossoverSetupOut:
    return EmaCrossoverSetupOut.model_validate(payload)


def _rally_setup_out(payload: dict[str, Any]) -> RallySetupOut:
    return RallySetupOut.model_validate(payload)


def _ema_pullback_setup_out(payload: dict[str, Any]) -> EmaPullbackSetupOut:
    return EmaPullbackSetupOut(
        date=date.fromisoformat(payload["date"]),
        low=float(payload["low"]),
        close=float(payload["close"]),
        ema50=float(payload["ema50"]),
        ema200=float(payload["ema200"]),
        rsi14=float(payload["rsi14"]),
        atr14=float(payload["atr14"]),
        entry_date=(date.fromisoformat(payload["entryDate"]) if payload.get("entryDate") else None),
        entry=float(payload["entry"]) if payload.get("entry") is not None else None,
        stop_loss=(float(payload["stopLoss"]) if payload.get("stopLoss") is not None else None),
        take_profit=(
            float(payload["takeProfit"]) if payload.get("takeProfit") is not None else None
        ),
    )


def _breakout_setup_out(payload: dict[str, Any]) -> BreakoutSetupOut:
    return BreakoutSetupOut(
        date=date.fromisoformat(payload["date"]),
        high=float(payload["high"]),
        low=float(payload["low"]),
        close=float(payload["close"]),
        volume=float(payload["volume"]),
        average_volume20=float(payload["averageVolume20"]),
        volume_ratio=float(payload["volumeRatio"]),
        resistance20=float(payload["resistance20"]),
        ema50=float(payload["ema50"]),
        ema200=float(payload["ema200"]),
        rsi14=float(payload["rsi14"]),
        atr14=float(payload["atr14"]),
        prior_atr14=float(payload["priorAtr14"]),
        extension_pct=float(payload["extensionPct"]),
        entry_date=date.fromisoformat(payload["entryDate"]) if payload.get("entryDate") else None,
        entry=float(payload["entry"]) if payload.get("entry") is not None else None,
        stop_loss=float(payload["stopLoss"]) if payload.get("stopLoss") is not None else None,
        take_profit=(
            float(payload["takeProfit"]) if payload.get("takeProfit") is not None else None
        ),
    )


def _weekly_trendline_setup_out(payload: dict[str, Any]) -> WeeklyTrendlineBreakoutSetupOut:
    return WeeklyTrendlineBreakoutSetupOut(
        date=date.fromisoformat(payload["date"]),
        open=float(payload["open"]),
        high=float(payload["high"]),
        low=float(payload["low"]),
        close=float(payload["close"]),
        trendline_value=float(payload["trendlineValue"]),
        slope_per_week=float(payload["slopePerWeek"]),
        touch_count=int(payload["touchCount"]),
        touches=[
            TrendlineTouchOut(
                date=date.fromisoformat(touch["date"]),
                high=float(touch["high"]),
                line_value=float(touch["lineValue"]),
            )
            for touch in payload.get("touches", [])
        ],
        entry_date=date.fromisoformat(payload["entryDate"]) if payload.get("entryDate") else None,
        entry=float(payload["entry"]) if payload.get("entry") is not None else None,
        stop_loss=float(payload["stopLoss"]),
    )


def _swing_confluence_setup_out(payload: dict[str, Any]) -> SwingConfluenceSetupOut:
    return SwingConfluenceSetupOut.model_validate(payload)


def build_scan_out(session: Session, scan_id: UUID, *, settings: Settings | None = None) -> ScanOut:
    """Assemble the API view of a stored scan.

    Matches and diagnostics are read back out of ``scan_results`` rather than
    kept in memory, which proves the persisted audit trail is complete: if a
    value is missing here, it was missing from the database too.
    """
    config = settings or get_settings()
    repo = ScanRepo(session)
    run = repo.get_run(scan_id)
    if run is None:
        raise ValidationError(
            f"Scan {scan_id} does not exist.",
            code=ErrorCode.NOT_FOUND,
            status_code=404,
            details={"scanId": str(scan_id)},
        )

    results = repo.results_for(scan_id)
    strategy = get_strategy(run.strategy_id)
    matches: list[MatchOut] = []
    diagnostics: list[DiagnosticOut] = []
    for row in results:
        payload = dict(row.calculation_payload or {})
        sync_failure = payload.get("syncFailure")
        if isinstance(sync_failure, dict) and sync_failure.get("code"):
            diagnostics.append(
                DiagnosticOut(
                    instrument_key=row.instrument_key,
                    symbol=row.symbol,
                    code=str(sync_failure["code"]),
                    message=str(sync_failure.get("message") or ""),
                    latest_data_date=row.latest_data_date,
                )
            )
        if row.matched:
            matches.append(
                MatchOut(
                    instrument_key=row.instrument_key,
                    symbol=row.symbol,
                    latest_data_date=row.latest_data_date,
                    setups=[
                        FundamentalGrowthSetupOut.model_validate(setup)
                        if strategy.id is StrategyId.FUNDAMENTAL_GROWTH
                        else AmcSetupOut.model_validate(setup)
                        if strategy.id is StrategyId.ALPHA_MOMENTUM_COMPOUNDER
                        else GapUpMomentumSetupOut.model_validate(setup)
                        if strategy.id is StrategyId.GAP_UP_MOMENTUM
                        else MomentumLeaderSetupOut.model_validate(setup)
                        if strategy.id is StrategyId.MOMENTUM_LEADERS
                        else RelativeStrengthBreakoutSetupOut.model_validate(setup)
                        if strategy.id is StrategyId.RELATIVE_STRENGTH_BREAKOUT
                        else _golden_cross_setup_out(setup)
                        if strategy.id is StrategyId.EMA_GOLDEN_CROSS
                        else _ema_crossover_setup_out(setup)
                        if strategy.id is StrategyId.EMA_CROSSOVER
                        else EmaClusterCrossSetupOut.model_validate(setup)
                        if strategy.id is StrategyId.EMA_CLUSTER_CROSS
                        else _ema_pullback_setup_out(setup)
                        if strategy.id is StrategyId.DAILY_EMA_PULLBACK
                        else _breakout_setup_out(setup)
                        if strategy.id
                        in (StrategyId.ABOUT_TO_BREAKOUT, StrategyId.BREAKOUT_CONFIRMED)
                        else _weekly_trendline_setup_out(setup)
                        if strategy.id is StrategyId.WEEKLY_TRENDLINE_BREAKOUT
                        else _swing_confluence_setup_out(setup)
                        if strategy.id
                        in (
                            StrategyId.SWING_CONFLUENCE,
                            StrategyId.MINERVINI_VCP,
                            StrategyId.J_LAW_CONFLUENCE,
                        )
                        else _rally_setup_out(setup)
                        if strategy.id is StrategyId.WEEKLY_RALLY_SETUP
                        else _setup_out(setup)
                        for setup in payload.get("setups", [])
                    ],
                    fundamentals=(
                        FundamentalEvidenceOut.model_validate(payload["fundamentals"])
                        if isinstance(payload.get("fundamentals"), dict)
                        else None
                    ),
                )
            )
        elif row.diagnostic_code:
            diagnostics.append(
                DiagnosticOut(
                    instrument_key=row.instrument_key,
                    symbol=row.symbol,
                    code=row.diagnostic_code,
                    message=row.diagnostic_message or diagnostic_message(row.diagnostic_code),
                    latest_data_date=row.latest_data_date,
                )
            )

    if strategy.id in (
        StrategyId.ALPHA_MOMENTUM_COMPOUNDER,
        StrategyId.FUNDAMENTAL_GROWTH,
    ):
        matches.sort(
            key=lambda match: (
                -int(getattr(match.setups[0], "score", 0)),
                -float(getattr(match.setups[0], "risk_reward", 0)),
                -float(getattr(match.setups[0], "relative_strength_percentile", 0)),
            )
        )

    watchlist_name: str | None = None
    if run.watchlist_id is not None:
        watchlist = WatchlistRepo(session).get(run.watchlist_id)
        watchlist_name = watchlist.name if watchlist is not None else None

    base = config.scanner
    scanner = _scanner_for(run, base)
    strategy_config = run.strategy_config or {}
    average_type = str(strategy_config.get("averageType", "EMA"))
    ordered_matches = (
        sorted(
            matches,
            key=lambda match: int(getattr(match.setups[0], "rank", len(matches) + 1)),
        )
        if strategy.id is StrategyId.GAP_UP_MOMENTUM
        else matches
        if strategy.id in (StrategyId.ALPHA_MOMENTUM_COMPOUNDER, StrategyId.FUNDAMENTAL_GROWTH)
        else sorted(matches, key=lambda match: match.symbol)
    )
    return ScanOut(
        id=run.id,
        status=run.status,
        source=run.source,
        strategy_id=strategy.id,
        strategy_name=(
            strategy.name
            if average_type == "SMA"
            else "EMA golden cross"
            if strategy.id is StrategyId.EMA_GOLDEN_CROSS
            else strategy.name
        ),
        timeframe=_run_timeframe(run, strategy),
        started_at=run.started_at,
        completed_at=run.completed_at,
        as_of_session=run.as_of_session,
        sessions_checked=[date.fromisoformat(day) for day in run.sessions_checked or []],
        settings=ScanSettingsOut(
            ema_lengths=list(base.ema_lengths),
            bb_period=run.bb_period,
            bb_std_dev=float(run.bb_stddev),
            minimum_fast_lanes=run.minimum_fast_lanes,
            comparison_bars=run.comparison_bars,
            lookback_sessions=run.lookback_sessions,
            require_bearish_candle=base.require_bearish_candle,
            require_positive_alpha=base.require_positive_alpha,
            fast_ema=scanner.golden_cross_fast_ema,
            slow_ema=scanner.golden_cross_slow_ema,
            average_type=average_type,
            cross_direction=scanner.ema_crossover_direction,
            rally_minimum_score=scanner.rally_minimum_score,
            rally_stage=scanner.rally_stage,
        ),
        summary=ScanSummary(
            requested=run.symbols_requested,
            scanned=run.symbols_scanned,
            matched=run.symbols_matched,
            invalid=max(0, run.symbols_requested - run.symbols_scanned),
        ),
        matches=ordered_matches,
        diagnostics=sorted(diagnostics, key=lambda item: (item.symbol, item.code)),
        error_summary=run.error_summary,
        watchlist_id=run.watchlist_id,
        watchlist_name=watchlist_name,
    )
