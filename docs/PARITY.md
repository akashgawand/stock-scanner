# TradingView parity — what is reproduced, what is decided, what is still unverified

**September 2026 review clarification:** the EMA implementation and its local
reference tests implement an SMA-seeded recurrence. Their agreement does not
certify the current TradingView runtime or the original indicator's output.
Keep the existing model until an export with matching prices, history start,
timeframe and Pine version establishes the required behavior. The formulas
below document that model, not a completed external parity validation.

This document records how the scanner's calculation core reproduces the original
Pine Script indicator, every place where a genuine judgement call had to be made,
and — importantly — what has **not** been verified yet.

> **Status: NOT validated against a live TradingView chart.** Everything below is
> validated against the *documented* Pine formulas and against independent
> reference implementations written inside the test suite. Nobody has yet put this
> scanner's numbers side by side with a real NSE chart on tradingview.com. The
> manual steps required to do that are listed at the end, and until someone works
> through them this document claims formula parity only.

---

## 1. What the scanner computes

Daily candles only, completed candles only. A candle qualifies as a **bearish
purple setup** when all four rules hold on the same bar:

| # | Rule | Test |
|---|------|------|
| 1 | `close < open` (a doji does **not** qualify) | `test_engine_lanes.py` |
| 2 | At least 2 of the 3 fast distance histograms sit **strictly** outside their own 20-bar / 2-sigma Bollinger Bands | `test_engine_lanes.py`, `test_bollinger.py` |
| 3 | `distance_200 > 0` **and** `distance_800 > 0` — the close is above both slow EMAs | `test_engine_lanes.py` |
| 4 | `alpha = stock_return − nifty_return > 0` over 248 stock bars | `test_engine_alpha.py` |

Only candles inside the supplied session window (the benchmark's latest three
completed sessions, newest first) are ever evaluated.

**Deliberately not implemented**, because they are not part of this strategy: any
breakout above the setup candle's high, any breakout-monitoring window, bullish
purple candles, order placement, stop-loss / target / position sizing, intraday
candles, and any requirement that the outside lanes agree on direction.

---

## 2. The Pine formulas being reproduced

### 2.1 `ta.ema`

TradingView documents the exponential moving average as:

```pinescript
pine_ema(src, length) =>
    alpha = 2 / (length + 1)
    sum = 0.0
    sum := na(sum[1]) ? ta.sma(src, length) : alpha * src + (1 - alpha) * sum[1]
    sum
```

Unrolled for a gap-free series, this is exactly what `app/indicators/ema.py`
implements:

```
alpha         = 2 / (length + 1)
ema[j]        = NaN                                       for j < length - 1
ema[length-1] = mean(values[0 : length])                  <- the seed bar
ema[j]        = alpha * values[j] + (1 - alpha) * ema[j-1] for j >= length
```

The `na(sum[1])` guard also gives Pine a **re-seeding** behaviour, which is
reproduced: whenever the previous EMA value is NaN — at the start of the series,
or after a NaN in the source has poisoned the recursion — the current bar is
seeded from the trailing `length`-bar SMA instead of from the recurrence.

### 2.2 `ta.sma` / `ta.stdev` (Bollinger Bands)

```
basis_N     = SMA(distance_N, 20)
deviation_N = population stdev(distance_N, 20)     # ddof = 0
upper_N     = basis_N + 2.0 * deviation_N
lower_N     = basis_N - 2.0 * deviation_N
```

Pine's `ta.stdev` divides the sum of squared deviations by `length`, not
`length - 1`. See §3.2.

### 2.3 Distance histograms

```
distance_N = ((close - EMA_N) / EMA_N) * 100
```

Real, unscaled percentages. The original Pine indicator additionally *normalised*
each lane and *soft-capped* the extremes so five histograms of very different
amplitudes could share one pane. Those are **drawing-only** transforms: they
change the picture, never the decision. They are deliberately absent from this
code, and `test_distance.py::test_distance_is_not_normalised_or_soft_capped`
locks that in — a 300 % gap reports `300.0`, uncapped.

---

## 3. Decisions

### 3.1 EMA seeding — `pandas.ewm` was rejected

`pandas.Series.ewm(span=n, adjust=False).mean()` applies the *same* smoothing
recurrence as Pine but seeds it differently:

| | seed | first emitted bar |
|---|---|---|
| Pine `ta.ema` | `SMA(values[0:length])` | bar `length - 1` |
| `pandas.ewm(adjust=False)` | `values[0]` | bar `0` |

