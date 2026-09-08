"""Market-session window selection.

The scanner evaluates the **latest three completed market sessions**, and a
"session" here is a real NSE trading day, never a calendar day. The authoritative
list of trading days is whatever session dates the *benchmark* (Nifty 50) has
candles for: if the index did not trade, no stock traded, so weekends, exchange
holidays and unplanned closures drop out for free without this module carrying a
holiday table.

A session counts as *completed* only once the exchange day is finished and the
daily candle can no longer change. That cut-off is configurable
(``market_close_finalization_hhmm``, default 16:00 IST — a comfortable margin
after the 15:30 close). Scanning at 11:00 on a trading day therefore looks at the
three sessions *before* today; scanning at 16:30 on the same day includes today.

All comparisons happen in ``Asia/Kolkata``. A naive ``now`` is read as IST; an
aware ``now`` in any zone is converted to IST first.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from typing import Literal

from app.core.config import IST

__all__ = [
    "is_session_complete",
    "latest_completed_sessions",
    "latest_completed_weekly_sessions",
    "parse_finalization",
]


def parse_finalization(hhmm: str) -> time:
    """Parse ``"16:00"`` (or ``"16:00:00"``) into a :class:`datetime.time`."""
    raw = (hhmm or "").strip()
    parts = raw.split(":")
    if len(parts) not in (2, 3):
        raise ValueError(f"invalid finalization time {hhmm!r}, expected HH:MM")
    try:
        numbers = [int(part) for part in parts]
    except ValueError as exc:
        raise ValueError(f"invalid finalization time {hhmm!r}, expected HH:MM") from exc

    hour, minute = numbers[0], numbers[1]
    second = numbers[2] if len(numbers) == 3 else 0
    if not (0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59):
        raise ValueError(f"invalid finalization time {hhmm!r}, out of range")
    return time(hour, minute, second)


def _to_ist(moment: datetime) -> datetime:
    """Interpret a naive datetime as IST, convert an aware one into IST."""
    if moment.tzinfo is None:
        return moment.replace(tzinfo=IST)
    return moment.astimezone(IST)


def is_session_complete(session_date: date, now_ist: datetime, finalization: time) -> bool:
    """True once ``session_date``'s daily candle is final and immutable.

    Completion is ``now >= session_date @ finalization`` in IST, so every session
    strictly older than today is complete and today's session only becomes
    complete after the cut-off.
    """
    now = _to_ist(now_ist)
    boundary = datetime.combine(session_date, finalization, tzinfo=IST)
    return now >= boundary


def candle_finalization(
    session_date: date, timeframe: Literal["day", "week"], finalization: time
) -> datetime:
    """Conservative completion boundary for provider daily / week-start bars."""
    day = session_date + timedelta(days=4) if timeframe == "week" else session_date
    return datetime.combine(day, finalization, tzinfo=IST)


def latest_completed_sessions(
    benchmark_sessions: Sequence[date],
    *,
    now_ist: datetime,
    count: int = 3,
    finalization: time = time(16, 0),
) -> tuple[date, ...]:
    """The newest ``count`` completed benchmark sessions, newest first.

    ``benchmark_sessions`` may arrive in any order and may contain duplicates or
    future dates; the result is de-duplicated, sorted newest-first and truncated
    to the sessions whose candles are final. It is shorter than ``count`` only
    when the benchmark simply does not have that many completed sessions.
    """
    if count <= 0:
        return ()

    unique = sorted({day for day in benchmark_sessions if day is not None}, reverse=True)
    completed: list[date] = []
    for day in unique:
        if is_session_complete(day, now_ist, finalization):
            completed.append(day)
        if len(completed) == count:
            break
    return tuple(completed)


def latest_completed_weekly_sessions(
    benchmark_sessions: Sequence[date],
    *,
    now_ist: datetime,
    count: int = 1,
    finalization: time = time(16, 0),
) -> tuple[date, ...]:
    """Newest provider weeks whose Friday finalization has passed."""
    if count <= 0:
        return ()

    now = _to_ist(now_ist)
    completed: list[date] = []
    for week_start in sorted(set(benchmark_sessions), reverse=True):
        boundary = datetime.combine(week_start + timedelta(days=4), finalization, tzinfo=IST)
        if now >= boundary:
            completed.append(week_start)
        if len(completed) == count:
            break
    return tuple(completed)
