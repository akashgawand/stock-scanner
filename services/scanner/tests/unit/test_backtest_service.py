from datetime import date

import pytest
from app.services.backtest_service import summarize_trades


def test_summary_uses_fixed_equal_signal_allocations_and_realized_drawdown() -> None:
    trades = [
        {"exitDate": date(2026, 1, 10), "returnPct": 10},
        {"exitDate": date(2026, 1, 20), "returnPct": -5},
        {"exitDate": date(2026, 2, 10), "returnPct": 20},
    ]

    summary, equity, drawdown, monthly = summarize_trades(trades, 90_000)

    assert summary["endingCapital"] == pytest.approx(97_500)
    assert summary["totalReturnPct"] == pytest.approx(8.333333)
    assert summary["winRatePct"] == pytest.approx(66.666667)
    assert summary["profitFactor"] == pytest.approx(6)
    assert summary["maxDrawdownPct"] == pytest.approx(-1.612903)
    assert equity[-1]["value"] == pytest.approx(97_500)
    assert drawdown[1]["value"] < 0
    assert monthly == [
        {"month": "2026-01", "returnPct": pytest.approx(1.666667)},
        {"month": "2026-02", "returnPct": pytest.approx(6.666667)},
    ]
