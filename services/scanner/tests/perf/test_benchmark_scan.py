"""Benchmark the scan engine and the candle write path.

Product spec §11 asks for "a benchmark test target for at least 500 symbols with
six years of daily candles". Six years of NSE dailies is about 1,500 bars, so the
full target is ~750,000 candles. That is far too slow for every ``pytest`` run,
so this module ships each benchmark twice:

* a **default-scale** version (40 symbols x 1500 bars) that runs in the ordinary
  suite in a few seconds and exists to catch a performance *regression* — if the
  engine suddenly gets ten times slower, this fails;
* a **full-scale** version (500 symbols x 1500 bars, and 750k database rows) that
  only runs with ``RUN_FULL_BENCHMARK=1``.

Run them like this::

    pytest tests/perf -q                         # default scale, a few seconds
    RUN_FULL_BENCHMARK=1 pytest tests/perf -q    # adds the 500-symbol target
    BENCH_SYMBOLS=120 BENCH_BARS=1500 pytest tests/perf -q -k default

A benchmark that measures the wrong path is worse than no benchmark, so every
test here also asserts *correctness* properties: every symbol gets a verdict,
every match carries at least one setup candle, every non-match carries a
diagnostic code, and the universe really does produce matches rather than
bailing out early on some data problem.

The measurement code itself lives in ``tools/run_benchmark.py`` — the same code
the standalone CLI runs — so the numbers printed here and the numbers a developer
gets from the CLI can never disagree.
"""

from __future__ import annotations

import pytest
from tools.run_benchmark import (
    EngineReport,
    format_db_report,
    format_engine_report,
    machine_info,
    measure_db,
    measure_engine,
)

from tests.perf.conftest import (
    FULL_BARS,
    FULL_BENCHMARK_ENV,
    FULL_SYMBOLS,
    bench_bars,
    bench_symbols,
    full_benchmark_enabled,
)
from tests.perf.generator import generate_universe

pytestmark = pytest.mark.perf

#: Symbols written by the *default-scale* database benchmark. SQLite plus
#: SQLAlchemy's per-statement compilation costs a few thousand rows a second, so
#: this is kept tiny on purpose; the real throughput number comes from the
#: full-scale run.
DEFAULT_DB_SYMBOLS = 4

#: Generous ceiling for one symbol's scan. The observed figure on the reference
#: laptop is 40-46 ms for 1500 bars; this is a "something is catastrophically
#: wrong" tripwire, not a target, so that a slow shared CI runner or a hot laptop
#: never makes the suite flaky.
MAX_MEAN_MS_PER_SYMBOL = 500.0

#: How much more a single symbol may cost at 500 symbols than at 50. Measured on
#: the reference machine: 1.07x (36.9 ms -> 39.5 ms), i.e. essentially flat. A
#: quadratic scan would show 10x here, so this leaves plenty of slack for noise.
MAX_SCALING_FACTOR = 2.0

#: Diagnostics the generator deliberately plants. Only checked when the universe
#: is large enough to contain them (see ``generator._sessions_for``).
_SHORT_HISTORY_INDEX = 25
_STALE_INDEX = 31

requires_full_benchmark = pytest.mark.skipif(
    not full_benchmark_enabled(),
    reason=f"set {FULL_BENCHMARK_ENV}=1 to run the full-scale benchmark",
)


def _emit(capsys: pytest.CaptureFixture[str], text: str) -> None:
    """Print past pytest's capture so a benchmark actually reports something."""
    with capsys.disabled():
        print(f"\n{text}\n")


def _assert_every_symbol_has_a_verdict(report: EngineReport) -> None:
    """The invariants that make the timing number meaningful."""
    assert report.symbols > 0
    assert report.candles > 0
    assert len(report.sessions) == 3, "the engine window is the latest three sessions"

    # Every symbol is accounted for exactly once: it either matched, or it
    # carries a diagnostic code explaining why not.
    assert report.matched + sum(report.diagnostics.values()) == report.symbols
    assert all(code for code in report.diagnostics), "a non-match must name its diagnostic"

    # A benchmark where nothing matches never builds a SetupCandle, never sorts
    # setups and never fills the matched payload - it would be measuring the
    # cheap half of the engine.
    assert report.matched > 0, "no symbol matched; the benchmark is exercising the wrong path"
    assert report.setups >= report.matched, "a matched symbol must carry at least one setup"