The seeding error decays as `(1 - alpha)^n`. For the fast lanes (10, 20, 50) it
washes out within a few hundred bars, so on a 1100-bar history the two agree
bit-for-bit at the newest bar. For the **slow** lanes it does not: after 300 bars
EMA 800 still carries ≈47 % of its initial error (`exp(-300 · 2/801) ≈ 0.47`), and
rule 3 — "is the close above the EMA 800?" — is decided by exactly that number.
A wrong seed silently flips symbols in and out of the result set.

Tests:

* `test_ema_parity.py::test_golden_length_three_is_exact` — hand-computed, exact:
  seed `mean(10,11,12) = 11.0`, then `12.0`, then `13.0` (length 3 gives
  `alpha = 0.5`, so every step is exactly representable in float64).
* `test_ema_parity.py::test_matches_independent_naive_reference` — agreement with
  a plain-Python reference loop transcribed from the Pine docs, for lengths
  10 / 20 / 50 / 200 / 800 over the committed 1100-bar fixture. The reference
  shares no code with the implementation.
* `test_ema_parity.py::test_pandas_ewm_disagrees_around_the_seed` — proves the two
  differ at and just after the seed bar, for every length.
* `test_ema_parity.py::test_pandas_ewm_error_survives_to_the_newest_bar_on_slow_lanes`
  — proves the difference is still present at bar 1100 for EMA 200 and EMA 800.

The recurrence is sequential, so it is written as an explicit loop over a
contiguous float64 array. That is the only loop in the calculation core.

### 3.2 Population (`ddof=0`), not sample, standard deviation

Pine's `ta.stdev` is the biased estimator: it divides by `length`. NumPy's and
pandas' defaults (`Series.std()`) divide by `length - 1`. Using the sample
estimator would widen every band by `sqrt(20/19) ≈ 1.0263` and silently suppress
marginal setups.

`test_bollinger.py::test_deviation_is_population_ddof_zero` uses the textbook
series `[2, 4, 4, 4, 5, 5, 7, 9]`: mean 5, sum of squared deviations 32, so
population sd is exactly `sqrt(32/8) = 2.0` while sample sd is
`sqrt(32/7) = 2.13809…`. The test asserts the former, asserts the value is *not*
the latter, and asserts that `pandas.Series.std()` returns the wrong one.

**Known, accepted difference.** TradingView's documented `pine_stdev` includes a
`isZero(...)` epsilon guard that rounds near-zero deviations to zero before
squaring. This implementation does not reproduce that guard — it affects only
values within floating-point noise of the mean and cannot change a `>`/`<`
comparison against a band by any material amount. It is recorded here rather than
hidden.

The rolling mean and stdev are computed **two-pass over explicit windows**
(`numpy.lib.stride_tricks.sliding_window_view`), not through an online/streaming
accumulator. That is the same arithmetic Pine's documented loop performs, and it
makes hand-computed expectations match to full float64 precision.

### 3.3 "Outside" is a state, not a crossover — and the inequality is strict

```
outside_N = distance_N > upper_N  OR  distance_N < lower_N
```

* **State, not event.** The rule is evaluated independently on every bar. It does
  not ask what the previous bar did, so a histogram that stays outside for five
  sessions is outside on all five. Crossover / crossunder logic is never used.
  `test_bollinger.py::test_outside_is_a_state_not_a_crossover` walks three
  consecutive outside bars.
* **Strict.** A value sitting exactly on a band is *inside*. This has a neat
  closed-form witness: one outlier `D` among `n-1` zeros puts the upper band at
  `D · (1 + 2·sqrt(n-1)) / n`, which for `n = 5` is exactly `D`. The outlier is
  therefore exactly on its own band and must not count
  (`test_single_outlier_lands_exactly_on_the_band_for_period_five`). At `n = 6`
  the band drops to `0.912·D` and the same outlier *is* outside
  (`test_strictly_beyond_the_band_is_outside`).
* Bands need 20 valid observations; before that they are NaN, and a NaN band makes
  both comparisons `False`.

### 3.4 Mixed lane directions are allowed — and are, in practice, unreachable

The strategy explicitly permits upper, lower and **mixed** combinations: nothing
in the engine compares one lane's direction with another's, and
`LaneMix.MIXED` is derived and reported correctly
(`test_engine_lanes.py::test_lane_mix_upper_lower_and_mixed`,
`test_setup_candle_reports_mixed_lane_mix`).

