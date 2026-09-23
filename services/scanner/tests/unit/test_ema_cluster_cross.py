from __future__ import annotations

from datetime import date, timedelta

import pytest
from app.core.config import ScannerSettings
from app.core.errors import ErrorCode
from app.scans.ema_cluster_cross import PAIR_WINDOW, scan_symbol
from app.scans.types import Candle


def _candles(*, signal_volume: float = 2000, volumes_available: bool = True) -> list[Candle]:
    closes = [100.0] * 210 + [120.0] * 10
    start = date(2025, 1, 1)
    candles = []
    for index, close in enumerate(closes):
        high = 125.0 if index == 205 else close
        volume = 1000.0 if volumes_available else 0.0
        if index == 210:
            volume = signal_volume if volumes_available else 0.0
        candles.append(
            Candle(
                session_date=start + timedelta(days=index),
                open=close,
                high=high,
                low=close,
                close=close,
                volume=volume,
            )
        )
    return candles


def test_both_recent_crosses_match_with_resistance_and_volume_evidence() -> None:
    candles = _candles()

    result = scan_symbol(
        "NSE_EQ|PAIR",
        "PAIR",
        candles,
        [candle.session_date for candle in candles[-10:]],
        ScannerSettings(),
    )

    assert result.matched is True
    setup = result.setups[0]
    assert setup.ema20_cross_date == candles[-10].session_date
    assert setup.ema50_cross_date == candles[-10].session_date
    assert setup.cross_gap_sessions == 0
    assert setup.signal_age_sessions == 9
    assert setup.next_resistance == 125.0
    assert setup.distance_to_resistance_pct == pytest.approx(4.1666667)
    assert setup.ema20_volume_change_pct == pytest.approx(100.0)
    assert setup.ema20_volume_risen is True
    assert setup.ema50_volume_change_pct == pytest.approx(100.0)
    assert setup.ema50_volume_risen is True
    assert PAIR_WINDOW == 7


def test_cross_older_than_ten_session_window_is_not_repeated() -> None:
    candles = _candles()

    result = scan_symbol(
        "NSE_EQ|OLD",
        "OLD",
        candles,
        [candle.session_date for candle in candles[-9:]],
        ScannerSettings(),
    )

    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.NO_MATCH)


def test_missing_volume_is_reported_without_rejecting_price_signal() -> None:
    candles = _candles(volumes_available=False)

    result = scan_symbol(
        "NSE_EQ|NOVOLUME",
        "NOVOLUME",
        candles,
        [candle.session_date for candle in candles[-10:]],
        ScannerSettings(),
    )

    assert result.matched is True
    assert result.setups[0].ema20_volume_change_pct is None
    assert result.setups[0].ema20_volume_risen is None


def test_short_history_is_a_data_diagnostic() -> None:
    candles = _candles()[:199]

    result = scan_symbol(
        "NSE_EQ|SHORT",
        "SHORT",
        candles,
        [candle.session_date for candle in candles[-10:]],
        ScannerSettings(),
    )

    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.INSUFFICIENT_HISTORY_SLOW_EMA)
