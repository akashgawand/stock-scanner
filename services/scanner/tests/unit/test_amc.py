from datetime import date, timedelta

from app.core.config import ScannerSettings
from app.data_providers.base import CompanyIncome, FundamentalHistoryPoint
from app.scans.amc import apply_earnings, scan_universe
from app.scans.types import AmcSetup, Candle


def _bars(slope: float, *, breakout: bool = True) -> list[Candle]:
    days = [date(2024, 1, 1) + timedelta(days=index) for index in range(280)]
    bars = []
    for index, day in enumerate(days):
        close = 100 + index * slope
        bars.append(Candle(day, close - 0.3, close + 1, close - 1, close, 1_000_000))
    anchor = bars[-11].close
    for offset in range(10):
        close = anchor + (offset % 4) * 1.0
        bars[-10 + offset] = Candle(
            days[-10 + offset], close - 0.2, close + 0.5, close - 0.5, close, 700_000
        )
    if breakout:
        trigger = max(bar.high for bar in bars[-10:-1])
        close = trigger + 0.05
        bars[-1] = Candle(days[-1], close - 0.4, close + 0.4, close - 0.6, close, 2_500_000)
    return bars


def _income(revenue: float, profit: float) -> CompanyIncome:
    return CompanyIncome(
        revenue=(
            FundamentalHistoryPoint("Jun 2026", 100, revenue),
            FundamentalHistoryPoint("Mar 2026", 80, revenue - 5),
        ),
        net_profit=(
            FundamentalHistoryPoint("Jun 2026", 30, profit),
            FundamentalHistoryPoint("Mar 2026", 20, profit - 10),
        ),
    )


def test_amc_scores_confirmed_leader_after_earnings_catalyst():
    benchmark = _bars(0.08, breakout=False)
    items = [(f"NSE_EQ|S{i}", f"S{i}", _bars(0.22 + i * 0.02)) for i in range(5)]
    industries = {key: "Industrials" for key, _symbol, _bars_value in items}

    results = scan_universe(
        items, benchmark, [benchmark[-1].session_date], ScannerSettings(), industries
    )
    candidates = [result for result in results if result.matched]

    assert candidates
    completed = apply_earnings(candidates[-1], _income(24, 31))
    assert completed.matched is True
    setup = completed.setups[0]
    assert isinstance(setup, AmcSetup)
    assert setup.score >= 80
    assert setup.grade in {"A+", "A", "B+"}
    assert setup.verdict == "HIGH_QUALITY_CANDIDATE"
    assert setup.setup_type == "EARNINGS_BREAKOUT"
    assert setup.score_breakdown["earnings"] == 20
    assert setup.market_regime in {"GREEN", "YELLOW", "RED"}
    assert 0 < setup.risk_pct <= 7
    assert setup.risk_reward >= 1.8


def test_amc_rejects_candidate_without_required_growth():
    benchmark = _bars(0.08, breakout=False)
    items = [(f"NSE_EQ|S{i}", f"S{i}", _bars(0.22 + i * 0.02)) for i in range(5)]
    industries = {key: "Industrials" for key, _symbol, _bars_value in items}
    candidate = next(
        result
        for result in scan_universe(
            items, benchmark, [benchmark[-1].session_date], ScannerSettings(), industries
        )
        if result.matched
    )

    rejected = apply_earnings(candidate, _income(10, 15))

    assert rejected.matched is False
    assert rejected.setups == ()
    assert rejected.diagnostic_message == (
        "AMC requires revenue growth of 20% or profit growth of 25%."
    )
