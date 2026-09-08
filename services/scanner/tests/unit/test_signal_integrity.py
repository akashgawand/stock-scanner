"""Regression checks from the swing-strategy correctness review."""

from datetime import date, timedelta

import pytest
from app.core.config import Settings
from app.core.errors import AppError, ErrorCode
from app.scans.engine import validated_candles
from app.scans.swing_score import FundamentalInputs, _clean, analyze
from app.scans.types import Candle, SymbolScanResult
from app.services.scan_service import _apply_fundamental_filter


def test_impossible_ohlc_is_rejected_by_both_calculation_paths() -> None:
    for high, low, close in [(90, 110, 100), (110, 90, 120), (99, 90, 95)]:
        candle = Candle(date(2026, 9, 4), 100, high, low, close, 1000)
        with pytest.raises(AppError) as error:
            validated_candles([candle])
        assert error.value.code == ErrorCode.INVALID_CANDLE_DATA
        assert _clean([candle]) == ([], 1)


def test_negative_stop_and_wide_stop_are_not_viable() -> None:
    for high, low in [(100, 1), (11, 8)]:
        rows = [
            Candle(date(2025, 1, 1) + timedelta(days=i), 10, high, low, 10, 1_000_000)
            for i in range(70)
        ]
        report = analyze("TEST", "TEST", rows, [], rows)
        assert report.trade_plan.risk_pct is None or report.trade_plan.risk_pct > 8
        assert not report.trade_plan.viable


def test_partial_fundamentals_do_not_claim_full_pillar_coverage() -> None:
    report = analyze(
        "TEST", "TEST", [], [], [], fundamentals=FundamentalInputs(revenue_growth_pct=30)
    )
    pillar = next(p for p in report.pillars if p.key == "FUNDAMENTALS")
    assert sum(f.available for f in pillar.factors) == 1
    assert 0 < pillar.available_points < pillar.max_points


async def test_vcp_requires_contraction_before_fetching_fundamentals() -> None:
    candidate = SymbolScanResult(
        "TEST", "TEST", True, payload={"frameworks": ["CHAIKIN_ACCUMULATION"]}
    )

    def unexpected_provider(*args, **kwargs):
        pytest.fail("A non-VCP setup should not fetch fundamentals")

    results = await _apply_fundamental_filter(
        None, [candidate], "minervini", provider_factory=unexpected_provider, settings=Settings()
    )
    assert not results[0].matched
    assert results[0].payload["vetoes"] == ["volatility_contraction_required"]
