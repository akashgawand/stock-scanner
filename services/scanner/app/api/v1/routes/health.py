"""Liveness and readiness.

Two routes with deliberately different contracts:

``GET /health``
    Always ``200`` while the process is alive. ``status`` degrades to
    ``"degraded"`` and ``database`` to ``false`` when the database does not
    answer, because a health check that goes silent tells an operator nothing:
    a body that says *what* is broken is far more useful than a connection
    reset. This is what a human (and the UI banner) looks at.

``GET /ready``
    ``503`` when the database is unreachable. This is what a load balancer or
    an orchestrator looks at: an instance that cannot reach PostgreSQL must be
    taken out of rotation, not handed traffic it will fail.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Response, status

from app.api.deps import SessionDep
from app.api.v1.schemas import HealthResponse
from app.core.config import IST
from app.db.session import ping

router = APIRouter(tags=["health"])

#: Kept in step with ``pyproject.toml``'s ``project.version``. The service is
#: not installed as a distribution, so there is no metadata to read it from.
APP_VERSION = "1.0.0"


@router.get("/health", response_model=HealthResponse, summary="Liveness and database check")
def health(session: SessionDep) -> HealthResponse:
    """Report process health plus a real ``SELECT 1`` against the database."""
    database_ok = ping(session)
    return HealthResponse(
        status="ok" if database_ok else "degraded",
        version=APP_VERSION,
        database=database_ok,
        time=datetime.now(IST),
    )


@router.get("/ready", response_model=HealthResponse, summary="Readiness for traffic")
def ready(session: SessionDep, response: Response) -> HealthResponse:
    """``200`` when the service can serve requests, ``503`` when it cannot."""
    database_ok = ping(session)
    if not database_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HealthResponse(
        status="ok" if database_ok else "degraded",
        version=APP_VERSION,
        database=database_ok,
        time=datetime.now(IST),
    )
