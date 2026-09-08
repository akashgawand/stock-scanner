from datetime import UTC, datetime

import pytest
from app.data_providers.base import (
    CompanyIncome,
    FundamentalHistoryPoint,
    KeyRatio,
    ShareHolding,
)
from app.scans.fundamentals import (
    FundamentalsUnavailable,
    evaluate_law,
    evaluate_minervini,
)

NOW = datetime(2026, 9, 2, tzinfo=UTC)


def point(period: str, value: float, change: float | None = None) -> FundamentalHistoryPoint:
    return FundamentalHistoryPoint(period, value, change)


def income(revenue_change: float = 5, profit_change: float = 7) -> CompanyIncome:
    return CompanyIncome(
        revenue=(point("Jun 2026", 120, revenue_change),),
        net_profit=(point("Jun 2026", 20, profit_change),),
    )


def holdings(current: float = 10, previous: float = 9) -> tuple[ShareHolding, ...]:
    return tuple(
        ShareHolding(category, (point("Jun 2026", current), point("Mar 2026", previous)))
        for category in ("fii", "other_dii", "mutual_funds")
    )


def test_minervini_requires_growth_and_non_decreasing_institutional_ownership() -> None:
    passed = evaluate_minervini("INE001", income(), holdings(), NOW)
    failed = evaluate_minervini("INE001", income(profit_change=-1), holdings(8, 9), NOW)

    assert passed.passed is True
    assert failed.passed is False
    assert {check.key for check in failed.checks if not check.passed} == {
        "net_profit_growth",
        "institutional_holding",
    }
    assert "Net-profit growth" in failed.failure_message()


def test_law_requires_growth_and_sector_beating_roe_roce() -> None:
    ratios = (
        KeyRatio("ROE", 18, 16),
        KeyRatio("ROCE", 12, 14),
    )

    evidence = evaluate_law("INE001", income(), ratios, NOW)

    assert evidence.passed is False
    assert [check.key for check in evidence.checks if not check.passed] == ["roce"]


def test_missing_required_fundamental_field_is_unavailable() -> None:
    with pytest.raises(FundamentalsUnavailable, match="latest revenue growth"):
        evaluate_law("INE001", CompanyIncome((), ()), (), NOW)
