from __future__ import annotations

from datetime import date, timedelta

import pytest
from app.core.config import ScannerSettings
from app.core.errors import ErrorCode
from app.scans.ema_pullback import scan_symbol
from app.scans.types import Candle


def _pullback_candles(*, include_entry: bool = True, touch: bool = True) -> list[Candle]:
    start = date(2025, 1, 1)
    closes = [100.0 + index * 0.2 for index in range(200)] + [140.0] * 20
    candles = [
        Candle(
            session_date=start + timedelta(days=index),
            open=close,
            high=close + 1.0,
            low=close - 1.0,
            close=close,
            volume=1000,
        )
        for index, close in enumerate(closes)
    ]
    signal = candles[-1]
    candles[-1] = Candle(
        session_date=signal.session_date,
        open=139.0,
        high=141.0,
        low=130.0 if touch else 139.0,
        close=140.0,
        volume=1000,
    )
    if include_entry:
        candles.append(
            Candle(
                session_date=start + timedelta(days=len(candles)),
                open=142.0,
                high=144.0,
                low=141.0,
                close=143.0,
                volume=1000,
            )
        )
    return candles


def test_pullback_match_uses_next_open_for_one_to_two_risk_reward() -> None:
    candles = _pullback_candles()
    signal_date = candles[-2].session_date

    result = scan_symbol(
        "NSE_EQ|PULLBACK",
        "PULLBACK",
        candles,
        [signal_date],
        ScannerSettings(),
    )

    assert result.matched is True
    setup = result.setups[0]
    assert setup.date == signal_date
    assert setup.ema50 > setup.ema200
    assert setup.low <= setup.ema50 < setup.close
    assert setup.rsi14 > 50
    assert setup.entry_date == candles[-1].session_date
    assert setup.entry == 142.0
    assert setup.stop_loss == pytest.approx(setup.entry - setup.atr14)
    assert setup.take_profit == pytest.approx(setup.entry + 2 * setup.atr14)


def test_latest_signal_waits_for_next_open_without_lookahead() -> None:
    candles = _pullback_candles(include_entry=False)

    result = scan_symbol(
        "NSE_EQ|LATEST",
        "LATEST",
        candles,
        [candles[-1].session_date],
        ScannerSettings(),
    )

    assert result.matched is True
    assert result.setups[0].entry is None
    assert result.setups[0].stop_loss is None
    assert result.setups[0].take_profit is None


def test_candle_that_does_not_touch_ema50_is_not_a_pullback() -> None:
    candles = _pullback_candles(include_entry=False, touch=False)

    result = scan_symbol(
        "NSE_EQ|NO_TOUCH",
        "NO_TOUCH",
        candles,
        [candles[-1].session_date],
        ScannerSettings(),
    )

    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.NO_MATCH)


def test_pullback_requires_enough_history_for_ema200() -> None:
    candles = _pullback_candles(include_entry=False)[:199]

    result = scan_symbol(
        "NSE_EQ|NEW",
        "NEW",
        candles,
        [candles[-1].session_date],
        ScannerSettings(),
    )

    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.INSUFFICIENT_HISTORY_PULLBACK)
