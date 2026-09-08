"""Watchlist routes - the named universes a scan runs over.

The interesting behaviour is symbol resolution. A watchlist stores *instrument
keys*, because tickers get reused and renamed while keys do not, so every
symbol a user types has to be resolved first. The response carries an
``unresolved`` list alongside the members: a symbol that matched nothing, or
matched several instruments, is reported back with its candidates instead of
being silently dropped or silently guessed.
"""

from __future__ import annotations

import csv
from io import StringIO
from typing import NamedTuple

import httpx
from fastapi import APIRouter, Response, status
from sqlalchemy.orm import Session

from app.api.deps import SessionDep, SettingsDep
from app.api.v1.schemas import (
    InstrumentOut,
    SymbolResolution,
    WatchlistCreate,
    WatchlistListResponse,
    WatchlistOut,
    WatchlistSymbolsUpdate,
)
from app.core.config import Settings
from app.core.errors import ConflictError, ErrorCode, NotFoundError, ProviderError, ValidationError
from app.db.models import Watchlist
from app.db.repositories import InstrumentRepo, WatchlistRepo
from app.services.instrument_service import (
    SymbolResolution as ResolvedSymbol,
)
from app.services.instrument_service import (
    resolve_instrument_keys,
    resolve_symbols,
)

router = APIRouter(prefix="/watchlists", tags=["watchlists"])

INDEX_PRESETS = {
    "nifty500": (
        "Nifty 500",
        "https://www.niftyindices.com/IndexConstituent/ind_nifty500list.csv",
    ),
    "nifty100": (
        "Nifty 100",
        "https://www.niftyindices.com/IndexConstituent/ind_nifty100list.csv",
    ),
}

NIFTY_MICROCAP_250_URL = (
    "https://www.niftyindices.com/IndexConstituent/ind_niftymicrocap250_list.csv"
)

#: Index CSVs every bulk preset seeds from, in priority order. The order is
#: load-bearing: the top-up below appends the rest of the master behind these,
#: and the target size truncates the tail, so whatever is listed here is what
#: survives a cap.
BULK_PRESET_SEEDS: tuple[tuple[str, str], ...] = (
    ("Nifty 500", INDEX_PRESETS["nifty500"][1]),
    ("Nifty Microcap 250", NIFTY_MICROCAP_250_URL),
)


class BulkPreset(NamedTuple):
    """A preset that seeds from indices and then fills from the master."""

    name: str
    target: int


#: The whole-market presets. ``target`` belongs to the preset rather than to
#: ``MAX_SYMBOLS_PER_WATCHLIST`` so that raising the global cap cannot silently
#: turn "NSE 2000" into a five-thousand-name list under its old name.
#:
#: A target is a ceiling, not a promise. NSE lists roughly 3,500 cash equities
#: in total, so ``nse5000`` fills to whatever the instrument master currently
#: holds and grows toward its target as NSE lists more. Read ``instrumentCount``
#: on the response for what was actually stored.
BULK_PRESETS: dict[str, BulkPreset] = {
    "nse2000": BulkPreset("NSE 2000", 2000),
    "nse5000": BulkPreset("NSE 5000", 5000),
}


def _to_schema(resolution: ResolvedSymbol) -> SymbolResolution:
    return SymbolResolution(
        input=resolution.input,
        status=resolution.status,
        instrument=(
            InstrumentOut.model_validate(resolution.instrument)
            if resolution.instrument is not None
            else None
        ),
        candidates=[InstrumentOut.model_validate(row) for row in resolution.candidates],
    )


def _watchlist_out(
    session: Session,
    watchlist: Watchlist,
    unresolved: list[ResolvedSymbol] | None = None,
) -> WatchlistOut:
    repo = WatchlistRepo(session)
    instruments = repo.instruments(watchlist.id)
    return WatchlistOut(
        id=watchlist.id,
        name=watchlist.name,
        created_at=watchlist.created_at,
        updated_at=watchlist.updated_at,
        instrument_count=len(repo.instrument_keys(watchlist.id)),
        instruments=[InstrumentOut.model_validate(row) for row in instruments],
        unresolved=[_to_schema(item) for item in (unresolved or [])],
    )


def _resolve_membership(
    session: Session,
    settings: Settings,
    *,
    symbols: list[str],
    instrument_keys: list[str],
) -> tuple[list[str], list[ResolvedSymbol]]:
    """Turn symbols and keys into a member list plus what could not be resolved."""
    resolutions = resolve_symbols(session, symbols)
    resolved_keys = [
        item.instrument.instrument_key
        for item in resolutions
        if item.status == "RESOLVED" and item.instrument is not None
    ]
    unresolved = [item for item in resolutions if item.status != "RESOLVED"]

    known_keys = resolve_instrument_keys(session, instrument_keys)
    unknown_keys = [key for key in instrument_keys if key and key not in known_keys]
    unresolved.extend(
        ResolvedSymbol(input=key, status="NOT_FOUND") for key in dict.fromkeys(unknown_keys)
    )

    members = list(dict.fromkeys([*resolved_keys, *known_keys]))
    if len(members) > settings.max_symbols_per_watchlist:
        raise ValidationError(
            f"A watchlist may hold at most {settings.max_symbols_per_watchlist} instruments; "
            f"{len(members)} were supplied.",
            details={"limit": settings.max_symbols_per_watchlist, "supplied": len(members)},
        )
    return members, unresolved


