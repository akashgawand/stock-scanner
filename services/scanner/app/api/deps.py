"""Shared FastAPI dependencies.

Everything a route needs that is not in the request body lives here, as an
overridable dependency. Two of them are deliberate *seams*:

* :func:`get_provider_factory` hands a route a callable that builds a market
  data provider, instead of the provider itself. Building it eagerly would ask
  for the Upstox token on every request - including the ones that do not need
  it - and would turn "scan without syncing" into an authentication error.
  Tests override this one function to inject a fake provider, so the whole
  stack above the network boundary runs for real.
* :func:`get_scheduler` exposes the process-wide scheduler (or ``None`` when
  this process does not own the timer) so the schedule route can report the
  real next fire time rather than guessing.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.auth.token_store import TokenStore
from app.auth.upstox_oauth import UpstoxOAuth
from app.core.config import Settings, get_settings
from app.db.session import get_session
from app.services.scan_service import ProviderFactory
from app.services.scheduler import ScanScheduler
from app.services.sync_service import build_upstox_provider

__all__ = [
    "OAuthDep",
    "ProviderFactoryDep",
    "SchedulerDep",
    "SessionDep",
    "SettingsDep",
    "TokenStoreDep",
    "get_oauth",
    "get_provider_factory",
    "get_scheduler",
    "get_token_store",
]

SessionDep = Annotated[Session, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


def get_token_store(session: SessionDep) -> TokenStore:
    """The Upstox token store bound to this request's session."""
    return TokenStore(session)


TokenStoreDep = Annotated[TokenStore, Depends(get_token_store)]


async def get_oauth(settings: SettingsDep) -> AsyncIterator[UpstoxOAuth]:
    """An Upstox OAuth client whose HTTP transport is closed with the request."""
    client = UpstoxOAuth(settings=settings)
    try:
        yield client
    finally:
        await client.aclose()


OAuthDep = Annotated[UpstoxOAuth, Depends(get_oauth)]


def get_provider_factory() -> ProviderFactory:
    """Return the callable that builds a market data provider for a session."""
    return build_upstox_provider


ProviderFactoryDep = Annotated[ProviderFactory, Depends(get_provider_factory)]


def get_scheduler(request: Request) -> ScanScheduler | None:
    """The scheduler this process owns, or ``None`` when it owns none."""
    return getattr(request.app.state, "scheduler", None)


SchedulerDep = Annotated[ScanScheduler | None, Depends(get_scheduler)]
