"""Every non-match carries the most specific diagnostic code, and an audit trail."""

from __future__ import annotations

import math
from datetime import date

import pytest
from app.core.config import ScannerSettings
from app.core.errors import AppError, ErrorCode, diagnostic_message
from app.scans.engine import build_indicator_frame, scan_symbol
from app.scans.types import Candle

from tests.fixtures import builders

SHOCK = builders.SHOCK_THREE_LANES

#: Small-EMA configuration used to reach the band check without 800 bars.
TINY = ScannerSettings(
    ema_lengths=(3, 5, 8),
    fast_ema_lengths=(3, 5, 8),
    slow_ema_lengths=(8,),
    comparison_bars=2,
)


def bad_price_candles(dates: list[date], index: int, **overrides: float) -> list[Candle]:
    candles = builders.stock_candles(dates=dates)
    original = candles[index]
    fields = {
        "open": original.open,
        "high": original.high,
        "low": original.low,
        "close": original.close,
        "volume": original.volume,
        **overrides,
    }
    candles[index] = Candle(session_date=original.session_date, **fields)
    return candles


# --------------------------------------------------------------------------- #
# no data at all
# --------------------------------------------------------------------------- #
def test_no_data(dates: list[date], nifty: list[Candle], settings: ScannerSettings) -> None:
    result = scan_symbol("NSE_EQ|E", "E", [], nifty, [dates[-1]], settings)

    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.NO_DATA)
    assert result.diagnostic_message == diagnostic_message(ErrorCode.NO_DATA)
    assert result.latest_data_date is None
    assert result.setups == ()


# --------------------------------------------------------------------------- #
# structurally broken input
# --------------------------------------------------------------------------- #
def test_duplicate_session_dates_are_rejected_not_silently_dropped(
    dates: list[date], nifty: list[Candle], settings: ScannerSettings
) -> None:
    candles = builders.stock_candles(dates=dates)
    duplicated = [*candles, candles[400]]

    result = scan_symbol("NSE_EQ|D", "D", duplicated, nifty, [dates[-1]], settings)

    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.DUPLICATE_CANDLES)
    assert result.latest_data_date == dates[-1]
    assert result.payload["details"]["dates"] == [dates[400].isoformat()]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("close", 0.0),
        ("close", -12.5),
        ("open", float("nan")),
        ("high", float("inf")),
        ("low", 0.0),
    ],
)
def test_non_finite_and_non_positive_prices_are_rejected(
    dates: list[date],
    nifty: list[Candle],
    settings: ScannerSettings,
    field: str,
    value: float,
) -> None:
    candles = bad_price_candles(dates, 700, **{field: value})

    result = scan_symbol("NSE_EQ|I", "I", candles, nifty, [dates[-1]], settings)

    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.INVALID_CANDLE_DATA)
    assert result.payload["details"]["field"] == field
    assert result.payload["details"]["date"] == dates[700].isoformat()


def test_negative_volume_is_rejected(
    dates: list[date], nifty: list[Candle], settings: ScannerSettings
) -> None:
    candles = bad_price_candles(dates, 12, volume=-5.0)

    result = scan_symbol("NSE_EQ|V", "V", candles, nifty, [dates[-1]], settings)

    assert result.diagnostic_code == str(ErrorCode.INVALID_CANDLE_DATA)
    assert result.payload["details"]["field"] == "volume"


def test_zero_volume_is_fine(
    dates: list[date], nifty: list[Candle], settings: ScannerSettings
) -> None:
    candles = builders.stock_candles(dates=dates, shocks={-1: SHOCK}, bearish_at=(-1,))
    zeroed = [
        Candle(
            session_date=c.session_date,
            open=c.open,
            high=c.high,
            low=c.low,
            close=c.close,
            volume=0.0,
        )
        for c in candles
    ]

    assert scan_symbol("NSE_EQ|T", "T", zeroed, nifty, [dates[-1]], settings).matched


def test_build_indicator_frame_raises_on_bad_input(
    dates: list[date], settings: ScannerSettings
) -> None:
    with pytest.raises(AppError) as empty:
        build_indicator_frame([], settings)
    assert empty.value.code is ErrorCode.NO_DATA

    candles = builders.stock_candles(dates=dates[:50])
    with pytest.raises(AppError) as duplicated:
        build_indicator_frame([*candles, candles[3]], settings)
    assert duplicated.value.code is ErrorCode.DUPLICATE_CANDLES

    with pytest.raises(AppError) as invalid:
        build_indicator_frame(bad_price_candles(dates[:50], 10, close=0.0), settings)
    assert invalid.value.code is ErrorCode.INVALID_CANDLE_DATA


