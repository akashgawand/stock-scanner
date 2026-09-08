"""Run the scanner performance benchmark outside pytest.

This is the tool a developer actually runs when they want numbers::

    python tools/run_benchmark.py                          # 40 symbols, 1500 bars
    python tools/run_benchmark.py --symbols 500 --bars 1500  # the spec target
    python tools/run_benchmark.py --symbols 500 --skip-db     # engine only
    python tools/run_benchmark.py --symbols 500 --json bench.json

It also carries the measurement code that ``tests/perf/test_benchmark_scan.py``
imports, so the pytest benchmark and the CLI can never drift apart and report
different things.

What is measured, and why it takes several passes
-------------------------------------------------
1. **Generation** (instrumented with :mod:`tracemalloc`) — how long the synthetic
   universe takes to build and, more importantly, how many bytes 500 symbols of
   six-year history occupy once they are live Python objects. ``tracemalloc``
   roughly triples the cost of the code it watches, so it is switched off again
   before anything that is timed for real.
2. **Per-symbol pass** — :func:`app.scans.engine.scan_symbol` called once per
   symbol with a stopwatch around each call, which is the only way to get a
   distribution (mean / median / p95) rather than a single total. This pass is
   slightly pessimistic: ``scan_symbol`` re-prepares the benchmark close series
   on every call, which ``scan_universe`` does exactly once.
3. **Universe pass** — one :func:`app.scans.engine.scan_universe` call. This is
   the number that matters, because it is the call the scan service makes.
4. **One-symbol memory pass** — the allocation high-water mark of a single
   symbol's scan. ``scan_universe`` keeps the whole dataset resident and works
   through it one symbol at a time, so this transient working set is the part
   that does *not* grow with the universe.
5. **Peak RSS** — read from the operating system at the end (Win32
   ``GetProcessMemoryInfo`` / POSIX ``getrusage``), so it is the true
   whole-process high-water mark including NumPy buffers and the interpreter
   itself. No third-party dependency is involved.

The database benchmark is separate and optional (``--skip-db``): it writes the
generated candles through :meth:`app.db.repositories.CandleRepo.upsert_many` into
a **temporary file-backed SQLite database** — a file, not ``:memory:``, so the
journal and fsync work of a real write path is included — and then reads every
row back through ``load_candles``.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import shutil
import statistics
import sys
import tempfile
import time
import tracemalloc
import warnings
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

SERVICE_ROOT = Path(__file__).resolve().parent.parent
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))

from app.core.config import ScannerSettings  # noqa: E402
from app.scans.engine import scan_symbol, scan_universe  # noqa: E402
from app.scans.types import Candle, SymbolScanResult  # noqa: E402
from tests.perf.generator import generate_universe  # noqa: E402

__all__ = [
    "DEFAULT_BARS",
    "DEFAULT_SYMBOLS",
    "DbReport",
    "EngineReport",
    "Timing",
    "format_db_report",
    "format_engine_report",
    "machine_info",
    "main",
    "measure_db",
    "measure_engine",
    "peak_rss_bytes",
]

#: Default scale: small enough for the ordinary test suite, wide enough to catch
#: a regression. Six years of NSE dailies is ~1480-1500 bars.
DEFAULT_SYMBOLS = 40
DEFAULT_BARS = 1500

#: Rows handed to one ``upsert_many`` call in the database benchmark. The repo
#: chunks internally at 1000 rows per statement; this is the caller-side batch.
DB_BATCH_ROWS = 1500

_PROVIDER = "UPSTOX"


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #
def _percentile(values: Sequence[float], fraction: float) -> float:
    """Nearest-rank percentile — no interpolation, no SciPy, correct for n=1."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, math.ceil(fraction * len(ordered)))
    return ordered[min(rank, len(ordered)) - 1]


