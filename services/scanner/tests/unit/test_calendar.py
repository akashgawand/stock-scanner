"""Market-session window selection.

Every date below is a real 2025 calendar date with its weekday spelled out in the
test name or comment, so the intent survives a future reader.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta

import pytest
from app.core.config import IST
from app.scans.calendar import (
    is_session_complete,
    latest_completed_sessions,
    latest_completed_weekly_sessions,
    parse_finalization,
)

FINAL = time(16, 0)

#: Mon 23 Jun -> Mon 30 Jun 2025, weekends absent because the index did not trade.
JUNE_SESSIONS = [
    date(2025, 6, 23),  # Mon
    date(2025, 6, 24),  # Tue
    date(2025, 6, 25),  # Wed
    date(2025, 6, 26),  # Thu
    date(2025, 6, 27),  # Fri
    date(2025, 6, 30),  # Mon
]

#: Fri 15 Aug 2025 is Independence Day - a weekday with no session at all.
AUGUST_SESSIONS = [
    date(2025, 8, 11),  # Mon
    date(2025, 8, 12),  # Tue
    date(2025, 8, 13),  # Wed
    date(2025, 8, 14),  # Thu
    # 15 Aug (Fri) - exchange holiday, deliberately absent
    date(2025, 8, 18),  # Mon
    date(2025, 8, 19),  # Tue
]


def ist(year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=IST)


# --------------------------------------------------------------------------- #
# parse_finalization
# --------------------------------------------------------------------------- #
def test_parse_finalization_hh_mm() -> None:
    assert parse_finalization("16:00") == time(16, 0)
    assert parse_finalization(" 09:15 ") == time(9, 15)
    assert parse_finalization("16:30:45") == time(16, 30, 45)


@pytest.mark.parametrize("bad", ["", "16", "16:00:00:00", "aa:bb", "24:00", "16:60"])
def test_parse_finalization_rejects_garbage(bad: str) -> None:
    with pytest.raises(ValueError, match="invalid finalization time"):
        parse_finalization(bad)


# --------------------------------------------------------------------------- #
# is_session_complete
# --------------------------------------------------------------------------- #
def test_session_incomplete_before_the_cut_off() -> None:
    assert is_session_complete(date(2025, 6, 30), ist(2025, 6, 30, 11, 0), FINAL) is False


def test_session_complete_exactly_at_the_cut_off() -> None:
    assert is_session_complete(date(2025, 6, 30), ist(2025, 6, 30, 16, 0), FINAL) is True


def test_session_complete_after_the_cut_off() -> None:
    assert is_session_complete(date(2025, 6, 30), ist(2025, 6, 30, 16, 30), FINAL) is True


def test_older_sessions_are_always_complete() -> None:
    assert is_session_complete(date(2025, 6, 27), ist(2025, 6, 30, 9, 0), FINAL) is True


def test_future_sessions_are_never_complete() -> None:
    assert is_session_complete(date(2025, 7, 1), ist(2025, 6, 30, 23, 59), FINAL) is False


def test_naive_now_is_read_as_ist() -> None:
    naive = datetime(2025, 6, 30, 16, 30)
    assert is_session_complete(date(2025, 6, 30), naive, FINAL) is True


def test_aware_non_ist_now_is_converted() -> None:
    """11:30 UTC == 17:00 IST, so the 16:00 IST session is already complete."""
    utc = datetime(2025, 6, 30, 11, 30, tzinfo=UTC)
    assert is_session_complete(date(2025, 6, 30), utc, FINAL) is True

    earlier = datetime(2025, 6, 30, 9, 0, tzinfo=UTC)  # 14:30 IST
    assert is_session_complete(date(2025, 6, 30), earlier, FINAL) is False


# --------------------------------------------------------------------------- #
# latest_completed_sessions
# --------------------------------------------------------------------------- #
def test_market_still_open_uses_the_previous_three_sessions() -> None:
    """Scanning at 11:00 on Mon 30 Jun: today's candle can still change."""
    result = latest_completed_sessions(
        JUNE_SESSIONS, now_ist=ist(2025, 6, 30, 11, 0), finalization=FINAL
    )
    assert result == (date(2025, 6, 27), date(2025, 6, 26), date(2025, 6, 25))


def test_scan_after_finalisation_includes_today() -> None:
    result = latest_completed_sessions(
        JUNE_SESSIONS, now_ist=ist(2025, 6, 30, 16, 30), finalization=FINAL
    )
    assert result == (date(2025, 6, 30), date(2025, 6, 27), date(2025, 6, 26))


