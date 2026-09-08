from __future__ import annotations

from datetime import date, timedelta

from app.core.config import ScannerSettings
from app.core.errors import ErrorCode
from app.scans.golden_cross import scan_symbol
from app.scans.types import Candle


def _candles(closes: list[float]) -> list[Candle]:
    start = date(2025, 1, 1)
    return [
        Candle(
            session_date=start + timedelta(days=index),
            open=close,
            high=close + 1,
            low=close - 1,
            close=close,
            volume=1000,
        )
        for index, close in enumerate(closes)
    ]


def test_sma_50_crossing_above_sma_200_matches() -> None:
    candles = _candles([200 - index * 0.5 for index in range(200)] + [300.0] * 13)
    session = candles[-1].session_date

    result = scan_symbol("NSE_EQ|CROSS", "CROSS", candles, [session], ScannerSettings())

    assert result.matched is True
    setup = result.setups[0]
    assert setup.date == session
    assert setup.previous_fast_ema_value <= setup.previous_slow_ema_value
    assert setup.fast_ema_value > setup.slow_ema_value


def test_already_above_does_not_repeat_the_signal() -> None:
    candles = _candles([200 - index * 0.5 for index in range(200)] + [300.0] * 14)

    result = scan_symbol(
        "NSE_EQ|ABOVE",
        "ABOVE",
        candles,
        [candles[-1].session_date],
        ScannerSettings(),
    )

    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.NO_MATCH)


def test_crossing_below_does_not_match() -> None:
    candles = _candles([100 + index * 0.5 for index in range(200)] + [20.0] * 8)

    result = scan_symbol(
        "NSE_EQ|DEATH",
        "DEATH",
        candles,
        [candles[-1].session_date],
        ScannerSettings(),
    )

    assert result.matched is False


def test_insufficient_history_is_reported() -> None:
    candles = _candles([100.0] * 199)

    result = scan_symbol(
        "NSE_EQ|NEW",
        "NEW",
        candles,
        [candles[-1].session_date],
        ScannerSettings(),
    )

    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.INSUFFICIENT_HISTORY_SLOW_EMA)


def test_custom_sma_periods_drive_the_crossover() -> None:
    settings = ScannerSettings(golden_cross_fast_ema=10, golden_cross_slow_ema=30)
    candles = _candles([200 - index for index in range(30)] + [300.0] * 20)
    sessions = [candle.session_date for candle in candles[-20:]]

    result = scan_symbol("NSE_EQ|CUSTOM", "CUSTOM", candles, sessions, settings)

    assert result.matched is True
    assert result.payload["fastEma"] == 10
    assert result.payload["slowEma"] == 30
    setup = result.setups[0]
    assert setup.previous_fast_ema_value <= setup.previous_slow_ema_value
    assert setup.fast_ema_value > setup.slow_ema_value
    position = candles.index(
        next(candle for candle in candles if candle.session_date == setup.date)
    )
    expected_fast = sum(candle.close for candle in candles[position - 9 : position + 1]) / 10
    expected_slow = sum(candle.close for candle in candles[position - 29 : position + 1]) / 30
    assert setup.fast_ema_value == expected_fast
    assert setup.slow_ema_value == expected_slow
