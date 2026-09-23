"""The versioned API router.

Every v1 route hangs off this one object, so ``main.py`` mounts a single router
at ``settings.api_prefix`` and the path prefix is never repeated in a route
module. ``/health`` and ``/ready`` are deliberately *not* here: they live at the
root so a probe does not have to know the API version.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1.routes import (
    analysis,
    auth,
    backtests,
    data,
    instruments,
    scans,
    schedule,
    strategies,
    watchlists,
)

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(instruments.router)
api_router.include_router(watchlists.router)
api_router.include_router(data.router)
api_router.include_router(strategies.router)
api_router.include_router(scans.router)
api_router.include_router(backtests.router)
api_router.include_router(analysis.router)
api_router.include_router(schedule.router)

__all__ = ["api_router"]
