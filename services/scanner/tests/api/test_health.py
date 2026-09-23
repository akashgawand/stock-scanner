"""Health, readiness, request ids and CORS - the cross-cutting behaviour."""

from __future__ import annotations

from collections.abc import Iterator

from app.db.models import ScanStatus
from app.db.repositories import ScanRepo, WatchlistRepo
from app.db.session import get_session
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from tests.api.conftest import UNKNOWN_ORIGIN, WEB_ORIGIN


class BrokenSession:
    """A session whose every query fails, standing in for a dead database."""

    def execute(self, *args: object, **kwargs: object) -> object:
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    def rollback(self) -> None:
        return None

    def commit(self) -> None:
        return None

    def close(self) -> None:
        return None


def _break_database(app: FastAPI) -> None:
    def broken() -> Iterator[BrokenSession]:
        yield BrokenSession()

    app.dependency_overrides[get_session] = broken


def test_health_reports_ok_with_a_live_database(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] is True
    assert body["version"]
    assert body["time"]


def test_health_degrades_but_stays_200_when_the_database_is_down(
    app: FastAPI, client: TestClient
) -> None:
    _break_database(app)

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "degraded"
    assert response.json()["database"] is False


def test_ready_is_200_when_the_database_answers(client: TestClient) -> None:
    assert client.get("/ready").status_code == 200


def test_ready_is_503_when_the_database_is_unreachable(app: FastAPI, client: TestClient) -> None:
    _break_database(app)

    response = client.get("/ready")

    assert response.status_code == 503
    assert response.json()["database"] is False


def test_startup_reaps_pending_scan_from_previous_process(app: FastAPI, db: Session) -> None:
    watchlist = WatchlistRepo(db).create("Interrupted")
    run = ScanRepo(db).create_run(
        source="UPSTOX",
        watchlist_id=watchlist.id,
        settings_snapshot={},
        strategy_id="ema_crossover",
    )
    db.commit()

    with TestClient(app):
        pass

    db.refresh(run)
    assert run.status == ScanStatus.FAILED
    assert run.error_summary == "Scan abandoned because the application restarted."
    assert ScanRepo(db).has_active_run(watchlist.id) is None


def test_every_response_carries_a_request_id(client: TestClient) -> None:
    response = client.get("/health")

    request_id = response.headers.get("x-request-id")
    assert request_id
    assert len(request_id) >= 8


def test_a_supplied_request_id_is_echoed_back(client: TestClient) -> None:
    response = client.get("/health", headers={"X-Request-ID": "trace-1234"})

    assert response.headers["x-request-id"] == "trace-1234"


def test_request_ids_differ_between_requests(client: TestClient) -> None:
    first = client.get("/health").headers["x-request-id"]
    second = client.get("/health").headers["x-request-id"]

    assert first != second


def test_cors_allows_the_configured_web_origin(client: TestClient) -> None:
    response = client.get("/health", headers={"Origin": WEB_ORIGIN})

    assert response.headers.get("access-control-allow-origin") == WEB_ORIGIN
    assert response.headers.get("access-control-allow-credentials") == "true"


def test_cors_does_not_allow_an_unknown_origin(client: TestClient) -> None:
    response = client.get("/health", headers={"Origin": UNKNOWN_ORIGIN})

    assert "access-control-allow-origin" not in response.headers


def test_cors_preflight_is_refused_for_an_unknown_origin(client: TestClient) -> None:
    preflight = client.options(
        "/api/v1/scans",
        headers={
            "Origin": UNKNOWN_ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )

    assert "access-control-allow-origin" not in preflight.headers


def test_cors_preflight_is_allowed_for_the_web_origin(client: TestClient) -> None:
    preflight = client.options(
        "/api/v1/scans",
        headers={
            "Origin": WEB_ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )

    assert preflight.headers.get("access-control-allow-origin") == WEB_ORIGIN
    assert "POST" in preflight.headers.get("access-control-allow-methods", "")
