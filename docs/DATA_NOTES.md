# Data notes and known limitations

Read this before you trust a number this tool prints.

The scanner's arithmetic is deterministic and tested. Its **inputs** are not
under its control. This page lists the ways real market data can be different
from what you assume, how each one distorts the output, and what to do about
it.

**Contents**

1. [The unverified question: adjusted or unadjusted?](#1-the-unverified-question-adjusted-or-unadjusted)
2. [Corporate actions](#2-corporate-actions)
3. [Never mix adjusted and unadjusted series](#3-never-mix-adjusted-and-unadjusted-series)
4. [Symbol changes and ISIN reconciliation](#4-symbol-changes-and-isin-reconciliation)
5. [Session dates, timezones and holidays](#5-session-dates-timezones-and-holidays)
6. [Data corrections and full syncs](#6-data-corrections-and-full-syncs)
7. [Survivorship and coverage](#7-survivorship-and-coverage)
8. [The TradingView spot-check procedure](#8-the-tradingview-spot-check-procedure)
9. [Summary of what is and is not verified](#9-summary-of-what-is-and-is-not-verified)

---

## 1. The unverified question: adjusted or unadjusted?

### The terms

- **Unadjusted** (also "raw") prices are the prices that actually printed on
  the exchange that day. If a stock split 1:10 overnight, yesterday's close is
  ₹2,000 and today's open is ₹200. The series contains a genuine 90% gap that
  no shareholder actually experienced.
- **Adjusted** (also "back-adjusted") prices have had every historical price
  before a corporate action rescaled so the series is continuous. After a 1:10
  split, the whole history before the split is divided by 10. The gap
  disappears. The prices shown for old dates are then **not** the prices that
  traded on those dates.

Neither is wrong. They answer different questions. But an indicator computed on
one is **not comparable** to the same indicator computed on the other.

### Why it matters to this scanner, specifically

Everything the scanner decides is built on **returns and distances from moving
averages**, and both are destroyed by an unadjusted split:

- A 1:10 split leaves EMA 10, EMA 20, EMA 50, EMA 200 and EMA 800 all still
  averaging pre-split prices while the close is post-split. `distance_N` goes
  to roughly −90% on every lane at once.
- Every lane blows through its lower Bollinger Band, so the 2-of-3 rule is
  trivially satisfied — for weeks, until the EMAs work through the gap.
- The 248-bar return becomes about −90%, so alpha becomes hugely negative and
  the symbol silently stops matching for a year.
- Because EMAs are **recursive**, one corrupted close contaminates every EMA
  value after it. The distortion does not end when the gap leaves the look-back
  window; it decays slowly.

In short: an unadjusted split first produces a burst of meaningless matches,
then a long period of meaningless non-matches.

### What we actually know

> **Whether the Upstox historical daily candle API returns adjusted or
> unadjusted prices has NOT been independently verified in this project.**
>
> No test in this repository proves it. No claim in this repository should be
> read as proving it. Before making any parity claim against TradingView — or
> before trusting a result across a corporate action — verify the current
> behaviour against the official Upstox API documentation
> (<https://upstox.com/developer/api-documentation/>) and confirm it empirically
> using the procedure in [section 8](#8-the-tradingview-spot-check-procedure).

Treat this as an open question, and re-check it: vendors change this behaviour,
sometimes without an announcement, and sometimes differently per endpoint.

### How to answer it yourself

Pick a stock with a **known, recent, large** split or bonus. Fetch its daily
candles through this app, and look at the two sessions either side of the
ex-date.

- Pre-ex-date close is roughly **N times** the post-ex-date open, with N the
  split ratio → **unadjusted**.
- Pre-ex-date close is roughly **continuous** with the post-ex-date open →
  **adjusted**.

Record the answer, the date you checked, and the symbol you used, in
`docs/PARITY.md`. Do not record it here as settled fact until it has been
checked.

---

## 2. Corporate actions

A **corporate action** is anything a company does that changes the share count
or the value attached to each share.

| Action | What happens to the price | Effect if the series is unadjusted |
| --- | --- | --- |
| **Stock split** (1:5, 1:10) | Price divided by the ratio overnight. | A −80% / −90% artificial gap. Every EMA lane, every band, and the 248-bar return are wrong for a long time. **The most damaging case.** |
| **Bonus issue** (1:1, 2:1) | Economically the same as a split. | Same as above. |
| **Rights issue** | A discounted new-share offer; the theoretical ex-rights price is below the cum-rights price. | A smaller but real artificial gap. |
| **Dividend** (especially special dividends) | The price drops by roughly the dividend on the ex-date. | Ordinary dividends are small noise; a large special dividend is a visible artificial drop. |
| **Merger / demerger / scheme of arrangement** | The instrument may be replaced, or value carved out into a new listing. | History before and after may not describe the same economic entity **at all** — an adjustment factor cannot fix this. |
| **Name / ticker change** | The price series is continuous; the identifier is not. | See [section 4](#4-symbol-changes-and-isin-reconciliation). |
| **Face-value change** | Similar to a split. | Artificial gap. |
| **Suspension / delisting** | Trading stops. | Gaps in the session index; likely `NO_SESSION_IN_WINDOW` or stale data. |

### What the scanner does about this

**Nothing.** There is no corporate-action table, no adjustment factor, and no
outlier filter. The scanner faithfully computes indicators on whatever candles
the provider gives it.

That is a deliberate choice — silently "fixing" prices would make the output
unreproducible and impossible to reconcile against a chart — but it means the
responsibility to notice is yours.

### Practical mitigation

- **Sanity-check any match with an extreme reading.** An `ema800Distance` of
  −85%, or a `stockReturn` near −90%, is far more likely to be a corporate
  action than a real move. Every setup carries these raw values precisely so
  you can spot that.
- **Check the stock's corporate-action history** for the last six years before
  believing a long-window number. NSE publishes them.
- **After a split or bonus in a stock you follow, re-run a full sync** for that
  symbol so any adjustment the provider has since applied is picked up. A
  provider that back-adjusts will rewrite history — and the scanner will only
  see the rewrite if it re-fetches it.
- **Prefer liquid, long-listed large-caps** while you are still building
  confidence in the pipeline.

---

## 3. Never mix adjusted and unadjusted series

The alpha rule subtracts two returns computed from two different instruments:

```
alpha = stockReturn − niftyReturn
```

If the stock series is adjusted and the Nifty series is not — or vice versa —
**that subtraction is meaningless**, and it will be meaningless silently. There
is no error, no warning, just a number that looks plausible.

This is a real risk, not a theoretical one, because the two series are
different *kinds* of instrument:

- the stock is an equity (`NSE_EQ|…`), which has corporate actions;
- the benchmark is an **index** (`NSE_INDEX|Nifty 50`), which does not. An
  index is recomputed by the exchange from its constituents, and constituent
  corporate actions are handled inside the index methodology.

So the two series can easily come from different code paths at the vendor, with
different adjustment policies.

**The rules:**

1. Both series must be on the **same adjustment basis**, or the comparison must
   be disclosed as approximate.
2. If you ever change the benchmark (`BENCHMARK_INSTRUMENT_KEY`), re-verify the
   basis of the new one.
3. If you introduce a second provider, **do not mix providers within one
   scan** — stock data from one and benchmark data from another is exactly the
   mismatch this section warns about.
4. If you knowingly run with a mismatch, say so wherever the results are
   shared. An undisclosed mismatch is the failure mode; a disclosed one is a
   caveat.

---

## 4. Symbol changes and ISIN reconciliation

### The identifiers

| Identifier | Example | Stable? |
| --- | --- | --- |
| **Ticker symbol** | `RELIANCE` | **No.** Companies rename; tickers get reused. |
| **ISIN** | `INE002A01018` | Mostly. Identifies the security, and survives a ticker rename. Changes on some restructurings. |
| **Upstox instrument key** | `NSE_EQ\|INE002A01018` | Provider-specific, but unambiguous within the provider. |

### Where it goes wrong

- **A rename between instrument refreshes.** Your watchlist entry says
  `OLDNAME`; the instrument master no longer has it. Best case it stops
  resolving (`INSTRUMENT_NOT_FOUND`) and you notice. Worst case the ticker has
  been reassigned to a *different* company, it resolves cleanly, and you are
  now scanning the wrong business without any error at all.
- **A merger.** The surviving entity's series may splice two histories
  together, so the 248-bar return spans two different companies.
- **An ISIN change** on a restructuring makes the same company look like a new
  instrument with no history — which shows up as
  `INSUFFICIENT_HISTORY_EMA800`.
- **Duplicate listings** — the same company under two instrument records, e.g.
  different series or share classes — can produce two rows for what you think
  of as one stock.

### What to do

1. **Store instruments by instrument key, not by ticker.** The database already
   keys `daily_candles` on `instrument_key`. Do the same in your own habits:
   `PUT /api/v1/watchlists/{id}/symbols` accepts an `instrumentKeys` array —
   use it for anything you care about.
2. **Refresh the instrument master weekly.** Renames and new listings only
   appear after a refresh.
3. **Reconcile by ISIN when something looks odd.** Search the instrument master
   for the ISIN rather than the ticker; if two candidates share an ISIN they
   are the same security.
4. **Re-check the `unresolved` list** every time you edit a watchlist. A symbol
   that stopped resolving is information, not noise.
5. **Treat a sudden history reset as a suspected identifier change**, not as a
   data-loss bug.

---

## 5. Session dates, timezones and holidays

- Every session date is derived in **`Asia/Kolkata` (IST)**, from the candle's
  timestamp. Deriving it in UTC or in the server's local zone shifts candles by
  a day near midnight, which silently misaligns the stock and benchmark series.
  A provider implementation that gets this wrong is a serious bug — see
  [docs/ARCHITECTURE.md](ARCHITECTURE.md#adding-a-provider).
- **The trading calendar is not hard-coded.** The set of valid sessions is
  whatever session dates **Nifty 50** has candles for. If the index did not
  trade, no stock traded. Weekends, exchange holidays and unplanned closures
  therefore drop out automatically, and no holiday table can drift out of date.
- **Special sessions** (Muhurat trading, exchange test sessions) appear as real
  sessions if the index has a candle for them. They are short, thin, and
  produce unusual candles. If one falls inside your three-session window,
  expect noise.
- **A session is "complete"** only after `MARKET_CLOSE_FINALIZATION_HHMM`
  (16:00 IST by default), safely after the 15:30 close. Scanning at 11:00 looks
  at the three sessions *before* today; scanning at 16:30 includes today.
- **A stock that did not trade** on one of the window's sessions does not get to
  reach further back for a fourth session. It is reported as
  `NO_SESSION_IN_WINDOW`. The window is the window.

---

## 6. Data corrections and full syncs

Exchanges and vendors **revise** recent candles: a bad print is cancelled, a
settlement price is corrected, a late trade is included.

An incremental sync requests only dates after the newest stored candle. This
lets overlapping watchlists reuse global candle history without duplicate API
calls. It does not automatically discover revisions to dates already stored.
Use a full sync when historical candles need to be corrected. Without that, a
corrected candle can keep its wrong value indefinitely and propagate into every
later EMA, distance, band and decision.

Limits you should know:

- **Corrections require a full sync.** A normal sync deliberately does not
  request dates already present.
- **Corrections are silent.** Nothing tells you a candle changed. If a scan
  result changes when the underlying data "should not have", a late correction
  is a likely explanation.
- **Upserts overwrite.** There is no history of previous values for a candle.

---

## 7. Survivorship and coverage

- **Only what you put in a watchlist is scanned.** There is no market-wide
  mode, so results reflect your universe and its biases — usually toward large,
  liquid, long-listed companies.
- **Delisted companies disappear** from the instrument master. Any analysis
  built only from currently-listed names has survivorship bias baked in.
- **Newly listed companies cannot match**, and will not for years, because
  EMA 800 needs more than 800 sessions. `INSUFFICIENT_HISTORY_EMA800` on a
  recent IPO is correct behaviour, not a bug.
- **Thinly traded stocks** produce wide, unstable Bollinger Bands on their
  distance lanes. A "setup" in an illiquid name may be one large trade.

---

## 8. The TradingView spot-check procedure

The scanner's maths is unit-tested against hand-computed values. That proves
the code implements the intended formulas. It does **not** prove the *inputs*
match what a chart shows. Only a manual comparison does that.

Do this after any change to the indicators or the provider, and whenever a
result surprises you.

### What you need

- A TradingView account (the free tier is sufficient).
- The Pine indicator that defines the strategy, applied to a chart.
- A scan result from this application containing at least one match.

### Step by step

1. **Pick one match.** Note its `symbol`, the setup `date`, and `close`.

2. **Open the same instrument on TradingView** — chart `NSE:<SYMBOL>`, interval
   **1 Day** (`1D`), regular trading hours.

3. **Check the raw candle first.** Compare `open`, `high`, `low` and `close`
   for that exact date against the chart.

   - If the OHLC does not match, **stop**. Nothing downstream can be right.
     Investigate the data source before looking at any indicator.
   - Small differences in the last decimal place are rounding and are fine.
   - A difference of a *factor* (10×, 5×, 2×) is a corporate action and means
     one side is adjusted and the other is not. Go back to
     [section 1](#1-the-unverified-question-adjusted-or-unadjusted).

4. **Compare the EMAs.** Add EMA 10, 20, 50, 200 and 800 to the chart. Read
   each value at the setup date and compare with what the scanner used. You can
   recompute the scanner's EMA from the reported distance:

   ```
   EMA_N = close / (1 + distance_N / 100)
   ```

   Expect agreement to several significant figures. A visible disagreement on
   EMA 800 specifically usually means **not enough history** — TradingView has
   loaded more bars than the scanner has stored. Scroll the chart far left to
   force TradingView to load full history before comparing.

5. **Compare the distance lanes.** For each of EMA 10 / 20 / 50, check the
   scanner's `distance` against `((close − EMA_N) / EMA_N) × 100` read off the
   chart.

   > The original Pine indicator normalises and soft-caps the histograms so
   > five lanes of very different amplitude can share one pane. Those are
   > **drawing-only** transforms. The scanner deliberately uses the raw,
   > unscaled percentages, so the *numbers* will differ from a normalised plot
   > even when both are correct. Compare against the raw formula, not against
   > the plotted height.

6. **Compare the Bollinger Bands.** For each fast lane, check `basis`,
   `upperBand` and `lowerBand` against a 20-period, 2.0-deviation band applied
   to that distance series.

   > TradingView's `ta.stdev` uses the **population** standard deviation
   > (divide by `length`). The scanner reproduces that. NumPy's and pandas'
   > defaults use the *sample* form (divide by `length − 1`), which widens
   > every band by `sqrt(20/19) ≈ 1.0263`. If your own recomputation is ~2.6%
   > wider than the scanner's, you used the wrong one.

7. **Verify the "outside" verdicts.** For each lane, confirm that `outside` and
   `direction` follow from the numbers, remembering both comparisons are
   **strict** — a value exactly on a band is inside — and that it is a per-bar
   state, not a crossover.

8. **Check the alpha window.** Take `comparisonAnchorDate` from the setup.
   Confirm it is 248 trading bars before the setup date **on the stock's own
   calendar**. Compute both returns by hand from the closes on the anchor and
   setup dates, and confirm `alpha = stockReturn − niftyReturn > 0`.

9. **Confirm the negative case too.** Take a symbol reported as `NO_MATCH` that
   you believed should have matched, and walk the same steps to find which
   condition failed. Verifying only the positives is how a false-negative bug
   survives.

### Recording the result

Write what you compared, on which symbol and date, what matched, what did not,
and what you concluded, into `docs/PARITY.md`. Include the date of the check —
a parity claim without a date is worthless, because both the vendor's data and
TradingView's can change.

**A spot check is a spot check.** One symbol on one date is evidence, not
proof. Repeat across several symbols, including one that has had a corporate
action, before treating parity as established.

---

## 9. Summary of what is and is not verified

| Claim | Status |
| --- | --- |
| The EMA reproduces Pine's `ta.ema` seeding rather than `pandas.ewm` | Implemented deliberately and unit-tested. See [ema.py](../services/scanner/app/indicators/ema.py). |
| Bollinger Bands use the population (`ddof=0`) standard deviation | Implemented deliberately and unit-tested. See [bollinger.py](../services/scanner/app/indicators/bollinger.py). |
| "Outside a band" is a strict, per-bar state, not a crossover | Implemented deliberately and unit-tested. |
| Distance lanes are raw unscaled percentages, with the Pine display-only normalisation omitted | Implemented deliberately. |
| **Upstox daily candles are adjusted / unadjusted** | **NOT VERIFIED.** See [section 1](#1-the-unverified-question-adjusted-or-unadjusted). |
| **Stock and benchmark series share one adjustment basis** | **NOT VERIFIED.** Follows from the above. |
| End-to-end agreement with a TradingView chart | Only as far as someone has run [section 8](#8-the-tradingview-spot-check-procedure) and recorded it in `docs/PARITY.md`. Check the date there. |
| Corporate actions are detected or compensated for | **Not implemented.** By design. |

If you extend this list, say who checked, when, and how. A claim nobody can
reproduce is worse than no claim.
