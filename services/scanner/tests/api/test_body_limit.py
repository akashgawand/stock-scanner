"""Request-size defences.

These cover the two ways an unauthenticated client could otherwise make the
server do unbounded work: a huge upload body, and a huge symbol list.

The upload case is the subtle one. FastAPI parses a multipart body *before* it
solves route dependencies, and Starlette spools file parts to disk, so a limit
declared as a route dependency would run only after the file had already
landed. The check therefore lives in ASGI middleware, and the test below proves
the ordering by sending a body far larger than the limit and asserting the
request never reaches the route.
"""

from __future__ import annotations

import pytest
from app.api.body_limit import BodyLimitMiddleware
from app.api.v1.schemas import (
    MAX_UNIVERSE_ITEMS,
    DataSyncRequest,
    ScanCreateRequest,
    WatchlistCreate,
    WatchlistSymbolsUpdate,
)
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

LIMIT = 2048


@pytest.fixture
def limited_client() -> TestClient:
    """A minimal app with the middleware and a route that records arrival."""
    app = FastAPI()
    app.state.reached = 0

    @app.post("/echo")
    async def echo(payload: dict | None = None) -> dict:
        app.state.reached += 1
        return {"ok": True}

    @app.post("/upload")
    async def upload(request: Request) -> dict:
        # Reads the body, exactly as the real CSV route does when it parses the
        # multipart form. The streaming counter can only fire on a consumed
        # body -- an unread body costs the server nothing.
        await request.body()
        app.state.reached += 1
        return {"ok": True}

    app.add_middleware(BodyLimitMiddleware, max_bytes=LIMIT)
    return TestClient(app)


def test_small_body_passes_through(limited_client: TestClient) -> None:
    response = limited_client.post("/echo", json={"hello": "world"})
    assert response.status_code == 200
    assert limited_client.app.state.reached == 1


def test_oversized_declared_body_is_rejected(limited_client: TestClient) -> None:
    response = limited_client.post("/upload", content=b"x" * (LIMIT + 1))
    assert response.status_code == 413
    body = response.json()
    assert body["error"]["code"] == "REQUEST_TOO_LARGE"
    assert body["error"]["details"]["limitBytes"] == LIMIT
    # The whole point: the route never ran, so nothing was spooled.
    assert limited_client.app.state.reached == 0


def test_oversized_multipart_upload_never_reaches_the_route(
    limited_client: TestClient,
) -> None:
    files = {"file": ("big.csv", b"a" * (LIMIT * 4), "text/csv")}
    response = limited_client.post("/upload", files=files)
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "REQUEST_TOO_LARGE"
    assert limited_client.app.state.reached == 0


def test_negative_content_length_is_rejected(limited_client: TestClient) -> None:
    """A negative Content-Length previously turned a bounded read into
    read-until-EOF in python-multipart. Reject it outright rather than coerce."""
    response = limited_client.post("/upload", content=b"abc", headers={"Content-Length": "-1"})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert limited_client.app.state.reached == 0


def test_malformed_content_length_is_rejected(limited_client: TestClient) -> None:
    response = limited_client.post(
        "/upload", content=b"abc", headers={"Content-Length": "not-a-number"}
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert limited_client.app.state.reached == 0


def test_chunked_body_is_counted_when_content_length_is_absent(
    limited_client: TestClient,
) -> None:
    """Without Content-Length the header check cannot fire, so the streaming
    counter has to catch it instead.

    This path aborts rather than draining, so the client may see the 413 or a
    reset connection depending on timing. What must hold either way is that the
    route never ran, i.e. nothing was spooled to disk.
    """

    def chunks():
        for _ in range(8):
            yield b"y" * 512

    try:
        response = limited_client.post("/upload", content=chunks())
    except Exception:  # a reset is an acceptable outcome on this path
        pass
    else:
        assert response.status_code == 413
        assert response.json()["error"]["code"] == "REQUEST_TOO_LARGE"

    assert limited_client.app.state.reached == 0


def test_get_requests_are_untouched(limited_client: TestClient) -> None:
    assert limited_client.get("/missing").status_code == 404


@pytest.mark.parametrize(
    "model, field",
    [
        (WatchlistCreate, "symbols"),
        (WatchlistSymbolsUpdate, "symbols"),
        (WatchlistSymbolsUpdate, "instrument_keys"),
        (DataSyncRequest, "instrument_keys"),
        (ScanCreateRequest, "instrument_keys"),
    ],
)
def test_universe_lists_are_capped(model: type, field: str) -> None:
    """One request must not be able to order an unbounded six-year backfill."""
    base = {"name": "x"} if model is WatchlistCreate else {}

    ok = model(**base, **{field: ["SYM"] * MAX_UNIVERSE_ITEMS})
    assert len(getattr(ok, field)) == MAX_UNIVERSE_ITEMS

    with pytest.raises(ValueError):
        model(**base, **{field: ["SYM"] * (MAX_UNIVERSE_ITEMS + 1)})