# --------------------------------------------------------------------------- #
# not enough history
# --------------------------------------------------------------------------- #
def test_recent_ipo_cannot_reach_ema_800(
    dates: list[date], nifty: list[Candle], settings: ScannerSettings
) -> None:
    listed = dates[-300:]
    candles = builders.stock_candles(dates=listed, shocks={-1: SHOCK}, bearish_at=(-1,))

    result = scan_symbol("NSE_EQ|IPO", "IPO", candles, nifty, [listed[-1]], settings)

    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.INSUFFICIENT_HISTORY_EMA800)
    assert result.payload["barCount"] == 300
    assert result.payload["requiredBars"] == 800
    assert result.latest_data_date == listed[-1]


def test_exactly_799_bars_is_still_insufficient(
    dates: list[date], nifty: list[Candle], settings: ScannerSettings
) -> None:
    short = dates[-799:]
    candles = builders.stock_candles(dates=short)

    result = scan_symbol("NSE_EQ|S", "S", candles, nifty, [short[-1]], settings)

    assert result.diagnostic_code == str(ErrorCode.INSUFFICIENT_HISTORY_EMA800)


def test_exactly_800_bars_clears_the_ema_gate(
    dates: list[date], nifty: list[Candle], settings: ScannerSettings
) -> None:
    short = dates[-800:]
    candles = builders.stock_candles(dates=short)

    result = scan_symbol("NSE_EQ|S", "S", candles, nifty, [short[-1]], settings)

    assert result.diagnostic_code != str(ErrorCode.INSUFFICIENT_HISTORY_EMA800)
    assert not math.isnan(result.payload["sessions"][0]["ema800Distance"])


def test_too_few_observations_for_the_bands() -> None:
    """Small EMAs clear the slow gate, but 25 bars still cannot fill a 20-bar
    band on the 8-period lane (its distance only exists from bar 8 onwards)."""
    short = builders.trading_dates(25)
    candles = builders.stock_candles(dates=short)
    benchmark = builders.benchmark_candles(short)

    result = scan_symbol("NSE_EQ|B", "B", candles, benchmark, [short[-1]], TINY)

    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.INSUFFICIENT_HISTORY_BANDS)
    assert result.payload["distanceObservations"]["ema8"] == 18
    assert result.payload["requiredObservations"] == 20


def test_enough_observations_clears_the_band_gate() -> None:
    longer = builders.trading_dates(40)
    candles = builders.stock_candles(dates=longer)
    benchmark = builders.benchmark_candles(longer)

    result = scan_symbol("NSE_EQ|B", "B", candles, benchmark, [longer[-1]], TINY)

    assert result.diagnostic_code != str(ErrorCode.INSUFFICIENT_HISTORY_BANDS)


# --------------------------------------------------------------------------- #
# clean data, simply no setup
# --------------------------------------------------------------------------- #
def test_clean_history_without_a_setup_reports_no_match(
    dates: list[date], nifty: list[Candle], settings: ScannerSettings
) -> None:
    candles = builders.stock_candles(dates=dates)
    three = [dates[-1], dates[-2], dates[-3]]

    result = scan_symbol("NSE_EQ|Q", "Q", candles, nifty, three, settings)

    assert result.matched is False
    assert result.diagnostic_code == str(ErrorCode.NO_MATCH)
    assert result.diagnostic_message == diagnostic_message(ErrorCode.NO_MATCH)
    assert len(result.payload["sessions"]) == 3


