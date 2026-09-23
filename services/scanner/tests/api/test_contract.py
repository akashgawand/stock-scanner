"""The API contract itself: routes, camelCase, and the one error envelope."""

from __future__ import annotations

import pytest
from app.api.v1.routes import health as health_route
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.api.conftest import (
    BENCHMARK_KEY,
    BENCHMARK_RECORD,
    BENCHMARK_SYMBOL,
    benchmark_series,
    instrument_record,
    matching_stock,
    seed_benchmark_state,
    seed_candles,
    seed_instruments,
    trading_dates,
)

#: Every route the frontend calls, exactly as it calls it.
EXPECTED_ROUTES: list[tuple[str, str]] = [
    ("get", "/health"),
    ("get", "/ready"),
    ("get", "/api/v1/auth/upstox/status"),
    ("get", "/api/v1/auth/upstox/start"),
    ("get", "/api/v1/auth/upstox/callback"),
    ("delete", "/api/v1/auth/upstox/connection"),
    ("post", "/api/v1/instruments/refresh"),
    ("get", "/api/v1/instruments/search"),
    ("post", "/api/v1/watchlists"),
    ("get", "/api/v1/watchlists"),
    ("get", "/api/v1/watchlists/{watchlist_id}"),
    ("put", "/api/v1/watchlists/{watchlist_id}/symbols"),
    ("delete", "/api/v1/watchlists/{watchlist_id}"),
    ("post", "/api/v1/data/sync"),
    ("get", "/api/v1/data/sync/active"),
    ("delete", "/api/v1/data/sync/{sync_id}"),
    ("get", "/api/v1/data/status"),
    ("get", "/api/v1/strategies"),
    ("post", "/api/v1/scans"),
    ("get", "/api/v1/scans"),
    ("get", "/api/v1/scans/latest"),
    ("get", "/api/v1/scans/{scan_id}"),
    ("post", "/api/v1/scans/csv"),
    ("get", "/api/v1/schedule"),
    ("put", "/api/v1/schedule"),
]


@pytest.mark.parametrize(("method", "path"), EXPECTED_ROUTES)
def test_every_documented_route_exists(client: TestClient, method: str, path: str) -> None:
    document = client.get("/openapi.json").json()

    assert path in document["paths"], f"{path} is missing from the OpenAPI document"
    assert method in document["paths"][path], f"{method.upper()} {path} is missing"


def test_openapi_is_servable_and_named(client: TestClient) -> None:
    document = client.get("/openapi.json").json()

    assert document["info"]["title"]
    assert document["info"]["version"]
    assert document["openapi"].startswith("3.")


def test_scan_schemas_are_camel_case(client: TestClient) -> None:
    schemas = client.get("/openapi.json").json()["components"]["schemas"]

    assert "asOfSession" in schemas["ScanOut"]["properties"]
    assert "sessionsChecked" in schemas["ScanOut"]["properties"]
    assert "fastCount" in schemas["SetupOut"]["properties"]
    assert "ema200Distance" in schemas["SetupOut"]["properties"]
    assert "ema800Distance" in schemas["SetupOut"]["properties"]
    assert "instrumentKey" in schemas["MatchOut"]["properties"]
    assert "upperBand" in schemas["LaneOut"]["properties"]
    assert "strategyId" in schemas["ScanOut"]["properties"]
    assert "previousFastEmaValue" in schemas["GoldenCrossSetupOut"]["properties"]
    assert "takeProfit" in schemas["EmaPullbackSetupOut"]["properties"]
    assert "resistance20" in schemas["BreakoutSetupOut"]["properties"]
    assert "volumeRatio" in schemas["BreakoutSetupOut"]["properties"]
    assert "trendlineValue" in schemas["WeeklyTrendlineBreakoutSetupOut"]["properties"]
    assert "touches" in schemas["WeeklyTrendlineBreakoutSetupOut"]["properties"]
    gap_properties = schemas["GapUpMomentumSetupOut"]["properties"]
    assert "openingGapPct" in gap_properties
    assert "priorClose" in gap_properties
    assert "scoreBreakdown" not in gap_properties


