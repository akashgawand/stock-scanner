"""Orchestration for the single-symbol swing analyser.

:mod:`app.scans.swing_score` is pure — it takes candle sequences and five
fundamental numbers and returns a report. Everything impure that the report
needs happens here:

1. **Resolve** what the user typed. A ticker goes through the same resolver the
   watchlist editor uses, so an ambiguous symbol comes back as ``AMBIGUOUS``
   with candidates rather than being guessed at.
2. **Make the data current.** Analysing a symbol that has never been in a
   watchlist has to work, so a missing or stale instrument is synced on demand
   — daily *and* weekly, because the score reads both timeframes.
3. **Fetch fundamentals** by ISIN, tolerantly. Upstox does not publish them for
   every instrument, and a 404 on a shareholding endpoint must cost the report
   one pillar, not the whole answer.
4. **Score**, and assemble the API response.

The tolerance rule runs through all of it: a failure that affects one symbol is
recorded against that symbol and the rest of the batch still returns. The only
errors that stop everything are the ones that make *any* answer impossible — no
benchmark in the instrument master, or no Upstox connection when one is needed.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal

from sqlalchemy.orm import Session

from app.api.v1.schemas import (
    ErrorBody,
    InstrumentOut,
    SwingAnalysisRequest,
    SwingAnalysisResponse,
    SwingReportOut,
)
from app.api.v1.schemas import (
    SymbolResolution as SymbolResolutionOut,
)
from app.core.config import IST, Settings, get_settings
from app.core.errors import AppError, ErrorCode
from app.data_providers.base import (
    CompanyIncome,
    FundamentalHistoryPoint,
    KeyRatio,
    MarketDataProvider,
    ShareHolding,
)
from app.db.models import Instrument
from app.db.repositories import CandleRepo, InstrumentRepo
from app.scans import swing_score
from app.scans.calendar import parse_finalization
from app.scans.swing_score import FundamentalInputs, SwingScoreReport
from app.scans.types import Candle
from app.services.instrument_service import (
    require_benchmark_key,
    resolve_instrument_keys,
    resolve_symbols,
)
from app.services.scan_service import ProviderFactory
from app.services.sync_service import (
    build_upstox_provider,
    completed_session_window,
    require_current_benchmark,
    require_idle_sync,
    sync_instruments,
)

logger = logging.getLogger(__name__)

__all__ = ["analyze_symbols"]

#: Daily bars loaded per symbol. EMA 200 plus the 248-bar comparison window and
#: the 252-bar percentile distributions need roughly 500; 600 leaves headroom
#: without pulling a six-year history into memory for a single report.
DAILY_HISTORY_LIMIT = 600

#: Weekly bars loaded per symbol. The weekly EMA 50 and SMA 30 need 50-ish.
WEEKLY_HISTORY_LIMIT = 160

#: Shareholding categories summed into the institutional-ownership factor.
#: Identical to :mod:`app.scans.fundamentals` so the two surfaces agree.
INSTITUTIONAL_CATEGORIES = ("fii", "other_dii", "mutual_funds")


@dataclass(frozen=True, slots=True)
class _Target:
    """One instrument that survived resolution and will be scored."""

    instrument_key: str
    symbol: str
    name: str
    isin: str | None


# --------------------------------------------------------------------------- #
# resolution
# --------------------------------------------------------------------------- #
def _resolve(
    session: Session, request: SwingAnalysisRequest
) -> tuple[list[_Target], list[SymbolResolutionOut]]:
    """Turn typed symbols and instrument keys into instruments to score.

    Keys are trusted (they came from a scan result or the picker); free-text
    symbols go through the resolver, and anything it cannot pin down is
    returned for the UI to ask about rather than being silently dropped.
    """
    repo = InstrumentRepo(session)
    ordered: dict[str, Instrument] = {}
    unresolved: list[SymbolResolutionOut] = []

    for key in resolve_instrument_keys(session, request.instrument_keys):
        row = repo.get(key)
        if row is not None:
            ordered.setdefault(row.instrument_key, row)

    if request.symbols:
        for resolution in resolve_symbols(session, list(request.symbols)):
            if resolution.status == "RESOLVED" and resolution.instrument is not None:
                ordered.setdefault(resolution.instrument.instrument_key, resolution.instrument)
                continue
            unresolved.append(
                SymbolResolutionOut(
                    input=resolution.input,
                    status=resolution.status,
                    instrument=None,
                    candidates=[
                        InstrumentOut.model_validate(candidate)
                        for candidate in resolution.candidates
                    ],
                )
            )

    # An instrument key the caller sent that is not in the master is reported
    # the same way a bad ticker is, so the UI has one list to render.
    known = set(ordered)
    for key in request.instrument_keys:
        cleaned = key.strip()
        if cleaned and cleaned not in known:
            unresolved.append(SymbolResolutionOut(input=cleaned, status="NOT_FOUND"))

    targets = [
        _Target(
            instrument_key=row.instrument_key,
            symbol=row.symbol,
            name=row.name,
            isin=(row.isin or "").strip().upper() or None,
        )
        for row in ordered.values()
    ]
    return targets, unresolved


# --------------------------------------------------------------------------- #
# data freshness
# --------------------------------------------------------------------------- #
def _latest_completed(
    session: Session,
    benchmark_key: str,
    settings: Settings,
    timeframe: Literal["day", "week"] = "day",
) -> date | None:
    window = completed_session_window(
        session, benchmark_key, count=1, settings=settings, timeframe=timeframe
    )
    return window[0] if window else None


async def _refresh(
    session: Session,
    targets: Sequence[_Target],
    provider: MarketDataProvider,
    settings: Settings,
) -> list[ErrorBody]:
    """Sync whichever timeframes are behind, for whichever symbols are behind.

    The benchmark is fetched first by :func:`sync_instruments` itself, so a symbol
    that is current but sits on a stale benchmark still gets a fresh index.
    """
    failures: list[ErrorBody] = []
    keys = [target.instrument_key for target in targets]

    timeframes: tuple[Literal["day", "week"], ...] = ("day", "week")
    for timeframe in timeframes:
        # A cached benchmark cannot establish its own freshness. Refresh each
        # requested symbol and the benchmark, overlapping the latest stored bar.
        outcome = await sync_instruments(
            session, provider, keys, settings=settings, timeframe=timeframe
        )
        failures.extend(
            ErrorBody(
                code=failure.code,
                message=f"{failure.symbol} ({timeframe}): {failure.message}",
                details={
                    "symbol": failure.symbol,
                    "timeframe": timeframe,
                    "instrumentKey": failure.instrument_key,
                },
            )
            for failure in outcome.failures
        )
    return failures


# --------------------------------------------------------------------------- #
# fundamentals
# --------------------------------------------------------------------------- #
def _latest_change(history: Sequence[FundamentalHistoryPoint]) -> tuple[str, float] | None:
    """Newest reported change, or ``None`` when Upstox published none.

    Deliberately a tolerant twin of the helper in :mod:`app.scans.fundamentals`,
    which raises. There, a missing number must fail a gate; here it must only
    cost one factor.
    """
    if not history or history[0].change_pct is None:
        return None
    value = float(history[0].change_pct)
    return history[0].period, value


def _institutional(
    holdings: Sequence[ShareHolding],
) -> tuple[str, float, float] | None:
    """Total FII + DII + mutual-fund holding for the two newest comparable periods."""
    by_category = {item.category: item for item in holdings}
    if any(category not in by_category for category in INSTITUTIONAL_CATEGORIES):
        return None

    histories = {
        category: {point.period: point.value for point in by_category[category].history}
        for category in INSTITUTIONAL_CATEGORIES
    }
    periods = [
        point.period
        for point in by_category[INSTITUTIONAL_CATEGORIES[0]].history
        if all(point.period in histories[category] for category in INSTITUTIONAL_CATEGORIES)
    ]
    if len(periods) < 2:
        return None
    current, previous = periods[0], periods[1]
    return (
        f"{current} vs {previous}",
        float(sum(histories[category][current] for category in INSTITUTIONAL_CATEGORIES)),
        float(sum(histories[category][previous] for category in INSTITUTIONAL_CATEGORIES)),
    )


def _ratio(ratios: Sequence[KeyRatio], name: str) -> tuple[float, float] | None:
    for ratio in ratios:
        if ratio.name.upper() == name:
            return float(ratio.company_value), float(ratio.sector_value)
    return None


def _fundamental_inputs(
    income: CompanyIncome | None,
    holdings: Sequence[ShareHolding] | None,
    ratios: Sequence[KeyRatio] | None,
    reason: str,
) -> FundamentalInputs:
    revenue = _latest_change(income.revenue) if income else None
    profit = _latest_change(income.net_profit) if income else None
    institutional = _institutional(holdings) if holdings else None
    roe = _ratio(ratios, "ROE") if ratios else None
    roce = _ratio(ratios, "ROCE") if ratios else None

    return FundamentalInputs(
        revenue_growth_pct=revenue[1] if revenue else None,
        revenue_period=revenue[0] if revenue else "",
        net_profit_growth_pct=profit[1] if profit else None,
        net_profit_period=profit[0] if profit else "",
        institutional_holding_pct=institutional[1] if institutional else None,
        previous_institutional_holding_pct=institutional[2] if institutional else None,
        institutional_period=institutional[0] if institutional else "",
        roe_pct=roe[0] if roe else None,
        sector_roe_pct=roe[1] if roe else None,
        roce_pct=roce[0] if roce else None,
        sector_roce_pct=roce[1] if roce else None,
        unavailable_reason=reason,
    )


async def _fetch_fundamentals(
    targets: Sequence[_Target],
    provider: MarketDataProvider,
    settings: Settings,
) -> dict[str, FundamentalInputs]:
    """One bounded fan-out over the three Upstox fundamental endpoints.

    Every call is individually tolerated: a symbol whose shareholding endpoint
    fails still gets its revenue and ROE factors. Only an expired token is
    re-raised, because every later call in the batch would fail the same way.
    """
    semaphore = asyncio.Semaphore(settings.provider_max_concurrency)

    async def one(target: _Target) -> tuple[str, FundamentalInputs]:
        if not target.isin:
            return target.instrument_key, _fundamental_inputs(
                None, None, None, "The instrument master has no ISIN for this symbol."
            )
        async with semaphore:
            results = await asyncio.gather(
                provider.fetch_income_statement(target.isin),
                provider.fetch_share_holdings(target.isin),
                provider.fetch_key_ratios(target.isin),
                return_exceptions=True,
            )

        collected: list[object | None] = []
        reasons: list[str] = []
        for label, result in zip(("income", "holdings", "ratios"), results, strict=True):
            if isinstance(result, BaseException):
                if isinstance(result, AppError) and result.code is ErrorCode.UPSTOX_AUTH_EXPIRED:
                    raise result
                reasons.append(f"{label}: {getattr(result, 'message', str(result))}")
                collected.append(None)
            else:
                collected.append(result)

        income, holdings, ratios = collected
        return target.instrument_key, _fundamental_inputs(
            income if isinstance(income, CompanyIncome) else None,
            holdings if isinstance(holdings, tuple) else None,
            ratios if isinstance(ratios, tuple) else None,
            "; ".join(reasons),
        )

    pairs = await asyncio.gather(*(one(target) for target in targets))
    return dict(pairs)


# --------------------------------------------------------------------------- #
# entry point
# --------------------------------------------------------------------------- #
def _as_candles(rows: Sequence[object]) -> list[Candle]:
    return [
        Candle(
            session_date=row.session_date,  # type: ignore[attr-defined]
            open=float(row.open),  # type: ignore[attr-defined]
            high=float(row.high),  # type: ignore[attr-defined]
            low=float(row.low),  # type: ignore[attr-defined]
            close=float(row.close),  # type: ignore[attr-defined]
            volume=float(row.volume),  # type: ignore[attr-defined]
        )
        for row in rows
    ]


async def analyze_symbols(
    session: Session,
    request: SwingAnalysisRequest,
    *,
    provider_factory: ProviderFactory | None = None,
    settings: Settings | None = None,
) -> SwingAnalysisResponse:
    """Resolve, refresh, score and assemble the response for one request."""
    config = settings or get_settings()
    benchmark_key = require_benchmark_key(session, config)
    targets, unresolved = _resolve(session, request)
    requested = len(targets) + len(unresolved)
    if targets:
        require_idle_sync(session, ["day", "week"])

    failures: list[ErrorBody] = []
    fundamentals: dict[str, FundamentalInputs] = {}
    synced = False

    if targets and (request.sync or request.include_fundamentals):
        factory = provider_factory or build_upstox_provider
        provider = factory(session, settings=config)
        try:
            if request.sync:
                failures.extend(await _refresh(session, targets, provider, config))
                synced = not failures
                if any(f.details.get("instrumentKey") == benchmark_key for f in failures):
                    raise AppError(
                        "Benchmark sync failed. Refresh data before analysing.",
                        code=ErrorCode.DATA_NOT_READY,
                    )
            if request.include_fundamentals:
                fundamentals = await _fetch_fundamentals(targets, provider, config)
        finally:
            await provider.aclose()

    latest_completed = _latest_completed(session, benchmark_key, config)
    moment = datetime.now(IST)
    finalization = parse_finalization(config.market_close_finalization_hhmm)
    analysis_time = (
        min(moment, datetime.combine(latest_completed, finalization, tzinfo=IST))
        if latest_completed
        else moment
    )
    weekly_window = completed_session_window(
        session, benchmark_key, count=1, settings=config, timeframe="week", now=analysis_time
    )
    if targets:
        require_current_benchmark(session, benchmark_key, "day", config, moment)
        require_current_benchmark(session, benchmark_key, "week", config, analysis_time)
    daily_repo = CandleRepo(session, "day")
    weekly_repo = CandleRepo(session, "week")
    benchmark_daily = _as_candles(
        daily_repo.load_candles(
            benchmark_key,
            limit=DAILY_HISTORY_LIMIT,
            completed_at=moment,
            finalization=finalization,
            through=latest_completed,
        )
    )
    if targets and not benchmark_daily:
        raise AppError(
            "No finalized benchmark candles are available. Sync data first.",
            code=ErrorCode.DATA_NOT_READY,
        )

    reports: list[SwingReportOut] = []
    for target in targets:
        if any(f.details.get("instrumentKey") == target.instrument_key for f in failures):
            continue
        try:
            daily_rows = daily_repo.load_candles(
                target.instrument_key,
                limit=DAILY_HISTORY_LIMIT,
                completed_at=moment,
                finalization=finalization,
                through=latest_completed,
            )
            if daily_rows and latest_completed and daily_rows[-1].session_date != latest_completed:
                failures.append(
                    ErrorBody(
                        code=str(ErrorCode.DATA_NOT_READY),
                        message=f"{target.symbol} has no finalized candle for {latest_completed}.",
                        details={"symbol": target.symbol},
                    )
                )
                continue
            weekly_rows = weekly_repo.load_candles(
                target.instrument_key,
                limit=WEEKLY_HISTORY_LIMIT,
                completed_at=analysis_time,
                finalization=finalization,
                through=latest_completed,
            )
            if weekly_rows and weekly_window and weekly_rows[-1].session_date != weekly_window[0]:
                failures.append(
                    ErrorBody(
                        code=str(ErrorCode.DATA_NOT_READY),
                        message=f"{target.symbol} has stale weekly data. Refresh before analysing.",
                        details={"symbol": target.symbol, "timeframe": "week"},
                    )
                )
                continue
            report = swing_score.analyze(
                target.instrument_key,
                target.symbol,
                _as_candles(daily_rows),
                _as_candles(weekly_rows),
                benchmark_daily,
                name=target.name,
                isin=target.isin,
                fundamentals=fundamentals.get(target.instrument_key),
            )
        except Exception:  # pragma: no cover - defensive; the analyser does not raise
            logger.exception("Swing analysis failed for %s", target.symbol)
            failures.append(
                ErrorBody(
                    code=str(ErrorCode.INTERNAL_ERROR),
                    message=f"{target.symbol} could not be analysed.",
                    details={"symbol": target.symbol},
                )
            )
            continue
        reports.append(_to_out(report))

    # Best evidence first: that is the order a decision gets made in.
    reports.sort(key=lambda item: item.score, reverse=True)

    return SwingAnalysisResponse(
        requested=requested,
        analyzed=len(reports),
        latest_completed_session=latest_completed,
        benchmark_instrument_key=benchmark_key,
        synced=synced,
        reports=reports,
        unresolved=unresolved,
        failures=failures,
    )


def _to_out(report: SwingScoreReport) -> SwingReportOut:
    """Validate the pure dataclass into the API contract.

    ``ApiModel`` sets ``from_attributes``, so the nested frozen dataclasses map
    field-for-field; nothing is re-listed here that the analyser already named.
    """
    return SwingReportOut.model_validate(report)