def test_weekend_scan_uses_the_last_three_weekday_sessions() -> None:
    """Sat 5 Jul: Saturday and Sunday are calendar days, never sessions."""
    july = [
        date(2025, 6, 30),
        date(2025, 7, 1),
        date(2025, 7, 2),
        date(2025, 7, 3),
        date(2025, 7, 4),
    ]
    result = latest_completed_sessions(july, now_ist=ist(2025, 7, 5, 10, 0), finalization=FINAL)
    assert result == (date(2025, 7, 4), date(2025, 7, 3), date(2025, 7, 2))


def test_exchange_holiday_is_skipped_not_counted() -> None:
    """Scanning Mon 18 Aug at 11:00 - 15 Aug (holiday), 16/17 (weekend) all skipped."""
    result = latest_completed_sessions(
        AUGUST_SESSIONS, now_ist=ist(2025, 8, 18, 11, 0), finalization=FINAL
    )
    assert result == (date(2025, 8, 14), date(2025, 8, 13), date(2025, 8, 12))
    assert date(2025, 8, 15) not in result


def test_calendar_days_are_never_invented() -> None:
    """A three-week benchmark gap yields the session before it, not a calendar day."""
    sessions = [date(2025, 5, 2), date(2025, 5, 5), date(2025, 6, 2), date(2025, 6, 3)]
    result = latest_completed_sessions(sessions, now_ist=ist(2025, 6, 4, 17, 0), finalization=FINAL)
    assert result == (date(2025, 6, 3), date(2025, 6, 2), date(2025, 5, 5))
    for day in result:
        assert day in sessions


def test_unsorted_and_duplicated_input_is_normalised() -> None:
    noisy = [
        date(2025, 6, 26),
        date(2025, 6, 30),
        date(2025, 6, 27),
        date(2025, 6, 30),
        date(2025, 6, 25),
        date(2025, 6, 26),
    ]
    result = latest_completed_sessions(noisy, now_ist=ist(2025, 6, 30, 17, 0), finalization=FINAL)
    assert result == (date(2025, 6, 30), date(2025, 6, 27), date(2025, 6, 26))


def test_future_dated_benchmark_rows_are_excluded() -> None:
    polluted = [*JUNE_SESSIONS, date(2025, 7, 1), date(2025, 7, 2)]
    result = latest_completed_sessions(
        polluted, now_ist=ist(2025, 6, 30, 17, 0), finalization=FINAL
    )
    assert result == (date(2025, 6, 30), date(2025, 6, 27), date(2025, 6, 26))


def test_result_is_shorter_when_the_benchmark_is_short() -> None:
    result = latest_completed_sessions(
        [date(2025, 6, 26), date(2025, 6, 27)],
        now_ist=ist(2025, 6, 30, 17, 0),
        finalization=FINAL,
    )
    assert result == (date(2025, 6, 27), date(2025, 6, 26))


def test_empty_benchmark_gives_empty_window() -> None:
    assert latest_completed_sessions([], now_ist=ist(2025, 6, 30, 17, 0)) == ()


def test_count_can_be_widened_or_disabled() -> None:
    four = latest_completed_sessions(
        JUNE_SESSIONS, now_ist=ist(2025, 6, 30, 17, 0), count=4, finalization=FINAL
    )
    assert four == (
        date(2025, 6, 30),
        date(2025, 6, 27),
        date(2025, 6, 26),
        date(2025, 6, 25),
    )
    assert latest_completed_sessions(JUNE_SESSIONS, now_ist=ist(2025, 6, 30, 17, 0), count=0) == ()


def test_custom_finalisation_time_shifts_the_window() -> None:
    at_1520 = ist(2025, 6, 30, 15, 20)
    assert latest_completed_sessions(JUNE_SESSIONS, now_ist=at_1520, finalization=time(15, 0))[
        0
    ] == date(2025, 6, 30)
    assert latest_completed_sessions(JUNE_SESSIONS, now_ist=at_1520, finalization=time(16, 0))[
        0
    ] == date(2025, 6, 27)


def test_window_is_strictly_newest_first() -> None:
    result = latest_completed_sessions(
        JUNE_SESSIONS, now_ist=ist(2025, 6, 30, 17, 0), finalization=FINAL
    )
    assert list(result) == sorted(result, reverse=True)
    assert result[0] - result[-1] > timedelta(0)


def test_current_provider_week_is_excluded_until_friday_finalization() -> None:
    weeks = [date(2025, 6, 16), date(2025, 6, 23), date(2025, 6, 30)]

    before_close = latest_completed_weekly_sessions(
        weeks, now_ist=ist(2025, 7, 4, 15, 59), finalization=FINAL
    )
    after_close = latest_completed_weekly_sessions(
        weeks, now_ist=ist(2025, 7, 4, 16, 0), finalization=FINAL
    )

    assert before_close == (date(2025, 6, 23),)
    assert after_close == (date(2025, 6, 30),)
