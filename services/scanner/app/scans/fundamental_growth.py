"""Pure fundamental growth, quality and valuation ranking."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import date

from app.core.config import ScannerSettings
from app.core.errors import ErrorCode
from app.data_providers.base import CompanyIncome, FundamentalHistoryPoint, KeyRatio
from app.scans.types import Candle, FundamentalGrowthSetup, SymbolScanResult

MINIMUM_SCORE = 60
CONFIG = {"minimumScore": MINIMUM_SCORE, "rankingBasis": "current fundamentals only"}


def scan_universe(
    items: Sequence[tuple[str, str, Sequence[Candle]]],
    _benchmark: Sequence[Candle],
    sessions: Sequence[date],
    _settings: ScannerSettings,
) -> list[SymbolScanResult]:
    as_of = max(sessions) if sessions else None
    return [
        SymbolScanResult(
            instrument_key=key,
            symbol=symbol,
            matched=bool(bars and as_of),
            latest_data_date=bars[-1].session_date if bars else None,
            diagnostic_code=None if bars and as_of else str(ErrorCode.DATA_NOT_READY),
            diagnostic_message=None if bars and as_of else "One completed session is required.",
        )
        for key, symbol, bars in items
    ]


def _growth(history: Sequence[FundamentalHistoryPoint]) -> tuple[str, float, bool | None] | None:
    if not history or history[0].change_pct is None:
        return None
    current = float(history[0].change_pct)
    previous = (
        float(history[1].change_pct)
        if len(history) > 1 and history[1].change_pct is not None
        else None
    )
    return history[0].period, current, current > previous if previous is not None else None


def _tier(value: float, tiers: Sequence[tuple[float, int]]) -> int:
    return next((points for threshold, points in tiers if value >= threshold), 0)


def apply_fundamentals(
    result: SymbolScanResult,
    income: CompanyIncome,
    ratios: Sequence[KeyRatio],
) -> SymbolScanResult:
    revenue = _growth(income.revenue)
    profit = _growth(income.net_profit)
    if revenue is None or profit is None or revenue[1] <= 0 or profit[1] <= 0:
        return _reject(result, "Revenue and net profit must both be growing.", "growth")

    values = {ratio.name.strip().upper(): ratio for ratio in ratios}
    required = ("P/E", "P/B", "ROA", "ROE", "ROCE", "EV/EBITDA")
    if any(name not in values for name in required):
        return _reject(
            result,
            "P/E, P/B, ROA, ROE, ROCE and EV/EBITDA are required.",
            "ratios_unavailable",
            ErrorCode.DATA_NOT_READY,
        )
    pe, pb, roa, roe, roce, ev = (values[name] for name in required)
    if min(roa.company_value, roe.company_value, roce.company_value) <= 0:
        return _reject(result, "ROA, ROE and ROCE must all be positive.", "profitability")

    growth_score = (
        _tier(revenue[1], ((20, 15), (10, 12), (5, 9), (0.000001, 5)))
        + _tier(profit[1], ((25, 15), (15, 12), (5, 9), (0.000001, 5)))
        + (5 if revenue[2] is True else 0)
        + (5 if profit[2] is True else 0)
    )
    quality_score = (
        5
        + (10 if roe.company_value >= roe.sector_value else 0)
        + (10 if roce.company_value >= roce.sector_value else 0)
        + (10 if roa.company_value >= roa.sector_value else 0)
    )
    valuation_score = sum(
        points
        for ratio, points in ((pe, 10), (pb, 7), (ev, 8))
        if ratio.company_value > 0
        and ratio.sector_value > 0
        and ratio.company_value <= ratio.sector_value
    )
    breakdown: dict[str, float] = {
        "growth": float(growth_score),
        "quality": float(quality_score),
        "valuation": float(valuation_score),
    }
    score = round(sum(breakdown.values()))
    if score < MINIMUM_SCORE:
        return _reject(
            result,
            f"Fundamental score {score}/100 is below {MINIMUM_SCORE}.",
            "minimum_score",
        )

    premiums = [
        label
        for label, ratio in (("P/E", pe), ("P/B", pb), ("EV/EBITDA", ev))
        if ratio.sector_value > 0 and ratio.company_value > ratio.sector_value
    ]
    watchouts = [
        f"{', '.join(premiums)} trade above sector benchmarks."
        if premiums
        else "Valuation ratios are at or below sector benchmarks."
    ]
    if revenue[2] is False or profit[2] is False:
        watchouts.append("At least one reported growth rate is decelerating.")
    watchouts.append("Current fundamentals are a snapshot, not a future-return forecast.")
    periods = " / ".join(dict.fromkeys((revenue[0], profit[0])))
    assert result.latest_data_date is not None
    setup = FundamentalGrowthSetup(
        date=result.latest_data_date,
        score=score,
        grade="A+" if score >= 85 else "A" if score >= 75 else "B",
        score_breakdown=breakdown,
        revenue_growth_pct=revenue[1],
        profit_growth_pct=profit[1],
        revenue_accelerating=revenue[2],
        profit_accelerating=profit[2],
        reporting_period=periods,
        pe_ratio=pe.company_value,
        sector_pe_ratio=pe.sector_value,
        pb_ratio=pb.company_value,
        sector_pb_ratio=pb.sector_value,
        roa_pct=roa.company_value,
        sector_roa_pct=roa.sector_value,
        roe_pct=roe.company_value,
        sector_roe_pct=roe.sector_value,
        roce_pct=roce.company_value,
        sector_roce_pct=roce.sector_value,
        ev_ebitda=ev.company_value,
        sector_ev_ebitda=ev.sector_value,
        expectation=(
            "High current fundamental strength; verify that future filings sustain growth."
            if score >= 85
            else "Solid current fundamentals; monitor growth persistence and valuation."
        ),
        watchouts=tuple(watchouts),
    )
    return replace(result, setups=(setup,), payload={**result.payload, "ranking": setup.as_dict()})


def _reject(
    result: SymbolScanResult,
    message: str,
    veto: str,
    code: ErrorCode = ErrorCode.NO_MATCH,
) -> SymbolScanResult:
    return replace(
        result,
        matched=False,
        setups=(),
        diagnostic_code=str(code),
        diagnostic_message=message,
        payload={**result.payload, "vetoes": [veto]},
    )


__all__ = ["CONFIG", "apply_fundamentals", "scan_universe"]
