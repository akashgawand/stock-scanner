import math
from datetime import date, timedelta

from app.core.config import ScannerSettings
from app.scans.momentum_leaders import scan_universe
from app.scans.types import Candle


def test_ranks_only_structurally_healthy_momentum_leaders():
    days = [date(2024, 1, 1) + timedelta(days=i) for i in range(280)]
    benchmark = [
        Candle(day, close, close + 1, close - 1, close, 2_000_000)
        for i, day in enumerate(days)
        for close in [200 + i * 0.08]
    ]
    items = []
    for index in range(10):
        slope = 0.10 + index * 0.015
        bars = [
            Candle(day, close - 0.2, close + 1, close - 1, close, 2_000_000)
            for i, day in enumerate(days)
            for close in [100 + i * slope + 1.5 * math.sin(i / 2)]
        ]
        items.append((f"NSE_EQ|S{index}", f"S{index}", bars))

    results = scan_universe(items, benchmark, [days[-1]], ScannerSettings())

    winners = [result for result in results if result.matched]
    assert [result.symbol for result in winners] == ["S8", "S9"]
    best = winners[-1].setups[0].as_dict()
    assert best["rank"] == 1
    assert best["verdict"] == "MOMENTUM_RALLY"
    assert best["higherHighs"] is True
    assert best["higherLows"] is True
    assert best["return1mPct"] > 0
    assert best["relativeStrength6mPct"] > 0
    assert 0 < best["riskPct"] <= 8
    assert best["minimumHoldingSessions"] == 20
    assert best["maximumHoldingSessions"] == 40