def _run_engine_benchmark(capsys: pytest.CaptureFixture[str], symbols: int, bars: int) -> None:
    report, _items, _benchmark, _sessions = measure_engine(symbols, bars)
    info = machine_info()
    _emit(
        capsys,
        f"{info['platform']} | {info['processor']} | python {info['python']}\n"
        f"{format_engine_report(report)}",
    )

    _assert_every_symbol_has_a_verdict(report)
    assert report.universe_seconds > 0.0
    assert report.symbols_per_second > 0.0
    assert report.per_symbol.count == symbols
    assert report.per_symbol.median_ms <= report.per_symbol.p95_ms <= report.per_symbol.max_ms
    assert report.per_symbol.mean_ms < MAX_MEAN_MS_PER_SYMBOL, (
        f"mean {report.per_symbol.mean_ms:.1f} ms/symbol exceeds the "
        f"{MAX_MEAN_MS_PER_SYMBOL:.0f} ms regression ceiling"
    )
    assert report.dataset_bytes > 0
    assert report.symbol_peak_bytes > 0

    if symbols > _SHORT_HISTORY_INDEX:
        assert "INSUFFICIENT_HISTORY_EMA800" in report.diagnostics
    if symbols > _STALE_INDEX:
        assert "NO_SESSION_IN_WINDOW" in report.diagnostics


def _run_db_benchmark(capsys: pytest.CaptureFixture[str], symbols: int, bars: int) -> None:
    items, _benchmark, _sessions = generate_universe(symbols, bars)
    expected_rows = sum(len(series) for _key, _symbol, series in items)

    report = measure_db(items)
    _emit(capsys, format_db_report(report))

    assert report.rows_written == expected_rows, "every generated candle must be written"
    assert report.rows_read == expected_rows, "and every written candle must read back"
    assert report.write_rows_per_second > 0.0
    assert report.read_rows_per_second > 0.0
    assert report.database_bytes > 0


# --------------------------------------------------------------------------- #
# engine
# --------------------------------------------------------------------------- #
def test_scan_benchmark_default_scale(capsys: pytest.CaptureFixture[str]) -> None:
    """40 symbols x six years: fast enough to live in the ordinary suite."""
    _run_engine_benchmark(capsys, bench_symbols(), bench_bars())


@requires_full_benchmark
def test_scan_benchmark_full_scale(capsys: pytest.CaptureFixture[str]) -> None:
    """The spec target: 500 symbols x ~1500 daily bars, about 750k candles."""
    _run_engine_benchmark(capsys, bench_symbols(FULL_SYMBOLS), bench_bars(FULL_BARS))


@requires_full_benchmark
def test_scan_scales_linearly_with_symbol_count(capsys: pytest.CaptureFixture[str]) -> None:
    """Time per symbol must not grow materially as the universe grows.

    ``scan_universe`` prepares the benchmark series once and then loops, with no
    cross-symbol state, so cost should be O(symbols). This asserts the claim
    instead of taking it on trust.

    Measured on the reference machine, per-symbol cost was 36.9 ms at 50 symbols
    and 39.5 ms at 500 — flat from 100 upwards, with the smallest universe
    slightly cheaper because its working set stays warmer in cache.

    The tolerance is still deliberately loose, because this is a laptop-grade
    measurement subject to thermal drift and CI noise. What must never happen is
    per-symbol cost tracking the universe size: an accidental quadratic would
    make 10x the symbols cost 10x per symbol, which ``MAX_SCALING_FACTOR``
    catches with room to spare. See docs/PERFORMANCE.md for the full table.
    """
    bars = bench_bars(FULL_BARS)
    rows: list[tuple[int, float, float]] = []
    for symbols in (50, 100, 250, 500):
        report, _items, _benchmark, _sessions = measure_engine(symbols, bars)
        rows.append((symbols, report.universe_seconds, report.universe_seconds / symbols * 1000.0))

    table = "\n".join(
        f"  {symbols:>4} symbols  {seconds:7.2f} s  {per_symbol:7.2f} ms/symbol"
        for symbols, seconds, per_symbol in rows
    )
    _emit(capsys, f"Scaling ({bars} bars per symbol)\n{'-' * 62}\n{table}")

    baseline = rows[0][2]
    largest = rows[-1][2]
    assert largest < baseline * MAX_SCALING_FACTOR, (
        f"per-symbol cost grew from {baseline:.2f} ms at {rows[0][0]} symbols to "
        f"{largest:.2f} ms at {rows[-1][0]} - scan_universe is not scaling linearly"
    )


# --------------------------------------------------------------------------- #
# persistence
# --------------------------------------------------------------------------- #
def test_candle_write_benchmark_default_scale(capsys: pytest.CaptureFixture[str]) -> None:
    """A few thousand rows through the real upsert path, against a real file."""
    _run_db_benchmark(capsys, DEFAULT_DB_SYMBOLS, bench_bars())


@requires_full_benchmark
def test_candle_write_benchmark_full_scale(capsys: pytest.CaptureFixture[str]) -> None:
    """The backfill-sized write: ~750,000 rows, then read every one of them back."""
    _run_db_benchmark(capsys, bench_symbols(FULL_SYMBOLS), bench_bars(FULL_BARS))