# --------------------------------------------------------------------------- #
# the audit trail
# --------------------------------------------------------------------------- #
def test_non_match_payload_is_fully_auditable(
    dates: list[date], nifty: list[Candle], settings: ScannerSettings
) -> None:
    candles = builders.stock_candles(dates=dates, shocks={-1: SHOCK})  # bullish shock
    three = [dates[-1], dates[-2], dates[-3]]

    result = scan_symbol("NSE_EQ|Q", "Q", candles, nifty, three, settings)
    session = result.payload["sessions"][0]

    assert session["date"] == dates[-1].isoformat()
    assert session["bearish"] is False
    assert session["fastCount"] == 3
    assert session["matched"] is False
    assert session["reason"]
    assert session["slowReady"] is True
    assert session["ema200Distance"] is not None
    assert session["ema800Distance"] is not None
    assert session["stockReturn"] is not None
    assert session["niftyReturn"] is not None
    assert session["alpha"] is not None
    assert session["comparisonAnchorDate"] == dates[-1 - 248].isoformat()

    assert [lane["ema"] for lane in session["lanes"]] == [10, 20, 50]
    for lane in session["lanes"]:
        assert lane["distance"] is not None
        assert lane["basis"] is not None
        assert lane["upperBand"] is not None
        assert lane["lowerBand"] is not None
        assert lane["outside"] is True
        assert lane["direction"] == "LOWER"

    assert result.payload["window"] == [day.isoformat() for day in three]
    assert result.payload["comparisonBars"] == 248
    assert result.payload["minimumFastLanes"] == 2
    assert result.payload["latestDataDate"] == dates[-1].isoformat()


def test_payload_floats_are_json_safe(
    dates: list[date], nifty: list[Candle], settings: ScannerSettings
) -> None:
    """Unavailable numbers are ``None``, never NaN, so the payload serialises."""
    import json

    listed = dates[-820:]
    candles = builders.stock_candles(dates=listed)

    result = scan_symbol("NSE_EQ|W", "W", candles, nifty, [listed[-1]], settings)

    encoded = json.dumps(result.payload, allow_nan=False)
    assert "NaN" not in encoded


# --------------------------------------------------------------------------- #
# completeness
# --------------------------------------------------------------------------- #
def test_every_scan_diagnostic_code_is_reachable(
    dates: list[date], nifty: list[Candle], settings: ScannerSettings
) -> None:
    three = [dates[-1], dates[-2], dates[-3]]
    clean = builders.stock_candles(dates=dates)
    tiny_dates = builders.trading_dates(25)

    produced = {
        scan_symbol("K", "K", [], nifty, three, settings).diagnostic_code,
        scan_symbol("K", "K", [*clean, clean[9]], nifty, three, settings).diagnostic_code,
        scan_symbol(
            "K", "K", bad_price_candles(dates, 9, close=0.0), nifty, three, settings
        ).diagnostic_code,
        scan_symbol(
            "K",
            "K",
            builders.stock_candles(dates=dates[-300:]),
            nifty,
            three,
            settings,
        ).diagnostic_code,
        scan_symbol(
            "K",
            "K",
            builders.stock_candles(dates=tiny_dates),
            builders.benchmark_candles(tiny_dates),
            [tiny_dates[-1]],
            TINY,
        ).diagnostic_code,
        scan_symbol(
            "K", "K", builders.stock_candles(dates=dates[:-5]), nifty, three, settings
        ).diagnostic_code,
        scan_symbol(
            "K",
            "K",
            builders.stock_candles(dates=builders.trading_dates(900)),
            builders.benchmark_candles(builders.trading_dates(900)),
            [builders.trading_dates(900)[-1]],
            ScannerSettings(comparison_bars=1000),
        ).diagnostic_code,
        scan_symbol("K", "K", clean, nifty[-200:], three, settings).diagnostic_code,
        scan_symbol("K", "K", clean, nifty, three, settings).diagnostic_code,
    }

    assert produced == {
        str(ErrorCode.NO_DATA),
        str(ErrorCode.DUPLICATE_CANDLES),
        str(ErrorCode.INVALID_CANDLE_DATA),
        str(ErrorCode.INSUFFICIENT_HISTORY_EMA800),
        str(ErrorCode.INSUFFICIENT_HISTORY_BANDS),
        str(ErrorCode.NO_SESSION_IN_WINDOW),
        str(ErrorCode.INSUFFICIENT_HISTORY_COMPARISON),
        str(ErrorCode.MISSING_BENCHMARK_ALIGNMENT),
        str(ErrorCode.NO_MATCH),
    }


def test_matched_result_has_no_diagnostic(
    dates: list[date], nifty: list[Candle], settings: ScannerSettings
) -> None:
    candles = builders.stock_candles(dates=dates, shocks={-1: SHOCK}, bearish_at=(-1,))

    result = scan_symbol("NSE_EQ|T", "T", candles, nifty, [dates[-1]], settings)

    assert result.matched is True
    assert result.diagnostic_code is None
    assert result.diagnostic_message is None
    assert result.as_dict()["diagnosticCode"] is None
