from dataclasses import replace
from datetime import date, timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest
from app.core.config import ScannerSettings
from app.scans.relative_strength_breakout import replay_trade, scan_universe
from app.scans.strategies import get_strategy
from app.scans.types import Candle
from app.services.scan_service import _scan_in_chunks


def universe(count=30):
    days = [date(2024, 1, 1) + timedelta(days=i) for i in range(240)]
    benchmark = [
        Candle(day, 200 + i * 0.1, 201 + i * 0.1, 199 + i * 0.1, 200 + i * 0.1, 1_000_000)
        for i, day in enumerate(days)
    ]
    items = []
    for j in range(count):
        closes = [100 + i * (0.1 + j * 0.015) for i in range(len(days))]
        bars = [
            Candle(day, close, close + 0.3, close - 0.3, close, 3_000_000)
            for day, close in zip(days, closes, strict=True)
        ]
        price = bars[-2].high + 1
        bars[-1] = Candle(days[-1], price - 0.3, price + 0.2, price - 0.8, price, 4_500_000)
        items.append((f"NSE_EQ|S{j:02}", f"S{j:02}", bars))
    return items, benchmark


def test_rank_across_all_batches_with_no_signal_bar_in_volume_average():
    items, benchmark = universe()
    result = _scan_in_chunks(
        items,
        benchmark,
        [benchmark[-1].session_date],
        ScannerSettings(),
        get_strategy("relative_strength_breakout"),
        Mock(),
        uuid4(),
    )
    winners = [r for r in result if r.matched]
    assert len(winners) == 6  # 20% of 30, not 5 + 1 independently within batches.
    assert [r.symbol for r in winners] == [f"S{i:02}" for i in range(24, 30)]
    signal = winners[-1].setups[0].as_dict()
    assert signal["rank"] == 1
    assert signal["eligibleCount"] == 30
    assert signal["volumeRatio"] == 1.5
    assert signal["replay"]["status"] == "PENDING_OPEN"
    reverse = scan_universe(
        list(reversed(items)), benchmark, [benchmark[-1].session_date], ScannerSettings()
    )
    assert {r.symbol for r in reverse if r.matched} == {r.symbol for r in winners}


def test_historical_ranking_cannot_see_future_returns():
    items, benchmark = universe(5)
    day = benchmark[-1].session_date
    before = scan_universe(items, benchmark, [day], ScannerSettings())
    tomorrow = day + timedelta(days=1)
    extended = [
        (
            key,
            symbol,
            [*bars, Candle(tomorrow, bars[-1].close, 10_000, bars[-1].close, 10_000, 1_000_000)],
        )
        for key, symbol, bars in items
    ]
    benchmark.append(Candle(tomorrow, 300, 301, 299, 300, 1_000_000))
    after = scan_universe(extended, benchmark, [tomorrow, day], ScannerSettings())
    prior = next(r.setups[0].as_dict() for r in before if r.matched)
    later = next(s.as_dict() for r in after for s in r.setups if s.date == day)
    assert later["rank"] == prior["rank"]
    assert later["relativeStrengthPct"] == prior["relativeStrengthPct"]
    assert later["initialStop"] == prior["initialStop"]


def test_regime_liquidity_and_missing_sessions():
    items, benchmark = universe(5)
    day = benchmark[-1].session_date
    falling = [replace(c, open=100, high=101, low=99, close=100) for c in benchmark]
    assert not any(r.matched for r in scan_universe(items, falling, [day], ScannerSettings()))
    # No ranking against a tiny / illiquid universe, even if one name breaks out.
    thin = [(k, s, [replace(c, volume=1) for c in bars]) for k, s, bars in items[:1]] + items[1:]
    assert not any(r.matched for r in scan_universe(thin, benchmark, [day], ScannerSettings()))
    key, symbol, bars = items[-1]
    incomplete = [*items[:-1], (key, symbol, bars[:-10] + bars[-9:])]
    result = scan_universe(incomplete, benchmark, [day], ScannerSettings())
    assert result[-1].diagnostic_code == "DATA_NOT_READY"


def replay(bars):
    signal = Candle(date(2024, 1, 1), 100, 101, 99, 100, 1)
    future = [
        Candle(signal.session_date + timedelta(days=i + 1), *bar, 1) for i, bar in enumerate(bars)
    ]
    return replay_trade([signal, *future], 0, [2.0] * (len(future) + 1), 99, 101, 96)


@pytest.mark.parametrize("opening", [99, 101.01, 95])
def test_invalid_open_expires_instead_of_chasing(opening):
    assert replay([(opening, opening + 1, opening - 1, opening)])["status"] == "SKIPPED_OPEN"


def test_stop_first_on_ambiguous_entry_bar():
    result = replay([(100, 110, 95, 108)])
    assert result["events"] == [{"date": "2024-01-02", "action": "STOP_EXIT", "price": 96}]


def test_partial_then_trail_only_next_session_and_gap_stop():
    result = replay([(100, 110, 97, 108)])
    assert result["status"] == "OPEN"  # Same-bar low 97 must not hit the new 104 stop.
    assert result["activeStop"] == 104
    assert result["events"][0]["price"] == 108
    result = replay([(100, 110, 97, 108), (107, 109, 103, 108)])
    assert result["events"][-1]["price"] == 104
    gap = replay([(100, 110, 97, 108), (90, 95, 88, 92)])
    assert gap["events"][-1]["price"] == 90


def test_time_exit_after_twenty_completed_sessions():
    bars = [(100, 101, 99, 100)] * 20
    pending = replay(bars)
    assert pending["status"] == "TIME_EXIT_PENDING"
    assert pending["holdingSessions"] == 20
    closed = replay([*bars, (102, 103, 101, 102)])
    assert closed["status"] == "CLOSED"
    assert closed["holdingSessions"] == 20
    assert closed["events"][-1]["action"] == "TIME_EXIT"
    assert closed["events"][-1]["price"] == 102


def test_trail_never_decreases_when_atr_rises():
    signal = Candle(date(2024, 1, 1), 100, 101, 99, 100, 1)
    first = replace(signal, session_date=date(2024, 1, 2), high=110, low=97, close=108)
    second = replace(signal, session_date=date(2024, 1, 3), open=108, high=110, low=105, close=106)
    result = replay_trade([signal, first, second], 0, [2, 2, 10], 99, 101, 96)
    assert result["activeStop"] == 104
