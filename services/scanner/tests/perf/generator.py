"""Deterministic synthetic market data at benchmark scale.

Why this exists next to :mod:`tests.fixtures.builders`
------------------------------------------------------
``tests/fixtures/builders.py`` builds *hand-calibrated* series: closed-form sine
paths with single-bar shocks placed exactly where a unit test needs them. That is
the right tool for asserting an indicator value, and the wrong tool for a
benchmark — 500 identical sine waves would give the branch predictor and the CPU
cache an easy ride that real NSE history never gives it.

This module instead draws a **geometric random walk** per symbol (log-normal
daily returns, per-symbol drift, occasional jump shocks), which is the standard
toy model of an equity price path and produces the messy, non-repeating input the
engine really has to chew through.

Determinism
-----------
Nothing here reads the clock, the network or the environment. Every random draw
comes from a ``numpy.random.default_rng`` seeded from ``(seed, crc32(symbol))``,
so:

* the same ``seed`` gives byte-identical candles on every run and every machine;
* ``crc32`` is used rather than ``hash()`` because ``hash()`` of a ``str`` is
  salted per process (``PYTHONHASHSEED``) and would not be reproducible;
* a symbol's series depends only on its own name, never on how many other
  symbols were generated, so a 40-symbol run is a strict prefix of a 500-symbol
  run and their numbers are directly comparable.

Making a plausible fraction actually match
------------------------------------------
A benchmark where nothing matches measures the wrong code path: the engine would
never build a ``SetupCandle``, never sort setups and never fill the matched
payload. So a fixed fraction of symbols (every ``SETUP_EVERY``-th) gets an extra
downward jump deliberately placed on one of the three window sessions. That jump
drops the close far enough below the fast EMAs to push ``distance_10`` and
``distance_20`` outside their Bollinger Bands, and because the open is anchored
to the previous close the candle is bearish for free.

Those symbols are *candidates*, not guaranteed matches: they still have to pass
the "close above EMA 200 and EMA 800" trend filter and the 248-bar alpha test,
both of which depend on their own random walk. The observed match rate is
therefore an emergent property of the data, which is exactly what the benchmark
should report rather than assume.

Diagnostic paths are exercised too
----------------------------------
Real universes contain instruments that cannot be scanned, and those take a
*cheaper* path through the engine (an early return before the session loop). The
generator plants two kinds:

* **short history** — every ``SHORT_EVERY``-th symbol gets ``SHORT_HISTORY_BARS``
  bars, which is plenty for the Bollinger Bands but short of EMA 800, so the
  engine returns ``INSUFFICIENT_HISTORY_EMA800``;
* **stale** — every ``STALE_EVERY``-th symbol stops trading ``STALE_GAP_SESSIONS``
  sessions before the window (a suspension or delisting), so the engine returns
  ``NO_SESSION_IN_WINDOW``.
"""

from __future__ import annotations

import zlib
from collections.abc import Sequence
from datetime import date, datetime, time, timedelta

import numpy as np
from app.core.config import IST
from app.scans.calendar import latest_completed_sessions
from app.scans.types import Candle

__all__ = [
    "BENCHMARK_INSTRUMENT_KEY",
    "BENCHMARK_SYMBOL",
    "DEFAULT_END",
    "SIX_YEAR_BARS",
    "generate_benchmark",
    "generate_series",
    "generate_sessions",
    "generate_universe",
    "instrument_key_for",
    "symbol_for",
]

# --------------------------------------------------------------------------- #
# calendar
# --------------------------------------------------------------------------- #
#: Newest synthetic session. A Monday, so the weekday walk-back is stable.
DEFAULT_END = date(2025, 6, 30)

#: Roughly six years of NSE daily sessions (~248 trading days a year).
SIX_YEAR_BARS = 1500

_WEEKEND = frozenset({5, 6})

# --------------------------------------------------------------------------- #
# price-path parameters
#
# Calibrated so that a plausible minority of symbols match: the daily sigma sets
# the width of the distance histograms' Bollinger Bands, and SETUP_SHOCK has to
# clear two of those bands while leaving the close above the EMA 200 that the
# per-symbol drift has dragged upwards. Changing any of these changes the
# observed match count, so they are asserted (loosely) by the benchmark test.
# --------------------------------------------------------------------------- #
#: Daily log-return standard deviation (~14% annualised).
DAILY_SIGMA = 0.009
#: Mean and spread of the per-symbol daily drift (~19% a year on average).
DRIFT_MEAN = 0.00070
DRIFT_SPREAD = 0.00035
#: Extra log return applied to an engineered setup bar (~-5.4%).
SETUP_SHOCK = -0.055
#: Probability that any given bar carries an ordinary jump shock, and its size.
NOISE_SHOCK_PROBABILITY = 0.006
NOISE_SHOCK_MIN = 0.025
NOISE_SHOCK_MAX = 0.070
#: Fraction of ordinary shocks that jump upwards instead of down.
NOISE_SHOCK_UP_FRACTION = 0.35
#: Overnight gap between the previous close and the next open.
GAP_SIGMA = 0.003
#: Wick size above/below the candle body, as a fraction of the body extreme.
WICK_SIGMA = 0.004