def _require(session: Session, watchlist_id: int) -> Watchlist:
    watchlist = WatchlistRepo(session).get(watchlist_id)
    if watchlist is None:
        raise NotFoundError(
            f"Watchlist {watchlist_id} does not exist.",
            details={"watchlistId": watchlist_id},
        )
    return watchlist


def _download_preset_symbols(slug: str, name: str, url: str) -> list[str]:
    try:
        response = httpx.get(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (compatible; PurpleScanner/1.0)",
                "Referer": "https://www.niftyindices.com/",
            },
            timeout=20,
            follow_redirects=True,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise ProviderError(
            f"Could not download {name} constituents from NSE.",
            code=ErrorCode.PROVIDER_UNAVAILABLE,
            details={"preset": slug, "url": url},
        ) from exc

    rows = csv.DictReader(StringIO(response.text))
    symbols = [row.get("Symbol", "").strip().upper() for row in rows]
    symbols = [symbol for symbol in dict.fromkeys(symbols) if symbol]
    if not symbols:
        raise ProviderError(
            f"NSE returned no symbols for {name}.",
            code=ErrorCode.PROVIDER_BAD_RESPONSE,
            details={"preset": slug, "url": url},
        )
    return symbols


def _preset_members(session: Session, slug: str) -> tuple[str, list[str], list[str]]:
    bulk = BULK_PRESETS.get(slug.lower())
    if bulk is not None:
        symbols = [
            symbol
            for label, url in BULK_PRESET_SEEDS
            for symbol in _download_preset_symbols(slug, label, url)
        ]
        return bulk.name, symbols, []

    preset = INDEX_PRESETS.get(slug.lower())
    if preset is None:
        raise NotFoundError(f"Watchlist preset {slug!r} does not exist.", details={"preset": slug})
    name, url = preset
    return name, _download_preset_symbols(slug, name, url), []


@router.post(
    "",
    response_model=WatchlistOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a watchlist",
)
def create_watchlist(
    payload: WatchlistCreate,
    session: SessionDep,
    settings: SettingsDep,
) -> WatchlistOut:
    """Create a named universe, resolving any symbols supplied with it."""
    repo = WatchlistRepo(session)
    name = payload.name.strip()
    if not name:
        raise ValidationError("A watchlist needs a name.")
    if repo.get_by_name(name) is not None:
        raise ConflictError(f"A watchlist called {name!r} already exists.", details={"name": name})

    members, unresolved = _resolve_membership(
        session, settings, symbols=list(payload.symbols), instrument_keys=[]
    )
    watchlist = repo.create(name)
    if members:
        repo.set_instruments(watchlist.id, members)
    return _watchlist_out(session, watchlist, unresolved)


@router.get("", response_model=WatchlistListResponse, summary="List watchlists")
def list_watchlists(session: SessionDep) -> WatchlistListResponse:
    repo = WatchlistRepo(session)
    return WatchlistListResponse(
        watchlists=[_watchlist_out(session, row) for row in repo.list_all()]
    )


@router.post(
    "/presets/{preset}",
    response_model=WatchlistOut,
    summary="Create or refresh a preset watchlist",
)
def create_preset_watchlist(
    preset: str,
    session: SessionDep,
    settings: SettingsDep,
) -> WatchlistOut:
    """Create or refresh a watchlist from NSE's official index constituent CSV."""
    name, symbols, instrument_keys = _preset_members(session, preset)
    repo = WatchlistRepo(session)
    members, unresolved = _resolve_membership(
        session, settings, symbols=symbols, instrument_keys=instrument_keys
    )
    bulk = BULK_PRESETS.get(preset.lower())
    if bulk is not None:
        limit = min(bulk.target, settings.max_symbols_per_watchlist)
        extras = InstrumentRepo(session).active_nse_equity_keys()
        members = list(dict.fromkeys([*members, *extras]))[:limit]
    watchlist = repo.get_by_name(name) or repo.create(name)
    repo.set_instruments(watchlist.id, members)
    return _watchlist_out(session, watchlist, unresolved)


@router.get("/{watchlist_id}", response_model=WatchlistOut, summary="Read one watchlist")
def get_watchlist(watchlist_id: int, session: SessionDep) -> WatchlistOut:
    return _watchlist_out(session, _require(session, watchlist_id))


@router.put(
    "/{watchlist_id}/symbols",
    response_model=WatchlistOut,
    summary="Replace a watchlist's members",
)
def replace_symbols(
    watchlist_id: int,
    payload: WatchlistSymbolsUpdate,
    session: SessionDep,
    settings: SettingsDep,
) -> WatchlistOut:
    """Replace the membership set from symbols and/or instrument keys."""
    watchlist = _require(session, watchlist_id)
    members, unresolved = _resolve_membership(
        session,
        settings,
        symbols=list(payload.symbols),
        instrument_keys=list(payload.instrument_keys),
    )
    WatchlistRepo(session).set_instruments(watchlist_id, members)
    return _watchlist_out(session, watchlist, unresolved)


@router.delete(
    "/{watchlist_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a watchlist",
)
def delete_watchlist(watchlist_id: int, session: SessionDep) -> Response:
    if not WatchlistRepo(session).delete(watchlist_id):
        raise NotFoundError(
            f"Watchlist {watchlist_id} does not exist.",
            details={"watchlistId": watchlist_id},
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
