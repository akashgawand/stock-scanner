"""Instrument master and watchlist routes."""

from __future__ import annotations

import httpx
import pytest
import respx
from app.api.v1.routes import watchlists
from app.core.config import reset_settings_cache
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


@respx.mock
def test_preset_watchlist_downloads_symbols_and_refreshes_existing(
    client: TestClient, db: Session
) -> None:
    seed_instruments(db, [instrument_record("ACME"), instrument_record("BETA")])
    respx.get("https://www.niftyindices.com/IndexConstituent/ind_nifty100list.csv").mock(
        return_value=httpx.Response(
            200,
            text=(
                "Company Name,Industry,Symbol,Series,ISIN Code\n"
                "Acme Ltd.,Capital Goods,ACME,EQ,INE000000001\n"
                "Beta Ltd.,Financial Services,BETA,EQ,INE000000002\n"
            ),
        )
    )

    first = client.post("/api/v1/watchlists/presets/nifty100").json()
    second = client.post("/api/v1/watchlists/presets/nifty100").json()

    assert first["id"] == second["id"]
    assert second["name"] == "Nifty 100"
    assert second["instrumentCount"] == 2
    assert [item["symbol"] for item in second["instruments"]] == ["ACME", "BETA"]
    assert [item["name"] for item in client.get("/api/v1/watchlists").json()["watchlists"]] == [
        "Nifty 100"
    ]


def _mock_bulk_preset_seeds(nifty500: str = "ACME", microcap: str = "BETA") -> None:
    """Stub the index CSVs every bulk preset seeds from."""
    respx.get("https://www.niftyindices.com/IndexConstituent/ind_nifty500list.csv").mock(
        return_value=httpx.Response(200, text=f"Symbol\n{nifty500}\n")
    )
    respx.get("https://www.niftyindices.com/IndexConstituent/ind_niftymicrocap250_list.csv").mock(
        return_value=httpx.Response(200, text=f"Symbol\n{microcap}\n")
    )


@respx.mock
def test_nse_2000_preset_starts_with_official_total_market_and_fills_from_master(
    client: TestClient, db: Session
) -> None:
    seed_instruments(
        db,
        [instrument_record("ACME"), instrument_record("BETA"), instrument_record("GAMMA")],
    )
    _mock_bulk_preset_seeds()

    body = client.post("/api/v1/watchlists/presets/nse2000").json()

    assert body["name"] == "NSE 2000"
    assert body["instrumentCount"] == 3
    assert {item["symbol"] for item in body["instruments"]} == {"ACME", "BETA", "GAMMA"}


@respx.mock
def test_nse_5000_preset_is_a_watchlist_of_its_own(client: TestClient, db: Session) -> None:
    seed_instruments(
        db,
        [instrument_record("ACME"), instrument_record("BETA"), instrument_record("GAMMA")],
    )
    _mock_bulk_preset_seeds()

    nse2000 = client.post("/api/v1/watchlists/presets/nse2000").json()
    nse5000 = client.post("/api/v1/watchlists/presets/nse5000").json()

    assert nse5000["name"] == "NSE 5000"
    assert nse5000["id"] != nse2000["id"]
    assert nse5000["instrumentCount"] == 3
    assert {item["symbol"] for item in nse5000["instruments"]} == {"ACME", "BETA", "GAMMA"}


@respx.mock
def test_bulk_presets_pull_in_the_narrower_nse_equity_series(
    client: TestClient, db: Session
) -> None:
    """SME and trade-for-trade shares are equities; government securities are not."""
    seed_instruments(
        db,
        [
            instrument_record("ACME"),
            instrument_record("SMECO", instrument_type="SM"),
            instrument_record("T2TCO", instrument_type="BE"),
            instrument_record("GOISEC", instrument_type="SG"),
        ],
    )
    _mock_bulk_preset_seeds(microcap="ACME")

    body = client.post("/api/v1/watchlists/presets/nse5000").json()

    symbols = {item["symbol"] for item in body["instruments"]}
    assert {"ACME", "SMECO", "T2TCO"} <= symbols
    assert "GOISEC" not in symbols


@respx.mock
def test_a_bulk_preset_target_is_independent_of_the_global_cap(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Raising MAX_SYMBOLS_PER_WATCHLIST must not inflate the smaller preset."""
    seed_instruments(db, [instrument_record(f"SYM{index:03d}") for index in range(6)])
    _mock_bulk_preset_seeds(nifty500="SYM000", microcap="SYM001")
    monkeypatch.setitem(watchlists.BULK_PRESETS, "nse2000", watchlists.BulkPreset("NSE 2000", 2))

    small = client.post("/api/v1/watchlists/presets/nse2000").json()
    large = client.post("/api/v1/watchlists/presets/nse5000").json()

    assert small["instrumentCount"] == 2
    assert {item["symbol"] for item in small["instruments"]} == {"SYM000", "SYM001"}
    assert large["instrumentCount"] == 6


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