#: Benchmark (Nifty 50 stand-in) path — lower drift and volatility than a single
#: stock, so alpha is driven by the stock and roughly half the universe beats it.
BENCHMARK_DRIFT = 0.00040
BENCHMARK_SIGMA = 0.006
BENCHMARK_LEVEL = 20_000.0
BENCHMARK_INSTRUMENT_KEY = "NSE_INDEX|Nifty 50"
BENCHMARK_SYMBOL = "NIFTY 50"

# --------------------------------------------------------------------------- #
# universe composition
# --------------------------------------------------------------------------- #
#: Every Nth symbol gets an engineered setup on a window session.
SETUP_EVERY = 4
#: Every Nth symbol has too little history for EMA 800.
SHORT_EVERY = 25
#: Every Nth symbol stopped trading before the window.
STALE_EVERY = 31
#: Bars kept by a short-history symbol (>= 20 for bands, < 800 for EMA 800).
SHORT_HISTORY_BARS = 600
#: Sessions a stale symbol is missing at the end of its history.
STALE_GAP_SESSIONS = 10
#: Window offsets an engineered setup may land on (newest three sessions).
SETUP_OFFSETS = (-1, -2, -3)

_PRICE_DP = 4
_MIN_VOLUME = 50_000
_MAX_VOLUME = 5_000_000


def symbol_for(index: int) -> str:
    """Stable synthetic ticker for the ``index``-th universe member."""
    return f"PSX{index:04d}"


def instrument_key_for(symbol: str) -> str:
    """Upstox-shaped instrument key for a synthetic ticker."""
    return f"NSE_EQ|{symbol}"


def generate_sessions(count: int, end: date = DEFAULT_END) -> list[date]:
    """``count`` weekday sessions ending on ``end`` inclusive, oldest first.

    Weekday-only is the same simplification ``tests/fixtures/builders`` makes:
    exchange holidays would only remove bars, and the benchmark cares about how
    many bars there are, not which calendar days they fell on.
    """
    if count <= 0:
        return []
    days: list[date] = []
    cursor = end
    while len(days) < count:
        if cursor.weekday() not in _WEEKEND:
            days.append(cursor)
        cursor -= timedelta(days=1)
    days.reverse()
    return days


def _symbol_seed(symbol: str) -> int:
    """Process-stable integer derived from a symbol name."""
    return zlib.crc32(symbol.encode("utf-8"))


def _rng(seed: int, symbol: str) -> np.random.Generator:
    return np.random.default_rng([int(seed), _symbol_seed(symbol)])


def _candles(
    sessions: Sequence[date],
    closes: np.ndarray,
    rng: np.random.Generator,
) -> list[Candle]:
    """Attach opens, wicks and volume to a close path.

    The open is the previous close plus a small overnight gap, so whether a
    candle is bearish falls out of the walk itself instead of being dictated —
    and a bar carrying a sharp downward shock is bearish automatically.
    """
    count = closes.shape[0]
    opens = np.empty(count, dtype="float64")
    opens[0] = closes[0] * (1.0 - GAP_SIGMA)
    opens[1:] = closes[:-1] * (1.0 + GAP_SIGMA * rng.standard_normal(count - 1))

    body_high = np.maximum(opens, closes)
    body_low = np.minimum(opens, closes)
    # Clipped so an extreme normal draw can never produce a non-positive low,
    # which the engine would (correctly) reject as invalid candle data.
    up_wick = np.minimum(np.abs(rng.standard_normal(count)), 5.0) * WICK_SIGMA
    down_wick = np.minimum(np.abs(rng.standard_normal(count)), 5.0) * WICK_SIGMA
    highs = body_high * (1.0 + up_wick)
    lows = body_low * (1.0 - down_wick)
    volumes = rng.integers(_MIN_VOLUME, _MAX_VOLUME, size=count)

    open_list = np.round(opens, _PRICE_DP).tolist()
    high_list = np.round(highs, _PRICE_DP).tolist()
    low_list = np.round(lows, _PRICE_DP).tolist()
    close_list = np.round(closes, _PRICE_DP).tolist()
    volume_list = volumes.astype("float64").tolist()

    return [
        Candle(
            session_date=day,
            open=open_value,
            high=high_value,
            low=low_value,
            close=close_value,
            volume=volume_value,
        )
        for day, open_value, high_value, low_value, close_value, volume_value in zip(
            sessions, open_list, high_list, low_list, close_list, volume_list, strict=True
        )
    ]


