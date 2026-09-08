"""Single-symbol swing analysis.

``POST /analysis/swing`` is the one route here. Unlike ``POST /scans`` it never
returns a 202: it is capped at
:data:`~app.api.v1.schemas.MAX_ANALYSIS_SYMBOLS` instruments precisely so it can
always answer inline, because a report the user asked for by name is worthless
if they have to poll for it.

It also never reports "no match". Every resolved symbol comes back with a full
graded report; a symbol that resolves to nothing is listed in ``unresolved``
with its candidates, and a symbol whose data could not be refreshed is listed
in ``failures`` while still being scored on whatever history is stored.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import ProviderFactoryDep, SessionDep, SettingsDep
from app.api.rate_limit import analysis_rate_limit
from app.api.v1.schemas import (
    MAX_ANALYSIS_SYMBOLS,
    SwingAnalysisRequest,
    SwingAnalysisResponse,
)
from app.core.errors import ValidationError
from app.services.analysis_service import analyze_symbols

router = APIRouter(prefix="/analysis", tags=["analysis"])


@router.post(
    "/swing",
    response_model=SwingAnalysisResponse,
    dependencies=[Depends(analysis_rate_limit)],
    summary="Score one or more symbols for a swing trade",
)
async def swing(
    payload: SwingAnalysisRequest,
    session: SessionDep,
    settings: SettingsDep,
    provider_factory: ProviderFactoryDep,
) -> SwingAnalysisResponse:
    """Grade every requested symbol on trend, momentum, strength, volume,
    volatility and fundamentals, and return the full evidence for each."""
    total = len(payload.symbols) + len(payload.instrument_keys)
    if total == 0:
        raise ValidationError(
            "Provide at least one symbol or instrument key to analyse.",
            details={"symbols": [], "instrumentKeys": []},
        )
    if total > MAX_ANALYSIS_SYMBOLS:
        raise ValidationError(
            f"Analyse at most {MAX_ANALYSIS_SYMBOLS} symbols per request; {total} were sent.",
            details={"requested": total, "maximum": MAX_ANALYSIS_SYMBOLS},
        )

    return await analyze_symbols(
        session,
        payload,
        provider_factory=provider_factory,
        settings=settings,
    )
