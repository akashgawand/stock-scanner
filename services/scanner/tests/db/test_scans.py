"""ScanRepo behaviour: lifecycle, concurrency guard, results and cascades."""

from __future__ import annotations

from datetime import date, timedelta
from uuid import uuid4

import pytest
from app.core.errors import NotFoundError
from app.db.base import utcnow
from app.db.models import ScanResult, ScanRun, ScanStatus
from app.db.repositories import ScanRepo, ScanResultInput, WatchlistRepo
from sqlalchemy import func, select
from sqlalchemy.orm import Session

SNAPSHOT = {
    "lookback_sessions": 3,
    "comparison_bars": 248,
    "bb_period": 20,
    "bb_std_dev": 2.5,
    "minimum_fast_lanes": 2,
    "symbols_requested": 7,
}


def test_create_run_captures_the_settings_snapshot(session: Session) -> None:
    run = ScanRepo(session).create_run(
        source="UPSTOX", watchlist_id=None, settings_snapshot=SNAPSHOT
    )

    assert run.id is not None
    assert run.status == ScanStatus.PENDING
    assert run.source == "UPSTOX"
    assert run.strategy_id == "purple_setup"
    assert run.strategy_config == {}
    assert run.created_at.tzinfo is not None
    assert run.sessions_checked == []
    assert run.lookback_sessions == 3
    assert run.comparison_bars == 248
    assert run.bb_period == 20
    assert run.bb_stddev == 2.5
    assert isinstance(run.bb_stddev, float)
    assert run.minimum_fast_lanes == 2
    assert run.symbols_requested == 7
    assert run.symbols_scanned == 0
    assert run.symbols_matched == 0


def test_create_run_persists_strategy_identity_and_config(session: Session) -> None:
    run = ScanRepo(session).create_run(
        source="UPSTOX",
        watchlist_id=None,
        settings_snapshot=SNAPSHOT,
        strategy_id="ema_golden_cross",
        strategy_config={"fastEma": 50, "slowEma": 200},
    )

    session.flush()
    session.expire_all()
    stored = ScanRepo(session).get_run(run.id)
    assert stored is not None
    assert stored.strategy_id == "ema_golden_cross"
    assert stored.strategy_config == {"fastEma": 50, "slowEma": 200}


def test_create_run_accepts_camel_case_and_falls_back_to_defaults(session: Session) -> None:
    repo = ScanRepo(session)
    camel = repo.create_run(
        source="CSV",
        watchlist_id=None,
        settings_snapshot={"bbStdDev": 1.5, "lookbackSessions": 5, "comparisonBars": 100},
    )
    assert camel.bb_stddev == 1.5
    assert camel.lookback_sessions == 5
    assert camel.comparison_bars == 100

    bare = repo.create_run(source="CSV", watchlist_id=None, settings_snapshot={})
    assert (bare.bb_period, bare.bb_stddev, bare.minimum_fast_lanes) == (20, 2.0, 2)
    assert (bare.lookback_sessions, bare.comparison_bars) == (3, 248)


def test_lifecycle_pending_running_completed(session: Session) -> None:
    repo = ScanRepo(session)
    run = repo.create_run(source="UPSTOX", watchlist_id=None, settings_snapshot=SNAPSHOT)

    repo.mark_running(run.id)
    session.expire_all()
    run = repo.get_run(run.id)
    assert run.status == ScanStatus.RUNNING
    assert run.started_at is not None
    assert run.heartbeat_at is not None

    started_at = run.started_at
    sessions = [date(2024, 5, 3), date(2024, 5, 2), date(2024, 5, 1)]
    repo.complete_run(
        run.id,
        status="COMPLETED",
        as_of_session=sessions[0],
        sessions_checked=sessions,
        scanned=7,
        matched=2,
    )
    session.expire_all()
    run = repo.get_run(run.id)

    assert run.status == ScanStatus.COMPLETED
    assert run.completed_at is not None
    assert run.started_at == started_at
    assert run.as_of_session == date(2024, 5, 3)
    assert run.sessions_checked == ["2024-05-03", "2024-05-02", "2024-05-01"]
    assert (run.symbols_scanned, run.symbols_matched) == (7, 2)
    assert run.error_summary is None


def test_complete_run_supports_partial_with_an_error_summary(session: Session) -> None:
    repo = ScanRepo(session)
    run = repo.create_run(source="UPSTOX", watchlist_id=None, settings_snapshot=SNAPSHOT)
    repo.complete_run(
        run.id,
        status="PARTIAL",
        as_of_session=date(2024, 5, 3),
        sessions_checked=[date(2024, 5, 3)],
        scanned=5,
        matched=1,
        error_summary="2 symbols failed to sync",
    )
    session.expire_all()
    stored = repo.get_run(run.id)
    assert stored.status == ScanStatus.PARTIAL
    assert stored.error_summary == "2 symbols failed to sync"


