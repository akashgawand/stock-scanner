"""Shared fixtures for the calculation-core tests.

The heavy lifting lives in :mod:`tests.fixtures.builders`; this module only wires
those deterministic builders up as pytest fixtures so the test bodies stay short
and readable.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date

import pytest
from app.core.config import ScannerSettings
from app.scans.types import Candle

from tests.fixtures import builders
from tests.fixtures.builders import (
    DEFAULT_BARS,
    benchmark_candles,
    read_candles_csv,
    stock_candles,
    trading_dates,
)


@pytest.fixture
def settings() -> ScannerSettings:
    """The authoritative strategy defaults (10/20/50/200/800, 20x2, 2 lanes, 248)."""
    return ScannerSettings()


@pytest.fixture
def dates() -> list[date]:
    """1100 weekday sessions ending 2025-06-30, oldest first."""
    return trading_dates(DEFAULT_BARS)


@pytest.fixture
def window(dates: list[date]) -> list[date]:
    """The latest three sessions of :func:`dates`, newest first."""
    return [dates[-1], dates[-2], dates[-3]]


@pytest.fixture
def nifty(dates: list[date]) -> list[Candle]:
    """A near-flat Nifty 50 stand-in covering every stock session."""
    return benchmark_candles(dates)


@pytest.fixture
def make_stock() -> Callable[..., list[Candle]]:
    """Parametric stock builder — see :func:`tests.fixtures.builders.stock_candles`."""
    return stock_candles


@pytest.fixture
def matching_stock(dates: list[date]) -> list[Candle]:
    """A stock whose newest session is a qualifying bearish purple setup."""
    return stock_candles(dates=dates, shocks={-1: builders.SHOCK_THREE_LANES}, bearish_at=(-1,))


@pytest.fixture
def fixture_stock() -> list[Candle]:
    """The committed ``purple_setup_stock.csv`` fixture."""
    return read_candles_csv(builders.FIXTURE_DIR / "purple_setup_stock.csv")


@pytest.fixture
def fixture_nifty() -> list[Candle]:
    """The committed ``nifty_benchmark.csv`` fixture."""
    return read_candles_csv(builders.FIXTURE_DIR / "nifty_benchmark.csv")


@pytest.fixture
def ema_reference_closes() -> list[float]:
    """Closes of the committed ``ema_reference.csv`` fixture."""
    candles = read_candles_csv(builders.FIXTURE_DIR / "ema_reference.csv")
    return [candle.close for candle in candles]


def closes_of(candles: Sequence[Candle]) -> list[float]:
    """Convenience accessor used by several tests."""
    return [candle.close for candle in candles]