Empirically, however, a mixed result **cannot be produced from a real daily close
series**, and this was checked hard before concluding it:

* 20 000 randomised two-sinusoid price paths — zero mixed bars.
* ~2 900 bars of a deterministic random walk, five seeds, three volatilities —
  every outside bar was co-directional (`LLL`, `UUU`, `.UU`, `L..`, …); not one
  mixed pattern occurred.
* A hill-climbing search over 55 freely-chosen closes, optimising directly for
  "lane 10 below its lower band **and** lane 50 above its upper band", converged
  to −0.59 and never crossed zero, in both orientations.

There is a first-order argument for why. Writing `b_N` for the recent mean of
`distance_N` and `s_N ≥ 0` for its deviation, and using
`EMA_10 / EMA_50 ≈ (1 + b_50) / (1 + b_10)`, the condition "price low enough for
lane 10 to break its lower band **and** high enough for lane 50 to break its
upper band" reduces to

```
-2·s_10·(1 + b_50)  >  2·s_50·(1 + b_10)
```

which is impossible for non-negative deviations. The mirror orientation reduces
the same way. Second-order terms (the `alpha` feedback of the current bar into its
own EMA) leave a little slack, which is why this is stated as *empirically
unreachable* rather than *proven impossible*.

**Consequence for the code:** the mixed branch is kept, because the strategy says
mixed qualifies and the engine must not silently add a directional-agreement
requirement. It is tested at the level where the rule lives (`LaneValues` →
`LaneMix`) rather than through a price fixture, because no price fixture exists.

### 3.5 Rule 3 — close above both slow EMAs (deliberate tightening)

The original specification for the slow lanes was an *availability* check:
`distance_200` and `distance_800` present and `!= 0`. **This has been deliberately
tightened to a trend filter:**

```
slow_ready =
    distance_200 is not null AND distance_800 is not null
    AND distance_200 > 0
    AND distance_800 > 0
```

Semantically: the close must sit **above** both the EMA 200 and the EMA 800. A
negative distance (close below a slow EMA) now disqualifies the setup, where
previously it qualified. Zero still disqualifies — the inequality is **strict**,
consistent with rule 2's band comparisons and rule 4's `alpha > 0`.

The two failure modes are reported **separately**, and conflating them would be a
bug:

| situation | diagnostic |
|---|---|
| the slow distance cannot be computed at all (not enough history) | `INSUFFICIENT_HISTORY_EMA800` |
| the distances exist and simply fail `> 0` | ordinary rule failure → `NO_MATCH` |

The per-session payload always records `ema200Distance`, `ema800Distance`,
`slowAvailable` and `slowReady`, so a reviewer can see which of the two happened.

Tests: `test_engine_lanes.py` covers close above both (qualifies), below EMA 200
only, below EMA 800 only (a long decline that has recently reversed — the only
price shape where that occurs), below both, and exactly `0.0` (a perfectly flat
price, where EMA 800 equals the close to the bit).

### 3.6 Nifty alignment

The **stock's** daily trading-date index is the anchor calendar. The benchmark is
sorted and de-duplicated *first*, then reindexed onto the stock's dates with
forward-fill:

```python
nifty.reindex(stock_dates, method="ffill")
```

Consequences, each of them a decision:

* Both series always start and end on **exactly the same calendar dates**; they can
  never drift apart. (`test_stock_and_nifty_use_the_same_start_and_end_dates`)
* Forward-fill only, **never back-fill**. A stock date before the benchmark's
  history stays NaN, because back-filling would invent a price that never existed.
  (`test_nifty_is_never_back_filled_so_an_early_anchor_fails`)
* A missing or unusable benchmark close at either the anchor date or the setup
  date rejects the comparison with `MISSING_BENCHMARK_ALIGNMENT`. No value is
  manufactured.
* The comparison window is counted in **stock trading bars** (`i - 248`), not
  calendar days. A suspended stock's anchor therefore lands further back in the
  calendar but is still exactly 248 of its own bars.
  (`test_a_suspended_stock_anchors_on_bars_not_calendar_days`)
* **Asymmetric strictness, on purpose.** The scanned symbol *rejects* duplicate
  session dates (a data-pipeline bug worth surfacing). The shared benchmark
  *cleans* them — de-duplicating, and dropping non-finite/non-positive closes so
  the forward-fill carries the last genuinely valid close. One bad index row must
  not fail every symbol in the scan.

