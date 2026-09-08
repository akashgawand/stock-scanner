"""Candle colour, fast-lane counting, lane mix and slow-EMA readiness."""

from __future__ import annotations

from datetime import date

import pytest
from app.core.config import ScannerSettings
from app.core.errors import ErrorCode
from app.scans.engine import _lane_mix, build_indicator_frame, scan_symbol
from app.scans.types import BandDirection, LaneMix, LaneValues, SetupCandle

from tests.fixtures import builders


def lane(ema: int, *, outside: bool, direction: str | None) -> LaneValues:
    return LaneValues(
        ema=ema,
        distance=-1.0,
        basis=0.0,
        upper_band=1.0,
        lower_band=-0.5,
        outside=outside,
        direction=BandDirection(direction) if direction else None,
    )


# --------------------------------------------------------------------------- #
# how many fast lanes are outside
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("shock", "expected"),
    [
        (builders.SHOCK_NO_LANES, 0),
        (builders.SHOCK_ONE_LANE, 1),
        (builders.SHOCK_TWO_LANES, 2),
        (builders.SHOCK_THREE_LANES, 3),
    ],
)
def test_fast_count_for_zero_one_two_and_three_outside_lanes(
    dates: list[date], settings: ScannerSettings, shock: float, expected: int
) -> None:
    candles = builders.stock_candles(dates=dates, shocks={-1: shock}, bearish_at=(-1,))
    frame = build_indicator_frame(candles, settings)

    assert int(frame["fast_count"].iloc[-1]) == expected


@pytest.mark.parametrize(
    ("shock", "should_match"),
    [
        (builders.SHOCK_NO_LANES, False),
        (builders.SHOCK_ONE_LANE, False),
        (builders.SHOCK_TWO_LANES, True),
        (builders.SHOCK_THREE_LANES, True),
    ],
)
def test_any_two_of_three_lanes_is_enough(
    dates: list[date],
    window: list[date],
    nifty: list,
    settings: ScannerSettings,
    shock: float,
    should_match: bool,
) -> None:
    candles = builders.stock_candles(dates=dates, shocks={-1: shock}, bearish_at=(-1,))
    result = scan_symbol("NSE_EQ|T", "T", candles, nifty, window, settings)

    assert result.matched is should_match
    if not should_match:
        newest = result.payload["sessions"][0]
        assert newest["fastCondition"] is False
        assert "fast lanes" in newest["reason"]


def test_minimum_fast_lanes_setting_is_honoured(
    dates: list[date], window: list[date], nifty: list
) -> None:
    candles = builders.stock_candles(
        dates=dates, shocks={-1: builders.SHOCK_TWO_LANES}, bearish_at=(-1,)
    )
    strict = ScannerSettings(minimum_fast_lanes=3)
    lenient = ScannerSettings(minimum_fast_lanes=1)

    assert scan_symbol("K", "K", candles, nifty, window, strict).matched is False
    assert scan_symbol("K", "K", candles, nifty, window, lenient).matched is True


def test_outside_lanes_do_not_have_to_agree_on_direction(
    dates: list[date], window: list[date], nifty: list, settings: ScannerSettings
) -> None:
    """Nothing in the engine compares lane directions to each other."""
    candles = builders.stock_candles(
        dates=dates, shocks={-1: builders.SHOCK_THREE_LANES}, bearish_at=(-1,)
    )
    result = scan_symbol("NSE_EQ|T", "T", candles, nifty, window, settings)
    setup = result.setups[0]

    assert {lane.direction for lane in setup.outside_lanes} == {BandDirection.LOWER}
    assert setup.lane_mix is LaneMix.LOWER


# --------------------------------------------------------------------------- #
# lane mix
# --------------------------------------------------------------------------- #
def test_lane_mix_upper_lower_and_mixed() -> None:
    upper = [lane(10, outside=True, direction="UPPER"), lane(20, outside=True, direction="UPPER")]
    lower = [lane(10, outside=True, direction="LOWER"), lane(20, outside=True, direction="LOWER")]
    mixed = [lane(10, outside=True, direction="LOWER"), lane(50, outside=True, direction="UPPER")]

    assert _lane_mix(upper) == "UPPER"
    assert _lane_mix(lower) == "LOWER"
    assert _lane_mix(mixed) == "MIXED"
    assert _lane_mix([lane(10, outside=False, direction=None)]) is None


