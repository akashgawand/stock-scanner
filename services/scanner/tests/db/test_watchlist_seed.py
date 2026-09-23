"""Portable watchlist seed validation and idempotent database installation."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import app.services.watchlist_seed as seed_module
import pytest
from app.db.models import Instrument
from app.db.repositories import InstrumentRepo, WatchlistRepo
from app.services.market_universe import UniverseSourceError
from app.services.watchlist_seed import _data_digest, load_seed, seed_watchlists
from sqlalchemy import update
from sqlalchemy.orm import Session

from .conftest import instrument_record

SEED = Path(__file__).resolve().parents[2] / "seeds" / "watchlist_presets.json"


def _seed_master(session: Session, payload: dict) -> None:
    InstrumentRepo(session).upsert_many(
        [
            instrument_record(
                row["sourceSymbol"],
                instrument_key=f"NSE_EQ|{row['isin']}",
                isin=row["isin"],
            )
            for row in payload["securities"]
        ]
    )


def test_committed_seed_is_complete_and_checksum_protected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = load_seed(SEED)

    assert len(payload["presets"]) == 77
    assert (
        len(next(row for row in payload["presets"] if row["slug"] == "nse2000")["memberIsins"])
        == 2000
    )
    assert len(payload["securities"]) == 2009
    assert payload["obsoletePresetSlugs"] == ["nse5000"]
    assert payload["sourceBatchSha256"] == (
        "6c2802218105060bac6ad8de3bb6c8bed4872f5540fa0f682aad08f95b62a029"
    )

    changed = dict(payload)
    changed["presets"] = [dict(row) for row in payload["presets"]]
    changed["presets"][0]["name"] = "Tampered"
    path = tmp_path / "changed.json"
    path.write_text(json.dumps(changed), encoding="utf-8")
    with pytest.raises(UniverseSourceError, match="checksum changed"):
        load_seed(path)

    incomplete = dict(payload)
    incomplete["presets"] = [row for row in payload["presets"] if row["slug"] != "nse2000"]
    incomplete["dataSha256"] = _data_digest(incomplete)
    monkeypatch.setattr(seed_module, "APPROVED_SEED_DATA_SHA256", incomplete["dataSha256"])
    path.write_text(json.dumps(incomplete), encoding="utf-8")
    with pytest.raises(UniverseSourceError, match="exact approved catalog"):
        load_seed(path)


def test_seed_is_atomic_shape_checked_and_idempotent(session: Session) -> None:
    payload = load_seed(SEED)
    _seed_master(session, payload)
    keys = [f"NSE_EQ|{row['isin']}" for row in payload["securities"]]
    obsolete = WatchlistRepo(session).create("NSE 5000", preset_slug="nse5000")
    WatchlistRepo(session).set_instruments(obsolete.id, keys[:2])

    first = seed_watchlists(session, payload)
    second = seed_watchlists(session, payload)

    assert (first.created, first.updated, first.deleted) == (77, 0, 1)
    assert (second.created, second.updated, second.deleted) == (0, 77, 0)
    assert first.memberships == second.memberships == 8790
    assert WatchlistRepo(session).get_by_preset_slug("nse5000") is None
    nse2000 = WatchlistRepo(session).get_by_preset_slug("nse2000")
    assert nse2000 is not None
    assert len(WatchlistRepo(session).instrument_keys(nse2000.id)) == 2000


def test_seed_refuses_a_complete_but_stale_instrument_master(session: Session) -> None:
    payload = load_seed(SEED)
    _seed_master(session, payload)
    session.execute(update(Instrument).values(refreshed_at=datetime.now(UTC) - timedelta(days=2)))
    session.flush()

    with pytest.raises(UniverseSourceError, match="master is stale"):
        seed_watchlists(session, payload)
    assert WatchlistRepo(session).list_all() == []