### 3.7 Sessions are trading days, never calendar days

The window comes from the benchmark's own session dates: if Nifty 50 did not
trade, nobody traded, so weekends, exchange holidays and unplanned closures drop
out without this code carrying a holiday table. A session counts as *complete*
only once `now_ist >= session_date @ finalization` (default 16:00 IST, a margin
after the 15:30 close), so an 11:00 scan sees the three sessions *before* today
and a 16:30 scan includes today. All comparisons happen in `Asia/Kolkata`; a naive
`now` is read as IST, an aware `now` is converted. (`test_calendar.py`)

### 3.8 Other correctness decisions

* Candles are sorted ascending before any calculation.
* Duplicate session dates are **rejected explicitly** (`DUPLICATE_CANDLES`), never
  silently de-duplicated.
* Non-finite or non-positive OHLC values are rejected (`INVALID_CANDLE_DATA`).
  Zero volume is fine; negative volume is not.
* Everything stays float64 end to end. **The engine never rounds** — rounding is a
  presentation concern for the API/UI. Payload floats that cannot be computed are
  emitted as `null`, never NaN, so the audit trail is JSON-serialisable.
* Symbols are computed completely independently, so EMAs and rolling windows can
  never bleed across instruments. (`test_symbols_never_share_indicator_state`)
* No look-ahead: appending future candles cannot change an earlier session's
  verdict. (`test_appending_future_candles_cannot_change_an_earlier_verdict`)

---

## 4. Diagnostic codes

Evaluated in this order; the most specific applicable one wins.

| Code | Meaning |
|---|---|
| `NO_DATA` | no candles at all |
| `DUPLICATE_CANDLES` | two rows for one session date |
| `INVALID_CANDLE_DATA` | non-finite, zero or negative prices |
| `INSUFFICIENT_HISTORY_EMA800` | fewer than 800 valid closes, or no slow distance computable on any window session |
| `INSUFFICIENT_HISTORY_BANDS` | fewer than 20 valid distance observations on a fast lane |
| `NO_SESSION_IN_WINDOW` | the stock has no candle on any window session |
| `INSUFFICIENT_HISTORY_COMPARISON` | `i - comparison_bars < 0` |
| `MISSING_BENCHMARK_ALIGNMENT` | no usable aligned Nifty close at the anchor or setup date |
| `NO_MATCH` | everything computed cleanly, no session qualified |

`test_engine_diagnostics.py::test_every_scan_diagnostic_code_is_reachable`
produces all nine in one test and asserts the set is exactly this list, so a new
code cannot be added without a scenario that reaches it.

**Two orderings were ambiguous in the specification and were resolved as
follows.** Both are visible in the payload either way.

1. *EMA 800 vs. empty window.* The specification ranks
   `INSUFFICIENT_HISTORY_EMA800` above `NO_SESSION_IN_WINDOW`, but one of its two
   triggers ("EMA 800 is NaN on every session in the window") needs a non-empty
   window to mean anything. Resolution: the bar-count trigger (fewer than 800
   rows) is checked *before* the window, matching the stated priority; the
   NaN-on-every-window-session refinement is checked *after*, since it is
   undefined on an empty window.
2. *Data-availability vs. merit, across sessions.* If any window session could not
   be fully evaluated (no comparison history, or no aligned benchmark close), the
   symbol reports that code rather than `NO_MATCH` — even when another session was
   evaluated and rejected on the merits. Rationale: for an unevaluable session the
   engine genuinely does not know whether it would have matched, and claiming
   `NO_MATCH` would overstate what was checked. The per-session `reason` still
   reports the first failing rule in strategy order, so the audit trail reads
   naturally.

---

## 5. Fixtures — which one proves what

Committed under `services/scanner/tests/fixtures/`, described by `manifest.json`.
Every fixture is a closed-form function of the bar index — no RNG, no clock — and
`test_fixture_files.py` re-runs the builders and asserts the committed CSVs still
match, so a builder cannot drift away from the data this document describes.

| Fixture | Proves |
|---|---|
| `ema_reference.csv` (60 bars) | seed bar equals `SMA(first length bars)`; NaN warm-up; `pandas.ewm` disagreement |
| `purple_setup_stock.csv` (1100 bars) | EMA 10/20/50/200/800 agree with the independent naive loop; a single bearish shock drives all three fast lanes outside; the close stays above both slow EMAs; alpha over 248 bars is positive; the newest session is returned as a match |
| `nifty_benchmark.csv` (1100 bars) | benchmark alignment onto the stock calendar; a near-flat index isolates stock outperformance |