def test_complete_run_rejects_an_unknown_status(session: Session) -> None:
    repo = ScanRepo(session)
    run = repo.create_run(source="UPSTOX", watchlist_id=None, settings_snapshot=SNAPSHOT)
    with pytest.raises(ValueError):
        repo.complete_run(
            run.id,
            status="ALMOST",
            as_of_session=None,
            sessions_checked=[],
            scanned=0,
            matched=0,
        )


def test_fail_run(session: Session) -> None:
    repo = ScanRepo(session)
    run = repo.create_run(source="UPSTOX", watchlist_id=None, settings_snapshot=SNAPSHOT)
    repo.mark_running(run.id)
    repo.fail_run(run.id, "Upstox rate-limited the request.")

    session.expire_all()
    stored = repo.get_run(run.id)
    assert stored.status == ScanStatus.FAILED
    assert stored.error_summary == "Upstox rate-limited the request."
    assert stored.completed_at is not None


def test_heartbeat_updates_the_stamp_and_ignores_missing_runs(session: Session) -> None:
    repo = ScanRepo(session)
    run = repo.create_run(source="UPSTOX", watchlist_id=None, settings_snapshot=SNAPSHOT)
    repo.mark_running(run.id)

    stale = utcnow() - timedelta(minutes=30)
    run.heartbeat_at = stale
    session.flush()

    repo.heartbeat(run.id)
    assert run.heartbeat_at > stale  # caller's instance is refreshed in place

    session.expire_all()
    assert repo.get_run(run.id).heartbeat_at > stale

    repo.heartbeat(uuid4())  # no such run: silently ignored


def test_transitions_on_a_missing_run_raise_not_found(session: Session) -> None:
    repo = ScanRepo(session)
    ghost = uuid4()
    assert repo.get_run(ghost) is None
    with pytest.raises(NotFoundError):
        repo.mark_running(ghost)
    with pytest.raises(NotFoundError):
        repo.fail_run(ghost, "nope")


def test_list_and_latest_runs(session: Session) -> None:
    wl = WatchlistRepo(session).create("Momentum")
    repo = ScanRepo(session)

    first = repo.create_run(source="UPSTOX", watchlist_id=wl.id, settings_snapshot=SNAPSHOT)
    second = repo.create_run(source="UPSTOX", watchlist_id=None, settings_snapshot=SNAPSHOT)
    # created_at is generated per call; force a deterministic ordering.
    first.created_at = utcnow() - timedelta(minutes=5)
    second.created_at = utcnow()
    session.flush()

    assert [r.id for r in repo.list_runs()] == [second.id, first.id]
    assert [r.id for r in repo.list_runs(limit=1)] == [second.id]
    assert [r.id for r in repo.list_runs(watchlist_id=wl.id)] == [first.id]
    assert repo.latest_run().id == second.id
    assert repo.latest_run(watchlist_id=wl.id).id == first.id
    assert repo.latest_run(watchlist_id=999) is None


def test_has_active_run(session: Session) -> None:
    wl = WatchlistRepo(session).create("Momentum")
    repo = ScanRepo(session)

    assert repo.has_active_run(wl.id) is None
    assert repo.has_active_run(None) is None

    pending = repo.create_run(source="UPSTOX", watchlist_id=wl.id, settings_snapshot=SNAPSHOT)
    assert repo.has_active_run(wl.id).id == pending.id
    # A watchlist scan does not block an ad-hoc scan, or another watchlist.
    assert repo.has_active_run(None) is None
    assert repo.has_active_run(12345) is None

    repo.mark_running(pending.id)
    assert repo.has_active_run(wl.id).id == pending.id

    repo.complete_run(
        pending.id,
        status="COMPLETED",
        as_of_session=date(2024, 5, 3),
        sessions_checked=[date(2024, 5, 3)],
        scanned=1,
        matched=0,
    )
    assert repo.has_active_run(wl.id) is None

    adhoc = repo.create_run(source="CSV", watchlist_id=None, settings_snapshot=SNAPSHOT)
    assert repo.has_active_run(None).id == adhoc.id


def test_reap_stale_runs(session: Session) -> None:
    repo = ScanRepo(session)
    wl = WatchlistRepo(session).create("Momentum")

    stale = repo.create_run(source="UPSTOX", watchlist_id=wl.id, settings_snapshot=SNAPSHOT)
    fresh = repo.create_run(source="UPSTOX", watchlist_id=None, settings_snapshot=SNAPSHOT)
    repo.mark_running(stale.id)
    repo.mark_running(fresh.id)

    stale.heartbeat_at = utcnow() - timedelta(hours=3)
    session.flush()

    done = repo.create_run(source="CSV", watchlist_id=None, settings_snapshot=SNAPSHOT)
    repo.complete_run(
        done.id,
        status="COMPLETED",
        as_of_session=None,
        sessions_checked=[],
        scanned=0,
        matched=0,
    )
    done.completed_at = utcnow() - timedelta(hours=5)
    done.heartbeat_at = utcnow() - timedelta(hours=5)
    session.flush()

    assert repo.reap_stale_runs(60) == 1

    session.expire_all()
    assert repo.get_run(stale.id).status == ScanStatus.FAILED
    assert "heartbeat" in repo.get_run(stale.id).error_summary
    assert repo.get_run(fresh.id).status == ScanStatus.RUNNING
    assert repo.get_run(done.id).status == ScanStatus.COMPLETED

    # Nothing stale left.
    assert repo.reap_stale_runs(60) == 0


