# Performance — how fast the scanner is, measured

The product spec (§11) asks for "a benchmark test target for at least 500 symbols
with six years of daily candles" and for the observed runtime to be written down.
This document is that write-up.

Every number below was **measured on a real machine and copied out of the tool's
output**. Nothing here is extrapolated from a smaller run, and nothing here is an
estimate. Where something is an estimate rather than a measurement — the initial
Upstox backfill, which this benchmark deliberately does not touch — it is labelled
as such in [section 9](#9-what-to-expect-in-production).

---

## Contents

1. [What the benchmark measures](#1-what-the-benchmark-measures)
2. [How to run it](#2-how-to-run-it)
3. [The machine the numbers came from](#3-the-machine-the-numbers-came-from)
4. [Headline result: 500 symbols, six years](#4-headline-result-500-symbols-six-years)
5. [Does it scale linearly?](#5-does-it-scale-linearly)
6. [Memory](#6-memory)
7. [Where the time actually goes](#7-where-the-time-actually-goes)
8. [The database write path](#8-the-database-write-path)
9. [What to expect in production](#9-what-to-expect-in-production)
10. [The synthetic data, and why it matters](#10-the-synthetic-data-and-why-it-matters)
11. [Re-running and updating this document](#11-re-running-and-updating-this-document)

---

## 1. What the benchmark measures

Two separate things, because they have completely different costs and completely
different fixes if either one is too slow.

**The scan engine.** `app/scans/engine.py` turns candles into verdicts: it builds
five EMAs, three distance histograms, three sets of Bollinger Bands, and then
evaluates the newest three market sessions against the four purple-setup rules.
It is pure CPU — no network, no database, no threads. This is what
`scan_universe(...)` costs.

**The candle write path.** `CandleRepo.upsert_many(...)` in
`app/db/repositories.py` is what a data sync uses to store fetched candles, and
`CandleRepo.load_candles(...)` is what a scan uses to read them back. This is
measured against a **file-backed SQLite database in a temporary directory** — a
real file, not `:memory:`, so the journalling and `fsync` work of a real write is
included.

**What is deliberately *not* measured here:** anything involving Upstox. The
benchmark makes no HTTP request, needs no credentials, and never touches the
network. The initial six-year backfill is dominated by Upstox's rate limits, not
by this code — see [section 9](#9-what-to-expect-in-production).

### The vocabulary, defined once

| Term | Meaning |
| --- | --- |
| **Symbol** | One instrument (one NSE stock) with its own candle history. |
| **Bar** / **candle** | One completed daily OHLCV row. ~248 a year on NSE, so six years ≈ 1,480–1,500. |
| **Universe** | The set of symbols one scan covers. The spec target is 500. |
| **Window** | The latest three completed market sessions — the only candles a scan actually judges. |
| **Setup** | A candle that satisfied all four rules. A matched symbol carries at least one. |
| **Diagnostic code** | The machine-readable reason a symbol did *not* match (`NO_MATCH`, `INSUFFICIENT_HISTORY_EMA800`, …). |
| **RSS** | Resident set size — the RAM the process actually occupies, as the operating system sees it. |
| **p95** | The 95th percentile: 95% of symbols were faster than this. It exposes the slow tail that an average hides. |

---

## 2. How to run it

All commands run from `services/scanner`.

### The standalone tool (what you probably want)

```bash
python tools/run_benchmark.py                            # 40 symbols x 1500 bars
python tools/run_benchmark.py --symbols 500 --bars 1500  # the spec target
python tools/run_benchmark.py --symbols 500 --skip-db    # engine only, no database
python tools/run_benchmark.py --symbols 500 --json bench.json
```

`--json` writes the same numbers as a machine-readable file, which is what you
want if you are comparing two commits.

### As tests

```bash
pytest tests/perf -q                        # default scale, a few seconds
RUN_FULL_BENCHMARK=1 pytest tests/perf -q   # adds the 500-symbol + 750k-row runs
```

`pytest tests/perf -q` finishes in about **7–10 seconds** (roughly 6 seconds of
actual benchmarking, the rest interpreter and import startup) and runs as part of
the ordinary suite, so a change that makes the engine ten times slower fails CI
instead of being discovered in production. The full-scale tests are skipped
unless `RUN_FULL_BENCHMARK=1` is set; with it, the suite takes roughly **5–6
minutes**, most of which is the 731,840-row database write.

| Environment variable | Effect |
| --- | --- |
| `RUN_FULL_BENCHMARK=1` | Enables the 500-symbol scan, the scaling sweep and the 750k-row database test. |
| `BENCH_SYMBOLS=n` | Overrides the symbol count of whichever benchmark is running. |
| `BENCH_BARS=n` | Overrides the bars per symbol (1500 ≈ six years). |

The benchmarks also assert **correctness**, not just speed: every symbol must get
a verdict, every match must carry at least one setup candle, every non-match must
name a diagnostic code, and the universe must actually produce matches. A
benchmark where nothing matches would be timing the cheap half of the engine.

---

## 3. The machine the numbers came from

| | |
| --- | --- |
| Machine | HP Victus 16-e0xxx laptop |
| CPU | AMD Ryzen 5 5600H, 6 cores / 12 threads, 3.3 GHz base |
| RAM | 8 GB (7.3 GB visible to Windows) |
| Disk | WD SN730 512 GB NVMe SSD |
| OS | Windows 11 Home Single Language, build 26200 |
| Python | 3.13.7 (64-bit) |
| Libraries | NumPy 2.3.3, pandas 2.3.3, SQLAlchemy 2.0.43 |

Two caveats that a reader should hold on to:

* **The scan engine is single-threaded.** Eleven of the twelve hardware threads
  sit idle throughout. More cores would not help without changing the code.
* **This is a laptop.** A multi-minute run heats it up and the CPU clocks down, so
  expect **10–15% run-to-run variance**. Every table below therefore shows two
  independent runs rather than one flattering number.

---

## 4. Headline result: 500 symbols, six years

500 symbols × 1,500 daily bars. The generator gives a few symbols deliberately
short or stale history (see [section 10](#10-the-synthetic-data-and-why-it-matters)),
so the exact candle count is **731,840** rather than a round 750,000.

Run A is `tools/run_benchmark.py --symbols 500 --bars 1500`; run B is
`RUN_FULL_BENCHMARK=1 pytest tests/perf -q`. Same code, same data, different
processes.

| Measurement | Run A | Run B |
| --- | ---: | ---: |
| Candles scanned | 731,840 | 731,840 |
| **`scan_universe` wall clock** | **20.93 s** | **19.60 s** |
| Throughput | 23.9 symbols/s | 25.5 symbols/s |
| Per-symbol mean | 46.27 ms | 41.52 ms |
| Per-symbol median | 46.08 ms | 41.71 ms |
| Per-symbol p95 | 56.33 ms | 47.32 ms |
| Per-symbol max | 108.01 ms | 96.50 ms |
| Matched symbols | 70 | 70 |
| Setup candles found | 92 | 92 |

**A 500-symbol, six-year scan takes about 20 seconds of CPU on a laptop.**

The match and diagnostic breakdown was byte-identical in both runs, which is the
point of a deterministic generator:

| Outcome | Symbols | Share |
| --- | ---: | ---: |
| Matched (≥1 setup in the window) | 70 | 14.0% |
| `NO_MATCH` — evaluated, did not qualify | 394 | 78.8% |
| `INSUFFICIENT_HISTORY_EMA800` — under 800 bars | 20 | 4.0% |
| `NO_SESSION_IN_WINDOW` — stopped trading before the window | 16 | 3.2% |

### Why the per-symbol mean is higher than the wall clock implies

20.93 s over 500 symbols is 41.9 ms per symbol, yet the per-symbol mean says
46.27 ms. That is not a contradiction. The distribution is measured by calling
`scan_symbol` once per symbol, and `scan_symbol` re-prepares the Nifty 50 close
series on **every** call, whereas `scan_universe` prepares it **once** and then
loops. The gap (5–10%) is the price of that convenience, and it only exists in
the measurement harness — production code calls `scan_universe`.

### Default scale, for comparison

40 symbols × 1,500 bars (59,090 candles), the size that runs in the ordinary
test suite:

| Measurement | Value |
| --- | ---: |
| `scan_universe` wall clock | 1.25 – 1.57 s |
| Per-symbol mean | 34 – 42 ms |
| Matched symbols | 6 (9 setups) |
| Peak process RSS | ~148 MB |

---

## 5. Does it scale linearly?

`scan_universe` prepares the benchmark series once and then loops over symbols
with no shared state between them, so the cost *should* be O(symbols). Claiming
that is easy; the benchmark measures it. All four sizes below ran back-to-back in
one process (`test_scan_scales_linearly_with_symbol_count`):

| Symbols | Total | Per symbol |
| ---: | ---: | ---: |
| 50 | 1.84 s | 36.87 ms |
| 100 | 3.96 s | 39.61 ms |
| 250 | 9.85 s | 39.41 ms |
| 500 | 19.76 s | 39.53 ms |

Ten times the symbols costs **10.7 times** the time. Per-symbol cost is flat from
100 symbols upwards; the 50-symbol row is marginally cheaper because a smaller
working set stays warmer in cache. There is no hidden quadratic — no cross-symbol
sort, no all-pairs comparison, no repeated benchmark preparation.

The test asserts this permanently: per-symbol cost at 500 symbols must stay under
2× the cost at 50. An accidental quadratic would show 10× and fail loudly.

**Rule of thumb: ~40 ms per symbol per scan, times however many symbols you
have.** 1,000 symbols would be ~40 s; 5,000 would be ~3.5 minutes.

---

## 6. Memory

The scan service loads each symbol's **entire** history, never a truncated tail.
That is deliberate, and it is a correctness requirement rather than a nicety: the
EMA recurrence is seeded once from the first 800 bars and then propagates forward,
so starting it later produces different EMA 200 / EMA 800 values and therefore
different verdicts. The memory cost of that decision is worth quantifying, which
is what these figures do.

| Measurement | 500 symbols | 40 symbols |
| --- | ---: | ---: |
| Candle dataset, live Python objects (`tracemalloc`) | 146.0 MB | 12.1 MB |
| Transient working set, one symbol (`tracemalloc`) | 1.1 MB | 1.1 MB |
| **Peak process RSS (OS high-water mark)** | **573 MB** | **148 MB** |

Reading these three numbers together:

* **146 MB** is what 731,840 `Candle` objects cost — about **200 bytes per
  candle**. A candle is 6 numbers, so the raw data is ~48 bytes; the rest is
  Python object overhead (each `float` and each `date` is a separate heap object).
* **1.1 MB** is the indicator DataFrame for one symbol: ~30 columns × 1,500 rows
  of float64, plus the Bollinger intermediates. It is *transient* — it is freed
  when the next symbol starts, so it does not accumulate. This is why per-symbol
  memory does not grow with universe size.
* **573 MB** is the honest number to plan capacity against. It is larger than
  146 + 1.1 because it includes the interpreter, NumPy, pandas and SQLAlchemy
  (~100 MB before any work starts), the generated dataset, the per-symbol frames,
  and the accumulated `SymbolScanResult` payloads (every symbol keeps a full audit
  trail of its three window sessions).

**A 500-symbol scan needs roughly 600 MB of headroom.** A 1 GB container is
tight; 2 GB is comfortable. Scaling to 2,000 symbols would need ~2 GB for the
candles alone, and at that point streaming symbols in batches — rather than
loading the whole universe up front — becomes the change to make.

Note the measurement method: `tracemalloc` (standard library) attributes Python
and NumPy allocations precisely; the process peak comes from the OS itself
(`GetProcessMemoryInfo` on Windows, `getrusage` on POSIX) through `ctypes`. No
third-party profiler is used, because the project does not need a dependency to
print a number.

---

## 7. Where the time actually goes

Profiled with `cProfile` over a 20-symbol scan. The shares are **relative**:
`cProfile` inflates Python-level function calls (1.17 s profiled versus 0.65 s
real), so read the percentages as attribution, not as absolute time.

| Stage | Share of scan | What it does |
| --- | ---: | --- |
| `build_indicator_frame` | **94.9%** | Everything below — builds the full indicator DataFrame |
| ├ `ema_frame` | 19.6% | Five EMAs; `tradingview_ema`'s Python recurrence is 16.3% on its own |
| ├ `distance_frame` | 18.9% | Five `((close − ema) / ema) × 100` histograms |
| ├ `band_direction` | 18.6% | `"UPPER"` / `"LOWER"` / `None` per bar, per fast lane |
| ├ `_validated_candles` | 9.9% | Sort, duplicate check, and a positive-finite check on every price |
| ├ `bollinger_bands` | 5.5% | Rolling mean and population stdev over the distance histograms |
| └ `outside_band` | 2.4% | Two strict comparisons per bar |
| `_evaluate_session` | **2.2%** | The four purple-setup rules on the three window candles |
| `_align_benchmark` | 0.5% | Reindex Nifty onto the stock's trading dates |
| `_benchmark_close_series` | 0.2% | Prepared once per universe, not per symbol |

The single most useful thing to understand about this engine:

> **Roughly 95% of the work is computing indicators over 1,500 bars, and roughly
> 2% is judging the three candles anybody cares about.**

Six years of history is not a nice-to-have that could be trimmed for speed — it
*is* the cost. Reducing `BACKFILL_YEARS` would make scans faster and answers
wrong (see [OPERATIONS.md §4](OPERATIONS.md#4-the-initial-six-year-backfill)).

Three observations worth recording, none of which is a bug:

* **The EMA recurrence is the largest single hotspot** (16.3%) and is a deliberate
  Python loop — `pandas.ewm` seeds differently from Pine Script and would break
  TradingView parity ([PARITY.md](PARITY.md)). Correctness beats speed here.
* **`band_direction` costs about as much as the entire EMA recurrence** (18.6%).
  It allocates an object-dtype Series of `None` and assigns into it with two
  boolean masks, which is the slowest thing pandas can be asked to do. It is the
  clearest optimisation target if the scan ever needs to be faster.
* **Input validation is 10%** of the scan. Every price of every bar is checked for
  positive-finiteness on every scan. That is a deliberate trade — the engine
  refuses to compute on data it would have rejected — and 4 ms per symbol is a
  fair price for it.

**Garbage collection is not a factor.** Re-running the 500-symbol scan with
`gc.freeze()` (20.58 s) and with `gc.disable()` (20.29 s) against the normal
20.67 s changes the result by under 2%, so the 146 MB live object set is not
taxing the collector in any way that matters.

---

## 8. The database write path

Same 731,840 candles, written through the real `CandleRepo.upsert_many` into a
file-backed SQLite database, then read back through `load_candles`.

| Measurement | Run A | Run B |
| --- | ---: | ---: |
| Rows written | 731,840 | 731,840 |
| Write time | 154.23 s | 142.80 s |
| **Write throughput** | **4,745 rows/s** | **5,125 rows/s** |
| Rows read back | 731,840 | 731,840 |
| Read time | 12.23 s | 14.83 s |
| **Read throughput** | **59,829 rows/s** | **49,347 rows/s** |
| Database file on disk | 175.4 MB | 175.4 MB |

At default scale (4 symbols, 6,000 rows) the same path gives 5,166–6,525 rows/s
writing and 82,784–104,116 rows/s reading — the small run is slightly faster per
row because the B-tree is still tiny.

### Writing is ~12× slower than reading, and SQLite is not the reason

A `cProfile` run over the write path attributes about **76%** of the time to
SQLAlchemy *compiling the SQL statement* (`_compile_w_cache`, almost all of it in
`sql/crud.py:_extend_values_for_multiparams` and `_create_bind_param`), and only
about 12% to actually executing it against SQLite. The reason
is structural: `_upsert` builds an `INSERT … VALUES (…)` construct holding 1,000
rows — 12,000 bind parameters — and a multi-VALUES construct cannot be served
from SQLAlchemy's compiled-statement cache, so a fresh 12,000-parameter statement
is compiled for every chunk. The database itself is barely working.

This is a characteristic of the existing repository layer, not a defect: the
chunked multi-VALUES upsert is what makes `ON CONFLICT DO UPDATE` correct and
portable across PostgreSQL and SQLite, and correcting an overlapping re-fetch
instead of duplicating it is worth far more than write throughput. It is recorded
here so that nobody profiles a slow backfill and blames the disk.

Two things follow for anyone reading a backfill's progress:

* **Storing candles is not the bottleneck of a backfill.** 731,840 rows in ~2.5
  minutes is far quicker than fetching them from Upstox, which is rate-limited.
* **Production uses PostgreSQL, which is not measured here.** These numbers
  characterise the *code path*, and the compilation cost above is dialect-neutral,
  so PostgreSQL will land in the same order of magnitude — but that is reasoning,
  not a measurement. If it matters to you, point the benchmark at PostgreSQL and
  measure it.

---

## 9. What to expect in production

### A daily scan of 500 symbols

| Step | Cost | Basis |
| --- | --- | --- |
| Read 731,840 candles out of the database | ~15 s on SQLite | measured (section 8) |
| Run the scan engine | ~20 s | measured (section 4) |
| Write 500 result rows | well under a second | 500 rows at thousands of rows/s |
| **Total** | **under a minute** | |

So the daily scan is comfortably a "press the button and wait half a minute"
operation, not a batch job. Memory is the constraint worth watching, not time:
budget ~600 MB (section 6).

### The initial six-year backfill is a different animal entirely

The first sync for a symbol fetches six years of daily candles from Upstox. That
cost is **network- and rate-limit-bound**, and none of it is measured by this
benchmark — no request in this document went anywhere near Upstox.

What is known, and where it comes from:

* The V3 daily endpoint can return the configured six-year range in the default
  `CANDLE_CHUNK_DAYS` window (3650 days), so a first backfill is roughly **one
  historical request per symbol**. That is arithmetic from the configuration,
  not a measurement.
* `PROVIDER_MAX_CONCURRENCY` (default 6) caps how many symbols are fetched at
  once, and rate-limited responses are retried with exponential backoff.
* Finalized incremental daily syncs use OHLC V3 batches of up to 500 instruments;
  historical requests remain the fallback for first loads and multi-session gaps.
* [OPERATIONS.md §4](OPERATIONS.md#4-the-initial-six-year-backfill) gives rough
  wall-clock expectations and is explicit that those are **estimates, not
  measurements**.

**Do not mix these two numbers up.** The scan is ~20 seconds of CPU. The one-off
backfill that feeds it may take an hour of mostly waiting. Making the scanner
faster does nothing for the backfill, and no published Upstox timing figure
appears in this document because none was measured. Upstox's own published limits
change over time; the [Upstox API documentation](https://upstox.com/developer/api-documentation/)
is the only authority on them.

---

## 10. The synthetic data, and why it matters

`tests/perf/generator.py` builds the universe. It never touches the network and
never reads the clock, so the benchmark is reproducible anywhere.

**It is a geometric random walk**, not the sine waves used by the unit-test
fixtures in `tests/fixtures/builders.py`. Five hundred copies of a smooth
closed-form curve would give the CPU's branch predictor and caches an easy ride
that real NSE history never gives them, and the timings would flatter the engine.

**It is deterministic.** Every draw comes from `numpy.random.default_rng` seeded
from `(seed, crc32(symbol))`. `crc32` rather than `hash()`, because Python salts
string hashes per process. A symbol's series depends only on its own name, so a
40-symbol run is a strict prefix of a 500-symbol run. Both full-scale runs in
section 4 produced exactly 731,840 candles, 70 matches and 92 setups.

**It produces matches on purpose.** Every 4th symbol gets an extra downward jump
placed on one of the three window sessions, which pushes two fast lanes outside
their Bollinger Bands and — because the open is anchored to the previous close —
makes that candle bearish for free. Those symbols are *candidates*, not
guaranteed matches: they still have to clear the "close above EMA 200 and EMA
800" trend filter and the 248-bar alpha test using their own random walk. The
500-symbol universe contains 116 such candidates and **70 symbols matched** —
plus the occasional plain symbol whose ordinary random jump happened to land in
the window, which is exactly the messy behaviour real data has. A benchmark
where nothing matched would never build a `SetupCandle`, never sort setups and
never fill a matched payload — it would be timing the cheap half of the engine,
so the tests assert that the match count is non-zero.

**It exercises the failure paths too**, because those are cheaper and would
otherwise flatter the average: every 25th symbol has only 600 bars
(`INSUFFICIENT_HISTORY_EMA800`) and every 31st stops trading ten sessions before
the window (`NO_SESSION_IN_WINDOW`). Together they are 7.2% of the universe,
which is a realistic share of unusable instruments.

---

## 11. Re-running and updating this document

The numbers here describe one laptop. If you are evaluating a change, what
matters is the *ratio* between a before-run and an after-run on **your** machine,
measured back to back, not the absolute figures in this file.

```bash
cd services/scanner
git stash                                                        # baseline
python tools/run_benchmark.py --symbols 500 --skip-db --json before.json
git stash pop                                                    # your change
python tools/run_benchmark.py --symbols 500 --skip-db --json after.json
```

`--skip-db` is the right flag for engine work: it removes the ~2.5-minute
database write, and that write is dominated by SQLAlchemy statement compilation
that engine changes cannot affect anyway.

If you replace the table in section 4, replace the machine specification in
section 3 in the same commit. A timing without its machine is not a measurement.

### Related reading

| Document | Why you would open it |
| --- | --- |
| [OPERATIONS.md](OPERATIONS.md) | Running syncs and scans day to day, and the backfill's real-world cost. |
| [ARCHITECTURE.md](ARCHITECTURE.md) | What `scan_universe` is called by, and where the results end up. |
| [PARITY.md](PARITY.md) | Why the EMA is a hand-written Python loop instead of `pandas.ewm`. |
| [DATA_NOTES.md](DATA_NOTES.md) | Why six years of history is the minimum the strategy can work with. |
