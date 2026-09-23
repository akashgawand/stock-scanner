from datetime import date, timedelta

import pytest
from app.core.config import ScannerSettings
from app.scans.gap_up_momentum import scan_universe
from app.scans.types import Candle
from tools.evaluate_gap_up_momentum import evaluate


def _days(count: int = 201) -> list[date]:
    return [date(2025, 1, 1) + timedelta(days=index) for index in range(count)]


def _benchmark(days: list[date]) -> list[Candle]:
    return [
        Candle(day, close - 0.2, close + 0.8, close - 0.8, close, 2_000_000)
        for index, day in enumerate(days)
        for close in [200 + index * 0.04]
    ]


def _gap_bars(
    days: list[date],
    *,
    opening_gap_pct: float = 5,
    close_location_pct: float = 95,
    volume_ratio: float = 3,
) -> list[Candle]:
    bars = [
        Candle(day, close - 0.2, close + 1.5, close - 1.5, close, 2_000_000)
        for index, day in enumerate(days)
        for close in [100 + index * 0.15]
    ]
    previous_close = bars[-2].close - 2
    previous = Candle(
        days[-2],
        previous_close + 1,
        previous_close + 1.4,
        previous_close - 0.8,
        previous_close,
        2_000_000,
    )
    signal_open = previous_close * (1 + opening_gap_pct / 100)
    signal_low = max(previous.high + 0.2, signal_open - 0.2)
    signal_high = signal_open + 3
    signal_close = signal_low + (signal_high - signal_low) * close_location_pct / 100
    bars[-2] = previous
    bars[-1] = Candle(
        days[-1],
        signal_open,
        signal_high,
        signal_low,
        signal_close,
        2_000_000 * volume_ratio,
    )
    return bars


def test_matches_and_ranks_every_positive_opening_gap():
    days = _days()
    benchmark = _benchmark(days)
    stronger = _gap_bars(days, opening_gap_pct=5, close_location_pct=95, volume_ratio=3)
    weaker = _gap_bars(days, opening_gap_pct=4, close_location_pct=85, volume_ratio=2.5)

    results = scan_universe(
        [("NSE_EQ|WEAK", "WEAK", weaker), ("NSE_EQ|STRONG", "STRONG", stronger)],
        benchmark,
        [days[-1]],
        ScannerSettings(),
    )

    matches = {result.symbol: result.setups[0].as_dict() for result in results if result.matched}
    assert matches["STRONG"]["rank"] == 1
    assert matches["STRONG"]["openingGapPct"] == pytest.approx(5)
    assert matches["STRONG"]["open"] > matches["STRONG"]["priorClose"]


def test_ignores_gap_fill_and_close_quality_but_rejects_non_gap():
    days = _days()
    benchmark = _benchmark(days)
    filled = _gap_bars(days)
    filled[-1] = Candle(
        filled[-1].session_date,
        filled[-1].open,
        filled[-1].high,
        filled[-2].high,
        filled[-1].close,
        filled[-1].volume,
    )
    weak_close = _gap_bars(days)
    weak_close[-1] = Candle(
        weak_close[-1].session_date,
        weak_close[-1].open,
        weak_close[-1].high,
        weak_close[-1].low,
        weak_close[-1].low + (weak_close[-1].high - weak_close[-1].low) * 0.69,
        weak_close[-1].volume,
    )

    no_gap = _gap_bars(days)
    flat_open = no_gap[-2].close
    no_gap[-1] = Candle(
        no_gap[-1].session_date,
        flat_open,
        flat_open + 1,
        flat_open - 1,
        flat_open + 0.5,
        no_gap[-1].volume,
    )
    results = scan_universe(
        [
            ("NSE_EQ|FILLED", "FILLED", filled),
            ("NSE_EQ|WEAK", "WEAK", weak_close),
            ("NSE_EQ|FLAT", "FLAT", no_gap),
        ],
        benchmark,
        [days[-1]],
        ScannerSettings(),
    )

    by_symbol = {result.symbol: result for result in results}
    assert by_symbol["FILLED"].matched
    assert by_symbol["WEAK"].matched
    assert not by_symbol["FLAT"].matched
    assert by_symbol["FLAT"].diagnostic_code == "NO_MATCH"


def test_signal_does_not_use_future_candles():
    days = _days(204)
    benchmark = _benchmark(days)
    bars = _gap_bars(days[:201])
    initial = scan_universe(
        [("NSE_EQ|ACME", "ACME", bars)], benchmark, [days[200]], ScannerSettings()
    )[0]
    changed_future = [
        *bars,
        Candle(days[201], 500, 510, 490, 505, 50_000_000),
        Candle(days[202], 20, 21, 19, 20, 50_000_000),
    ]
    repeated = scan_universe(
        [("NSE_EQ|ACME", "ACME", changed_future)], benchmark, [days[200]], ScannerSettings()
    )[0]

    assert initial.as_dict() == repeated.as_dict()


def test_walk_forward_report_measures_three_and_five_session_targets():
    days = _days(206)
    benchmark = _benchmark(days)
    signal_bars = _gap_bars(days[:201])
    reference = signal_bars[-1].close
    future = [
        Candle(day, close - 1, close + 1, close - 2, close, 2_000_000)
        for index, day in enumerate(days[201:])
        for close in [reference * (1.04 + index * 0.03)]
    ]

    report = evaluate(
        [("NSE_EQ|ACME", "ACME", [*signal_bars, *future])],
        benchmark,
        start=days[200],
        end=days[200],
    )

    assert report["signals"] == 1
    assert report["target8Touch3Pct"] == 100
    assert report["target10Touch5Pct"] == 100
