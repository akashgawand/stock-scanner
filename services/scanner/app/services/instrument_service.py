"""Instrument-master orchestration: refresh, resolve, freshness.

Three jobs, all of them about *identity* rather than prices:

1. :func:`refresh_instruments` downloads the provider's master, keeps only the
   NSE cash-equity and index rows, upserts them, deactivates whatever the
   provider no longer lists, and records **the benchmark instrument key the
   provider actually published**. The configured
   ``BENCHMARK_INSTRUMENT_KEY`` is a hint, never an assumption: if Nifty 50 is
   absent from the master the refresh fails loudly with
   ``BENCHMARK_NOT_RESOLVED`` rather than leaving a hard-coded key that would
   silently produce an empty benchmark - and therefore a wrong alpha - later.
2. :func:`resolve_symbols` turns what a user typed into instrument keys. A
   symbol that matches nothing is ``NOT_FOUND``; one that matches several rows
   is ``AMBIGUOUS`` **with every candidate returned**. The service never picks
   one: guessing between two instruments that share a ticker would scan the
   wrong company and nobody would notice.
3. :func:`instruments_stale` answers "is this master old enough to mislead me?"
   - it is stale when it has never been fetched, when it is older than the most
   recent completed session, or when it is simply more than a day old.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Literal, cast

from sqlalchemy.orm import Session

from app.core.config import IST, Settings, get_settings
from app.core.errors import AppError, ErrorCode, NotFoundError
from app.data_providers.base import InstrumentRecord, MarketDataProvider, ProviderName
from app.data_providers.instruments import (
    is_supported_instrument,
    normalize_symbol,
    parse_symbol_list,
    resolve_benchmark,
)
from app.db.models import Instrument
from app.db.repositories import (
    InstrumentRecordLike,
    InstrumentRepo,
    SyncStateRepo,
    WatchlistRepo,
)

__all__ = [
    "InstrumentRefreshOutcome",
    "SymbolResolution",
    "instrument_state_key",
    "instruments_refreshed_at",
    "instruments_stale",
    "refresh_instruments",
    "require_benchmark_key",
    "resolve_instrument_keys",
    "resolve_symbols",
    "resolve_universe_entries",
    "resolved_benchmark_key",
]

logger = logging.getLogger(__name__)

#: How old a master may get before it is considered stale regardless of sessions.
MAX_MASTER_AGE = timedelta(hours=24)

#: ``SyncStateRepo`` payload keys.
BENCHMARK_KEY_FIELD = "benchmarkInstrumentKey"
BENCHMARK_SYMBOL_FIELD = "benchmarkSymbol"
REFRESHED_AT_FIELD = "refreshedAt"


def instrument_state_key(provider: str = ProviderName.UPSTOX.value) -> str:
    """Return the ``provider_sync_state`` key holding this master's bookkeeping."""
    return f"instruments:{provider}"


@dataclass(frozen=True, slots=True)
class InstrumentRefreshOutcome:
    """Result of one instrument-master refresh."""

    provider: str
    total: int
    stored: int
    deactivated: int
    refreshed_at: datetime
    benchmark_instrument_key: str


@dataclass(frozen=True, slots=True)
class SymbolResolution:
    """What one user-entered symbol resolved to.

    ``candidates`` is populated for ``AMBIGUOUS`` so the UI can ask the user
    which instrument they meant.
    """

    input: str
    status: Literal["RESOLVED", "NOT_FOUND", "AMBIGUOUS"]
    instrument: Instrument | None = None
    candidates: tuple[Instrument, ...] = field(default_factory=tuple)


async def refresh_instruments(
    session: Session,
    provider: MarketDataProvider,
    *,
    settings: Settings | None = None,
) -> InstrumentRefreshOutcome:
    """Download, filter and store the provider's instrument master."""
    config = settings or get_settings()
    provider_name = str(getattr(provider, "name", ProviderName.UPSTOX.value))

    records = await provider.fetch_instruments()
    supported: list[InstrumentRecord] = [r for r in records if is_supported_instrument(r)]
    logger.info(
        "Instrument master for %s: %d rows, %d supported NSE rows",
        provider_name,
        len(records),
        len(supported),
    )

    benchmark = resolve_benchmark(
        supported, config.benchmark_instrument_key, config.benchmark_symbol
    )
    if benchmark is None:
        raise AppError(
            f"{config.benchmark_symbol} is not present in the {provider_name} instrument "
            "master, so the benchmark for the alpha comparison cannot be resolved. "
            "Refusing to fall back to the configured key.",
            code=ErrorCode.BENCHMARK_NOT_RESOLVED,
            status_code=502,
            details={
                "configuredKey": config.benchmark_instrument_key,
                "benchmarkSymbol": config.benchmark_symbol,
                "supportedRows": len(supported),
            },
        )

    repo = InstrumentRepo(session)
    # ``InstrumentRecord`` is a frozen dataclass, so it satisfies
    # ``InstrumentRecordLike`` structurally at runtime but not to a type checker
    # (a protocol attribute is implicitly settable). The cast records that.
    stored = repo.upsert_many(cast("Sequence[InstrumentRecordLike]", supported))
    deactivated = repo.deactivate_missing(
        provider_name, {record.instrument_key for record in supported}
    )
    refreshed_at = repo.refreshed_at(provider_name) or datetime.now(UTC)

    SyncStateRepo(session).set(
        instrument_state_key(provider_name),
        {
            BENCHMARK_KEY_FIELD: benchmark.instrument_key,
            BENCHMARK_SYMBOL_FIELD: benchmark.symbol,
            REFRESHED_AT_FIELD: refreshed_at.isoformat(),
            "total": len(records),
            "stored": stored,
            "deactivated": deactivated,
        },
    )
    logger.info(
        "Stored %d instruments for %s (deactivated %d); benchmark=%s",
        stored,
        provider_name,
        deactivated,
        benchmark.instrument_key,
    )
    return InstrumentRefreshOutcome(
        provider=provider_name,
        total=len(records),
        stored=stored,
        deactivated=deactivated,
        refreshed_at=refreshed_at,
        benchmark_instrument_key=benchmark.instrument_key,
    )