def test_strategy_catalog_exposes_stable_ids(client: TestClient) -> None:
    body = client.get("/api/v1/strategies").json()

    assert [strategy["id"] for strategy in body["strategies"]] == [
        "purple_setup",
        "ema_golden_cross",
        "daily_ema_pullback",
        "about_to_breakout",
        "breakout_confirmed",
        "weekly_trendline_breakout",
        "swing_confluence",
        "minervini_vcp",
        "j_law_confluence",
        "ema_crossover",
        "ema_cluster_cross",
        "weekly_rally_setup",
        "relative_strength_breakout",
        "momentum_leaders",
        "alpha_momentum_compounder",
        "fundamental_growth",
        "gap_up_momentum",
    ]
    assert body["strategies"][1]["requiredHistoryBars"] == 201
    assert body["strategies"][2]["requiredHistoryBars"] == 201
    assert body["strategies"][3]["requiredHistoryBars"] == 201
    assert body["strategies"][4]["requiredHistoryBars"] == 201
    assert body["strategies"][5]["requiredHistoryBars"] == 30
    assert body["strategies"][5]["timeframe"] == "week"
    # Only the EMA crossover lets the caller pick the timeframe; every other
    # strategy is defined on exactly one and must say so.
    assert [strategy["timeframeSelectable"] for strategy in body["strategies"]] == [
        False,
        False,
        False,
        False,
        False,
        False,
        False,
        False,
        False,
        True,
        False,
        False,
        False,
        False,
        False,
        False,
        False,
    ]
    assert [strategy["requiresFundamentals"] for strategy in body["strategies"]] == [
        False,
        False,
        False,
        False,
        False,
        False,
        False,
        True,
        True,
        False,
        False,
        False,
        False,
        False,
        True,
        True,
        False,
    ]
    assert body["strategies"][7]["supportsCsv"] is False
    assert body["strategies"][8]["supportsCsv"] is False
    # The rally scanner is weekly-only and needs 60 completed weeks before it
    # can reach a verdict on the merits.
    assert body["strategies"][11]["timeframe"] == "week"
    assert body["strategies"][11]["requiredHistoryBars"] == 60


def test_a_real_scan_response_is_camel_case(client: TestClient, db: Session) -> None:
    seed_instruments(db, [instrument_record("ACME"), BENCHMARK_RECORD])
    seed_benchmark_state(db)
    dates = trading_dates(1100)
    seed_candles(db, "NSE_EQ|ACME", "ACME", matching_stock(dates))
    seed_candles(db, BENCHMARK_KEY, BENCHMARK_SYMBOL, benchmark_series(dates))
    watchlist = client.post("/api/v1/watchlists", json={"name": "C", "symbols": ["ACME"]}).json()

    body = client.post("/api/v1/scans", json={"watchlistId": watchlist["id"], "sync": False}).json()

    assert "asOfSession" in body
    assert "sessionsChecked" in body
    assert "errorSummary" in body
    assert "watchlistId" in body
    setup = body["matches"][0]["setups"][0]
    assert {"fastCount", "laneMix", "ema200Distance", "ema800Distance"} <= set(setup)
    assert {"stockReturn", "niftyReturn", "comparisonAnchorDate"} <= set(setup)
    assert "instrumentKey" in body["matches"][0]
    assert "upperBand" in setup["lanes"][0]
    assert body["settings"]["bbStdDev"] == 2.0


# --------------------------------------------------------------------------- #
# error envelope
# --------------------------------------------------------------------------- #
def _assert_envelope(payload: dict, code: str) -> None:
    assert set(payload) == {"error"}
    assert set(payload["error"]) == {"code", "message", "details"}
    assert payload["error"]["code"] == code
    assert isinstance(payload["error"]["message"], str) and payload["error"]["message"]
    assert isinstance(payload["error"]["details"], dict)


def test_404_on_an_unknown_route_uses_the_envelope(client: TestClient) -> None:
    response = client.get("/api/v1/does-not-exist")

    assert response.status_code == 404
    _assert_envelope(response.json(), "NOT_FOUND")


def test_405_uses_the_envelope(client: TestClient) -> None:
    response = client.delete("/health")

    assert response.status_code == 405
    _assert_envelope(response.json(), "NOT_FOUND")


def test_404_from_a_route_uses_the_envelope(client: TestClient) -> None:
    _assert_envelope(client.get("/api/v1/watchlists/999").json(), "NOT_FOUND")


def test_409_uses_the_envelope(client: TestClient) -> None:
    client.post("/api/v1/watchlists", json={"name": "Dup"})

    response = client.post("/api/v1/watchlists", json={"name": "Dup"})

    assert response.status_code == 409
    _assert_envelope(response.json(), "CONFLICT")


def test_422_uses_the_envelope_with_field_details(client: TestClient) -> None:
    response = client.post("/api/v1/watchlists", json={"symbols": ["ACME"]})

    assert response.status_code == 422
    payload = response.json()
    _assert_envelope(payload, "VALIDATION_ERROR")
    assert payload["error"]["details"]["fields"][0]["field"] == "name"


def test_429_uses_the_envelope(client: TestClient) -> None:
    for _ in range(7):
        client.post("/api/v1/data/sync", json={})

    response = client.post("/api/v1/data/sync", json={})

    assert response.status_code == 429
    _assert_envelope(response.json(), "RATE_LIMITED")
    assert "retry-after" in response.headers


def test_500_uses_the_envelope_and_leaks_nothing(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    def explode(_session: object) -> bool:
        raise RuntimeError("connection string postgres://user:hunter2@db/scanner")

    monkeypatch.setattr(health_route, "ping", explode)

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/health")

    assert response.status_code == 500
    _assert_envelope(response.json(), "INTERNAL_ERROR")
    assert "hunter2" not in response.text
    assert "Traceback" not in response.text
    assert response.headers.get("x-request-id")