def test_save_results_and_filtering(session: Session) -> None:
    repo = ScanRepo(session)
    run = repo.create_run(source="UPSTOX", watchlist_id=None, settings_snapshot=SNAPSHOT)

    written = repo.save_results(
        run.id,
        [
            ScanResultInput(
                instrument_key="NSE_EQ|TCS",
                symbol="TCS",
                matched=True,
                latest_data_date=date(2024, 5, 3),
                calculation_payload={"setups": [{"date": "2024-05-03"}]},
            ),
            ScanResultInput(
                instrument_key="NSE_EQ|RELIANCE",
                symbol="RELIANCE",
                matched=False,
                diagnostic_code="NO_MATCH",
                diagnostic_message="No qualifying setup.",
                latest_data_date=date(2024, 5, 3),
            ),
        ],
    )
    assert written == 2
    assert repo.save_results(run.id, []) == 0

    everything = repo.results_for(run.id)
    assert [r.symbol for r in everything] == ["RELIANCE", "TCS"]
    assert [r.symbol for r in repo.results_for(run.id, matched=True)] == ["TCS"]
    assert [r.symbol for r in repo.results_for(run.id, matched=False)] == ["RELIANCE"]

    tcs = repo.results_for(run.id, matched=True)[0]
    assert tcs.calculation_payload == {"setups": [{"date": "2024-05-03"}]}
    assert tcs.latest_data_date == date(2024, 5, 3)
    assert tcs.created_at.tzinfo is not None

    reliance = repo.results_for(run.id, matched=False)[0]
    assert reliance.diagnostic_code == "NO_MATCH"
    assert reliance.calculation_payload == {}


def test_save_results_is_an_upsert(session: Session) -> None:
    repo = ScanRepo(session)
    run = repo.create_run(source="UPSTOX", watchlist_id=None, settings_snapshot=SNAPSHOT)

    repo.save_results(
        run.id, [ScanResultInput(instrument_key="NSE_EQ|TCS", symbol="TCS", matched=False)]
    )
    repo.save_results(
        run.id,
        [
            ScanResultInput(
                instrument_key="NSE_EQ|TCS",
                symbol="TCS",
                matched=True,
                calculation_payload={"fastCount": 3},
            )
        ],
    )

    results = repo.results_for(run.id)
    assert len(results) == 1
    assert results[0].matched is True
    assert results[0].calculation_payload == {"fastCount": 3}


def test_save_results_batches_large_payloads(session: Session) -> None:
    repo = ScanRepo(session)
    run = repo.create_run(source="UPSTOX", watchlist_id=None, settings_snapshot=SNAPSHOT)
    inputs = [
        ScanResultInput(instrument_key=f"NSE_EQ|SYM{i:04d}", symbol=f"SYM{i:04d}", matched=False)
        for i in range(2500)
    ]
    assert repo.save_results(run.id, inputs) == 2500
    assert len(repo.results_for(run.id)) == 2500


def test_deleting_a_run_cascades_to_results(session: Session) -> None:
    repo = ScanRepo(session)
    keep = repo.create_run(source="UPSTOX", watchlist_id=None, settings_snapshot=SNAPSHOT)
    drop = repo.create_run(source="UPSTOX", watchlist_id=None, settings_snapshot=SNAPSHOT)
    for run in (keep, drop):
        repo.save_results(
            run.id,
            [ScanResultInput(instrument_key="NSE_EQ|TCS", symbol="TCS", matched=True)],
        )

    session.delete(session.get(ScanRun, drop.id))
    session.flush()

    assert session.scalar(select(func.count()).select_from(ScanResult)) == 1
    assert repo.results_for(drop.id) == []
    assert len(repo.results_for(keep.id)) == 1


def test_deleting_a_watchlist_nulls_the_run_reference(session: Session) -> None:
    watchlists = WatchlistRepo(session)
    repo = ScanRepo(session)
    wl = watchlists.create("Momentum")
    run = repo.create_run(source="UPSTOX", watchlist_id=wl.id, settings_snapshot=SNAPSHOT)

    watchlists.delete(wl.id)
    session.expire_all()

    assert repo.get_run(run.id).watchlist_id is None
