"""Watchlist routes - the named universes a scan runs over.

The interesting behaviour is symbol resolution. A watchlist stores *instrument
keys*, because tickers get reused and renamed while keys do not, so every
symbol a user types has to be resolved first. The response carries an
``unresolved`` list alongside the members: a symbol that matched nothing, or
matched several instruments, is reported back with its candidates instead of
being silently dropped or silently guessed.
"""

from __future__ import annotations

from fastapi import APIRouter, Response, status
from sqlalchemy.orm import Session

from app.api.deps import SessionDep, SettingsDep
from app.api.v1.schemas import (
    InstrumentOut,
    PresetCatalogItem,
    PresetCatalogResponse,
    SymbolResolution,
    WatchlistCreate,
    WatchlistListResponse,
    WatchlistOut,
    WatchlistSummaryListResponse,
    WatchlistSummaryOut,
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
from app.services.market_universe import UniverseSourceError
from app.services.preset_refresh import OfficialPresetSource, catalog, prepare_preset, write_audit

router = APIRouter(prefix="/watchlists", tags=["watchlists"])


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
        preset_slug=watchlist.preset_slug,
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


@router.get(
    "/summaries",
    response_model=WatchlistSummaryListResponse,
    summary="List watchlists without their instruments",
)
def list_watchlist_summaries(session: SessionDep) -> WatchlistSummaryListResponse:
    return WatchlistSummaryListResponse(
        watchlists=[
            WatchlistSummaryOut(
                id=row.id,
                name=row.name,
                preset_slug=row.preset_slug,
                created_at=row.created_at,
                updated_at=row.updated_at,
                instrument_count=count,
            )
            for row, count in WatchlistRepo(session).list_summaries()
        ]
    )


@router.get(
    "/presets",
    response_model=PresetCatalogResponse,
    summary="List source-backed watchlist presets",
)
def list_preset_catalog() -> PresetCatalogResponse:
    source = OfficialPresetSource()
    try:
        entries = catalog(source)
    except UniverseSourceError as exc:
        raise ProviderError(
            "Could not load the NSE preset catalog.",
            code=ErrorCode.PROVIDER_UNAVAILABLE,
            details={"reason": str(exc)},
        ) from exc
    finally:
        source.close()
    return PresetCatalogResponse(
        presets=[
            PresetCatalogItem(
                slug=item.slug,
                name=item.name,
                group=item.group,
                provenance=item.provenance,
                description=item.description,
                price_filtered=item.price_filtered,
            )
            for item in entries
        ]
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
    """Atomically create or refresh a validated source-backed preset."""
    slug = preset.strip().lower()
    repo = WatchlistRepo(session)
    watchlist = repo.get_by_preset_slug(slug)
    previous = tuple(repo.instruments(watchlist.id)) if watchlist else ()
    try:
        prepared = prepare_preset(
            slug,
            InstrumentRepo(session).active_nse_equities(),
            previous_instruments=previous,
        )
    except UniverseSourceError as exc:
        if "does not exist" in str(exc):
            raise NotFoundError(
                f"Watchlist preset {slug!r} does not exist.", details={"preset": slug}
            ) from exc
        raise ProviderError(
            f"Could not build the {slug!r} watchlist preset.",
            code=ErrorCode.PROVIDER_BAD_RESPONSE,
            details={"preset": slug, "reason": str(exc)},
        ) from exc
    if len(prepared.instrument_keys) > settings.max_symbols_per_watchlist:
        raise ValidationError(
            f"A watchlist may hold at most {settings.max_symbols_per_watchlist} instruments; "
            f"the preset contains {len(prepared.instrument_keys)}.",
            details={
                "limit": settings.max_symbols_per_watchlist,
                "supplied": len(prepared.instrument_keys),
            },
        )
    existing_name = repo.get_by_name(prepared.name)
    if watchlist is None and existing_name is not None:
        raise ConflictError(
            f"A saved universe already uses the name {prepared.name!r}.",
            details={"name": prepared.name},
        )
    if watchlist is None:
        watchlist = repo.create(prepared.name, preset_slug=slug)
    elif watchlist.name != prepared.name:
        watchlist.name = prepared.name
    audit_path = write_audit(prepared)
    repo.set_instruments(watchlist.id, prepared.instrument_keys)
    # The path is deliberately logged through the standard request log rather
    # than added to the public contract; the artifact is local operator data.
    _ = audit_path
    return _watchlist_out(session, watchlist)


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
