from __future__ import annotations

from datetime import date, timedelta

import pytest
from app.core.config import ScannerSettings
from app.core.errors import ErrorCode
from app.scans.breakout import scan_symbol
from app.scans.types import Candle


def _candles(*, confirmed: bool, include_entry: bool = False) -> list[Candle]:
    start = date(2025, 1, 1)
    closes = [100.0 + i * 0.12 + (-1) ** i * 0.8 for i in range(200)]
    closes += [124.0 + i * 0.05 + (-1) ** i * 0.1 for i in range(20)]
    if confirmed:
        closes[-1] = 125.6

    candles = [
        Candle(
            session_date=start + timedelta(days=i),
            open=close,
            high=close + (2.0 if i < 200 else 0.4),
            low=close - (2.0 if i < 200 else 0.4),
            close=close,
            volume=1600.0 if i == len(closes) - 1 else 1000.0,
        )
        for i, close in enumerate(closes)
    ]
    if include_entry:
        candles.append(
            Candle(
                session_date=start + timedelta(days=len(candles)),
                open=126.0,
                high=127.0,
                low=125.0,
                close=126.5,
                volume=1000.0,
            )
        )
    return candles


def test_about_to_breakout_matches_compression_near_prior_resistance() -> None:
    candles = _candles(confirmed=False)
    signal = candles[-1]

    result = scan_symbol(
        "NSE_EQ|WATCH",
        "WATCH",
        candles,
        [signal.session_date],
        ScannerSettings(),
        confirmed=False,
    )

    assert result.matched is True
    setup = result.setups[0]
    assert 0.95 * setup.resistance20 <= setup.close <= setup.resistance20
    assert setup.atr14 < setup.prior_atr14
    assert setup.volume_ratio == pytest.approx(1.6)
    assert setup.ema200 < setup.ema50 < setup.close
    assert 50 <= setup.rsi14 <= 68
    assert setup.extension_pct <= 15
    assert setup.entry is None


def test_confirmed_breakout_excludes_signal_from_resistance_and_uses_next_open() -> None:
    candles = _candles(confirmed=True, include_entry=True)
    signal = candles[-2]

    result = scan_symbol(
        "NSE_EQ|BREAKOUT",
        "BREAKOUT",
        candles,
        [signal.session_date],
        ScannerSettings(),
        confirmed=True,
    )

    assert result.matched is True
    setup = result.setups[0]
    assert setup.high > setup.resistance20
    assert setup.close > setup.resistance20
    assert setup.volume_ratio == pytest.approx(1.6)
    assert setup.entry_date == candles[-1].session_date
    assert setup.entry == 126.0
    assert setup.stop_loss == pytest.approx(setup.low - setup.atr14)
    risk = setup.entry - setup.stop_loss
    assert setup.take_profit == pytest.approx(setup.entry + 2 * risk)


def test_confirmed_breakout_latest_signal_waits_for_next_open() -> None:
    candles = _candles(confirmed=True)

    result = scan_symbol(
        "NSE_EQ|LATEST",
        "LATEST",
        candles,
        [candles[-1].session_date],
        ScannerSettings(),
        confirmed=True,
    )

    assert result.matched is True
    assert result.setups[0].entry is None
    assert result.setups[0].stop_loss is None
    assert result.setups[0].take_profit is None


def test_breakout_requires_strict_volume_confirmation() -> None:
    candles = _candles(confirmed=True)
    signal = candles[-1]
    candles[-1] = Candle(
        session_date=signal.session_date,
        open=signal.open,
        high=signal.high,
        low=signal.low,
        close=signal.close,
        volume=1500.0,
    )

    result = scan_symbol(
        "NSE_EQ|NO_VOLUME",
        "NO_VOLUME",
        candles,
        [signal.session_date],
        ScannerSettings(),
        confirmed=True,
    )

    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.NO_MATCH)


def test_breakout_requires_enough_history_for_ema200() -> None:
    candles = _candles(confirmed=False)[:199]

    result = scan_symbol(
        "NSE_EQ|NEW",
        "NEW",
        candles,
        [candles[-1].session_date],
        ScannerSettings(),
        confirmed=False,
    )

    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.INSUFFICIENT_HISTORY_BREAKOUT)
