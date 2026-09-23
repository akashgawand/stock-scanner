"""WatchlistRepo behaviour, including membership uniqueness and cascades."""

from __future__ import annotations

import pytest
from app.core.errors import NotFoundError
from app.db.models import WatchlistInstrument
from app.db.repositories import InstrumentRepo, WatchlistRepo
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .conftest import instrument_record


def test_create_get_and_list(session: Session) -> None:
    repo = WatchlistRepo(session)
    momentum = repo.create("Momentum")
    breakout = repo.create("Breakout")

    assert momentum.id is not None
    assert momentum.created_at.tzinfo is not None
    assert repo.get(momentum.id) is momentum
    assert repo.get(9999) is None
    assert repo.get_by_name("Momentum") is momentum
    assert repo.get_by_name("nope") is None
    assert [w.name for w in repo.list_all()] == ["Breakout", "Momentum"]
    assert breakout.name == "Breakout"


def test_preset_slug_is_stable_and_summaries_include_counts(session: Session) -> None:
    repo = WatchlistRepo(session)
    preset = repo.create("Nifty 200", preset_slug="nifty200")
    repo.set_instruments(preset.id, ["A", "B"])

    assert repo.get_by_preset_slug("nifty200") is preset
    assert repo.get_by_preset_slug("missing") is None
    assert repo.list_summaries() == [(preset, 2)]


def test_duplicate_name_is_rejected(session: Session) -> None:
    repo = WatchlistRepo(session)
    repo.create("Momentum")
    with pytest.raises(IntegrityError):
        repo.create("Momentum")
    session.rollback()


def test_set_instruments_replaces_the_whole_set(session: Session) -> None:
    repo = WatchlistRepo(session)
    watchlist = repo.create("Momentum")

    assert repo.set_instruments(watchlist.id, ["A", "B", "C"]) == 3
    assert repo.instrument_keys(watchlist.id) == ["A", "B", "C"]

    assert repo.set_instruments(watchlist.id, ["C", "D"]) == 2
    assert repo.instrument_keys(watchlist.id) == ["C", "D"]

    assert repo.set_instruments(watchlist.id, []) == 0
    assert repo.instrument_keys(watchlist.id) == []


def test_set_instruments_deduplicates_and_drops_blanks(session: Session) -> None:
    repo = WatchlistRepo(session)
    watchlist = repo.create("Momentum")
    assert repo.set_instruments(watchlist.id, ["A", "A", "", "B", "A"]) == 2
    assert repo.instrument_keys(watchlist.id) == ["A", "B"]


def test_add_instruments_only_counts_new_members(session: Session) -> None:
    repo = WatchlistRepo(session)
    watchlist = repo.create("Momentum")

    assert repo.add_instruments(watchlist.id, ["A", "B"]) == 2
    assert repo.add_instruments(watchlist.id, ["B", "C"]) == 1
    assert repo.add_instruments(watchlist.id, ["A", "B", "C"]) == 0
    assert repo.add_instruments(watchlist.id, []) == 0
    assert repo.instrument_keys(watchlist.id) == ["A", "B", "C"]


def test_membership_is_unique_per_watchlist(session: Session) -> None:
    repo = WatchlistRepo(session)
    watchlist = repo.create("Momentum")
    repo.set_instruments(watchlist.id, ["A"])

    session.add(WatchlistInstrument(watchlist_id=watchlist.id, instrument_key="A"))
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_same_key_may_live_in_two_watchlists(session: Session) -> None:
    repo = WatchlistRepo(session)
    first = repo.create("First")
    second = repo.create("Second")
    repo.set_instruments(first.id, ["A"])
    repo.set_instruments(second.id, ["A"])
    assert repo.instrument_keys(first.id) == ["A"]
    assert repo.instrument_keys(second.id) == ["A"]


def test_instruments_resolves_against_the_master(session: Session) -> None:
    InstrumentRepo(session).upsert_many([instrument_record("TCS"), instrument_record("RELIANCE")])
    repo = WatchlistRepo(session)
    watchlist = repo.create("Momentum")
    repo.set_instruments(watchlist.id, ["NSE_EQ|TCS", "NSE_EQ|RELIANCE", "NSE_EQ|UNKNOWN"])

    resolved = repo.instruments(watchlist.id)
    assert [i.symbol for i in resolved] == ["RELIANCE", "TCS"]


def test_touch_bumps_updated_at_in_place_and_on_disk(session: Session) -> None:
    repo = WatchlistRepo(session)
    watchlist = repo.create("Momentum")
    original = watchlist.updated_at

    repo.touch(watchlist.id)
    # The caller's instance is refreshed, not left stale.
    assert watchlist.updated_at >= original

    session.expire_all()
    assert repo.get(watchlist.id).updated_at >= original

    repo.touch(4242)  # no such watchlist: silently ignored


def test_set_instruments_touches_the_watchlist(session: Session) -> None:
    repo = WatchlistRepo(session)
    watchlist = repo.create("Momentum")
    original = watchlist.updated_at

    repo.set_instruments(watchlist.id, ["A"])
    assert watchlist.updated_at >= original


def test_missing_watchlist_raises_not_found(session: Session) -> None:
    repo = WatchlistRepo(session)
    with pytest.raises(NotFoundError):
        repo.set_instruments(4242, ["A"])
    with pytest.raises(NotFoundError):
        repo.add_instruments(4242, ["A"])


def test_delete_cascades_membership(session: Session) -> None:
    repo = WatchlistRepo(session)
    watchlist = repo.create("Momentum")
    repo.set_instruments(watchlist.id, ["A", "B"])

    assert repo.delete(watchlist.id) is True
    assert repo.delete(watchlist.id) is False
    assert session.scalar(select(func.count()).select_from(WatchlistInstrument)) == 0
