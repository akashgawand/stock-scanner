"""The FastAPI application.

Assembly order matters, so it is spelled out here rather than scattered:

1. **Logging** is configured before anything else, so startup failures are
   readable.
2. **Middleware** wraps every request: the request-id/context middleware
   outermost (it must see even the responses the CORS layer produces), then
   CORS restricted to exactly one origin.
3. **Exception handlers** guarantee the single error envelope.
4. **Routers**: ``/health`` and ``/ready`` at the root, everything else under
   ``settings.api_prefix``.
5. **Lifespan**: on startup, abandoned scan runs are reaped (a process killed
   mid-scan would otherwise leave a ``RUNNING`` row blocking every later scan)
   and the scheduler is started *only* if this process owns it. On shutdown the
   scheduler is stopped.

CORS is pinned to ``settings.web_origin``. It is never ``*``: credentials are
allowed, and a wildcard origin with credentials is both forbidden by the
browsers and a genuine hole - any site the user visits could call this API on
their behalf.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.body_limit import BodyLimitMiddleware
from app.api.exception_handlers import install_exception_handlers
from app.api.v1.router import api_router
from app.api.v1.routes.health import APP_VERSION
from app.api.v1.routes.health import router as health_router
from app.core.config import Settings, get_settings
from app.core.logging import RequestContextMiddleware, configure_logging
from app.db.repositories import SyncRunRepo
from app.db.session import session_scope
from app.services.scan_service import reap_stale_runs
from app.services.scheduler import ScanScheduler, scheduler_enabled

__all__ = ["app", "create_app"]

logger = logging.getLogger(__name__)

DESCRIPTION = """
Decision-support scanner for the bearish purple setup on NSE daily candles.

It finds and explains setups. It **never places, modifies or cancels orders**,
and holds no entry, stop-loss, target, position-size or portfolio logic.
""".strip()

#: Methods and headers the browser client actually uses. Listing them (instead
#: of ``*``) keeps the preflight response honest about the API's surface.
CORS_METHODS = ["GET", "POST", "PUT", "DELETE", "OPTIONS"]
CORS_HEADERS = ["Accept", "Authorization", "Content-Type", "X-Request-ID"]
CORS_EXPOSE = ["X-Request-ID", "Retry-After"]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Reap dead work, start the scheduler, and unwind both on shutdown."""
    settings: Settings = app.state.settings
    try:
        with session_scope() as session:
            # Background tasks live in this process and cannot survive a restart.
            reap_stale_runs(session, 0)
            SyncRunRepo(session).reap_stale_runs(0)
    except Exception:
        # A database that is down must not stop the process from starting:
        # ``/health`` is then able to report *why* nothing works.
        logger.exception("Could not reap stale scan or sync runs at startup")

    scheduler: ScanScheduler | None = None
    if scheduler_enabled(settings):
        scheduler = ScanScheduler(settings=settings)
        try:
            with session_scope() as session:
                from app.db.repositories import ScheduleRepo

                config = ScheduleRepo(session).get()
                time_of_day = config.time_of_day if config.enabled else settings.schedule_hhmm
            scheduler.start(time_of_day)
        except Exception:
            logger.exception("Could not start the scan scheduler")
            scheduler = None
    app.state.scheduler = scheduler

    try:
        yield
    finally:
        if scheduler is not None:
            scheduler.shutdown()


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the application. Tests call this to get an isolated instance."""
    config = settings or get_settings()
    configure_logging(config.log_level)

    application = FastAPI(
        title=config.app_name,
        version=APP_VERSION,
        description=DESCRIPTION,
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url=None,
        openapi_url="/openapi.json",
    )
    application.state.settings = config
    application.state.scheduler = None

    # Added first, so it is the INNERMOST layer -- it must sit directly above
    # routing, because FastAPI parses a multipart body before it solves route
    # dependencies. A size check declared as a dependency would therefore run
    # only after the upload had already been spooled to disk.
    application.add_middleware(BodyLimitMiddleware, max_bytes=config.csv_max_bytes)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=[config.web_origin],
        allow_credentials=True,
        allow_methods=CORS_METHODS,
        allow_headers=CORS_HEADERS,
        expose_headers=CORS_EXPOSE,
        max_age=600,
    )
    # Added last, so it is the outermost layer and stamps every response.
    application.add_middleware(RequestContextMiddleware)

    install_exception_handlers(application)

    application.include_router(health_router)
    application.include_router(api_router, prefix=config.api_prefix)
    return application


app = create_app()