def test_setup_candle_reports_mixed_lane_mix() -> None:
    """A mixed setup is a first-class result: no directional agreement required."""
    setup = SetupCandle(
        date=date(2025, 6, 30),
        open=101.0,
        high=102.0,
        low=97.0,
        close=98.0,
        bearish=True,
        fast_count=2,
        lanes=(
            lane(10, outside=True, direction="LOWER"),
            lane(20, outside=False, direction=None),
            lane(50, outside=True, direction="UPPER"),
        ),
        ema200_distance=3.0,
        ema800_distance=12.0,
        stock_return=20.0,
        nifty_return=5.0,
        alpha=15.0,
        comparison_anchor_date=date(2024, 6, 28),
        stock_anchor_close=80.0,
        nifty_anchor_close=19000.0,
        nifty_close=19950.0,
    )

    assert setup.lane_mix is LaneMix.MIXED
    assert len(setup.outside_lanes) == 2
    assert setup.as_dict()["laneMix"] == "MIXED"


# --------------------------------------------------------------------------- #
# candle colour
# --------------------------------------------------------------------------- #
def test_bearish_candle_matches(
    dates: list[date], window: list[date], nifty: list, settings: ScannerSettings
) -> None:
    candles = builders.stock_candles(
        dates=dates, shocks={-1: builders.SHOCK_THREE_LANES}, bearish_at=(-1,)
    )
    result = scan_symbol("NSE_EQ|T", "T", candles, nifty, window, settings)

    assert result.matched is True
    assert result.setups[0].bearish is True
    assert result.setups[0].close < result.setups[0].open


def test_doji_does_not_qualify(
    dates: list[date], window: list[date], nifty: list, settings: ScannerSettings
) -> None:
    candles = builders.stock_candles(
        dates=dates, shocks={-1: builders.SHOCK_THREE_LANES}, doji_at=(-1,)
    )
    assert candles[-1].open == candles[-1].close

    result = scan_symbol("NSE_EQ|T", "T", candles, nifty, window, settings)

    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.NO_MATCH)
    newest = result.payload["sessions"][0]
    assert newest["bearish"] is False
    assert newest["fastCount"] == 3
    assert "not bearish" in newest["reason"]


def test_bullish_candle_does_not_qualify(
    dates: list[date], window: list[date], nifty: list, settings: ScannerSettings
) -> None:
    candles = builders.stock_candles(dates=dates, shocks={-1: builders.SHOCK_THREE_LANES})
    assert candles[-1].close > candles[-1].open

    result = scan_symbol("NSE_EQ|T", "T", candles, nifty, window, settings)

    assert result.matched is False
    assert result.payload["sessions"][0]["bearish"] is False


def test_bearish_requirement_can_be_switched_off(
    dates: list[date], window: list[date], nifty: list
) -> None:
    candles = builders.stock_candles(
        dates=dates, shocks={-1: builders.SHOCK_THREE_LANES}, doji_at=(-1,)
    )
    relaxed = ScannerSettings(require_bearish_candle=False)

    result = scan_symbol("NSE_EQ|T", "T", candles, nifty, window, relaxed)

    assert result.matched is True
    assert result.setups[0].bearish is False


# --------------------------------------------------------------------------- #
# slow-EMA trend filter: close must be strictly above EMA 200 AND EMA 800
# --------------------------------------------------------------------------- #
def test_close_above_both_slow_emas_qualifies(
    dates: list[date], window: list[date], nifty: list, settings: ScannerSettings
) -> None:
    candles = builders.stock_candles(
        dates=dates, shocks={-1: builders.SHOCK_THREE_LANES}, bearish_at=(-1,)
    )

    result = scan_symbol("NSE_EQ|T", "T", candles, nifty, window, settings)
    session = result.payload["sessions"][0]

    assert session["ema200Distance"] > 0.0
    assert session["ema800Distance"] > 0.0
    assert session["slowAvailable"] is True
    assert session["slowReady"] is True
    assert result.matched is True


