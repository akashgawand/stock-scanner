"""Pure fundamental gates for Champion Lab playbooks."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from app.data_providers.base import (
    CompanyIncome,
    FundamentalHistoryPoint,
    KeyRatio,
    ShareHolding,
)

PlaybookId = Literal["minervini", "law"]
Comparison = Literal["gt", "gte"]


class FundamentalsUnavailable(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class FundamentalCheck:
    key: str
    label: str
    actual: float
    benchmark: float
    comparison: Comparison
    period: str
    passed: bool

    def as_dict(self) -> dict[str, object]:
        return {
            "key": self.key,
            "label": self.label,
            "actual": self.actual,
            "benchmark": self.benchmark,
            "comparison": self.comparison,
            "period": self.period,
            "unit": "%",
            "passed": self.passed,
        }


@dataclass(frozen=True, slots=True)
class FundamentalEvidence:
    playbook_id: PlaybookId
    isin: str
    fetched_at: datetime
    checks: tuple[FundamentalCheck, ...]

    @property
    def passed(self) -> bool:
        return all(check.passed for check in self.checks)

    def as_dict(self) -> dict[str, object]:
        return {
            "provider": "UPSTOX",
            "playbookId": self.playbook_id,
            "isin": self.isin,
            "fetchedAt": self.fetched_at.isoformat(),
            "passed": self.passed,
            "checks": [check.as_dict() for check in self.checks],
        }

    def failure_message(self) -> str:
        failures = []
        for check in self.checks:
            if check.passed:
                continue
            operator = ">" if check.comparison == "gt" else ">="
            failures.append(
                f"{check.label} {check.actual:.2f}% must be {operator} {check.benchmark:.2f}%"
            )
        return "Fundamental filter failed: " + "; ".join(failures) + "."


def evaluate_minervini(
    isin: str,
    income: CompanyIncome,
    holdings: tuple[ShareHolding, ...],
    fetched_at: datetime,
) -> FundamentalEvidence:
    revenue_period, revenue_growth = _latest_change(income.revenue, "revenue growth")
    profit_period, profit_growth = _latest_change(income.net_profit, "net-profit growth")
    current_period, previous_period, current_holding, previous_holding = _institutional_holdings(
        holdings
    )
    checks = (
        _check("revenue_growth", "Revenue growth", revenue_growth, 0.0, "gt", revenue_period),
        _check("net_profit_growth", "Net-profit growth", profit_growth, 0.0, "gt", profit_period),
        _check(
            "institutional_holding",
            "Institutional ownership",
            current_holding,
            previous_holding,
            "gte",
            f"{current_period} vs {previous_period}",
        ),
    )
    return FundamentalEvidence("minervini", isin, fetched_at, checks)


def evaluate_law(
    isin: str,
    income: CompanyIncome,
    ratios: tuple[KeyRatio, ...],
    fetched_at: datetime,
) -> FundamentalEvidence:
    revenue_period, revenue_growth = _latest_change(income.revenue, "revenue growth")
    profit_period, profit_growth = _latest_change(income.net_profit, "net-profit growth")
    by_name = {ratio.name.upper(): ratio for ratio in ratios}
    try:
        roe = by_name["ROE"]
        roce = by_name["ROCE"]
    except KeyError as exc:
        raise FundamentalsUnavailable(f"Upstox did not return {exc.args[0]}.") from exc
    checks = (
        _check("revenue_growth", "Revenue growth", revenue_growth, 0.0, "gt", revenue_period),
        _check("net_profit_growth", "Net-profit growth", profit_growth, 0.0, "gt", profit_period),
        _check("roe", "ROE", roe.company_value, roe.sector_value, "gte", "Current"),
        _check("roce", "ROCE", roce.company_value, roce.sector_value, "gte", "Current"),
    )
    return FundamentalEvidence("law", isin, fetched_at, checks)


def _latest_change(history: tuple[FundamentalHistoryPoint, ...], label: str) -> tuple[str, float]:
    if not history or history[0].change_pct is None:
        raise FundamentalsUnavailable(f"Upstox did not return the latest {label}.")
    return history[0].period, history[0].change_pct


def _institutional_holdings(
    holdings: tuple[ShareHolding, ...],
) -> tuple[str, str, float, float]:
    required = ("fii", "other_dii", "mutual_funds")
    by_category = {item.category: item for item in holdings}
    if any(category not in by_category for category in required):
        raise FundamentalsUnavailable("Upstox did not return all institutional categories.")

    histories = {
        category: {point.period: point.value for point in by_category[category].history}
        for category in required
    }
    ordered_periods = [
        point.period
        for point in by_category[required[0]].history
        if all(point.period in histories[category] for category in required)
    ]
    if len(ordered_periods) < 2:
        raise FundamentalsUnavailable("Upstox did not return two comparable holding periods.")
    current_period, previous_period = ordered_periods[:2]
    current = sum(histories[category][current_period] for category in required)
    previous = sum(histories[category][previous_period] for category in required)
    return current_period, previous_period, current, previous


def _check(
    key: str,
    label: str,
    actual: float,
    benchmark: float,
    comparison: Comparison,
    period: str,
) -> FundamentalCheck:
    passed = actual > benchmark if comparison == "gt" else actual >= benchmark
    return FundamentalCheck(key, label, actual, benchmark, comparison, period, passed)
