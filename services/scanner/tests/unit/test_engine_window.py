"""The three-session window, multi-match ordering, look-ahead and grouping."""

from __future__ import annotations

from datetime import date

from app.core.config import ScannerSettings
from app.core.errors import ErrorCode
from app.scans.engine import scan_symbol, scan_universe
from app.scans.types import Candle

from tests.fixtures import builders

SHOCK = builders.SHOCK_THREE_LANES


# --------------------------------------------------------------------------- #
# the window is the window
# --------------------------------------------------------------------------- #
def test_setup_four_sessions_old_is_rejected(
    dates: list[date], nifty: list[Candle], settings: ScannerSettings
) -> None:
    candles = builders.stock_candles(dates=dates, shocks={-4: SHOCK}, bearish_at=(-4,))
    three = [dates[-1], dates[-2], dates[-3]]
    four = [dates[-1], dates[-2], dates[-3], dates[-4]]

    rejected = scan_symbol("NSE_EQ|O", "O", candles, nifty, three, settings)
    accepted = scan_symbol("NSE_EQ|O", "O", candles, nifty, four, settings)

    assert rejected.matched is False
    assert rejected.diagnostic_code == str(ErrorCode.NO_MATCH)
    assert [s["date"] for s in rejected.payload["sessions"]] == [day.isoformat() for day in three]

    # The setup is genuine - widening the window by one session finds it.
    assert accepted.matched is True
    assert accepted.setups[0].date == dates[-4]


def test_missing_session_does_not_extend_the_search_backwards(
    dates: list[date], nifty: list[Candle], settings: ScannerSettings
) -> None:
    """The stock did not trade on the middle window session and has a real setup
    on the session *before* the window. It must still not match."""
    traded = [day for day in dates if day != dates[-2]]
    candles = builders.stock_candles(dates=traded, shocks={-3: SHOCK}, bearish_at=(-3,))
    assert candles[-3].session_date == dates[-4]

    three = [dates[-1], dates[-2], dates[-3]]
    result = scan_symbol("NSE_EQ|G", "G", candles, nifty, three, settings)

    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.NO_MATCH)
    assert result.payload["windowSessionsPresent"] == [
        dates[-1].isoformat(),
        dates[-3].isoformat(),
    ]
    assert dates[-4].isoformat() not in [s["date"] for s in result.payload["sessions"]]

    widened = scan_symbol("NSE_EQ|G", "G", candles, nifty, [*three, dates[-4]], settings)
    assert widened.matched is True
    assert widened.setups[0].date == dates[-4]


def test_no_candle_on_any_window_session(
    dates: list[date], nifty: list[Candle], settings: ScannerSettings
) -> None:
    candles = builders.stock_candles(dates=dates[:-5])
    three = [dates[-1], dates[-2], dates[-3]]

    result = scan_symbol("NSE_EQ|H", "H", candles, nifty, three, settings)

    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.NO_SESSION_IN_WINDOW)
    assert result.latest_data_date == dates[-6]
    assert result.payload["windowSessionsPresent"] == []


def test_empty_window_yields_no_session_in_window(
    dates: list[date], nifty: list[Candle], settings: ScannerSettings
) -> None:
    candles = builders.stock_candles(dates=dates, shocks={-1: SHOCK}, bearish_at=(-1,))

    result = scan_symbol("NSE_EQ|H", "H", candles, nifty, [], settings)

    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.NO_SESSION_IN_WINDOW)


def test_history_outside_the_window_still_feeds_the_indicators(
    dates: list[date], nifty: list[Candle], settings: ScannerSettings
) -> None:
    candles = builders.stock_candles(dates=dates, shocks={-1: SHOCK}, bearish_at=(-1,))

    result = scan_symbol("NSE_EQ|T", "T", candles, nifty, [dates[-1]], settings)

    assert result.matched is True
    assert result.payload["barCount"] == len(dates)
    assert len(result.payload["sessions"]) == 1


# --------------------------------------------------------------------------- #
# several matches in one window
# --------------------------------------------------------------------------- #
def test_multiple_matches_are_returned_once_newest_first(
    dates: list[date], nifty: list[Candle], settings: ScannerSettings
) -> None:
    candles = builders.stock_candles(
        dates=dates,
        shocks={-3: SHOCK, -1: builders.SHOCK_THREE_LANES_REPEAT},
        bearish_at=(-1, -3),
    )
    three = [dates[-1], dates[-2], dates[-3]]

    result = scan_symbol("NSE_EQ|M", "M", candles, nifty, three, settings)

    assert result.matched is True
    assert [setup.date for setup in result.setups] == [dates[-1], dates[-3]]
    assert result.payload["matchedDates"] == [dates[-1].isoformat(), dates[-3].isoformat()]


