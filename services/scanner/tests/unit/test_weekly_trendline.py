from __future__ import annotations

from datetime import date, timedelta

import pytest
from app.core.config import ScannerSettings
from app.core.errors import ErrorCode
from app.scans.types import Candle
from app.scans.weekly_trendline import scan_symbol


def _weekly_breakout(*, include_entry: bool = True, third_touch: bool = True) -> list[Candle]:
    start = date(2025, 1, 6)
    candles: list[Candle] = []
    touch_positions = {5, 15, 25}
    for position in range(36):
        line = 150.0 - position
        high = line if position in touch_positions else line - 5.0
        if position == 25 and not third_touch:
            high = line - 5.0
        close = line - 10.0
        candles.append(
            Candle(
                session_date=start + timedelta(weeks=position),
                open=close - 1.0,
                high=high,
                low=close - 2.0,
                close=close,
                volume=1000.0,
            )
        )

    signal = candles[-1]
    candles[-1] = Candle(
        session_date=signal.session_date,
        open=112.0,
        high=120.0,
        low=110.0,
        close=118.0,
        volume=1500.0,
    )
    if include_entry:
        candles.append(
            Candle(
                session_date=start + timedelta(weeks=36),
                open=119.0,
                high=123.0,
                low=115.0,
                close=120.0,
                volume=900.0,
            )
        )
    return candles


def test_three_touch_descending_line_breakout_uses_next_week_open() -> None:
    candles = _weekly_breakout()
    signal_date = candles[-2].session_date

    result = scan_symbol("NSE_EQ|TEST", "TEST", candles, [signal_date], ScannerSettings())

    assert result.matched is True
    setup = result.setups[0]
    assert setup.date == signal_date
    assert setup.trendline_value == pytest.approx(115.0)
    assert setup.slope_per_week == pytest.approx(-1.0)
    assert [touch.date for touch in setup.touches] == [
        candles[index].session_date for index in (5, 15, 25)
    ]
    assert setup.entry_date == candles[-1].session_date
    assert setup.entry == 119.0
    assert setup.stop_loss == 110.0


def test_two_touches_do_not_form_a_valid_trendline() -> None:
    candles = _weekly_breakout(third_touch=False)

    result = scan_symbol(
        "NSE_EQ|TEST", "TEST", candles, [candles[-2].session_date], ScannerSettings()
    )

    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.NO_MATCH)


def test_latest_completed_breakout_waits_for_next_week_open() -> None:
    candles = _weekly_breakout(include_entry=False)

    result = scan_symbol(
        "NSE_EQ|TEST", "TEST", candles, [candles[-1].session_date], ScannerSettings()
    )

    assert result.matched is True
    assert result.setups[0].entry_date is None
    assert result.setups[0].entry is None
    assert result.setups[0].stop_loss == 110.0


def test_weekly_strategy_reports_insufficient_history() -> None:
    candles = _weekly_breakout()[:29]

    result = scan_symbol(
        "NSE_EQ|TEST", "TEST", candles, [candles[-1].session_date], ScannerSettings()
    )

    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.INSUFFICIENT_WEEKLY_HISTORY)