def generate_series(
    symbol: str,
    sessions: Sequence[date],
    *,
    seed: int,
    setup_at: int | None = None,
) -> list[Candle]:
    """A geometric random walk for ``symbol`` over ``sessions``, oldest first.

    ``setup_at`` optionally adds :data:`SETUP_SHOCK` to the log return of one bar
    (a negative index counts back from the newest). The shock propagates into
    every later close, exactly as a real gap-down would, and makes that bar a
    strong candidate for the scan's fast-lane condition.
    """
    count = len(sessions)
    if count == 0:
        return []

    rng = _rng(seed, symbol)
    drift = DRIFT_MEAN + DRIFT_SPREAD * float(rng.standard_normal())
    returns = drift + DAILY_SIGMA * rng.standard_normal(count)

    magnitudes = NOISE_SHOCK_MIN + (NOISE_SHOCK_MAX - NOISE_SHOCK_MIN) * rng.random(count)
    upward = rng.random(count) < NOISE_SHOCK_UP_FRACTION
    jumps = np.where(upward, magnitudes, -magnitudes)
    returns += np.where(rng.random(count) < NOISE_SHOCK_PROBABILITY, jumps, 0.0)

    returns[0] = 0.0
    if setup_at is not None:
        returns[setup_at] += SETUP_SHOCK

    start_price = 50.0 + float(_symbol_seed(symbol) % 950)
    closes = start_price * np.exp(np.cumsum(returns))
    return _candles(sessions, closes, rng)


def generate_benchmark(sessions: Sequence[date], *, seed: int = 0) -> list[Candle]:
    """A Nifty 50 stand-in covering every session, oldest first."""
    count = len(sessions)
    if count == 0:
        return []
    rng = _rng(seed, BENCHMARK_SYMBOL)
    returns = BENCHMARK_DRIFT + BENCHMARK_SIGMA * rng.standard_normal(count)
    returns[0] = 0.0
    closes = BENCHMARK_LEVEL * np.exp(np.cumsum(returns))
    return _candles(sessions, closes, rng)


def _sessions_for(index: int, sessions: Sequence[date]) -> tuple[list[date], int | None]:
    """Session slice and setup offset for the ``index``-th universe member.

    Precedence is short-history, then stale, then engineered setup, then a plain
    walk — so the planted diagnostic symbols are never silently turned into
    setup candidates.
    """
    if index % SHORT_EVERY == SHORT_EVERY - 1:
        return list(sessions[-SHORT_HISTORY_BARS:]), None
    if index % STALE_EVERY == STALE_EVERY - 1:
        return list(sessions[:-STALE_GAP_SESSIONS]), None
    if index % SETUP_EVERY == 0:
        return list(sessions), SETUP_OFFSETS[(index // SETUP_EVERY) % len(SETUP_OFFSETS)]
    return list(sessions), None


def generate_universe(
    n_symbols: int,
    n_bars: int,
    *,
    seed: int = 0,
    end: date = DEFAULT_END,
) -> tuple[list[tuple[str, str, list[Candle]]], list[Candle], list[date]]:
    """Build a whole benchmark universe.

    Returns ``(items, benchmark_candles, sessions_newest_first)`` where ``items``
    is exactly the ``(instrument_key, symbol, candles)`` shape
    :func:`app.scans.engine.scan_universe` consumes, and the session window is
    the newest three completed sessions as chosen by the real
    :func:`app.scans.calendar.latest_completed_sessions`.
    """
    sessions = generate_sessions(n_bars, end)
    benchmark = generate_benchmark(sessions, seed=seed)

    items: list[tuple[str, str, list[Candle]]] = []
    for index in range(n_symbols):
        symbol = symbol_for(index)
        own_sessions, setup_at = _sessions_for(index, sessions)
        items.append(
            (
                instrument_key_for(symbol),
                symbol,
                generate_series(symbol, own_sessions, seed=seed, setup_at=setup_at),
            )
        )

    # A fixed "now" one day after the newest session, past the 16:00 IST
    # finalisation cut-off, so the window is stable and does not depend on when
    # the benchmark happens to be run.
    now_ist = datetime.combine(sessions[-1] + timedelta(days=1), time(16, 0), tzinfo=IST)
    window = latest_completed_sessions(sessions, now_ist=now_ist, count=3)
    return items, benchmark, list(window)
