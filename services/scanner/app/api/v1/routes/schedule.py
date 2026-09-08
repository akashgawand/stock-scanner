"""Scheduled-scan settings.

The schedule lives in one database row, so it survives a restart and can be
changed without touching the environment. ``nextRunAt`` is read from the live
APScheduler job rather than computed, which means it is ``null`` in a process
that does not own the timer - and that is the honest answer: *this* process will
not fire it. See :mod:`app.services.scheduler` for why only one process may.

``PUT`` patches only the fields that were actually sent. ``watchlistId: null``
is therefore a deliberate "scan nothing" rather than an accidental erase, and
omitting the field leaves it alone.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import SchedulerDep, SessionDep
from app.api.v1.schemas import ScheduleSettings, ScheduleUpdate
from app.core.errors import NotFoundError, ValidationError
from app.db.models import ScheduleConfig
from app.db.repositories import ScheduleRepo, WatchlistRepo
from app.scans.strategies import get_strategy
from app.services.scheduler import ScanScheduler

router = APIRouter(prefix="/schedule", tags=["schedule"])


def _to_schema(config: ScheduleConfig, scheduler: ScanScheduler | None) -> ScheduleSettings:
    return ScheduleSettings(
        enabled=config.enabled,
        time_of_day=config.time_of_day,
        timezone=config.timezone,
        watchlist_id=config.watchlist_id,
        strategy_id=config.strategy_id,
        last_run_at=config.last_run_at,
        last_run_session=config.last_run_session,
        last_run_status=config.last_run_status,
        last_run_error_code=config.last_run_error_code,
        next_run_at=scheduler.next_run_at() if scheduler is not None else None,
    )


def _validated_time(value: str) -> str:
    """Reject an impossible clock time.

    The schema's pattern only proves the shape ``\\d\\d:\\d\\d``, so ``25:99``
    would otherwise be stored and blow up when the row is read back.
    """
    hour, _, minute = value.partition(":")
    if not (hour.isdigit() and minute.isdigit()):
        raise ValidationError("timeOfDay must look like HH:MM, for example 16:30.")
    if not (0 <= int(hour) <= 23 and 0 <= int(minute) <= 59):
        raise ValidationError(
            "timeOfDay must be a valid 24-hour time, for example 16:30.",
            details={"timeOfDay": value},
        )
    return value


@router.get("", response_model=ScheduleSettings, summary="Read the scheduled-scan settings")
def get_schedule(session: SessionDep, scheduler: SchedulerDep) -> ScheduleSettings:
    return _to_schema(ScheduleRepo(session).get(), scheduler)


@router.put("", response_model=ScheduleSettings, summary="Change the scheduled-scan settings")
def update_schedule(
    payload: ScheduleUpdate,
    session: SessionDep,
    scheduler: SchedulerDep,
) -> ScheduleSettings:
    """Patch the schedule and re-point the timer this process owns."""
    sent = payload.model_fields_set
    changes: dict[str, object] = {}
    if "enabled" in sent and payload.enabled is not None:
        changes["enabled"] = payload.enabled
    if "time_of_day" in sent and payload.time_of_day is not None:
        changes["time_of_day"] = _validated_time(payload.time_of_day)
    if "watchlist_id" in sent:
        watchlist_id = payload.watchlist_id
        if watchlist_id is not None and WatchlistRepo(session).get(watchlist_id) is None:
            raise NotFoundError(
                f"Watchlist {watchlist_id} does not exist.",
                details={"watchlistId": watchlist_id},
            )
        changes["watchlist_id"] = watchlist_id
    if "strategy_id" in sent and payload.strategy_id is not None:
        changes["strategy_id"] = str(get_strategy(payload.strategy_id).id)

    repo = ScheduleRepo(session)
    config = repo.update(**changes) if changes else repo.get()
    if scheduler is not None:
        scheduler.apply(enabled=config.enabled, time_of_day=config.time_of_day)
    return _to_schema(config, scheduler)
