"""Instrument master and watchlist routes."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import respx
from app.api.v1.routes import watchlists
from app.core.config import reset_settings_cache
from app.services.preset_refresh import CatalogEntry, PreparedPreset
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.api.conftest import (
    BENCHMARK_KEY,
    BENCHMARK_RECORD,
    INSTRUMENTS_URL,
    gzipped_master,
    instrument_record,
    seed_instruments,
)

EQUITY_ROW = {
    "instrument_key": "NSE_EQ|INE002A01018",
    "segment": "NSE_EQ",
    "exchange": "NSE",
    "trading_symbol": "RELIANCE",
    "name": "Reliance Industries",
    "instrument_type": "EQ",
    "isin": "INE002A01018",
}
INDEX_ROW = {
    "instrument_key": BENCHMARK_KEY,
    "segment": "NSE_INDEX",
    "exchange": "NSE_INDEX",
    "trading_symbol": "NIFTY 50",
    "name": "Nifty 50",
    "instrument_type": "INDEX",
}
DERIVATIVE_ROW = {
    "instrument_key": "NSE_FO|54321",
    "segment": "NSE_FO",
    "exchange": "NSE_FO",
    "trading_symbol": "RELIANCE25AUGFUT",
    "name": "Reliance Futures",
    "instrument_type": "FUT",
}


# --------------------------------------------------------------------------- #
# refresh
# --------------------------------------------------------------------------- #
@respx.mock
def test_refresh_stores_nse_rows_and_resolves_the_benchmark(raw_client: TestClient) -> None:
    respx.get(INSTRUMENTS_URL).mock(
        return_value=httpx.Response(
            200, content=gzipped_master([EQUITY_ROW, INDEX_ROW, DERIVATIVE_ROW])
        )
    )

    response = raw_client.post("/api/v1/instruments/refresh")

    assert response.status_code == 200
    body = response.json()
    assert body["provider"] == "UPSTOX"
    assert body["total"] == 3
    assert body["stored"] == 2  # the derivative is filtered out
    assert body["benchmarkInstrumentKey"] == BENCHMARK_KEY
    assert body["refreshedAt"]

    found = raw_client.get("/api/v1/instruments/search", params={"q": "RELIANCE"}).json()
    assert [item["symbol"] for item in found["results"]] == ["RELIANCE"]


@respx.mock
def test_refresh_refuses_a_master_without_the_benchmark(raw_client: TestClient) -> None:
    respx.get(INSTRUMENTS_URL).mock(
        return_value=httpx.Response(200, content=gzipped_master([EQUITY_ROW]))
    )

    response = raw_client.post("/api/v1/instruments/refresh")

    assert response.status_code == 502
    assert response.json()["error"]["code"] == "BENCHMARK_NOT_RESOLVED"


# --------------------------------------------------------------------------- #
# search
# --------------------------------------------------------------------------- #
def test_search_ranks_exact_symbols_first(client: TestClient, db: Session) -> None:
    seed_instruments(
        db,
        [
            instrument_record("ACME"),
            instrument_record("ACMETECH"),
            instrument_record("BETA", name="Acme Beta Holdings"),
        ],
    )

    body = client.get("/api/v1/instruments/search", params={"q": "acme"}).json()

    assert body["query"] == "acme"
    assert next(item["symbol"] for item in body["results"]) == "ACME"
    assert {item["symbol"] for item in body["results"]} == {"ACME", "ACMETECH", "BETA"}


def test_search_honours_the_limit(client: TestClient, db: Session) -> None:
    seed_instruments(db, [instrument_record(f"SYM{n}") for n in range(10)])

    body = client.get("/api/v1/instruments/search", params={"q": "SYM", "limit": 3}).json()

    assert len(body["results"]) == 3


def test_search_requires_a_query(client: TestClient) -> None:
    response = client.get("/api/v1/instruments/search", params={"q": ""})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


# --------------------------------------------------------------------------- #
# watchlists
# --------------------------------------------------------------------------- #
def test_create_watchlist_resolves_symbols(client: TestClient, db: Session) -> None:
    seed_instruments(db, [instrument_record("ACME"), instrument_record("BETA"), BENCHMARK_RECORD])

    response = client.post(
        "/api/v1/watchlists", json={"name": "Core", "symbols": ["acme", " beta "]}
    )

    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "Core"
    assert body["instrumentCount"] == 2
    assert [item["symbol"] for item in body["instruments"]] == ["ACME", "BETA"]
    assert body["unresolved"] == []


def test_create_watchlist_reports_unknown_symbols(client: TestClient, db: Session) -> None:
    seed_instruments(db, [instrument_record("ACME")])

    body = client.post(
        "/api/v1/watchlists", json={"name": "Mixed", "symbols": ["ACME", "NOSUCH"]}
    ).json()

    assert body["instrumentCount"] == 1
    assert len(body["unresolved"]) == 1
    assert body["unresolved"][0]["input"] == "NOSUCH"
    assert body["unresolved"][0]["status"] == "NOT_FOUND"


def test_create_watchlist_never_guesses_an_ambiguous_symbol(
    client: TestClient, db: Session
) -> None:
    seed_instruments(
        db,
        [
            instrument_record("DUAL", instrument_key="NSE_EQ|DUAL"),
            instrument_record(
                "DUAL",
                instrument_key="NSE_INDEX|DUAL",
                segment="NSE_INDEX",
                instrument_type="INDEX",
            ),
        ],
    )

    body = client.post("/api/v1/watchlists", json={"name": "Ambiguous", "symbols": ["DUAL"]}).json()

    assert body["instrumentCount"] == 0
    unresolved = body["unresolved"][0]
    assert unresolved["status"] == "AMBIGUOUS"
    assert unresolved["instrument"] is None
    assert {item["instrumentKey"] for item in unresolved["candidates"]} == {
        "NSE_EQ|DUAL",
        "NSE_INDEX|DUAL",
    }


def test_duplicate_watchlist_name_conflicts(client: TestClient) -> None:
    client.post("/api/v1/watchlists", json={"name": "Core", "symbols": []})

    response = client.post("/api/v1/watchlists", json={"name": "Core", "symbols": []})

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "CONFLICT"


def test_list_read_and_delete_watchlists(client: TestClient, db: Session) -> None:
    seed_instruments(db, [instrument_record("ACME")])
    created = client.post("/api/v1/watchlists", json={"name": "Core", "symbols": ["ACME"]}).json()

    listed = client.get("/api/v1/watchlists").json()
    fetched = client.get(f"/api/v1/watchlists/{created['id']}").json()
    deleted = client.delete(f"/api/v1/watchlists/{created['id']}")

    assert [item["name"] for item in listed["watchlists"]] == ["Core"]
    assert fetched["id"] == created["id"]
    assert deleted.status_code == 204
    assert client.get("/api/v1/watchlists").json()["watchlists"] == []


def test_watchlist_summaries_omit_member_payload(client: TestClient, db: Session) -> None:
    seed_instruments(db, [instrument_record("ACME"), instrument_record("BETA")])
    created = client.post(
        "/api/v1/watchlists", json={"name": "Core", "symbols": ["ACME", "BETA"]}
    ).json()

    body = client.get("/api/v1/watchlists/summaries").json()

    assert body == {
        "watchlists": [
            {
                "id": created["id"],
                "name": "Core",
                "presetSlug": None,
                "createdAt": created["createdAt"],
                "updatedAt": created["updatedAt"],
                "instrumentCount": 2,
            }
        ]
    }


def test_preset_catalog_exposes_dynamic_groups(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        watchlists,
        "catalog",
        lambda source: (
            CatalogEntry("nse2000", "NSE 2000", "custom", "screened", "Screened", True),
            CatalogEntry("nifty-metal", "Nifty Metal", "sectoral", "official", "Exact", False),
        ),
    )

    response = client.get("/api/v1/watchlists/presets")

    assert response.status_code == 200
    assert [(item["slug"], item["group"]) for item in response.json()["presets"]] == [
        ("nse2000", "custom"),
        ("nifty-metal", "sectoral"),
    ]


def test_preset_watchlist_uses_stable_slug_and_refreshes_existing(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seed_instruments(db, [instrument_record("ACME"), instrument_record("BETA")])
    monkeypatch.setattr(
        watchlists,
        "prepare_preset",
        lambda slug, instruments, **kwargs: PreparedPreset(
            slug, "Nifty 100", ("NSE_EQ|ACME", "NSE_EQ|BETA"), ()
        ),
    )
    monkeypatch.setattr(watchlists, "write_audit", lambda prepared: tmp_path / "audit.json")

    first = client.post("/api/v1/watchlists/presets/nifty100").json()
    second = client.post("/api/v1/watchlists/presets/nifty100").json()

    assert first["id"] == second["id"]
    assert second["name"] == "Nifty 100"
    assert second["presetSlug"] == "nifty100"
    assert second["instrumentCount"] == 2
    assert [item["symbol"] for item in second["instruments"]] == ["ACME", "BETA"]
    assert [item["name"] for item in client.get("/api/v1/watchlists").json()["watchlists"]] == [
        "Nifty 100"
    ]


def test_preset_passes_supported_nse_share_series_to_builder(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seed_instruments(
        db,
        [
            instrument_record("ACME"),
            instrument_record("SMECO", instrument_type="SM"),
            instrument_record("T2TCO", instrument_type="BE"),
        ],
    )
    seen = []

    def prepare(slug, instruments, **kwargs):
        seen.extend(item.symbol for item in instruments)
        return PreparedPreset(slug, "NSE 2000", ("NSE_EQ|ACME",), ())

    monkeypatch.setattr(watchlists, "prepare_preset", prepare)
    monkeypatch.setattr(watchlists, "write_audit", lambda prepared: tmp_path / "audit.json")

    body = client.post("/api/v1/watchlists/presets/nse2000").json()

    assert body["name"] == "NSE 2000"
    assert body["instrumentCount"] == 1
    assert seen == ["ACME", "SMECO", "T2TCO"]


def test_unknown_or_retired_preset_is_not_found(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing(*args, **kwargs):
        raise watchlists.UniverseSourceError("watchlist preset 'nse5000' does not exist")

    monkeypatch.setattr(watchlists, "prepare_preset", missing)
    response = client.post("/api/v1/watchlists/presets/nse5000")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_preset_source_failure_preserves_existing_membership(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed_instruments(db, [instrument_record("ACME")])
    repo = watchlists.WatchlistRepo(db)
    saved = repo.create("NSE 2000", preset_slug="nse2000")
    repo.set_instruments(saved.id, ["NSE_EQ|ACME"])
    db.commit()

    def fail(*args, **kwargs):
        raise watchlists.UniverseSourceError("official source is stale")

    monkeypatch.setattr(watchlists, "prepare_preset", fail)
    response = client.post("/api/v1/watchlists/presets/nse2000")

    assert response.status_code == 502
    assert watchlists.WatchlistRepo(db).instrument_keys(saved.id) == ["NSE_EQ|ACME"]


def test_reading_a_missing_watchlist_is_a_404_envelope(client: TestClient) -> None:
    response = client.get("/api/v1/watchlists/4242")

    assert response.status_code == 404
    assert response.json() == {
        "error": {
            "code": "NOT_FOUND",
            "message": "Watchlist 4242 does not exist.",
            "details": {"watchlistId": 4242},
        }
    }


def test_replacing_symbols_accepts_symbols_and_instrument_keys(
    client: TestClient, db: Session
) -> None:
    seed_instruments(db, [instrument_record("ACME"), instrument_record("BETA")])
    created = client.post("/api/v1/watchlists", json={"name": "Core", "symbols": ["ACME"]}).json()

    body = client.put(
        f"/api/v1/watchlists/{created['id']}/symbols",
        json={"symbols": ["BETA"], "instrumentKeys": ["NSE_EQ|ACME", "NSE_EQ|GHOST"]},
    ).json()

    assert {item["symbol"] for item in body["instruments"]} == {"ACME", "BETA"}
    assert [item["input"] for item in body["unresolved"]] == ["NSE_EQ|GHOST"]


def test_watchlist_size_is_capped(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed_instruments(db, [instrument_record("ACME"), instrument_record("BETA")])
    monkeypatch.setenv("MAX_SYMBOLS_PER_WATCHLIST", "1")
    reset_settings_cache()

    response = client.post(
        "/api/v1/watchlists", json={"name": "TooBig", "symbols": ["ACME", "BETA"]}
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert response.json()["error"]["details"]["limit"] == 1
