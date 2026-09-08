from __future__ import annotations

from datetime import date, timedelta

import pytest
from app.core.config import ScannerSettings
from app.core.errors import ErrorCode
from app.indicators.ema import tradingview_ema
from app.scans.ema_crossover import scan_symbol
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


def _settings(fast: int = 10, slow: int = 30, direction: str = "above") -> ScannerSettings:
    return ScannerSettings(
        golden_cross_fast_ema=fast,
        golden_cross_slow_ema=slow,
        ema_crossover_direction=direction,
    )


def test_fast_ema_crossing_above_slow_ema_matches() -> None:
    candles = _candles([200 - index for index in range(40)] + [300.0] * 20)
    sessions = [candle.session_date for candle in candles[-20:]]

    result = scan_symbol("NSE_EQ|UP", "UP", candles, sessions, _settings())

    assert result.matched is True
    setup = result.setups[0]
    assert setup.direction == "above"
    assert setup.previous_fast_value <= setup.previous_slow_value
    assert setup.fast_value > setup.slow_value
    assert setup.fast_length == 10
    assert setup.slow_length == 30


def test_reported_values_are_the_tradingview_ema_not_a_simple_average() -> None:
    """The whole point of this strategy is that it is exponential.

    A simple moving average of the same window would give a different number,
    so the assertion is against ``tradingview_ema`` at the matched bar.
    """
    closes = [200 - index for index in range(40)] + [300.0] * 20
    candles = _candles(closes)
    sessions = [candle.session_date for candle in candles[-20:]]

    result = scan_symbol("NSE_EQ|VALUES", "VALUES", candles, sessions, _settings())

    setup = result.setups[0]
    position = next(
        index for index, candle in enumerate(candles) if candle.session_date == setup.date
    )
    expected_fast = float(tradingview_ema(closes, 10).iloc[position])
    expected_slow = float(tradingview_ema(closes, 30).iloc[position])
    assert setup.fast_value == pytest.approx(expected_fast)
    assert setup.slow_value == pytest.approx(expected_slow)
    simple_fast = sum(closes[position - 9 : position + 1]) / 10
    assert setup.fast_value != pytest.approx(simple_fast)


def test_separation_is_the_percentage_gap_at_the_cross() -> None:
    candles = _candles([200 - index for index in range(40)] + [300.0] * 20)
    sessions = [candle.session_date for candle in candles[-20:]]

    setup = scan_symbol("NSE_EQ|GAP", "GAP", candles, sessions, _settings()).setups[0]

    expected = (setup.fast_value - setup.slow_value) / setup.slow_value * 100
    assert setup.separation_pct == pytest.approx(expected)
    assert setup.separation_pct > 0


def test_an_established_uptrend_is_not_reported_again() -> None:
    """The signal is the crossing event, not the state of being above."""
    candles = _candles([200 - index for index in range(40)] + [300.0] * 20)
    # The cross happened long before this single-session window.
    sessions = [candles[-1].session_date]

    result = scan_symbol("NSE_EQ|ESTABLISHED", "ESTABLISHED", candles, sessions, _settings())

    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.NO_MATCH)


def test_a_downward_cross_does_not_match_the_default_direction() -> None:
    candles = _candles([100 + index for index in range(40)] + [20.0] * 20)
    sessions = [candle.session_date for candle in candles[-20:]]

    result = scan_symbol("NSE_EQ|DOWN", "DOWN", candles, sessions, _settings())

    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.NO_MATCH)


def test_below_direction_finds_the_same_bar_the_other_way_round() -> None:
    candles = _candles([100 + index for index in range(40)] + [20.0] * 20)
    sessions = [candle.session_date for candle in candles[-20:]]

    result = scan_symbol("NSE_EQ|DEATH", "DEATH", candles, sessions, _settings(direction="below"))

    assert result.matched is True
    setup = result.setups[0]
    assert setup.direction == "below"
    assert setup.previous_fast_value >= setup.previous_slow_value
    assert setup.fast_value < setup.slow_value
    assert setup.separation_pct < 0


def test_any_ema_lengths_are_honoured() -> None:
    candles = _candles([200 - index for index in range(12)] + [400.0] * 10)
    sessions = [candle.session_date for candle in candles[-10:]]

    result = scan_symbol("NSE_EQ|TINY", "TINY", candles, sessions, _settings(fast=3, slow=9))

    assert result.matched is True
    assert result.payload["fastEma"] == 3
    assert result.payload["slowEma"] == 9
    assert result.setups[0].fast_length == 3
    assert result.setups[0].slow_length == 9


def test_history_shorter_than_the_slow_ema_is_a_data_diagnostic() -> None:
    candles = _candles([100.0 + index for index in range(29)])

    result = scan_symbol("NSE_EQ|NEW", "NEW", candles, [candles[-1].session_date], _settings())

    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.INSUFFICIENT_HISTORY_SLOW_EMA)


def test_a_symbol_with_no_candle_in_the_window_says_so() -> None:
    candles = _candles([200 - index for index in range(40)] + [300.0] * 20)

    result = scan_symbol("NSE_EQ|STALE", "STALE", candles, [date(2030, 1, 1)], _settings())

    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.NO_SESSION_IN_WINDOW)


def test_no_candles_at_all_is_no_data() -> None:
    result = scan_symbol("NSE_EQ|EMPTY", "EMPTY", [], [date(2025, 3, 3)], _settings())

    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.NO_DATA)


def test_every_evaluated_bar_is_persisted_for_audit() -> None:
    candles = _candles([200 - index for index in range(40)] + [300.0] * 20)
    sessions = [candle.session_date for candle in candles[-5:]]

    payload = scan_symbol("NSE_EQ|AUDIT", "AUDIT", candles, sessions, _settings()).payload

    assert [item["date"] for item in payload["sessions"]] == [
        day.isoformat() for day in sorted(sessions, reverse=True)
    ]
    assert payload["crossDirection"] == "above"
    assert payload["averageType"] == "EMA"
    assert all("fastValue" in item and "slowValue" in item for item in payload["sessions"])
