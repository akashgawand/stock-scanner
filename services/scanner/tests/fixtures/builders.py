"""Deterministic synthetic-candle builders.

Everything here is a closed-form function of the bar index — no random number
generator, no clock, no environment. Re-running any builder on any machine and
any NumPy version produces byte-identical output, which is what lets
``test_fixture_files.py`` assert that the committed CSVs under this directory
still match the code that produced them.

Shape of the synthetic price path::

    close[t] = start * (1 + drift * t) * (1 + wave * sin(2*pi*t / wave_period))

A slow linear drift supplies the 248-bar outperformance the strategy needs, and
a short low-amplitude wave supplies just enough movement for the Bollinger Bands
on the distance histograms to have a non-degenerate width. Setups are then
*engineered* by multiplying individual bars ("shocks"): a single sharp down-bar
drives the fast distance histograms outside their bands on exactly that session.

The wave period is short enough that EMA 50 smooths it away completely, so
``distance_50`` is nearly flat and gets the *narrowest* band; EMA 10 partly
follows the wave, so ``distance_10`` oscillates and gets the widest. A growing
shock therefore trips the lanes in the order 50, 20, 10 - which is exactly how
the 1-, 2- and 3-lane shock constants below were calibrated (empirically, and
re-asserted by ``tests/unit/test_engine_lanes.py``).
"""

from __future__ import annotations

import csv
import math
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, timedelta
from pathlib import Path

from app.scans.types import Candle

FIXTURE_DIR = Path(__file__).resolve().parent

#: Enough bars for EMA 800 plus a comfortable margin over 248 comparison bars.
DEFAULT_BARS = 1100

#: Last synthetic session; a Monday, so the weekday walk-back is stable.
DEFAULT_END = date(2025, 6, 30)

_WEEKEND = frozenset({5, 6})
_PRICE_DP = 4

CSV_FIELDS = ("session_date", "open", "high", "low", "close", "volume")

#: Default wave shape. Short period, so EMA 50 smooths it away entirely while
#: EMA 10 partly follows it — that is what gives the three lanes distinguishable
#: band widths and lets a single shock trip 1, 2 or 3 of them on demand.
DEFAULT_WAVE = 0.012
DEFAULT_WAVE_PERIOD = 9

#: Single-bar shock factors calibrated against that default path, verified by
#: ``tests/unit/test_engine_lanes.py``. Lane 50 has the narrowest band, so the
#: lanes trip in the order 50, 20, 10 as the shock grows. Every factor down to
#: ``SHOCK_THREE_LANES`` keeps the close above both slow EMAs.
SHOCK_NO_LANES = 0.9750
SHOCK_ONE_LANE = 0.9720
SHOCK_TWO_LANES = 0.9705
SHOCK_THREE_LANES = 0.9600

#: A *second* shock inside the same 20-bar band window has to be deeper, because
#: the first one already widened those bands.
SHOCK_THREE_LANES_REPEAT = 0.9500

#: Deeper shocks that still trip all three lanes but push the close *below* a
#: slow EMA, which the ``distance > 0`` trend filter must reject.
SHOCK_BELOW_EMA200 = 0.9000  # distance_200 < 0 < distance_800
SHOCK_BELOW_BOTH_SLOW = 0.7500  # distance_200 < 0 and distance_800 < 0


# --------------------------------------------------------------------------- #
# dates
# --------------------------------------------------------------------------- #
def trading_dates(count: int, *, end: date = DEFAULT_END) -> list[date]:
    """``count`` weekday sessions ending on ``end`` inclusive, oldest first."""
    days: list[date] = []
    cursor = end
    while len(days) < count:
        if cursor.weekday() not in _WEEKEND:
            days.append(cursor)
        cursor -= timedelta(days=1)
    days.reverse()
    return days


def drop_dates(dates: Sequence[date], missing: Iterable[date]) -> list[date]:
    """``dates`` without the given sessions — a stock that did not trade."""
    excluded = set(missing)
    return [day for day in dates if day not in excluded]


# --------------------------------------------------------------------------- #
# prices
# --------------------------------------------------------------------------- #
def _normalise(offsets: Iterable[int], count: int) -> set[int]:
    """Allow negative, end-relative indices (``-1`` is the newest bar)."""
    resolved: set[int] = set()
    for raw in offsets:
        index = raw if raw >= 0 else count + raw
        if not 0 <= index < count:
            raise IndexError(f"offset {raw} out of range for {count} bars")
        resolved.add(index)
    return resolved


def synthetic_closes(
    count: int,
    *,
    start: float = 100.0,
    drift: float = 0.0015,
    wave: float = DEFAULT_WAVE,
    wave_period: int = DEFAULT_WAVE_PERIOD,
    shocks: Mapping[int, float] | None = None,
) -> list[float]:
    """Closed-form close series with optional single-bar multiplicative shocks."""
    closes = [
        start * (1.0 + drift * t) * (1.0 + wave * math.sin(2.0 * math.pi * t / wave_period))
        for t in range(count)
    ]
    for raw, factor in (shocks or {}).items():
        index = raw if raw >= 0 else count + raw
        closes[index] *= factor
    return [round(value, _PRICE_DP) for value in closes]


