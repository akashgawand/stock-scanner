"""Registration and scale control for the performance benchmarks.

Two things happen here and nowhere else.

**The ``perf`` marker is registered.** ``pyproject.toml`` runs pytest with
``--strict-markers``, which turns an unknown marker into a hard error rather than
a warning. Markers are normally declared in ``[tool.pytest.ini_options]``, but a
``pytest_configure`` hook in a package-level ``conftest.py`` registers one just as
effectively and keeps this deliverable self-contained — no shared config file has
to be edited to add a benchmark.

**Scale comes from the environment.** ``BENCH_SYMBOLS`` and ``BENCH_BARS`` size
the universe, and ``RUN_FULL_BENCHMARK=1`` unlocks the 500-symbol / six-year
tests and the 750k-row database test. The defaults are deliberately small so
``pytest`` stays fast for everyone who is not benchmarking.
"""

from __future__ import annotations

import os

import pytest
from tools.run_benchmark import DEFAULT_BARS, DEFAULT_SYMBOLS

#: Environment variables that control the benchmark.
FULL_BENCHMARK_ENV = "RUN_FULL_BENCHMARK"
SYMBOLS_ENV = "BENCH_SYMBOLS"
BARS_ENV = "BENCH_BARS"

#: The scale the product spec asks to be demonstrated: 500 symbols, six years.
FULL_SYMBOLS = 500
FULL_BARS = 1500


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "perf: performance benchmark; full scale needs RUN_FULL_BENCHMARK=1",
    )


def _positive_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from None
    if value < 1:
        raise ValueError(f"{name} must be >= 1, got {value}")
    return value


def full_benchmark_enabled() -> bool:
    """True when ``RUN_FULL_BENCHMARK`` is set to something truthy."""
    return os.environ.get(FULL_BENCHMARK_ENV, "").strip().lower() in {"1", "true", "yes", "on"}


def bench_symbols(default: int = DEFAULT_SYMBOLS) -> int:
    """Symbols to scan: ``BENCH_SYMBOLS`` if set, else the caller's default.

    The default-scale test passes 40 and the full-scale test passes 500, so one
    environment variable resizes whichever of them is running.
    """
    return _positive_int(SYMBOLS_ENV, default)


def bench_bars(default: int = DEFAULT_BARS) -> int:
    """Bars per symbol: ``BENCH_BARS`` if set, else the caller's default."""
    return _positive_int(BARS_ENV, default)
