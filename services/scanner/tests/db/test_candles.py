"""CandleRepo behaviour: upserts, corrections, batching and float normalisation."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta

from app.core.config import IST
from app.db.models import DailyCandle, Instrument, WeeklyCandle
from app.db.repositories import CandleRepo, InstrumentRepo
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .conftest import candle, instrument_record

ACME = "NSE_EQ|ACME"
BETA = "NSE_EQ|BETA"


def test_finalized_loading_rejects_prefinalization_snapshots_before_limiting(
    session: Session,
) -> None:
    _instruments(session)
    repo = CandleRepo(session, "week")
    old = replace(candle(ACME, date(2026, 8, 24)), fetched_at=datetime(2026, 8, 28, 17, tzinfo=IST))
    provisional = replace(
        candle(ACME, date(2026, 8, 31)), fetched_at=datetime(2026, 9, 4, 8, tzinfo=IST)
    )
    repo.upsert_many([old, provisional])
    now = datetime(2026, 9, 7, 9, tzinfo=IST)
    assert [c.session_date for c in repo.load_candles(ACME, limit=1, completed_at=now)] == [
        old.session_date
    ]
    assert repo.load_sessions(ACME, completed_at=now) == [old.session_date]
    repo.upsert_many([replace(provisional, fetched_at=datetime(2026, 9, 4, 17, tzinfo=IST))])
    assert (
        repo.load_candles(ACME, limit=1, completed_at=now)[0].session_date
        == provisional.session_date
    )


def test_daily_finalization_and_as_of_cutoff(session: Session) -> None:
    _instruments(session)
    repo = CandleRepo(session)
    day = date(2026, 9, 4)
    repo.upsert_many([replace(candle(ACME, day), fetched_at=datetime(2026, 9, 4, 17, tzinfo=IST))])
    assert repo.load_candles(ACME, completed_at=datetime(2026, 9, 4, 15, tzinfo=IST)) == []
    assert len(repo.load_candles(ACME, completed_at=datetime(2026, 9, 4, 17, tzinfo=IST))) == 1
    assert repo.load_candles(ACME, through=date(2026, 9, 3)) == []


def _instruments(session: Session) -> None:
    InstrumentRepo(session).upsert_many(
        [
            instrument_record("ACME", instrument_key=ACME),
            instrument_record("BETA", instrument_key=BETA),
        ]
    )


def _series(instrument_key: str, start: date, count: int, symbol: str = "ACME") -> list:
    return [
        candle(instrument_key, start + timedelta(days=i), symbol=symbol, close=100.0 + i)
        for i in range(count)
    ]


def test_upsert_inserts_and_counts(session: Session) -> None:
    _instruments(session)
    repo = CandleRepo(session)
    assert repo.upsert_many(_series(ACME, date(2024, 1, 1), 5)) == 5
    assert repo.count_for(ACME) == 5
    assert repo.upsert_many([]) == 0


def test_upsert_same_session_updates_instead_of_duplicating(session: Session) -> None:
    """The incremental-sync overlap window must correct, not duplicate."""
    _instruments(session)
    repo = CandleRepo(session)
    day = date(2024, 3, 1)

    repo.upsert_many([candle(ACME, day, close=100.0, volume=1_000)])
    repo.upsert_many([candle(ACME, day, close=123.456789, volume=2_500)])

    assert repo.count_for(ACME) == 1
    total = session.scalar(
        select(func.count()).select_from(DailyCandle).where(DailyCandle.session_date == day)
    )
    assert total == 1

    rows = repo.load_candles(ACME)
    assert len(rows) == 1
    assert rows[0].close == 123.456789
    assert rows[0].volume == 2500.0


def test_weekly_candles_are_stored_separately_from_daily_candles(session: Session) -> None:
    _instruments(session)
    day = date(2024, 3, 4)
    CandleRepo(session).upsert_many([candle(ACME, day, close=100.0)])
    weekly = CandleRepo(session, "week")
    weekly.upsert_many([candle(ACME, day, close=125.0)])

    assert CandleRepo(session).load_candles(ACME)[0].close == 100.0
    assert weekly.load_candles(ACME)[0].close == 125.0
    assert session.scalar(select(func.count()).select_from(DailyCandle)) == 1
    assert session.scalar(select(func.count()).select_from(WeeklyCandle)) == 1


def test_upsert_dedupes_duplicate_sessions_in_one_batch(session: Session) -> None:
    _instruments(session)
    repo = CandleRepo(session)
    day = date(2024, 3, 1)
    written = repo.upsert_many([candle(ACME, day, close=10.0), candle(ACME, day, close=20.0)])
    assert written == 1
    assert repo.load_candles(ACME)[0].close == 20.0


def test_batched_upsert_of_more_than_two_thousand_candles(session: Session) -> None:
    _instruments(session)
    repo = CandleRepo(session)
    batch = _series(ACME, date(2015, 1, 1), 2500)

    assert repo.upsert_many(batch) == 2500
    assert repo.count_for(ACME) == 2500

    # Re-running the exact same batch corrects in place; still 2500 rows.
    assert repo.upsert_many(batch) == 2500
    assert repo.count_for(ACME) == 2500


def test_load_candles_is_ascending_and_returns_floats(session: Session) -> None:
    _instruments(session)
    repo = CandleRepo(session)
    days = [date(2024, 1, 5), date(2024, 1, 2), date(2024, 1, 3)]
    repo.upsert_many([candle(ACME, day, close=100.0 + i) for i, day in enumerate(days)])

    rows = repo.load_candles(ACME)
    assert [r.session_date for r in rows] == sorted(days)

    row = rows[0]
    assert isinstance(row.close, float)
    assert isinstance(row.open, float)
    assert isinstance(row.high, float)
    assert isinstance(row.low, float)
    assert isinstance(row.volume, float)
    assert isinstance(row.session_date, date)


def test_load_candles_limit_takes_the_most_recent_bars(session: Session) -> None:
    _instruments(session)
    repo = CandleRepo(session)
    repo.upsert_many(_series(ACME, date(2024, 1, 1), 10))

    rows = repo.load_candles(ACME, limit=3)
    assert [r.session_date for r in rows] == [
        date(2024, 1, 8),
        date(2024, 1, 9),
        date(2024, 1, 10),
    ]
    assert repo.load_candles(ACME, limit=0) == []
    assert repo.load_candles("NSE_EQ|NOPE") == []


def test_session_boundaries(session: Session) -> None:
    _instruments(session)
    repo = CandleRepo(session)
    repo.upsert_many(_series(ACME, date(2024, 1, 1), 4))
    repo.upsert_many(_series(BETA, date(2024, 2, 1), 2, symbol="BETA"))

    assert repo.first_session(ACME) == date(2024, 1, 1)
    assert repo.latest_session(ACME) == date(2024, 1, 4)
    assert repo.latest_session("NSE_EQ|NOPE") is None
    assert repo.first_session("NSE_EQ|NOPE") is None

    assert repo.latest_sessions([ACME, BETA, "NSE_EQ|NOPE"]) == {
        ACME: date(2024, 1, 4),
        BETA: date(2024, 2, 2),
    }
    assert repo.latest_sessions([]) == {}

    assert repo.counts_for([ACME, BETA, "NSE_EQ|NOPE"]) == {ACME: 4, BETA: 2, "NSE_EQ|NOPE": 0}
    assert repo.counts_for([]) == {}

    assert repo.load_sessions(ACME) == [
        date(2024, 1, 1),
        date(2024, 1, 2),
        date(2024, 1, 3),
        date(2024, 1, 4),
    ]


def test_status_reports_every_requested_key(session: Session) -> None:
    _instruments(session)
    repo = CandleRepo(session)
    repo.upsert_many(_series(ACME, date(2024, 1, 1), 3))

    rows = repo.status([BETA, ACME, "NSE_EQ|UNKNOWN"])
    assert [r.instrument_key for r in rows] == [BETA, ACME, "NSE_EQ|UNKNOWN"]

    beta, acme, unknown = rows
    assert (beta.symbol, beta.candle_count) == ("BETA", 0)
    assert beta.first_session is None and beta.latest_session is None

    assert acme.symbol == "ACME"
    assert acme.candle_count == 3
    assert acme.first_session == date(2024, 1, 1)
    assert acme.latest_session == date(2024, 1, 3)

    # No instrument-master row and no candles: falls back to the key itself.
    assert unknown.symbol == "NSE_EQ|UNKNOWN"
    assert unknown.candle_count == 0

    assert repo.status([]) == []


def test_open_interest_round_trips_and_may_be_null(session: Session) -> None:
    _instruments(session)
    repo = CandleRepo(session)
    repo.upsert_many(
        [
            candle(ACME, date(2024, 1, 1), open_interest=None),
            candle(ACME, date(2024, 1, 2), open_interest=42.5),
        ]
    )
    stored = session.scalars(select(DailyCandle).order_by(DailyCandle.session_date)).all()
    assert stored[0].open_interest is None
    assert float(stored[1].open_interest) == 42.5


def test_deleting_an_instrument_cascades_to_candles(session: Session) -> None:
    _instruments(session)
    repo = CandleRepo(session)
    repo.upsert_many(_series(ACME, date(2024, 1, 1), 3))
    repo.upsert_many(_series(BETA, date(2024, 1, 1), 2, symbol="BETA"))

    instrument = session.scalars(select(Instrument).where(Instrument.instrument_key == ACME)).one()
    session.delete(instrument)
    session.flush()

    assert repo.count_for(ACME) == 0
    assert repo.count_for(BETA) == 2


def test_timestamps_come_back_utc_aware(session: Session) -> None:
    _instruments(session)
    CandleRepo(session).upsert_many([candle(ACME, date(2024, 1, 1))])
    stored = session.scalars(select(DailyCandle)).one()
    assert stored.timestamp.tzinfo is not None
    assert stored.fetched_at.tzinfo is not None
    assert stored.timestamp.utcoffset() == timedelta(0)
