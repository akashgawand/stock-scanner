# Operating the scanner

How to go from an empty database to a scan you can read, and how to keep it
running day to day.

**Contents**

1. [Your first scan, start to finish](#1-your-first-scan-start-to-finish)
2. [Watchlists](#2-watchlists)
3. [Resolving ambiguous symbols](#3-resolving-ambiguous-symbols)
4. [The initial six-year backfill](#4-the-initial-six-year-backfill)
5. [Incremental syncs](#5-incremental-syncs)
6. [Running a scan](#6-running-a-scan)
7. [Reading the results](#7-reading-the-results)
8. [Reading the diagnostics](#8-reading-the-diagnostics)
9. [Scheduled scans](#9-scheduled-scans)
10. [Backup and recovery](#10-backup-and-recovery)
11. [Day-to-day checklist](#11-day-to-day-checklist)

---

## 1. Your first scan, start to finish

Assumes [docs/SETUP.md](SETUP.md) is done and both servers are running.

| # | Step | Where in the UI | Roughly how long |
| --- | --- | --- | --- |
| 1 | Connect Upstox | Dashboard (`/`) → **Connect Upstox** | seconds |
| 2 | Refresh the instrument master | Dashboard → refresh instruments | tens of seconds |
| 3 | Create a watchlist and add symbols | **Watchlists** (`/watchlists`) | minutes, by hand |
| 4 | Run the **initial full backfill** (six years) | Dashboard → sync, full | see [section 4](#4-the-initial-six-year-backfill) |
| 5 | Run the scan | Dashboard → scan | seconds to a couple of minutes |

Steps 1, 2 and 4 need a valid Upstox token. Step 4 is the slow one and you only
do it once per symbol.

The UI's pages are:

| Page | Path | For |
| --- | --- | --- |
| Dashboard | `/` | Connection state, sync, and running a scan. |
| Watchlists | `/watchlists` | Building and editing your universe. |
| Results | `/scans` | Scan history and matches. |
| Diagnostics | `/diagnostics` | Why symbols did not match. |
| CSV fallback | `/csv` | Scanning candles from a file, with no Upstox token. |
| Schedule | `/settings` | The optional daily scheduled scan. |

---

## 2. Watchlists

A **watchlist** is a named set of instruments. A scan runs over one watchlist.

There is no "scan the whole market" mode, and that is deliberate: a scan of
every NSE equity would need six years of history for thousands of symbols,
would take hours, and would trip Upstox's rate limits. You choose your universe.
The default cap is `MAX_SYMBOLS_PER_WATCHLIST` = **5000**.

### Preset universes

The preset picker is sourced from `GET /api/v1/watchlists/presets`. It contains
the official Nifty broad-market and stock-only sectoral indices, plus derived
industry groups such as **Industry: Textiles (Nifty Total Market)**. Official
index presets reproduce the published constituent file exactly and do not
apply a price filter.

| Preset | Watchlist | What it contains |
| --- | --- | --- |
| `nifty100` | Nifty 100 | Exact official index membership. |
| `nifty200` | Nifty 200 | Exact official index membership. |
| `nifty500` | Nifty 500 | Exact official index membership. |
| `nse2000` | NSE 2000 | Screened, price-qualified main-board company shares. |
| `nifty-metal` | Nifty Metal | Exact official sector-index membership. |
| `industry-textiles` | Industry: Textiles (Nifty Total Market) | Filtered industry members derived from Nifty Total Market. |

```
POST /api/v1/watchlists/presets/nse2000
```

`NSE 2000` is a custom universe, not an official Nifty index. It contains
exactly 2,000 active NSE main-board `EQ` company shares with `INE` ISINs that
traded on the latest completed session and closed at or above ₹10. Nifty Total
Market members and eligible listings from the prior 365 days are retained
first; remaining places are ranked by 20-session average traded value. Recent
listings can belong before they have the 800 bars required by the scanner.

Re-posting validates fresh official files and replaces membership atomically.
Failures leave the saved list unchanged. Audits and source hashes are written
under `.artifacts/watchlist-audits/`. To prepare and apply every supported
preset from one reviewed snapshot:

```
python tools/refresh_presets.py refresh-master
python tools/refresh_presets.py dry-run-all
python tools/refresh_presets.py apply <path-to-reviewed-batch.json> --sha256 <reviewed-sha256>
```

The dry run prints the manifest SHA-256 and saves it beside `batch.json`.
Review the audit, skipped-index reasons, and source files before applying that
exact hash. Apply refuses edited, stale, incomplete, or wrong-master batches.
An index whose published constituents include a suspended or unresolved stock
is reported as unavailable and can be retried after NSE Indices republishes it.

For a new server, the reviewed memberships are also committed as
`services/scanner/seeds/watchlist_presets.json`. After deploying the code and
setting `DATABASE_URL`, run from `services/scanner`:

```powershell
python -m alembic upgrade head
python tools/seed_watchlists.py --check
python tools/seed_watchlists.py --refresh-master
```

The seed command validates its checksum and the exact 77-list catalog before
writing. It then resolves every saved ISIN uniquely against an Upstox master
refreshed within the last 24 hours and installs all lists in one transaction. It is
safe to run again: existing presets are updated by slug and the retired
alphabetical `nse5000` list is removed. Rebuild and review a live-source batch
periodically because index membership and listings change after this seed was
generated.

Refresh the instrument master (`POST /api/v1/instruments/refresh`) first so new
listings resolve to current Upstox keys. `NSE 5000` is no longer offered because
it was an alphabetical provider-master slice rather than an index or screened
stock universe.

### Creating one

In the UI, create a watchlist, give it a name, and paste or type your symbols.
Via the API:

```
POST /api/v1/watchlists
{"name": "Nifty 100", "symbols": ["RELIANCE", "TCS", "INFY"]}
```

The response is a `WatchlistOut` containing:

- `instruments` — the symbols that resolved cleanly to exactly one instrument;
- `unresolved` — one entry per symbol that did **not** resolve, each with a
  `status` of `NOT_FOUND` or `AMBIGUOUS`, and, for `AMBIGUOUS`, the list of
  `candidates`.

Always read `unresolved`. A silently dropped symbol will never appear in a scan
and you will not notice.

Other operations: `GET /api/v1/watchlists`,
`GET /api/v1/watchlists/summaries`,
`GET /api/v1/watchlists/presets`,
`GET /api/v1/watchlists/{id}`,
`PUT /api/v1/watchlists/{id}/symbols`,
`DELETE /api/v1/watchlists/{id}`.

### Choosing a universe

Start small — 20 to 50 liquid large-caps — and get one full cycle working
before you scale up. Every symbol you add costs six years of backfill the first
time, and a slice of every incremental sync afterwards.

---

## 3. Resolving ambiguous symbols

The symbol you type (`RELIANCE`) is not what Upstox's API uses. It uses an
**instrument key** (`NSE_EQ|INE002A01018`). Turning one into the other is
called *resolution*, and it does not always produce a single answer.

`AMBIGUOUS` means several active instruments matched. Common causes:

- **The same ticker on several segments** — an equity, a futures contract and
  an options series can share a root symbol.
- **Two share classes** — companies with differential voting rights list more
  than one line under related tickers.
- **Reused tickers** — a delisted company's ticker can be reassigned.
- **Index vs stock name collisions** — searching `NIFTY` matches many
  instruments.

`NOT_FOUND` means nothing active matched at all:

- a typo,
- a symbol that changed (a rename is a *different* instrument record),
- a delisted or suspended company,
- a listing newer than your last instrument refresh — refresh and retry.

### How to fix it

1. **Search first.** `GET /api/v1/instruments/search?q=RELIANCE` (or the UI's
   symbol search) returns every candidate with its `instrumentKey`, `name`,
   `exchange`, `segment`, `instrumentType` and `isin`.
2. **Pick the right one.** For this scanner you almost always want
   `exchange = NSE`, `segment = NSE_EQ`, `instrumentType = EQ` — a cash-market
   equity, not a derivative.
3. **Use the ISIN to be certain.** The ISIN (International Securities
   Identification Number, e.g. `INE002A01018`) identifies the *company's
   security* and survives ticker renames. If two candidates share an ISIN they
   are the same underlying security.
4. **Add it by instrument key, not by symbol.**
   `PUT /api/v1/watchlists/{id}/symbols` accepts an `instrumentKeys` array
   alongside `symbols`; an instrument key is unambiguous by construction.

> A ticker rename between your last instrument refresh and today can quietly
> change which company a watchlist entry points at. Adding by instrument key
> avoids the whole class of problem. See
> [docs/DATA_NOTES.md](DATA_NOTES.md#symbol-changes-and-isin-reconciliation).

---

## 4. The initial six-year backfill

The first sync for a symbol fetches **six calendar years** of daily candles
(`BACKFILL_YEARS`, default `6`). Later syncs are incremental and quick.

### Why six years, and not one

Three separate rules force a long history, and the strictest wins.

**EMA 800 is the binding constraint.** An exponential moving average of length
800 produces no value at all until 800 bars have gone by — the scanner
reproduces Pine Script's `ta.ema`, which emits nothing before bar 800 and then
seeds itself from the 800-bar simple average. After that it still needs many
more bars before the value stops being dominated by the seed rather than by
recent prices.

NSE trades roughly **245–250 sessions a year**. So:

| History | NSE sessions | Enough for EMA 800? |
| --- | --- | --- |
| 1 year | ~248 | No — not remotely. Under a third of the requirement. |
| 2 years | ~496 | No. |
| 3 years | ~744 | No — still short of the first value. |
| 3.3 years | ~800 | The **very first** EMA 800 value appears, and it is just the 800-bar mean. |
| 6 years | ~1490 | Yes — around 690 sessions of warm-up past the seed. |

**The alpha comparison needs 248 bars** (`SCANNER_COMPARISON_BARS`) of both the
stock *and* Nifty 50, ending at the setup candle. Since setups may be found up
to three sessions back, that is ~251 sessions before the newest candle — on top
of everything the EMAs consume.

**The Bollinger Bands need 20 bars** of *distance* history, and each distance
value needs its EMA to exist first. So the bands over the EMA 50 lane need 50 +
20 bars minimum, and they inherit every constraint above.

Six years is the smallest round number that satisfies all three with genuine
warm-up room. **Lowering `BACKFILL_YEARS` does not make the scan faster; it
makes it return `INSUFFICIENT_HISTORY_EMA800` for everything.**

### How long it takes

An honest estimate, not a measurement — the real number depends on your network
and on how aggressively Upstox is rate-limiting at that moment.

The arithmetic: the V3 daily endpoint supports the configured six-year range in
one `CANDLE_CHUNK_DAYS` window (3650 days), so the initial backfill is roughly
**one historical request per symbol**, paced to protect the account quota.

| Watchlist size | Rough expectation |
| --- | --- |
| 20 symbols | under a minute in normal conditions |
| 100 symbols | a few minutes |
| 500 symbols | roughly ten minutes at the default historical-request pace |

Start it and leave it. If you see `PROVIDER_RATE_LIMITED`, **lower**
`PROVIDER_MAX_CONCURRENCY` and restart the sync — already-stored candles are
not re-fetched wastefully, and the operation is safe to repeat.

### Running it

- **UI**: the sync action with the full/complete-resync option selected.
- **API**: `POST /api/v1/data/sync` with

  ```json
  {"watchlistId": 1, "full": true}
  ```

`full: true` forces the six-year backfill. Omit it (or send `false`) for an
incremental sync.

The response reports `requested`, `synced`, `failed`, `candlesUpserted`,
`benchmarkLatestSession`, `latestCompletedSession`, a `failures` array of error
bodies, and a per-instrument `instruments` array with `candleCount`,
`firstSession` and `latestSession`.

**Check `failed` and `failures`.** A symbol that failed silently will produce a
diagnostic instead of a result at scan time.

### The benchmark is backfilled too

Alpha compares each stock against **Nifty 50**
(`BENCHMARK_INSTRUMENT_KEY = NSE_INDEX|Nifty 50`). The index needs the same
depth of history as the stocks. `GET /api/v1/data/status` reports
`benchmarkLatestSession`; if it is missing or stale, no symbol can compute
alpha and every result comes back `MISSING_BENCHMARK_ALIGNMENT`.

---

## 5. Incremental syncs

After the first backfill, a normal finalized daily sync fetches only what is new.
Upstox's OHLC V3 endpoint accepts as many as 500 instrument keys per request, so
the sync groups current instruments into provider-native batches. A 2,000-stock
universe therefore needs four quote requests, plus at most one for the benchmark.

The fast path runs only after `MARKET_CLOSE_FINALIZATION_HHMM`. Before that cut-off,
weekly syncs, full syncs, newly added instruments, and gaps older than the two
daily snapshots exposed by OHLC V3 keep using the historical-candle path.

Incremental sync starts after each instrument's newest stored candle, so stocks
shared by multiple watchlists are not fetched again for dates already present.
Use `full: true` when you intentionally need to replace historical candles.

Why run a full sync: exchanges and data vendors **correct**
recent candles. A bad print is cancelled, a settlement price is adjusted, a
late trade is included. If the scanner only ever appended new dates, a
corrected candle from two days ago would keep its wrong value forever — and
because every EMA is recursive, that one wrong close would propagate into every
subsequent EMA, distance, band and setup decision.

An incremental sync of a 100-symbol watchlist is a matter of seconds.

Run it: the UI's sync action, or `POST /api/v1/data/sync` with
`{"watchlistId": 1}`.

### Running the rally scanner

The rally scan is weekly-only and needs **60 completed weeks** per symbol, so a
watchlist that has only ever had a daily sync will return `NO_WEEKLY_DATA` for
every symbol, and one with a short weekly history returns
`INSUFFICIENT_WEEKLY_HISTORY`. Neither is a failure of the strategy — both mean
sync first.

```json
{"watchlistId": 1, "strategyId": "weekly_rally_setup", "sync": false}
```

Two optional fields narrow the report:

| Field | Default | Effect |
| --- | --- | --- |
| `rallyMinimumScore` | `65` | Candidates scoring below this are not returned at all |
| `rallyStage` | `"any"` | `"early"` returns only setups still under resistance; `"confirmed"` only completed breakouts |

A run that returns zero matches with a `COMPLETED` status is a genuine result:
nothing in the universe currently has the shape. Raise the minimum score to
shorten the list, or lower it to see marginal candidates.

### Running the gap-up momentum scanner

Run `gap_up_momentum` after the daily candle is final against any watchlist or
direct instrument-key universe. Each eligible equity needs only its latest two
completed daily sessions.

```json
{"watchlistId": 1, "strategyId": "gap_up_momentum", "sync": true}
```

Every stock whose latest open is strictly greater than its previous close is
returned, ordered by opening-gap percentage. No minimum gap, price, liquidity,
volume, trend, market, gap-hold, score or risk filter is applied.

### Weekly candles are a separate sync

Daily and weekly candles are fetched and stored separately, so an ordinary sync
leaves the weekly data untouched. A scan on weekly candles —
`weekly_rally_setup`, `weekly_trendline_breakout`, or `ema_crossover` with
`"timeframe": "week"` —
reads only what a weekly sync has stored, and reports `NO_DATA` for every
symbol until one has run. Trigger it from the weekly sync action in the UI, or
with

```json
{"watchlistId": 1, "timeframe": "week"}
```

How much history a crossover scan needs follows from its **slow** length. A
TradingView-seeded EMA emits nothing until its own length of bars has gone by,
and the crossover also compares against the bar before, so the newest bar
cannot be judged until at least `slowEma + 1` bars are stored. EMA 200 on
weekly candles is therefore roughly four years of weekly history, and a longer
slow length needs a deeper backfill again. Short of that the symbols come back
`INSUFFICIENT_HISTORY_SLOW_EMA`, which is a data-coverage gap, not a verdict of
`NO_MATCH`.

---

## 6. Running a scan

- **UI**: the scan action on a watchlist.
- **API**: `POST /api/v1/scans`

```json
{
  "watchlistId": 1,
  "sync": true
}
```

`sync: true` (the default) refreshes data first, so you scan today's candles.
Set it to `false` to scan whatever is already stored — useful when your Upstox
token has expired and you just want to re-read yesterday's result.

You may override the strategy parameters for a single scan without touching
configuration: `lookbackSessions`, `comparisonBars`, `bbPeriod`, `bbStdDev`,
`minimumFastLanes`. **An overridden scan is a different strategy** — the
settings actually used are echoed back in the result's `settings` block, so a
saved scan always records how it was produced.

The endpoint answers in one of two ways:

- **200** with the complete `ScanOut` — the scan finished inside the request.
- **202** with `{"id", "status", "pollUrl"}` — the scan is running in the
  background. Poll `GET /api/v1/scans/{id}` until `status` leaves `PENDING` /
  `RUNNING`.

Other endpoints: `GET /api/v1/scans` (history),
`GET /api/v1/scans/latest` (most recent),
`POST /api/v1/scans/csv` (scan candles from an uploaded CSV instead of Upstox —
the **CSV fallback** page at `/csv`, useful for checking the engine when you
have no token or no history).

Only one scan per watchlist runs at a time; a second attempt gets
`SCAN_ALREADY_RUNNING`. A scan stuck in `RUNNING` longer than
`SCAN_STALE_TIMEOUT_MINUTES` (60) is treated as dead so it cannot block you
permanently.

`status` values: `PENDING`, `RUNNING`, `COMPLETED` (every symbol was
evaluated), `PARTIAL` (some symbols failed — read `diagnostics`), `FAILED`.

---

## 7. Reading the results

### The scan header

| Field | Meaning |
| --- | --- |
| `asOfSession` | The newest completed NSE session the scan evaluated. **This, not today's date, is what the results describe.** |
| `sessionsChecked` | The exact session dates in the window, newest first — normally three. |
| `source` | `UPSTOX` or `CSV`. |
| `settings` | The strategy parameters actually used. |
| `summary` | `requested` / `scanned` / `matched` / `invalid` counts. |
| `diagnostics` | One entry per symbol that produced no match, with a reason code. |

`summary.matched` is small by design. Zero matches on a quiet day is a normal,
correct result.

### A match

Each entry in `matches` is one instrument, with `instrumentKey`, `symbol`,
`latestDataDate`, and a `setups` array — one entry per qualifying candle inside
the window. Two setups on one symbol means it qualified on two of the three
sessions.

### A setup — column by column

| Column | What it is | How to read it |
| --- | --- | --- |
| `date` | The session the setup occurred on. | Compare with `asOfSession`: the same date means yesterday's close; an older date means the setup is one or two sessions stale. |
| `open` `high` `low` `close` | The raw daily candle. | Sanity-check against your chart. |
| `bearish` | `close < open`. | Always `true` in a match. A doji does not qualify. |
| `fastCount` | How many of the three fast lanes (EMA 10 / 20 / 50) were outside their bands. | `2` or `3`. See below. |
| `laneMix` | `UPPER`, `LOWER` or `MIXED`. | The direction of those outside lanes. See below. |
| `lanes` | All three fast lanes with full detail. | The audit trail. |
| `outsideLanes` | Just the lanes that were outside. | The ones that triggered the match. |
| `ema200Distance` | `((close − EMA200) / EMA200) × 100`. | **Always `> 0` in a match** — the close was above the 200-period EMA. The larger the number, the further the stock is extended above its longer-term trend. |
| `ema800Distance` | Same for EMA 800. | **Also always `> 0` in a match.** The very-long-term trend filter. |
| `stockReturn` | The stock's return over the last 248 bars ending at this candle. | |
| `niftyReturn` | Nifty 50's return over the same window, aligned to the stock's trading dates. | |
| `alpha` | `stockReturn − niftyReturn`. | Always `> 0` in a match. See below. |
| `comparisonAnchorDate` | The session 248 bars back that both returns are measured from. | Useful when you want to reproduce the number on a chart. |

Each entry in `lanes` / `outsideLanes` carries:

| Field | Meaning |
| --- | --- |
| `ema` | Which lane: 10, 20 or 50. |
| `distance` | `((close − EMA_N) / EMA_N) × 100` — a real, unscaled percentage. |
| `basis` | 20-bar simple average of that distance series — the middle band. |
| `upperBand` / `lowerBand` | `basis ± 2.0 × population stdev`. |
| `outside` | `distance > upperBand` or `distance < lowerBand`, **strictly**. |
| `direction` | `UPPER`, `LOWER`, or `null` when the lane is inside. |

### What `fastCount` 2 vs 3 means

`fastCount` is how many of the three fast lanes were beyond their own bands on
that candle.

- **2 of 3** — the minimum that qualifies (`SCANNER_MINIMUM_FAST_LANES`). Two
  of the three time-frames show a statistically unusual distance from their
  EMA; the third does not.
- **3 of 3** — all three agree. The stretch is visible on the short, medium and
  longer fast time-frames at once.

3/3 is a *stronger* form of the same condition, not a different one. Both are
equal matches under the rule. Nothing in this application ranks or scores them
— if you want to treat 3/3 as more significant, that is your judgement, applied
outside the tool.

### What `UPPER`, `LOWER` and `MIXED` mean

`laneMix` summarises the direction of the lanes that were outside:

- **`UPPER`** — every outside lane was above its upper band. The close is
  unusually *far above* those EMAs. Combined with a bearish candle, this is the
  classic reading: an extended move up that closed down on the day.
- **`LOWER`** — every outside lane was below its lower band. The close is
  unusually far *below* those EMAs; the candle is bearish on top of an already
  extended decline.
- **`MIXED`** — the outside lanes disagree, e.g. the EMA 10 distance is above
  its upper band while the EMA 50 distance is below its lower band. This
  happens when a sharp recent move is running against a longer trend.

**All three qualify.** The rule counts *how many* lanes are outside, not which
way. `laneMix` is reported so you can tell the three situations apart — they
look very different on a chart — not because the scanner prefers one.

### What the slow lanes mean

`ema200Distance` and `ema800Distance` are the **long-term trend filter**. For a
candle to qualify, **both must be strictly greater than zero**:

```
distance_200 > 0   AND   distance_800 > 0
```

A positive distance means the close sat **above** that EMA. So a match is
always a stock trading above both its 200-period and its 800-period exponential
moving average — that is, one still in a longer-term uptrend on both horizons.

- A close **below either** slow EMA disqualifies the candle, however extreme
  the fast lanes are.
- The comparison is **strict**: a distance of exactly zero (close exactly on
  the EMA) also disqualifies.
- Both values must be computable at all, which is what forces the long history
  requirement — see [section 4](#4-the-initial-six-year-backfill).

Reading them: a large `ema200Distance` (say +25%) says the stock is a long way
above its longer-term average, so today's bearish stretched candle is a
pullback from an extended position. A small one (say +1.5%) says the stock is
only just holding above its 200-period EMA, and the qualifying condition is
marginal — a slightly lower close would have failed it.

Together with rule 4, the intent is a **short-term pullback inside a strong
long-term uptrend, in a stock that is out-performing the index**. The slow
lanes and alpha are what keep stocks that are simply falling out of the results.

### What alpha means

**Alpha** here is a plain relative-strength measure over a fixed window:

```
alpha = stockReturn − niftyReturn        (over the last 248 bars)
```

`alpha > 0` means the stock out-performed the Nifty 50 over roughly the last
year of trading. It is *not* the alpha of a regression model — there is no beta
adjustment and no risk model. It is a difference of two returns.

The alignment matters and is worth understanding:

- The **stock's own trading dates** are the anchor calendar. Whatever days that
  stock actually traded define the 248 bars.
- Nifty closes are then mapped onto those dates — sorted, de-duplicated, and
  forward-filled **only** where a date is genuinely missing from the index
  series.
- If the index has no usable close on a required anchor date, the symbol is
  reported as `MISSING_BENCHMARK_ALIGNMENT` rather than being silently
  approximated.

Why the rule is there: it restricts matches to stocks that have been *leading*
the market, so a bearish stretched candle is a pullback in something strong
rather than one more day in something already falling.

`comparisonAnchorDate` tells you exactly which session the window started from,
so you can reproduce both returns by hand.

---

## 8. Reading the diagnostics

`diagnostics` explains every symbol that was scanned and did **not** produce a
match. Each entry has `symbol`, `instrumentKey`, `code`, a human-readable
`message` and `latestDataDate`.

**A non-match always carries a code.** An empty diagnostics list next to zero
matches would itself be a bug.

Group them by what you should do:

**Nothing is wrong**

| Code | Meaning |
| --- | --- |
| `NO_MATCH` | Everything was evaluated; no candle in the window satisfied all four rules. This is the expected code for most symbols on most days. |

> **A stock trading below its EMA 200 or EMA 800 reports `NO_MATCH`, not an
> error.** The two slow-lane failure modes are deliberately kept apart: if a
> slow distance **cannot be computed at all**, the symbol lacks history and
> gets `INSUFFICIENT_HISTORY_EMA800`; if it computes fine and simply fails the
> `> 0` trend filter, that is an ordinary rule failure like any other and falls
> through to `NO_MATCH`. So "not in a long-term uptrend" and "I do not have
> enough data" never get confused for each other.

**You need more data — run a sync**

| Code | Meaning | Fix |
| --- | --- | --- |
| `NO_DATA` | No stored candles at all. | Sync this watchlist. |
| `INSUFFICIENT_HISTORY_EMA800` | Fewer than ~800 sessions plus warm-up. | Run a **full** sync. If the company listed recently, it simply cannot qualify yet. |
| `INSUFFICIENT_HISTORY_BANDS` | Fewer than 20 distance bars, so no bands. | Full sync. |
| `INSUFFICIENT_HISTORY_COMPARISON` | Fewer than 248 bars, so no alpha. | Full sync. |
| `STALE_LATEST_CANDLE` | Newest stored candle predates the scan window. | Sync. |
| `MISSING_BENCHMARK_ALIGNMENT` | Nifty 50 has no usable close on a required anchor date. | Sync the benchmark; check `benchmarkLatestSession` in `GET /api/v1/data/status`. |

**Something about the instrument**

| Code | Meaning | Fix |
| --- | --- | --- |
| `NO_SESSION_IN_WINDOW` | The symbol has no candle in the latest three sessions. | Usually suspended, halted, or newly listed. Verify it still trades. |
| `INSTRUMENT_NOT_FOUND` / `INSTRUMENT_AMBIGUOUS` | Resolution failed. | See [section 3](#3-resolving-ambiguous-symbols). |
| `DUPLICATE_CANDLES` | Two candles stored for one session date. | A data-integrity problem — re-sync that symbol; if it persists, report it. |
| `INVALID_CANDLE_DATA` | Non-finite or non-positive prices. | Bad upstream data. Re-sync; check the symbol on a chart. |

**Auth / provider** — `UPSTOX_AUTH_EXPIRED`, `PROVIDER_RATE_LIMITED`,
`PROVIDER_UNAVAILABLE` and friends are covered in
[docs/UPSTOX.md](UPSTOX.md#10-when-things-go-wrong).

The complete list, with the exact message text, is in
[services/scanner/app/core/errors.py](../services/scanner/app/core/errors.py).

---

## 9. Scheduled scans

The backend can run one scan a day by itself. **It is disabled by default.**

| Setting | Default | Meaning |
| --- | --- | --- |
| `SCHEDULE_ENABLED` | `false` | Master switch. |
| `SCHEDULE_HHMM` | `16:30` | Time of day, **Asia/Kolkata**. |

Behaviour when enabled:

- Fires at `SCHEDULE_HHMM` IST on **weekdays only**.
- **Verifies that a new completed Nifty 50 session actually exists** before
  scanning. On a market holiday, or before the session is finalised, there is
  no new session and the run is skipped — it does not scan yesterday's data
  again and record it as today's result.
- 16:30 IST is one hour after the 15:30 close and 30 minutes after
  `MARKET_CLOSE_FINALIZATION_HHMM` (16:00), which is when this app considers a
  session complete.
- **If the Upstox token has expired, the run is blocked with
  `UPSTOX_AUTH_EXPIRED` and stops.** It does not retry in a loop, because
  retrying cannot help — only you can reconnect (see
  [docs/UPSTOX.md](UPSTOX.md#6-daily-token-expiry)). The failure is recorded so
  you can see it.

Inspect and change it at `GET /api/v1/schedule` and `PUT /api/v1/schedule`.
The response reports `enabled`, `timeOfDay`, `timezone`, `watchlistId`,
`lastRunAt`, `lastRunSession`, `lastRunStatus`, `lastRunErrorCode` and
`nextRunAt`. **Read `lastRunErrorCode`** — it is how you find out the scheduler
has been quietly blocked for a week.

### Scheduling in production

> **Never run the in-process scheduler inside multiple web workers.**

A production ASGI deployment usually runs several worker processes
(`uvicorn --workers 4`, or Gunicorn with uvicorn workers). The scheduler is an
in-process timer, so **every worker would fire its own scan at 16:30**. With
four workers you get four concurrent scans hammering Upstox, four scan records,
and a race on the "is a scan already running" check. It is a genuine
distributed-systems bug, not a cosmetic one.

Pick one of these:

**Option A — an OS-level scheduler calling the API (recommended).**
Keep `SCHEDULE_ENABLED=false` everywhere and let the operating system decide
when to fire exactly once.

*Windows Task Scheduler:*

```powershell
$action  = New-ScheduledTaskAction -Execute "curl.exe" `
    -Argument '-s -X POST http://localhost:8000/api/v1/scans -H "Content-Type: application/json" -d "{\"watchlistId\":1,\"sync\":true}"'
$trigger = New-ScheduledTaskTrigger -Daily -At 16:30
Register-ScheduledTask -TaskName "PurpleScannerDailyScan" -Action $action -Trigger $trigger
```

*systemd timer (Linux):* a `purple-scan.service` of `Type=oneshot` running the
same `curl`, plus a `purple-scan.timer` with
`OnCalendar=Mon..Fri 16:30 Asia/Kolkata`.

*cron (Linux/macOS):*

```cron
30 16 * * 1-5 curl -s -X POST http://localhost:8000/api/v1/scans \
  -H 'Content-Type: application/json' -d '{"watchlistId":1,"sync":true}'
```

Set the machine's timezone (or `CRON_TZ`) so 16:30 really is IST.

**Option B — exactly one scheduler process.** Run a second, single-worker
deployment of the app with `SCHEDULE_ENABLED=true`, while the web-serving
deployment keeps `SCHEDULE_ENABLED=false`. One process, one timer, no race.

**Option C — a distributed lock.** If you must enable the scheduler across
workers, every run has to acquire a lock (a PostgreSQL advisory lock is the
obvious choice, since the database is already there) and skip if it cannot.
**This is not implemented.** Do not assume it is.

For a single-developer local install with one uvicorn process,
`SCHEDULE_ENABLED=true` is fine — but the machine has to be awake at 16:30 IST
with a valid token, which is why most people prefer to just click the button.

---

## 10. Backup and recovery

The database holds your instrument master, six years of candles for every
symbol you follow, your watchlists, your scan history and your encrypted token.
Losing it means re-running the whole backfill.

`pg_dump` and `pg_restore` ship with PostgreSQL. On the reference machine they
live beside `psql`:

```
C:\Program Files\PostgreSQL\18\bin\pg_dump.exe
C:\Program Files\PostgreSQL\18\bin\pg_restore.exe
```

### Back up

**Custom format (recommended)** — compressed, and restorable selectively:

```powershell
& "C:\Program Files\PostgreSQL\18\bin\pg_dump.exe" -U postgres -h localhost `
    -F c -f "backups\purple_scanner_2026-08-14.dump" purple_scanner
```

```bash
pg_dump -U postgres -h localhost -F c -f backups/purple_scanner_$(date +%F).dump purple_scanner
```

**Plain SQL** — human-readable, larger, restorable with `psql`:

```powershell
& "C:\Program Files\PostgreSQL\18\bin\pg_dump.exe" -U postgres -h localhost `
    -F p -f "backups\purple_scanner_2026-08-14.sql" purple_scanner
```

`-F c` = custom format, `-F p` = plain SQL, `-f` = output file.

A dated backups folder alongside the repository works well. **Do not commit
dumps** — they contain your encrypted token and a great deal of market data.

### Restore

Into a **fresh, empty** database:

```powershell
psql -U postgres -h localhost -c "CREATE DATABASE purple_scanner_restored;"

& "C:\Program Files\PostgreSQL\18\bin\pg_restore.exe" -U postgres -h localhost `
    -d purple_scanner_restored "backups\purple_scanner_2026-08-14.dump"
```

Restoring a plain-SQL dump instead:

```powershell
psql -U postgres -h localhost -d purple_scanner_restored -f "backups\purple_scanner_2026-08-14.sql"
```

To replace the live database, stop the backend first (it holds connections),
then:

```powershell
psql -U postgres -h localhost -c "DROP DATABASE purple_scanner;"
psql -U postgres -h localhost -c "CREATE DATABASE purple_scanner;"
& "C:\Program Files\PostgreSQL\18\bin\pg_restore.exe" -U postgres -h localhost -d purple_scanner "backups\purple_scanner_2026-08-14.dump"
```

If `DROP DATABASE` complains that the database is in use:

```powershell
psql -U postgres -h localhost -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = 'purple_scanner';"
```

After restoring, bring the schema to the current code revision:

```powershell
cd services\scanner
..\..\.venv\Scripts\python.exe -m alembic upgrade head
```

### Verify your backup

A backup you have never restored is a hope, not a backup. Once, restore into a
`_restored` database and check the row counts look sane:

```powershell
psql -U postgres -h localhost -d purple_scanner_restored -c "\dt"
```

### The encryption key is not in the dump

`TOKEN_ENCRYPTION_KEY` lives in `.env`, which is not part of a database dump.
Restoring onto a machine with a different key leaves the stored token
undecryptable — the app will report "not connected" and you reconnect once.
Nothing else is affected. Keep the key somewhere safe and separate (a password
manager), not in the same folder as the dumps.

### What is worth backing up

| Item | Back up? |
| --- | --- |
| `purple_scanner` database | **Yes** — it is the whole state. |
| `.env` (especially `TOKEN_ENCRYPTION_KEY`) | **Yes**, to a password manager. Never to git. |
| `.venv/`, `node_modules/` | No — regenerate with the setup scripts. |
| `tmp/logs/` | No. |

---

## 11. Day-to-day checklist

After 16:00 IST on a trading day:

1. Open <http://localhost:3000>.
2. **Reconnect Upstox** — yesterday's token died at 03:30 IST.
3. Run an **incremental sync** (seconds).
4. Run the **scan**.
5. Read `asOfSession` first — confirm the scan really covers the session you
   expect.
6. Read `summary`. Zero matches is a normal result.
7. Skim `diagnostics` for anything that is not `NO_MATCH`.
8. For each match, read `laneMix`, `fastCount`, `alpha` and the setup `date`.

Occasionally:

- **Weekly** — refresh the instrument master.
- **Weekly** — take a `pg_dump`.
- **Whenever you add symbols** — remember the first sync for them is a full
  six-year backfill.
- **Before trusting an unusual number** — read
  [docs/DATA_NOTES.md](DATA_NOTES.md) and spot-check against TradingView.
