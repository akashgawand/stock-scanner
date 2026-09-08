"""Instrument master routes: refresh it, search it.

``POST /instruments/refresh`` deliberately does **not** require an Upstox
connection: the master is a public gzipped JSON file, and forcing a login before
a user can even look up a symbol would be theatre. Candle endpoints are the ones
that need a token.

``GET /instruments/search`` is the resolver behind the symbol picker. It returns
candidates rather than a single answer, because two NSE instruments can share a
ticker and picking one for the user would silently scan the wrong company.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.api.deps import ProviderFactoryDep, SessionDep, SettingsDep
from app.api.rate_limit import sync_rate_limit
from app.api.v1.schemas import InstrumentOut, InstrumentRefreshResponse, InstrumentSearchResponse
from app.db.repositories import InstrumentRepo
from app.services.instrument_service import refresh_instruments

router = APIRouter(prefix="/instruments", tags=["instruments"])

#: Hard ceiling on ``limit`` so one query cannot pull the whole master.
MAX_SEARCH_RESULTS = 100


@router.post(
    "/refresh",
    response_model=InstrumentRefreshResponse,
    dependencies=[Depends(sync_rate_limit)],
    summary="Re-download the provider instrument master",
)
async def refresh(
    session: SessionDep,
    settings: SettingsDep,
    provider_factory: ProviderFactoryDep,
) -> InstrumentRefreshResponse:
    """Download, filter and store the master; resolve the benchmark from it."""
    provider = provider_factory(session, require_token=False)
    try:
        outcome = await refresh_instruments(session, provider, settings=settings)
    finally:
        await provider.aclose()
    return InstrumentRefreshResponse(
        provider=outcome.provider,
        total=outcome.total,
        stored=outcome.stored,
        refreshed_at=outcome.refreshed_at,
        benchmark_instrument_key=outcome.benchmark_instrument_key,
    )


@router.get(
    "/search",
    response_model=InstrumentSearchResponse,
    summary="Find instruments by symbol, name, key or ISIN",
)
def search(
    session: SessionDep,
    q: str = Query(min_length=1, max_length=64, description="Symbol, name, ISIN or key"),
    limit: int = Query(default=20, ge=1, le=MAX_SEARCH_RESULTS),
) -> InstrumentSearchResponse:
    """Rank exact symbol matches first, then prefixes, then anything containing ``q``."""
    rows = InstrumentRepo(session).search(q, limit=limit)
    return InstrumentSearchResponse(
        query=q,
        results=[InstrumentOut.model_validate(row) for row in rows],
    )