Parametric builders in `tests/fixtures/builders.py` cover the rest: calibrated
shock factors for 0 / 1 / 2 / 3 outside lanes, a deeper shock that pushes the close
below EMA 200 and below both slow EMAs, a decline-then-reversal path that puts the
close above EMA 200 but below EMA 800, IPO-length and suspended-stock histories,
and benchmark gaps.

---

## 6. Running the parity tests

```bash
cd services/scanner
../../.venv/Scripts/python.exe -m pytest tests/unit -q
../../.venv/Scripts/python.exe -m ruff check app/indicators app/scans tests/unit
../../.venv/Scripts/python.exe -m ruff format --check app/indicators app/scans tests/unit
```

Just the EMA parity checks:

```bash
cd services/scanner
../../.venv/Scripts/python.exe -m pytest tests/unit/test_ema_parity.py -q
```

---

## 7. Manual TradingView chart comparison — STILL TO BE DONE BY A HUMAN

None of the steps below have been performed. Formula parity against the Pine
documentation is not the same thing as agreement with a live chart: real data
brings adjustments, splits, holidays and vendor differences that no synthetic
fixture can reproduce. Until someone works through this list, do not describe the
scanner as "TradingView-verified".

Pick **three** NSE symbols with different profiles — one large-cap with a decade of
history, one mid-cap, one that listed within the last two years — and for each:

1. **Line up the data source.** Open the symbol on TradingView (NSE feed) on the
   **daily** timeframe, and pull the same symbol's daily candles through this
   app's provider. Confirm the last 10 sessions have identical OHLC. If they do
   not, stop — every later comparison is meaningless until the feeds agree.
   Check specifically for corporate actions: TradingView's default chart is
   adjusted, and an unadjusted feed will diverge across any split or bonus.
2. **EMA values.** Add EMA 10, 20, 50, 200 and 800 to the chart. Read each value
   off the TradingView data window for the latest three sessions, and compare with
   `build_indicator_frame(...)["ema_10"]` etc. Expect agreement to at least 4
   decimal places. A mismatch that *grows* with EMA length points at the seed;
   a constant offset points at the data feed.
3. **EMA 800 specifically.** This is the one most likely to disagree, because it
   needs ~800 clean bars before the newest one and is the slowest to forget its
   seed. Verify the symbol has enough TradingView history that its EMA 800 is not
   itself still warming up.
4. **Distance histograms.** For each fast lane compute
   `((close - EMA_N) / EMA_N) * 100` by hand from the chart's own numbers and
   compare with `distance_N`. Confirm the scanner's value is a *plain* percentage
   — if the original indicator is on the chart, its plotted histogram will differ
   because of lane normalisation and soft-capping; that difference is expected and
   correct.
5. **Bollinger Bands on the histograms.** Apply a 20-period, 2-standard-deviation
   Bollinger Band to each distance histogram in TradingView and compare basis,
   upper and lower with the scanner's. Confirm TradingView's band matches the
   `ddof=0` value, not `ddof=1`.
6. **Outside state.** Find a session where a histogram sits very close to a band
   and confirm both the chart and the scanner agree on inside vs outside. A bar
   that touches the band must read as *inside* in both.
7. **The 248-bar comparison.** On the chart, count back 248 **daily bars** (not
   248 calendar days) from a setup candle, note that date and close, and note the
   Nifty 50 close on the same two dates. Compute both returns and the alpha by
   hand and compare with `SetupCandle.stock_return` / `.nifty_return` / `.alpha`.
   Pay attention to any session where the stock traded and the index did not, or
   vice versa.
8. **Rule 3 on a real chart.** Find a session where the close is just below the
   EMA 200 or the EMA 800 and confirm the scanner rejects it. This rule is a
   deliberate tightening (§3.5) and is the most likely place for the scanner to
   disagree with someone's memory of the original indicator.
9. **End-to-end.** Pick a session the scanner reports as a match, open that chart,
   and confirm by eye: red candle, at least two histograms outside their bands,
   close above both slow EMAs, and the stock visibly ahead of Nifty over the past
   year.
10. **Record the results** — symbol, date, each value from both sides, and the
    delta — back into this document, and change the status banner at the top only
    once that table exists.