def test_window_supplied_oldest_first_is_still_reported_newest_first(
    dates: list[date], nifty: list[Candle], settings: ScannerSettings
) -> None:
    candles = builders.stock_candles(
        dates=dates,
        shocks={-3: SHOCK, -1: builders.SHOCK_THREE_LANES_REPEAT},
        bearish_at=(-1, -3),
    )
    ascending = [dates[-3], dates[-2], dates[-1]]

    result = scan_symbol("NSE_EQ|M", "M", candles, nifty, ascending, settings)

    assert [setup.date for setup in result.setups] == [dates[-1], dates[-3]]
    assert [s["date"] for s in result.payload["sessions"]] == [
        dates[-1].isoformat(),
        dates[-2].isoformat(),
        dates[-3].isoformat(),
    ]


# --------------------------------------------------------------------------- #
# causality
# --------------------------------------------------------------------------- #
def test_appending_future_candles_cannot_change_an_earlier_verdict(
    dates: list[date], nifty: list[Candle], settings: ScannerSettings
) -> None:
    candles = builders.stock_candles(dates=dates, shocks={999: SHOCK}, bearish_at=(999,))
    window = [dates[999], dates[998], dates[997]]

    as_of_then = scan_symbol("NSE_EQ|C", "C", candles[:1000], nifty, window, settings)
    with_future = scan_symbol("NSE_EQ|C", "C", candles, nifty, window, settings)

    assert as_of_then.matched is True
    assert with_future.matched is True
    assert as_of_then.payload["sessions"] == with_future.payload["sessions"]
    assert [s.date for s in as_of_then.setups] == [s.date for s in with_future.setups]
    assert as_of_then.setups[0].alpha == with_future.setups[0].alpha


def test_candles_supplied_out_of_order_are_sorted_first(
    dates: list[date], nifty: list[Candle], settings: ScannerSettings
) -> None:
    candles = builders.stock_candles(dates=dates, shocks={-1: SHOCK}, bearish_at=(-1,))
    shuffled = [*candles[500:], *candles[:500]]

    ordered = scan_symbol("NSE_EQ|T", "T", candles, nifty, [dates[-1]], settings)
    jumbled = scan_symbol("NSE_EQ|T", "T", shuffled, nifty, [dates[-1]], settings)

    assert jumbled.matched is ordered.matched
    assert jumbled.payload["sessions"] == ordered.payload["sessions"]


# --------------------------------------------------------------------------- #
# universe scanning
# --------------------------------------------------------------------------- #
def test_scan_universe_matches_per_symbol_scans(
    dates: list[date], nifty: list[Candle], settings: ScannerSettings
) -> None:
    hit = builders.stock_candles(dates=dates, shocks={-1: SHOCK}, bearish_at=(-1,))
    miss = builders.stock_candles(dates=dates)
    items = [("NSE_EQ|A", "AAA", hit), ("NSE_EQ|B", "BBB", miss)]
    three = [dates[-1], dates[-2], dates[-3]]

    results = scan_universe(items, nifty, three, settings)

    assert [r.symbol for r in results] == ["AAA", "BBB"]
    assert results[0].matched is True
    assert results[1].matched is False
    for result, (key, symbol, candles) in zip(results, items, strict=True):
        alone = scan_symbol(key, symbol, candles, nifty, three, settings)
        assert result.matched == alone.matched
        assert result.diagnostic_code == alone.diagnostic_code
        assert result.payload["sessions"] == alone.payload["sessions"]


def test_symbols_never_share_indicator_state(
    dates: list[date], nifty: list[Candle], settings: ScannerSettings
) -> None:
    """A neighbour priced 100x higher must not shift anyone's EMAs."""
    normal = builders.stock_candles(dates=dates, shocks={-1: SHOCK}, bearish_at=(-1,))
    giant = builders.stock_candles(dates=dates, start=50_000.0)
    three = [dates[-1], dates[-2], dates[-3]]

    solo = scan_universe([("A", "AAA", normal)], nifty, three, settings)
    crowded = scan_universe(
        [("Z", "ZZZ", giant), ("A", "AAA", normal), ("Y", "YYY", giant)],
        nifty,
        three,
        settings,
    )
    picked = next(r for r in crowded if r.symbol == "AAA")

    assert picked.payload["sessions"] == solo[0].payload["sessions"]


def test_scan_universe_on_empty_input(
    dates: list[date], nifty: list[Candle], settings: ScannerSettings
) -> None:
    assert scan_universe([], nifty, [dates[-1]], settings) == []