def test_close_below_ema200_is_rejected(
    dates: list[date], window: list[date], nifty: list, settings: ScannerSettings
) -> None:
    """Everything else qualifies; only distance_200 has gone negative."""
    candles = builders.stock_candles(
        dates=dates, shocks={-1: builders.SHOCK_BELOW_EMA200}, bearish_at=(-1,)
    )

    result = scan_symbol("NSE_EQ|B2", "B2", candles, nifty, window, settings)
    session = result.payload["sessions"][0]

    assert session["bearish"] is True
    assert session["fastCondition"] is True
    assert session["alphaPositive"] is True
    assert session["ema200Distance"] < 0.0
    assert session["ema800Distance"] > 0.0
    assert session["slowAvailable"] is True
    assert session["slowReady"] is False
    assert result.matched is False
    # Computable but failed the filter: an ordinary rule failure, not a history gap.
    assert session["failureCode"] is None
    assert "not above every slow EMA" in session["reason"]
    assert result.diagnostic_code == str(ErrorCode.NO_MATCH)


def test_close_below_both_slow_emas_is_rejected(
    dates: list[date], window: list[date], settings: ScannerSettings
) -> None:
    candles = builders.stock_candles(
        dates=dates, shocks={-1: builders.SHOCK_BELOW_BOTH_SLOW}, bearish_at=(-1,)
    )
    # A faster-falling index keeps alpha positive so the slow filter is the only
    # rule left standing between this candle and a match.
    weak_index = builders.benchmark_candles(dates, drift=-0.0008)

    result = scan_symbol("NSE_EQ|B3", "B3", candles, weak_index, window, settings)
    session = result.payload["sessions"][0]

    assert session["bearish"] is True
    assert session["fastCondition"] is True
    assert session["alphaPositive"] is True
    assert session["ema200Distance"] < 0.0
    assert session["ema800Distance"] < 0.0
    assert session["slowReady"] is False
    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.NO_MATCH)


def test_close_below_ema800_but_above_ema200_is_rejected(
    dates: list[date], window: list[date], nifty: list, settings: ScannerSettings
) -> None:
    """A long decline that has recently reversed: price has cleared the EMA 200
    but is still under the EMA 800. Both must be cleared, so this is a reject."""
    closes = builders.reversal_closes(
        len(dates), trough_at=1000, shocks={-1: builders.SHOCK_THREE_LANES}
    )
    candles = builders.make_candles(dates, closes, bearish_at=(-1,))

    result = scan_symbol("NSE_EQ|B8", "B8", candles, nifty, window, settings)
    session = result.payload["sessions"][0]

    assert session["bearish"] is True
    assert session["fastCondition"] is True
    assert session["alphaPositive"] is True
    assert session["ema200Distance"] > 0.0
    assert session["ema800Distance"] < 0.0
    assert session["slowReady"] is False
    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.NO_MATCH)


def test_exactly_zero_slow_distance_is_rejected(nifty: list) -> None:
    """A perfectly flat price makes EMA 800 equal the close, so distance_800 is
    exactly 0.0. Strict ``> 0`` therefore rejects it, just like every other
    inequality in this strategy."""
    session_dates = builders.trading_dates(1000)
    flat = builders.make_candles(session_dates, [100.0] * 1000, bearish_at=(-1,))
    benchmark = builders.benchmark_candles(session_dates)
    # Drop the fast-lane gate so the slow filter is the one that reports.
    relaxed = ScannerSettings(minimum_fast_lanes=0)

    result = scan_symbol("NSE_EQ|FLAT", "FLAT", flat, benchmark, [session_dates[-1]], relaxed)
    session = result.payload["sessions"][0]

    assert session["ema800Distance"] == 0.0
    assert session["slowAvailable"] is True
    assert session["slowReady"] is False
    assert session["failureCode"] is None
    assert "not above every slow EMA" in session["reason"]
    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.NO_MATCH)


def test_matched_setup_records_both_slow_distances(
    dates: list[date], window: list[date], nifty: list, settings: ScannerSettings
) -> None:
    candles = builders.stock_candles(
        dates=dates, shocks={-1: builders.SHOCK_THREE_LANES}, bearish_at=(-1,)
    )
    setup = scan_symbol("NSE_EQ|T", "T", candles, nifty, window, settings).setups[0]

    assert setup.ema200_distance > 0.0
    assert setup.ema800_distance > 0.0
    assert setup.fast_count == 3
    assert [lane.ema for lane in setup.lanes] == [10, 20, 50]
