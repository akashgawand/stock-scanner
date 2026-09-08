from __future__ import annotations

from datetime import date, timedelta

from app.api.v1.schemas import SwingConfluenceSetupOut
from app.core.config import ScannerSettings
from app.scans.confluence import scan_symbol
from app.scans.types import Candle


def _candles(count: int, *, weekly: bool = False, bearish: bool = False) -> list[Candle]:
    step = 7 if weekly else 1
    slope = -1.0 if bearish else (1.0 if weekly else 0.2)
    start = 200.0 if bearish else 100.0
    rows: list[Candle] = []
    for index in range(count):
        noise = 0.3 if not weekly and index % 2 else (-0.3 if not weekly else 0.0)
        close = start + slope * index + noise
        rows.append(
            Candle(
                session_date=date(2020, 1, 1) + timedelta(days=index * step),
                open=close - 0.1,
                high=close + 0.4,
                low=close - 0.4,
                close=close,
                volume=200_000,
            )
        )
    return rows


def _fresh_breakout(daily: list[Candle], position: int) -> None:
    prior = daily[position]
    close = max(candle.high for candle in daily[position - 20 : position]) + 0.01
    daily[position] = Candle(
        session_date=prior.session_date,
        open=close - 0.5,
        high=close + 0.3,
        low=close - 1.0,
        close=close,
        volume=400_000,
    )


def test_fresh_daily_breakout_in_weekly_uptrend_is_ranked() -> None:
    daily = _candles(260)
    weekly = _candles(60, weekly=True)
    _fresh_breakout(daily, 259)

    result = scan_symbol(
        "NSE_EQ|TEST",
        "TEST",
        daily,
        weekly,
        [daily[-1].session_date, daily[-2].session_date],
        [weekly[-1].session_date, weekly[-2].session_date],
        ScannerSettings(),
    )

    assert result.matched
    setup = result.setups[0]
    assert setup.setup_type == "BREAKOUT"
    assert setup.risk_reward >= 1.8
    assert setup.stop_loss < setup.entry < setup.target1 < setup.target2
    assert setup.score >= 60
    assert setup.weekly_stage2
    assert setup.trend_template
    assert setup.agreement_count >= 4
    assert "MINERVINI_TREND_TEMPLATE" in setup.frameworks
    SwingConfluenceSetupOut.model_validate(setup.as_dict())


def test_bearish_weekly_regime_is_a_hard_veto() -> None:
    daily = _candles(260)
    weekly = _candles(60, weekly=True, bearish=True)
    _fresh_breakout(daily, 259)

    result = scan_symbol(
        "NSE_EQ|TEST",
        "TEST",
        daily,
        weekly,
        [daily[-1].session_date, daily[-2].session_date],
        [weekly[-1].session_date, weekly[-2].session_date],
        ScannerSettings(),
    )

    assert not result.matched
    assert result.payload["vetoes"] == ["weekly_trend_not_bullish"]


def test_candles_after_completed_windows_do_not_change_decision() -> None:
    daily = _candles(260)
    weekly = _candles(60, weekly=True)
    _fresh_breakout(daily, 257)
    daily_window = [daily[257].session_date, daily[256].session_date]
    weekly_window = [weekly[57].session_date, weekly[56].session_date]

    complete_only = scan_symbol(
        "NSE_EQ|TEST",
        "TEST",
        daily[:258],
        weekly[:58],
        daily_window,
        weekly_window,
        ScannerSettings(),
    )
    with_future_rows = scan_symbol(
        "NSE_EQ|TEST",
        "TEST",
        daily,
        weekly,
        daily_window,
        weekly_window,
        ScannerSettings(),
    )

    assert complete_only.matched == with_future_rows.matched
    assert complete_only.setups[0].as_dict() == with_future_rows.setups[0].as_dict()


def test_latest_close_below_daily_trend_invalidates_prior_trigger() -> None:
    daily = _candles(260)
    weekly = _candles(60, weekly=True)
    _fresh_breakout(daily, 258)
    latest = daily[259]
    daily[259] = Candle(
        session_date=latest.session_date,
        open=152.5,
        high=153.2,
        low=152.0,
        close=153.0,
        volume=200_000,
    )
    baseline = scan_symbol(
        "NSE_EQ|TEST",
        "TEST",
        daily,
        weekly,
        [daily[-1].session_date, daily[-2].session_date],
        [weekly[-1].session_date, weekly[-2].session_date],
        ScannerSettings(),
    )
    assert baseline.matched

    daily[259] = Candle(
        session_date=latest.session_date,
        open=130.0,
        high=131.0,
        low=124.0,
        close=125.0,
        volume=200_000,
    )

    result = scan_symbol(
        "NSE_EQ|TEST",
        "TEST",
        daily,
        weekly,
        [daily[-1].session_date, daily[-2].session_date],
        [weekly[-1].session_date, weekly[-2].session_date],
        ScannerSettings(),
    )

    assert not result.matched
    assert "latest_daily_trend_invalidated" in result.payload["vetoes"]


def test_old_overhead_high_rejects_technical_trend_template() -> None:
    daily = _candles(260)
    weekly = _candles(60, weekly=True)
    old = daily[20]
    daily[20] = Candle(
        session_date=old.session_date,
        open=old.open,
        high=300.0,
        low=old.low,
        close=old.close,
        volume=old.volume,
    )
    _fresh_breakout(daily, 259)

    result = scan_symbol(
        "NSE_EQ|TEST",
        "TEST",
        daily,
        weekly,
        [daily[-1].session_date, daily[-2].session_date],
        [weekly[-1].session_date, weekly[-2].session_date],
        ScannerSettings(),
    )

    assert not result.matched
    assert "trend_template_not_confirmed" in result.payload["vetoes"]


def test_candidate_needs_contraction_or_positive_accumulation() -> None:
    daily = _candles(260)
    weekly = _candles(60, weekly=True)
    _fresh_breakout(daily, 259)
    signal = daily[-1]
    daily[-1] = Candle(
        session_date=signal.session_date,
        open=signal.open,
        high=signal.close + 20.0,
        low=signal.close - 1.0,
        close=signal.close,
        volume=signal.volume,
    )

    result = scan_symbol(
        "NSE_EQ|TEST",
        "TEST",
        daily,
        weekly,
        [daily[-1].session_date, daily[-2].session_date],
        [weekly[-1].session_date, weekly[-2].session_date],
        ScannerSettings(),
    )

    assert not result.matched
    assert "no_contraction_or_accumulation_confirmation" in result.payload["vetoes"]
