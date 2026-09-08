"""InstrumentRepo behaviour."""

from __future__ import annotations

from datetime import UTC, datetime

from app.db.repositories import InstrumentRepo
from sqlalchemy.orm import Session

from .conftest import instrument_record


def _seed(repo: InstrumentRepo) -> int:
    return repo.upsert_many(
        [
            instrument_record("RELIANCE", isin="INE002A01018"),
            instrument_record("TCS", isin="INE467B01029"),
            instrument_record("TATAMOTORS", isin="INE155A01022"),
            instrument_record(
                "NIFTY 50",
                instrument_key="NSE_INDEX|Nifty 50",
                exchange="NSE_INDEX",
                segment="NSE_INDEX",
                instrument_type="INDEX",
                name="Nifty 50",
            ),
        ]
    )


def test_upsert_inserts_then_updates(session: Session) -> None:
    repo = InstrumentRepo(session)
    assert repo.upsert_many([instrument_record("RELIANCE")]) == 1
    assert repo.count() == 1

    updated = instrument_record("RELIANCE", name="Reliance Industries Ltd", isin="INE002A01018")
    assert repo.upsert_many([updated]) == 1

    stored = repo.get("NSE_EQ|RELIANCE")
    assert stored is not None
    assert stored.name == "Reliance Industries Ltd"
    assert stored.isin == "INE002A01018"
    assert repo.count() == 1


def test_upsert_dedupes_within_one_batch(session: Session) -> None:
    repo = InstrumentRepo(session)
    written = repo.upsert_many(
        [
            instrument_record("ACME", name="First"),
            instrument_record("ACME", name="Last"),
        ]
    )
    assert written == 1
    stored = repo.get("NSE_EQ|ACME")
    assert stored is not None
    assert stored.name == "Last"


def test_upsert_many_empty_is_noop(session: Session) -> None:
    assert InstrumentRepo(session).upsert_many([]) == 0


def test_get_and_get_many_preserve_request_order(session: Session) -> None:
    repo = InstrumentRepo(session)
    _seed(repo)

    assert repo.get("NSE_EQ|TCS") is not None
    assert repo.get("NSE_EQ|MISSING") is None

    keys = ["NSE_EQ|TCS", "NSE_EQ|RELIANCE", "NSE_EQ|NOPE", "NSE_EQ|TCS"]
    found = repo.get_many(keys)
    assert [i.instrument_key for i in found] == ["NSE_EQ|TCS", "NSE_EQ|RELIANCE"]
    assert repo.get_many([]) == []


def test_search_ranks_exact_symbol_first(session: Session) -> None:
    repo = InstrumentRepo(session)
    _seed(repo)

    results = repo.search("tata")
    assert [i.symbol for i in results] == ["TATAMOTORS"]

    results = repo.search("TCS")
    assert results[0].symbol == "TCS"

    # name match
    assert any(i.symbol == "RELIANCE" for i in repo.search("Limited"))
    # isin match
    assert [i.symbol for i in repo.search("INE467B01029")] == ["TCS"]
    # blank query
    assert repo.search("   ") == []


def test_search_honours_limit_and_active_only(session: Session) -> None:
    repo = InstrumentRepo(session)
    _seed(repo)
    repo.upsert_many([instrument_record("TATASTEEL", active=False)])

    assert len(repo.search("ta", limit=1)) == 1
    active_symbols = {i.symbol for i in repo.search("tata")}
    assert active_symbols == {"TATAMOTORS"}
    all_symbols = {i.symbol for i in repo.search("tata", active_only=False)}
    assert all_symbols == {"TATAMOTORS", "TATASTEEL"}


def test_search_treats_wildcards_literally(session: Session) -> None:
    repo = InstrumentRepo(session)
    _seed(repo)
    # "%" would otherwise match everything, and "T_S" would otherwise match "TCS".
    assert repo.search("%") == []
    assert repo.search("T_S") == []
    assert repo.search("%TCS%") == []
    # A literal underscore still matches, because instrument keys contain one.
    assert {i.symbol for i in repo.search("NSE_EQ|TCS")} == {"TCS"}


def test_resolve_symbol_returns_nse_equity_and_index(session: Session) -> None:
    repo = InstrumentRepo(session)
    _seed(repo)
    # A futures contract on the same symbol must not be a candidate.
    repo.upsert_many(
        [
            instrument_record(
                "RELIANCE",
                instrument_key="NSE_FO|RELIANCE24AUGFUT",
                exchange="NSE",
                segment="NSE_FO",
                instrument_type="FUT",
            )
        ]
    )

    resolved = repo.resolve_symbol("reliance")
    assert [i.instrument_key for i in resolved] == ["NSE_EQ|RELIANCE"]

    index = repo.resolve_symbol("NIFTY 50")
    assert [i.instrument_key for i in index] == ["NSE_INDEX|Nifty 50"]

    assert repo.resolve_symbol("  ") == []
    assert repo.resolve_symbol("UNLISTED") == []


def test_resolve_symbol_sorts_equity_before_index(session: Session) -> None:
    repo = InstrumentRepo(session)
    repo.upsert_many(
        [
            instrument_record(
                "SHARED",
                instrument_key="NSE_INDEX|SHARED",
                exchange="NSE_INDEX",
                segment="NSE_INDEX",
                instrument_type="INDEX",
            ),
            instrument_record("SHARED", instrument_key="NSE_EQ|SHARED"),
        ]
    )
    assert [i.instrument_type for i in repo.resolve_symbol("SHARED")] == ["EQ", "INDEX"]


def test_deactivate_missing(session: Session) -> None:
    repo = InstrumentRepo(session)
    _seed(repo)

    deactivated = repo.deactivate_missing("UPSTOX", {"NSE_EQ|RELIANCE", "NSE_EQ|TCS"})
    assert deactivated == 2

    session.expire_all()
    assert repo.get("NSE_EQ|TATAMOTORS").active is False
    assert repo.get("NSE_EQ|RELIANCE").active is True

    # Idempotent: nothing left to deactivate.
    assert repo.deactivate_missing("UPSTOX", {"NSE_EQ|RELIANCE", "NSE_EQ|TCS"}) == 0
    # A different provider's rows are untouched.
    assert repo.deactivate_missing("CSV", set()) == 0


def test_refreshed_at_and_count(session: Session) -> None:
    repo = InstrumentRepo(session)
    assert repo.refreshed_at("UPSTOX") is None

    before = datetime.now(UTC)
    _seed(repo)
    stamp = repo.refreshed_at("UPSTOX")

    assert stamp is not None
    assert stamp.tzinfo is not None
    assert stamp >= before.replace(microsecond=0)

    assert repo.count() == 4
    assert repo.count("UPSTOX") == 4
    assert repo.count("CSV") == 0