def reversal_closes(
    count: int,
    *,
    trough_at: int,
    start: float = 100.0,
    fall: float = -0.0018,
    rise: float = 0.0040,
    wave: float = DEFAULT_WAVE,
    wave_period: int = DEFAULT_WAVE_PERIOD,
    shocks: Mapping[int, float] | None = None,
) -> list[float]:
    """A long decline that reverses into a rally at ``trough_at``.

    Produces the only shape where the close can be *above* the EMA 200 while
    still *below* the EMA 800: the recent rally has lifted price past the
    200-bar average, but the 800-bar average still carries the far higher prices
    from before the decline.
    """
    level = start
    closes: list[float] = []
    for t in range(count):
        if t:
            level *= 1.0 + (fall if t <= trough_at else rise)
        closes.append(level * (1.0 + wave * math.sin(2.0 * math.pi * t / wave_period)))
    for raw, factor in (shocks or {}).items():
        index = raw if raw >= 0 else count + raw
        closes[index] *= factor
    return [round(value, _PRICE_DP) for value in closes]


def make_candles(
    dates: Sequence[date],
    closes: Sequence[float],
    *,
    bearish_at: Iterable[int] = (),
    doji_at: Iterable[int] = (),
    volume: float = 1_000_000.0,
) -> list[Candle]:
    """Attach OHLC to a close series.

    Every bar is bullish (``open < close``) unless listed in ``bearish_at``
    (``open > close``) or ``doji_at`` (``open == close``). Indices may be
    negative, counted from the newest bar.
    """
    if len(dates) != len(closes):
        raise ValueError("dates and closes must be the same length")

    count = len(closes)
    bearish = _normalise(bearish_at, count)
    doji = _normalise(doji_at, count)
    overlap = bearish & doji
    if overlap:
        raise ValueError(f"bars {sorted(overlap)} are both bearish and doji")

    candles: list[Candle] = []
    for index, (day, close) in enumerate(zip(dates, closes, strict=True)):
        if index in bearish:
            open_ = round(close * 1.012, _PRICE_DP)
            high = round(open_ * 1.003, _PRICE_DP)
            low = round(close * 0.997, _PRICE_DP)
        elif index in doji:
            open_ = close
            high = round(close * 1.003, _PRICE_DP)
            low = round(close * 0.997, _PRICE_DP)
        else:
            open_ = round(close * 0.988, _PRICE_DP)
            high = round(close * 1.003, _PRICE_DP)
            low = round(open_ * 0.997, _PRICE_DP)
        candles.append(
            Candle(
                session_date=day,
                open=open_,
                high=high,
                low=low,
                close=close,
                volume=volume,
            )
        )
    return candles


def stock_candles(
    *,
    bars: int = DEFAULT_BARS,
    end: date = DEFAULT_END,
    dates: Sequence[date] | None = None,
    start: float = 100.0,
    drift: float = 0.0015,
    wave: float = DEFAULT_WAVE,
    wave_period: int = DEFAULT_WAVE_PERIOD,
    shocks: Mapping[int, float] | None = None,
    bearish_at: Iterable[int] = (),
    doji_at: Iterable[int] = (),
) -> list[Candle]:
    """A full synthetic stock history, shocks and candle colours applied."""
    session_dates = list(dates) if dates is not None else trading_dates(bars, end=end)
    closes = synthetic_closes(
        len(session_dates),
        start=start,
        drift=drift,
        wave=wave,
        wave_period=wave_period,
        shocks=shocks,
    )
    return make_candles(session_dates, closes, bearish_at=bearish_at, doji_at=doji_at)


def benchmark_candles(
    dates: Sequence[date],
    *,
    level: float = 20_000.0,
    drift: float = 0.0,
    wave: float = 0.001,
    wave_period: int = 13,
) -> list[Candle]:
    """A Nifty 50 stand-in. Flat by default so alpha is driven by the stock."""
    closes = synthetic_closes(
        len(dates), start=level, drift=drift, wave=wave, wave_period=wave_period
    )
    return make_candles(dates, closes)


# --------------------------------------------------------------------------- #
# named fixtures (mirrored by the committed CSVs in this directory)
# --------------------------------------------------------------------------- #
def purple_setup_stock() -> list[Candle]:
    """1100 bars whose newest session is a qualifying bearish purple setup."""
    return stock_candles(shocks={-1: SHOCK_THREE_LANES}, bearish_at=(-1,))


def purple_setup_benchmark() -> list[Candle]:
    """The Nifty series aligned to :func:`purple_setup_stock`'s dates."""
    return benchmark_candles(trading_dates(DEFAULT_BARS))


def ema_reference_series() -> list[Candle]:
    """A short, hand-checkable series used for the EMA parity tests."""
    dates = trading_dates(60, end=date(2024, 3, 29))
    closes = synthetic_closes(60, start=250.0, drift=0.002, wave=0.01, wave_period=7)
    return make_candles(dates, closes)


# --------------------------------------------------------------------------- #
# CSV round-trip
# --------------------------------------------------------------------------- #
def write_candles_csv(path: Path, candles: Sequence[Candle]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(CSV_FIELDS)
        for candle in candles:
            writer.writerow(
                [
                    candle.session_date.isoformat(),
                    f"{candle.open:.4f}",
                    f"{candle.high:.4f}",
                    f"{candle.low:.4f}",
                    f"{candle.close:.4f}",
                    f"{candle.volume:.1f}",
                ]
            )


def read_candles_csv(path: Path) -> list[Candle]:
    with path.open("r", newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    return [
        Candle(
            session_date=date.fromisoformat(row["session_date"]),
            open=float(row["open"]),
            high=float(row["high"]),
            low=float(row["low"]),
            close=float(row["close"]),
            volume=float(row["volume"]),
        )
        for row in rows
    ]
