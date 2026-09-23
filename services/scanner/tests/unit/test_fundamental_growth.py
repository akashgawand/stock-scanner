from datetime import date

from app.core.config import ScannerSettings
from app.data_providers.base import CompanyIncome, FundamentalHistoryPoint, KeyRatio
from app.scans.fundamental_growth import apply_fundamentals, scan_universe
from app.scans.types import Candle, FundamentalGrowthSetup


def _income(revenue: float = 24, profit: float = 31) -> CompanyIncome:
    return CompanyIncome(
        revenue=(
            FundamentalHistoryPoint("Jun 2026", 100, revenue),
            FundamentalHistoryPoint("Mar 2026", 80, 18),
        ),
        net_profit=(
            FundamentalHistoryPoint("Jun 2026", 30, profit),
            FundamentalHistoryPoint("Mar 2026", 20, 20),
        ),
    )


def _ratios() -> tuple[KeyRatio, ...]:
    return (
        KeyRatio("P/E", 22, 28),
        KeyRatio("P/B", 3, 4),
        KeyRatio("ROA", 12, 9),
        KeyRatio("ROE", 21, 16),
        KeyRatio("ROCE", 24, 18),
        KeyRatio("EV/EBITDA", 14, 17),
    )


def _candidate():
    day = date(2026, 9, 18)
    bar = Candle(day, 100, 101, 99, 100, 1)
    return scan_universe([("NSE_EQ|ACME", "ACME", [bar])], [], [day], ScannerSettings())[0]


def test_fundamental_growth_scores_only_reported_company_evidence():
    result = apply_fundamentals(_candidate(), _income(), _ratios())

    assert result.matched is True
    setup = result.setups[0]
    assert isinstance(setup, FundamentalGrowthSetup)
    assert setup.score == 100
    assert setup.score_breakdown == {"growth": 40, "quality": 35, "valuation": 25}
    assert setup.pe_ratio == 22
    assert setup.roce_pct == 24


def test_fundamental_growth_rejects_declining_profit():
    result = apply_fundamentals(_candidate(), _income(profit=-2), _ratios())

    assert result.matched is False
    assert result.diagnostic_message == "Revenue and net profit must both be growing."