def resolve_symbols(session: Session, raw_symbols: Sequence[str] | str) -> list[SymbolResolution]:
    """Resolve user-entered symbols to instruments, never guessing.

    ``raw_symbols`` may be one pasted blob or a list of them; both are split on
    commas, semicolons, tabs and newlines, normalised and de-duplicated while
    keeping the order the user typed.
    """
    blob = raw_symbols if isinstance(raw_symbols, str) else "\n".join(str(s) for s in raw_symbols)
    repo = InstrumentRepo(session)

    resolutions: list[SymbolResolution] = []
    for symbol in parse_symbol_list(blob):
        matches = repo.resolve_symbol(symbol)
        if not matches:
            resolutions.append(SymbolResolution(input=symbol, status="NOT_FOUND"))
        elif len(matches) == 1:
            resolutions.append(
                SymbolResolution(input=symbol, status="RESOLVED", instrument=matches[0])
            )
        else:
            resolutions.append(
                SymbolResolution(
                    input=symbol,
                    status="AMBIGUOUS",
                    candidates=tuple(matches),
                )
            )
    return resolutions


def resolve_instrument_keys(session: Session, instrument_keys: Sequence[str]) -> list[str]:
    """Return the subset of ``instrument_keys`` that exist in the master.

    Order and de-duplication follow the caller's input.
    """
    wanted = list(dict.fromkeys(key.strip() for key in instrument_keys if key and key.strip()))
    if not wanted:
        return []
    found = {row.instrument_key for row in InstrumentRepo(session).get_many(wanted)}
    return [key for key in wanted if key in found]


def resolve_universe_entries(
    session: Session,
    *,
    watchlist_id: int | None = None,
    instrument_keys: Sequence[str] = (),
) -> tuple[list[tuple[str, str]], list[str]]:
    """Return ``([(instrument_key, symbol), ...], unknown_keys)`` for a scan.

    A watchlist contributes its members; explicit ``instrument_keys`` are added
    after them, de-duplicated. Keys that no longer exist in the instrument
    master are returned separately rather than dropped, so the scan can report
    them as diagnostics instead of quietly scanning fewer symbols than asked.
    """
    wanted: list[str] = []
    if watchlist_id is not None:
        repo = WatchlistRepo(session)
        if repo.get(watchlist_id) is None:
            raise NotFoundError(
                f"Watchlist {watchlist_id} does not exist.",
                details={"watchlistId": watchlist_id},
            )
        wanted.extend(repo.instrument_keys(watchlist_id))
    wanted.extend(key.strip() for key in instrument_keys if key and key.strip())

    ordered = list(dict.fromkeys(wanted))
    if not ordered:
        return [], []

    found = {row.instrument_key: row.symbol for row in InstrumentRepo(session).get_many(ordered)}
    entries = [(key, found[key]) for key in ordered if key in found]
    missing = [key for key in ordered if key not in found]
    return entries, missing


def instruments_refreshed_at(
    session: Session, provider: str = ProviderName.UPSTOX.value
) -> datetime | None:
    """When this provider's master was last written, or ``None``."""
    return InstrumentRepo(session).refreshed_at(provider)


def instruments_stale(
    session: Session,
    *,
    latest_completed_session: date | None = None,
    now: datetime | None = None,
    provider: str = ProviderName.UPSTOX.value,
) -> bool:
    """True when the stored master is old enough to be misleading."""
    refreshed_at = instruments_refreshed_at(session, provider)
    if refreshed_at is None:
        return True
    moment = now or datetime.now(UTC)
    if refreshed_at.tzinfo is None:
        refreshed_at = refreshed_at.replace(tzinfo=UTC)
    if moment - refreshed_at > MAX_MASTER_AGE:
        return True
    if latest_completed_session is not None:
        return refreshed_at.astimezone(IST).date() < latest_completed_session
    return False


def resolved_benchmark_key(session: Session, settings: Settings | None = None) -> str | None:
    """Return the benchmark key recorded by the last refresh, if usable.

    Falls back to the configured key **only** when that key actually exists in
    the local master, so a stale configuration cannot invent a benchmark.
    """
    config = settings or get_settings()
    state = SyncStateRepo(session).get(instrument_state_key())
    key = state.get(BENCHMARK_KEY_FIELD)
    repo = InstrumentRepo(session)
    if isinstance(key, str) and key.strip():
        if repo.get(key) is not None:
            return key
        logger.warning("Recorded benchmark %s is no longer in the instrument master", key)

    configured = config.benchmark_instrument_key
    if configured and repo.get(configured) is not None:
        return configured

    matches = repo.resolve_symbol(normalize_symbol(config.benchmark_symbol))
    if len(matches) == 1:
        return matches[0].instrument_key
    return None


def require_benchmark_key(session: Session, settings: Settings | None = None) -> str:
    """Return the benchmark key or raise ``BENCHMARK_NOT_RESOLVED``."""
    key = resolved_benchmark_key(session, settings)
    if key:
        return key
    config = settings or get_settings()
    raise AppError(
        f"{config.benchmark_symbol} is not in the local instrument master. "
        "Refresh instruments before scanning.",
        code=ErrorCode.BENCHMARK_NOT_RESOLVED,
        status_code=409,
        details={"benchmarkSymbol": config.benchmark_symbol},
    )
