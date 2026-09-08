"""The optional daily scan, run in-process by APScheduler.

One cron job, weekdays, at ``ScheduleConfig.time_of_day`` (16:30 IST by
default), **disabled unless switched on**. It exists so a single-machine
install can wake up to a finished scan; it is not a substitute for a real job
runner.

.. warning::

   **Never run this inside more than one web worker.** The trigger is an
   in-process timer with no distributed lock, so ``uvicorn --workers 4`` fires
   four scans at 16:30 - four Upstox backfills, four scan records and a race on
   the "is a scan already running" check. Startup is therefore gated on
   ``SCHEDULE_ENABLED`` *and* on ``RUN_SCHEDULER != "0"``, which lets a
   multi-worker deployment disable the timer in the web workers and run it in
   exactly one dedicated process. The supported production options are: an
   OS-level scheduler (cron / systemd timer / Task Scheduler) calling
   ``POST /api/v1/scans``, or one single-worker scheduler process. A
   PostgreSQL-advisory-lock implementation would also work and **is not
   implemented here** - do not assume it is.

What the job checks, in order, before it scans anything:

1. **Is it switched on?** A disabled schedule does nothing at all.
2. **Is Upstox usable?** No token, or an expired one, records the run as
   blocked with ``UPSTOX_AUTH_EXPIRED`` and stops. Retrying cannot help - only
   a human can reconnect - so it never loops.
3. **Is there actually a new completed session?** The benchmark is refreshed
   first and the market calendar is read from *its* candles. Weekday does not
   imply trading day: on a holiday, or before the 16:00 IST finalisation, there
   is nothing new and the run is skipped. That is what makes the job
   idempotent - firing it twice for the same session scans once.
4. **Is a scan already running?** The same ``has_active_run`` lock a manual
   scan takes, so a scheduled run can never overlap one a human started.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from app.auth.token_store import TokenStore
from app.core.config import IST, Settings, get_settings
from app.core.errors import AppError, ErrorCode
from app.db.repositories import ScanRepo, ScheduleRepo
from app.db.session import session_scope
from app.scans.strategies import get_strategy
from app.services.scan_service import ProviderFactory, run_scan
from app.services.sync_service import build_upstox_provider, sync_instruments

__all__ = [
    "JOB_ID",
    "ScanScheduler",
    "ScheduledRun",
    "run_scheduled_scan",
    "scheduler_enabled",
]

logger = logging.getLogger(__name__)

#: The single APScheduler job id.
JOB_ID = "daily-purple-scan"

#: Environment switch that suppresses the timer without changing settings, so
#: the same image can serve web traffic in several workers and schedule in one.
RUN_SCHEDULER_ENV = "RUN_SCHEDULER"

#: ``ScheduleConfig.last_run_status`` values this module writes.
STATUS_DISABLED = "DISABLED"
STATUS_SKIPPED = "SKIPPED"
STATUS_BLOCKED = "BLOCKED"


@dataclass(frozen=True, slots=True)
class ScheduledRun:
    """What one trigger of the scheduled scan decided to do."""

    status: str
    session: date | None = None
    error_code: str | None = None
    scan_id: UUID | None = None


def scheduler_enabled(settings: Settings | None = None) -> bool:
    """True when this process should own the timer."""
    config = settings or get_settings()
    return bool(config.schedule_enabled) and os.environ.get(RUN_SCHEDULER_ENV, "1") != "0"


async def run_scheduled_scan(
    *,
    provider_factory: ProviderFactory | None = None,
    now: datetime | None = None,
    settings: Settings | None = None,
) -> ScheduledRun:
    """Execute one scheduled trigger. Safe to call directly (that is how it is tested)."""
    config = settings or get_settings()
    factory = provider_factory or build_upstox_provider
    moment = now or datetime.now(IST)

    with session_scope() as session:
        schedule_repo = ScheduleRepo(session)
        schedule = schedule_repo.get()
        if not schedule.enabled:
            logger.debug("Scheduled scan skipped: the schedule is disabled")
            return ScheduledRun(status=STATUS_DISABLED, session=schedule.last_run_session)

        last_session = schedule.last_run_session
        watchlist_id = schedule.watchlist_id
        strategy_id = schedule.strategy_id
        strategy = get_strategy(strategy_id)

        if watchlist_id is None:
            schedule_repo.record_run(
                status=STATUS_BLOCKED,
                session=last_session,
                error_code=str(ErrorCode.VALIDATION_ERROR),
            )
            logger.warning("Scheduled scan blocked: no watchlist is configured")
            return ScheduledRun(
                status=STATUS_BLOCKED,
                session=last_session,
                error_code=str(ErrorCode.VALIDATION_ERROR),
            )

        if not TokenStore(session).status(moment).connected:
            schedule_repo.record_run(
                status=STATUS_BLOCKED,
                session=last_session,
                error_code=str(ErrorCode.UPSTOX_AUTH_EXPIRED),
            )
            logger.warning("Scheduled scan blocked: Upstox is not connected")
            return ScheduledRun(
                status=STATUS_BLOCKED,
                session=last_session,
                error_code=str(ErrorCode.UPSTOX_AUTH_EXPIRED),
            )

        # Refresh the benchmark first: only its candles can say whether a new
        # session exists. A weekday is not evidence that the exchange opened.
        try:
            provider = factory(session)
            try:
                outcome = await sync_instruments(
                    session,
                    provider,
                    (),
                    now=moment,
                    settings=config,
                    timeframe=strategy.timeframe,
                )
            finally:
                await provider.aclose()
        except AppError as exc:
            schedule_repo.record_run(
                status=STATUS_BLOCKED, session=last_session, error_code=str(exc.code)
            )
            logger.warning("Scheduled scan blocked: %s", exc.code)
            return ScheduledRun(
                status=STATUS_BLOCKED, session=last_session, error_code=str(exc.code)
            )

        latest = outcome.latest_completed_session
        if latest is None or (last_session is not None and latest <= last_session):
            schedule_repo.record_run(status=STATUS_SKIPPED, session=last_session, error_code=None)
            logger.info("Scheduled scan skipped: no completed session newer than %s", last_session)
            return ScheduledRun(status=STATUS_SKIPPED, session=last_session)

        active = ScanRepo(session).has_active_run(watchlist_id)
        if active is not None:
            schedule_repo.record_run(
                status=STATUS_SKIPPED,
                session=last_session,
                error_code=str(ErrorCode.SCAN_ALREADY_RUNNING),
            )
            logger.info("Scheduled scan skipped: scan %s is already running", active.id)
            return ScheduledRun(
                status=STATUS_SKIPPED,
                session=last_session,
                error_code=str(ErrorCode.SCAN_ALREADY_RUNNING),
            )

        scan = await run_scan(
            session,
            watchlist_id=watchlist_id,
            sync=True,
            strategy_id=strategy_id,
            provider_factory=factory,
            now=moment,
            settings=config,
        )
        schedule_repo.record_run(status=scan.status, session=latest, error_code=None)
        logger.info("Scheduled scan %s finished with status %s", scan.id, scan.status)
        return ScheduledRun(status=scan.status, session=latest, scan_id=scan.id)


class ScanScheduler:
    """Owns the APScheduler instance and the single cron job."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        provider_factory: ProviderFactory | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._provider_factory = provider_factory
        self._scheduler = AsyncIOScheduler(timezone=IST)

    @property
    def running(self) -> bool:
        return bool(self._scheduler.running)

    def start(self, time_of_day: str | None = None) -> bool:
        """Start the timer if this process owns it. Returns whether it started."""
        if not scheduler_enabled(self._settings):
            logger.info(
                "Scheduler not started (schedule_enabled=%s, %s=%s)",
                self._settings.schedule_enabled,
                RUN_SCHEDULER_ENV,
                os.environ.get(RUN_SCHEDULER_ENV, "1"),
            )
            return False
        self.schedule(time_of_day or self._settings.schedule_hhmm)
        if not self._scheduler.running:
            self._scheduler.start()
        logger.info("Scheduler started; next run at %s", self.next_run_at())
        return True

    def schedule(self, time_of_day: str) -> None:
        """(Re)install the weekday cron job at ``HH:MM`` IST."""
        hour, minute = _parse_hhmm(time_of_day)
        self._scheduler.add_job(
            self._run,
            CronTrigger(day_of_week="mon-fri", hour=hour, minute=minute, timezone=IST),
            id=JOB_ID,
            name="Scheduled market scan",
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
            replace_existing=True,
        )

    def unschedule(self) -> None:
        """Remove the job, leaving the scheduler itself running."""
        if self._scheduler.get_job(JOB_ID) is not None:
            self._scheduler.remove_job(JOB_ID)

    def apply(self, *, enabled: bool, time_of_day: str) -> None:
        """Match the timer to the stored schedule after a settings change."""
        if not self._scheduler.running:
            return
        if enabled:
            self.schedule(time_of_day)
        else:
            self.unschedule()

    def next_run_at(self) -> datetime | None:
        """When the job fires next, or ``None`` when it is not scheduled."""
        if not self._scheduler.running:
            return None
        job = self._scheduler.get_job(JOB_ID)
        return getattr(job, "next_run_time", None) if job is not None else None

    def shutdown(self) -> None:
        if self._scheduler.running:
            self._scheduler.shutdown(wait=False)

    async def _run(self) -> None:
        try:
            await run_scheduled_scan(
                provider_factory=self._provider_factory, settings=self._settings
            )
        except Exception:  # never let a job death kill the timer
            logger.exception("Scheduled scan raised an unhandled error")


def _parse_hhmm(value: str) -> tuple[int, int]:
    hour, _, minute = (value or "16:30").partition(":")
    try:
        return int(hour), int(minute)
    except ValueError:  # pragma: no cover - schema-validated upstream
        return 16, 30