def peak_rss_bytes() -> int | None:
    """Whole-process peak resident set size, or ``None`` if unavailable.

    Windows exposes ``PeakWorkingSetSize`` through ``psapi``; POSIX exposes
    ``ru_maxrss`` (kilobytes on Linux, bytes on macOS). Both are reached through
    the standard library, because the project must not grow a dependency just to
    print a number.
    """
    if sys.platform == "win32":  # pragma: no cover - platform specific
        try:
            import ctypes
            from ctypes import wintypes

            class _Counters(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            psapi = ctypes.windll.psapi  # type: ignore[attr-defined]
            # Without explicit types ctypes assumes int, and the 64-bit process
            # handle is truncated on the way in, so the call quietly fails.
            kernel32.GetCurrentProcess.restype = wintypes.HANDLE
            psapi.GetProcessMemoryInfo.argtypes = [
                wintypes.HANDLE,
                ctypes.POINTER(_Counters),
                wintypes.DWORD,
            ]
            psapi.GetProcessMemoryInfo.restype = wintypes.BOOL

            counters = _Counters()
            counters.cb = ctypes.sizeof(_Counters)
            ok = psapi.GetProcessMemoryInfo(
                kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb
            )
            return int(counters.PeakWorkingSetSize) if ok else None
        except Exception:
            return None

    try:  # pragma: no cover - platform specific
        import resource

        maximum = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return int(maximum) if sys.platform == "darwin" else int(maximum) * 1024
    except Exception:
        return None


def machine_info() -> dict[str, Any]:
    """Everything about this box that belongs next to a timing number."""
    return {
        "platform": platform.platform(),
        "processor": platform.processor(),
        "python": platform.python_version(),
        "cpuCount": os.cpu_count(),
    }


def _mb(value: int | float | None) -> str:
    return "n/a" if value is None else f"{value / (1024 * 1024):.1f} MB"


# --------------------------------------------------------------------------- #
# reports
# --------------------------------------------------------------------------- #
@dataclass(frozen=True, slots=True)
class Timing:
    """Distribution of per-symbol scan times, in milliseconds."""

    count: int
    total_seconds: float
    mean_ms: float
    median_ms: float
    p95_ms: float
    max_ms: float

    @classmethod
    def from_samples(cls, samples: Sequence[float]) -> Timing:
        if not samples:
            return cls(0, 0.0, 0.0, 0.0, 0.0, 0.0)
        return cls(
            count=len(samples),
            total_seconds=sum(samples),
            mean_ms=statistics.fmean(samples) * 1000.0,
            median_ms=statistics.median(samples) * 1000.0,
            p95_ms=_percentile(samples, 0.95) * 1000.0,
            max_ms=max(samples) * 1000.0,
        )


@dataclass(frozen=True, slots=True)
class EngineReport:
    """Everything the engine benchmark measured for one universe."""

    symbols: int
    bars: int
    candles: int
    seed: int
    sessions: list[str]
    generation_seconds: float
    universe_seconds: float
    symbols_per_second: float
    per_symbol: Timing
    matched: int
    setups: int
    diagnostics: dict[str, int]
    dataset_bytes: int
    symbol_peak_bytes: int
    peak_rss_bytes: int | None

    def as_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["perSymbol"] = payload.pop("per_symbol")
        return payload


@dataclass(frozen=True, slots=True)
class DbReport:
    """Write and read throughput of the candle persistence path."""

    symbols: int
    rows_written: int
    write_seconds: float
    write_rows_per_second: float
    rows_read: int
    read_seconds: float
    read_rows_per_second: float
    database_bytes: int

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


# --------------------------------------------------------------------------- #
# engine benchmark
# --------------------------------------------------------------------------- #
def _summarise(results: Sequence[SymbolScanResult]) -> tuple[int, int, dict[str, int]]:
    matched = 0
    setups = 0
    diagnostics: dict[str, int] = {}
    for result in results:
        if result.matched:
            matched += 1
            setups += len(result.setups)
            continue
        code = result.diagnostic_code or "UNKNOWN"
        diagnostics[code] = diagnostics.get(code, 0) + 1
    return matched, setups, dict(sorted(diagnostics.items()))


def measure_engine(
    symbols: int = DEFAULT_SYMBOLS,
    bars: int = DEFAULT_BARS,
    *,
    seed: int = 0,
    settings: ScannerSettings | None = None,
    keep_universe: bool = False,
) -> tuple[EngineReport, list[tuple[str, str, list[Candle]]], list[Candle], list[date]]:
    """Generate a universe, scan it and report timings, matches and memory.

    With ``keep_universe`` the generated data is returned so a caller (the
    database benchmark, or a test asserting on results) can reuse it instead of
    paying to build it twice; otherwise the returned lists are empty.
    """
    scanner = settings or ScannerSettings()

    # --- phase 1: generation, instrumented ------------------------------- #
    tracemalloc.start()
    started = time.perf_counter()
    items, benchmark, sessions = generate_universe(symbols, bars, seed=seed)
    generation_seconds = time.perf_counter() - started
    dataset_bytes, _ = tracemalloc.get_traced_memory()
    tracemalloc.reset_peak()
    tracemalloc.stop()

    candles = sum(len(series) for _key, _symbol, series in items)

    # --- phase 2: per-symbol distribution -------------------------------- #
    samples: list[float] = []
    for instrument_key, symbol, series in items:
        at = time.perf_counter()
        scan_symbol(instrument_key, symbol, series, benchmark, sessions, scanner)
        samples.append(time.perf_counter() - at)

    # --- phase 3: the call the scan service actually makes ---------------- #
    started = time.perf_counter()
    results = scan_universe(items, benchmark, sessions, scanner)
    universe_seconds = time.perf_counter() - started

    # --- phase 4: transient working set of one symbol --------------------- #
    # scan_universe holds the whole dataset resident and processes one symbol at
    # a time, so total memory is roughly: interpreter + dataset + this figure.
    tracemalloc.start()
    if items:
        widest = max(items, key=lambda entry: len(entry[2]))
        scan_symbol(widest[0], widest[1], widest[2], benchmark, sessions, scanner)
    _current, symbol_peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    matched, setups, diagnostics = _summarise(results)
    report = EngineReport(
        symbols=len(items),
        bars=bars,
        candles=candles,
        seed=seed,
        sessions=[day.isoformat() for day in sessions],
        generation_seconds=generation_seconds,
        universe_seconds=universe_seconds,
        symbols_per_second=(len(items) / universe_seconds) if universe_seconds else 0.0,
        per_symbol=Timing.from_samples(samples),
        matched=matched,
        setups=setups,
        diagnostics=diagnostics,
        dataset_bytes=dataset_bytes,
        symbol_peak_bytes=symbol_peak,
        peak_rss_bytes=peak_rss_bytes(),
    )
    if keep_universe:
        return report, items, benchmark, sessions
    return report, [], [], []


def format_engine_report(report: EngineReport) -> str:
    """Human-readable block for the engine benchmark."""
    lines = [
        "Engine benchmark",
        "-" * 62,
        f"  symbols                 {report.symbols:,}",
        f"  bars per symbol         {report.bars:,}",
        f"  candles scanned         {report.candles:,}",
        f"  window sessions         {', '.join(report.sessions)}",
        f"  generation              {report.generation_seconds:8.2f} s (tracemalloc on)",
        f"  scan_universe           {report.universe_seconds:8.2f} s",
        f"  throughput              {report.symbols_per_second:8.1f} symbols/s",
        f"  per-symbol mean         {report.per_symbol.mean_ms:8.2f} ms",
        f"  per-symbol median       {report.per_symbol.median_ms:8.2f} ms",
        f"  per-symbol p95          {report.per_symbol.p95_ms:8.2f} ms",
        f"  per-symbol max          {report.per_symbol.max_ms:8.2f} ms",
        f"  candle dataset          {_mb(report.dataset_bytes):>11}  (traced allocations)",
        f"  per-symbol working set  {_mb(report.symbol_peak_bytes):>11}  (traced, one symbol)",
        f"  process peak RSS        {_mb(report.peak_rss_bytes):>11}  (OS high-water mark)",
        f"  matched                 {report.matched:,} symbols / {report.setups:,} setups",
        "  diagnostics",
    ]
    if report.diagnostics:
        width = max(len(code) for code in report.diagnostics)
        lines += [
            f"    {code.ljust(width)}  {count:,}" for code, count in report.diagnostics.items()
        ]
    else:
        lines.append("    (none - every symbol matched)")
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# database benchmark
# --------------------------------------------------------------------------- #
# Not frozen: the repository protocols (InstrumentRecordLike /
# NormalizedCandleLike) declare plain attributes, which a frozen dataclass does
# not structurally satisfy because its attributes are read-only.
@dataclass(slots=True)
class _Instrument:
    """Structural stand-in for ``data_providers.InstrumentRecord``."""

    provider: str
    instrument_key: str
    exchange: str
    segment: str
    symbol: str
    name: str
    instrument_type: str
    isin: str | None
    active: bool
    raw_metadata: dict[str, Any]


@dataclass(slots=True)
class _NormalizedCandle:
    """Structural stand-in for ``data_providers.NormalizedCandle``."""

    instrument_key: str
    symbol: str
    session_date: date
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    open_interest: float | None
    provider: str
    fetched_at: datetime


def _normalized(
    instrument_key: str, symbol: str, series: Sequence[Candle], fetched_at: datetime
) -> list[_NormalizedCandle]:
    return [
        _NormalizedCandle(
            instrument_key=instrument_key,
            symbol=symbol,
            session_date=candle.session_date,
            timestamp=datetime.combine(candle.session_date, datetime.min.time(), tzinfo=UTC)
            + timedelta(hours=10),
            open=candle.open,
            high=candle.high,
            low=candle.low,
            close=candle.close,
            volume=candle.volume,
            open_interest=None,
            provider=_PROVIDER,
            fetched_at=fetched_at,
        )
        for candle in series
    ]


def measure_db(items: Sequence[tuple[str, str, list[Candle]]]) -> DbReport:
    """Write every candle to a temp-file SQLite database, then read it back.

    A file-backed database is used on purpose: ``:memory:`` would skip the
    journal and fsync work that a real backfill pays for, and the point of this
    measurement is the write path, not SQLite's B-tree in a vacuum.
    """
    from app.db.base import Base
    from app.db.repositories import CandleRepo, InstrumentRepo
    from app.db.session import build_engine
    from sqlalchemy.exc import SAWarning
    from sqlalchemy.orm import Session

    directory = Path(tempfile.mkdtemp(prefix="purple-bench-"))
    database = directory / "benchmark.sqlite3"
    fetched_at = datetime.now(UTC)

    with warnings.catch_warnings():
        # SQLite has no native DECIMAL; SQLAlchemy warns once per Numeric column.
        warnings.filterwarnings(
            "ignore",
            message=r".*does \*not\* support Decimal objects natively.*",
            category=SAWarning,
        )
        engine = build_engine(f"sqlite+pysqlite:///{database.as_posix()}")
        try:
            Base.metadata.create_all(engine)
            with Session(engine) as session:
                # daily_candles.instrument_key is a foreign key, so the
                # instrument master has to exist before any candle does.
                InstrumentRepo(session).upsert_many(
                    [
                        _Instrument(
                            provider=_PROVIDER,
                            instrument_key=key,
                            exchange="NSE",
                            segment="NSE_EQ",
                            symbol=symbol,
                            name=f"{symbol} Limited",
                            instrument_type="EQ",
                            isin=None,
                            active=True,
                            raw_metadata={},
                        )
                        for key, symbol, _series in items
                    ]
                )
                session.commit()

                repo = CandleRepo(session)
                rows_written = 0
                started = time.perf_counter()
                for key, symbol, series in items:
                    rows = _normalized(key, symbol, series, fetched_at)
                    for start in range(0, len(rows), DB_BATCH_ROWS):
                        rows_written += repo.upsert_many(rows[start : start + DB_BATCH_ROWS])
                    session.commit()
                write_seconds = time.perf_counter() - started

                rows_read = 0
                started = time.perf_counter()
                for key, _symbol, _series in items:
                    rows_read += len(repo.load_candles(key))
                read_seconds = time.perf_counter() - started

            database_bytes = database.stat().st_size
        finally:
            engine.dispose()
            shutil.rmtree(directory, ignore_errors=True)

    return DbReport(
        symbols=len(items),
        rows_written=rows_written,
        write_seconds=write_seconds,
        write_rows_per_second=(rows_written / write_seconds) if write_seconds else 0.0,
        rows_read=rows_read,
        read_seconds=read_seconds,
        read_rows_per_second=(rows_read / read_seconds) if read_seconds else 0.0,
        database_bytes=database_bytes,
    )


def format_db_report(report: DbReport) -> str:
    """Human-readable block for the database benchmark."""
    return "\n".join(
        [
            "Database benchmark (file-backed SQLite)",
            "-" * 62,
            f"  symbols                 {report.symbols:,}",
            f"  rows written            {report.rows_written:,}",
            f"  write time              {report.write_seconds:8.2f} s",
            f"  write throughput        {report.write_rows_per_second:8,.0f} rows/s",
            f"  rows read back          {report.rows_read:,}",
            f"  read time               {report.read_seconds:8.2f} s",
            f"  read throughput         {report.read_rows_per_second:8,.0f} rows/s",
            f"  database file           {_mb(report.database_bytes):>11}",
        ]
    )


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Benchmark the purple-setup scan engine and candle write path.",
    )
    parser.add_argument(
        "--symbols", type=int, default=DEFAULT_SYMBOLS, help="Symbols to scan (default: 40)."
    )
    parser.add_argument(
        "--bars",
        type=int,
        default=DEFAULT_BARS,
        help="Daily bars per symbol (default: 1500, about six years).",
    )
    parser.add_argument("--json", type=Path, default=None, help="Also write results as JSON here.")
    parser.add_argument(
        "--skip-db", action="store_true", help="Only benchmark the engine, not the database."
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.symbols < 1 or args.bars < 1:
        _parser().error("--symbols and --bars must be >= 1")

    info = machine_info()
    print(f"{info['platform']} | {info['processor']} | python {info['python']}")
    print(f"universe: {args.symbols:,} symbols x {args.bars:,} bars\n")

    report, items, _benchmark, _sessions = measure_engine(
        args.symbols, args.bars, keep_universe=not args.skip_db
    )
    print(format_engine_report(report))

    payload: dict[str, Any] = {"machine": info, "engine": report.as_dict()}
    if not args.skip_db:
        db_report = measure_db(items)
        print()
        print(format_db_report(db_report))
        payload["database"] = db_report.as_dict()

    if args.json is not None:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")
        print(f"\nWrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
