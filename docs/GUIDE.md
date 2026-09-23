# Purple Setup Scanner — the complete guide

> **Who this is for.** Someone who has never seen this project. No prior knowledge of the codebase, of Upstox, or of the trading strategy is assumed. Every term is defined before it is used. If you only want to get it running, jump to [Part 3 — Setting it up once](#part-3--setting-it-up-once).

---

## Contents

- [Part 1 — What this thing is](#part-1--what-this-thing-is)
- [Part 2 — The words you need first](#part-2--the-words-you-need-first)
- [Part 3 — Setting it up once](#part-3--setting-it-up-once)
- [Part 4 — Using it, day to day](#part-4--using-it-day-to-day)
- [Part 5 — Reading the results](#part-5--reading-the-results)
- [Part 6 — When a stock is skipped](#part-6--when-a-stock-is-skipped)
- [Part 7 — How it is built](#part-7--how-it-is-built)
- [Part 8 — What is deliberately not built](#part-8--what-is-deliberately-not-built)
- [Part 9 — Troubleshooting](#part-9--troubleshooting)
- [Part 10 — Quick reference](#part-10--quick-reference)

---

## Part 1 — What this thing is

This is a **stock scanner**. You give it a list of Indian stocks. It watches them and tells you which ones just did something specific.

It is a **decision-support tool only**. It shows you a list. It never buys, sells, or places any order, and it has no connection to your money beyond reading your price data.

Here is the whole idea in one sentence:

> Find a strong stock that is still in a long-term uptrend and is beating the market, but which just had an unusually sharp down day.

The reasoning behind that combination is that a sharp drop in a stock that is otherwise healthy is a different event from a sharp drop in a stock that is already falling apart. This tool finds the first kind. What you do with that information is entirely up to you — the tool has no opinion.

### The four rules

A stock matches only when **all four** of these are true on the **same single day**:

| # | Rule | In plain words |
|---|---|---|
| 1 | `close < open` | The day was red — it closed lower than it opened. |
| 2 | At least 2 of 3 fast lanes outside their bands | The price stretched further from its short-term averages than it normally does. |
| 3 | `distance_200 > 0` and `distance_800 > 0` | The price is still above its 200-day and 800-day averages — the long trend is still up. |
| 4 | `alpha > 0` | Over the last ~1 year, the stock beat the Nifty 50 index. |

And that day must be one of the **last three completed trading sessions**.

![Anatomy of a qualifying setup](images/setup-anatomy.svg)

Rules 2 and 4 need some vocabulary, which is what the next part is for.

---

## Part 2 — The words you need first

Read this part once. Everything later assumes it.

### Daily candle

A **candle** is one day of trading squashed into four numbers: the **open** (first traded price), the **high**, the **low**, and the **close** (last traded price). This app uses **daily candles only** — one candle per trading day. There is no intraday, no 5-minute, no hourly data anywhere in the system.

A candle is **bearish** when `close < open`. If `close == open` exactly, that is a **doji**, and it does **not** count as bearish here.

### Session

A **session** is one day the exchange was actually open. Weekends are not sessions. Exchange holidays are not sessions. This matters because "the last three sessions" is not the same as "the last three days" — if you scan on a Monday, the last three sessions are probably Friday, Thursday and Wednesday.

> **Trap.** The app never guesses which days were sessions. It reads the real session dates from Nifty 50's own price history. That way, exchange holidays are handled correctly without anyone maintaining a holiday calendar.

### EMA (Exponential Moving Average)

An **average** of the closing price over the last N days, where recent days count for more than older ones. A 10-day EMA reacts quickly to new prices; an 800-day EMA barely moves.

This app uses five: **EMA 10, 20, 50, 200 and 800**.

- The three fast ones (10, 20, 50) detect a **short-term stretch**.
- The two slow ones (200, 800) detect the **long-term trend**.

> **Why 800 matters for setup.** An 800-day EMA needs more than 800 trading days of history before it produces a number at all. That is why the app downloads **six years** of data on first run. One year is nowhere near enough, and a stock with too little history will be reported as skipped rather than silently ignored.

### Distance percentage

How far today's close sits from an EMA, as a percentage:

```
distance_N = ((close − EMA_N) / EMA_N) × 100
```

So `distance_50 = -4.2` means the close is 4.2% **below** the 50-day EMA. A positive number means the close is **above** it.

Rule 3 is now readable: `distance_200 > 0 AND distance_800 > 0` simply means *the close is above both slow EMAs*.

### Bollinger Band, and what "outside" means

For each of the three fast distances, the app tracks how much that distance normally moves, and draws a band around its typical value:

```
basis  = 20-day average of distance_N
band   = basis ± 2 × (standard deviation of distance_N over 20 days)
```

A lane is **outside** when the distance is **beyond** its band:

```
outside_N = distance_N > upper_N  OR  distance_N < lower_N
```

Plain reading: *this stock is further from its own moving average than it usually gets.*

> **Trap.** The comparison is strict. Exactly touching a band does **not** count as outside. And it is a **state**, not an event — the app asks "is it outside today?", not "did it cross today?". A lane that has been outside for three days still counts on all three.

Rule 2 needs **at least 2 of the 3** fast lanes outside on the same candle. The app reports whether it was 2 of 3 or 3 of 3.

### Direction, and "MIXED"

Each outside lane is either **UPPER** (stretched above) or **LOWER** (stretched below). If the outside lanes disagree, the setup is labelled **MIXED**.

> **Worth knowing.** MIXED is supported everywhere in the code, but it is effectively unreachable in real price data. All three lanes are driven by the same closing price, so whatever pushes one lane to an extreme pushes the others the same way. A search across 400,000 simulated bars found 35,540 candles with 2+ lanes outside and **zero** mixed ones. If you filter for MIXED and see an empty table, that is the strategy behaving normally, not a bug.

### Alpha, and the Nifty 50

**Nifty 50** is the benchmark index for the Indian market — a stand-in for "the market as a whole".

**Alpha** is how much the stock beat the market by, over the last 248 trading bars (roughly one year):

```
stock_return = ((close_today − close_248_bars_ago) / close_248_bars_ago) × 100
nifty_return = (same calculation on Nifty 50, on the same dates)
alpha        = stock_return − nifty_return
```

Rule 4 requires `alpha > 0` — strictly positive. Exactly zero does not qualify.

> **Trap.** Every one of these numbers is a **percentage point**, not a fraction. `alpha = 7.20` means the stock beat the index by 7.20%. The same is true of every distance and band value in the app.

### Instrument key

Stock symbols get reused and renamed. So internally the app never identifies a stock by its display symbol — it uses Upstox's **instrument key** (something like `NSE_EQ|INE002A01018`). You will see symbols in the interface; the app is tracking keys underneath.

### Watchlist

A named list of stocks to scan. You can have several.

### Sync, and the backfill

**Sync** means fetching price data from Upstox and storing it locally.

- The **first** sync for a stock is a **backfill** — six years of daily candles. It is slow.
- Every sync after that is **incremental** — it fetches only missing dates and reuses candles already stored for stocks shared by other watchlists.

You never re-download six years twice.

---

## Part 3 — Setting it up once

### Before you start

You need these installed. The versions in brackets are what this was built and tested against.

| Tool | Version used | Check with |
|---|---|---|
| Node.js | 20.20.1 | `node --version` |
| Python | 3.13.7 | `py -3.13 --version` |
| PostgreSQL | 18.3 | `psql --version` |

There is **no Docker** anywhere in this project, deliberately. Everything runs as ordinary local processes.

### The setup flow

> Five one-time steps. The only one that commonly goes wrong is the Upstox redirect URL in step 4, which must match character for character.

```mermaid
flowchart LR
    A["1. Create database"] --> B["2. Create .env"]
    B --> C["3. Generate encryption key"]
    C --> D["4. Register Upstox app"]
    D --> E["5. Create tables"]
    E --> F["Ready to run"]

    classDef step fill:#1e293b,stroke:#64748b,color:#e2e8f0
    classDef done fill:#0f2e1d,stroke:#15803d,color:#bbf7d0
    class A,B,C,D,E step
    class F done
```

#### Step 1 — Create the database

```powershell
psql -U postgres -h localhost -c "CREATE DATABASE purple_scanner;"
```

It will ask for your `postgres` password.

#### Step 2 — Create your config file

```powershell
copy .env.example .env
```

#### Step 3 — Generate the encryption key

Your Upstox access token is stored encrypted. Generate the key that encrypts it:

```powershell
.venv\Scripts\python.exe scripts\generate_key.py
```

Copy the printed key into `.env` as `TOKEN_ENCRYPTION_KEY`.

> **Trap.** If this key is missing or invalid the app refuses to store a token at all. It will never quietly fall back to saving your token in plain text.

#### Step 4 — Register an Upstox app

Create an app in the Upstox developer portal, and set its redirect URL to **exactly** this:

```
http://localhost:8000/api/v1/auth/upstox/callback
```

> **Trap.** This must match character for character, including `http` (not `https`) and the port. A mismatch is the single most common setup failure, and Upstox's error message for it is not helpful.

Then put the credentials into `.env`:

```
UPSTOX_CLIENT_ID=your-key
UPSTOX_CLIENT_SECRET=your-secret
DATABASE_URL=postgresql+psycopg://postgres:YOUR_PASSWORD@localhost:5432/purple_scanner
```

#### Step 5 — Create the tables

```powershell
cd services\scanner
..\..\.venv\Scripts\python.exe -m alembic upgrade head
```

### Starting it

```powershell
.\scripts\run_local.ps1
```

Or start the two halves yourself, in two terminals:

```powershell
# Terminal 1 — backend, from services\scanner
..\..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000

# Terminal 2 — frontend, from apps\web
npm run dev
```

Then open **http://localhost:3000**.

> If PowerShell refuses to run the `.ps1` scripts, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` in that terminal first. It applies to that terminal only.

### Trying it with no Upstox account at all

You do not need to connect Upstox to see the scanner work. Go to **`/csv`** and upload a file shaped like this:

```csv
date,symbol,open,high,low,close,volume
2020-01-01,DEMO,100.0,101.2,99.4,99.8,120000
```

Include your benchmark (Nifty 50) as one of the symbols. It runs **the same scanner engine** as the live path — there is only one implementation of the maths in the codebase.

---

## Part 4 — Using it, day to day

```mermaid
sequenceDiagram
    actor You
    participant UI as Dashboard
    participant API as Backend
    participant UP as Upstox

    You->>UI: Connect Upstox
    UI->>UP: authorise
    UP-->>API: one-time code
    API->>API: exchange and encrypt token
    You->>UI: Refresh instruments
    API->>UP: download symbol master
    You->>UI: Run scan
    API->>UP: fetch only missing days
    API->>API: run scanner engine
    API-->>UI: matches plus diagnostics
```

### 1. Connect Upstox

On the dashboard, click **Connect Upstox**. You approve on Upstox's site and land back on the dashboard.

> **You must do this every day.** Upstox access tokens expire at **03:30 IST the next morning**, and Upstox does not issue refresh tokens, so there is no way to renew one automatically. The dashboard shows a clear **Reconnect Upstox** state when this happens. That is expected behaviour, not a fault.

### 2. Refresh instruments

Click **Refresh instruments**. This downloads the official list of NSE symbols so the app can turn what you type into instrument keys. Do it once a day, or whenever a symbol will not resolve.

### 3. Build a watchlist

Go to **`/watchlists`**. You can search for stocks one at a time, or paste a whole block separated by commas or newlines:

```
RELIANCE, TCS, INFY
HDFCBANK
```

Some entries will not resolve cleanly, and the app will show them instead of guessing:

- **NOT_FOUND** — no active NSE stock matches that symbol.
- **AMBIGUOUS** — several match, so you pick which one you meant.

> **Trap.** The app will never silently substitute a different security for one it could not resolve. If you ignore an unresolved entry, that stock is simply not in your watchlist.

### 4. Sync the data

Click **Sync data**. The first run backfills six years and takes a while — this is the slow step, and it is slow because of Upstox's rate limits, not because of the app. Later syncs fetch only what is missing.

### 5. Run the scan

Click **Run scan**. For a small watchlist the results come straight back. For a large one the scan runs in the background and the page polls until it finishes.

Once the data is cached, scanning is fast: **500 stocks in about 20 seconds** on a development laptop (see [PERFORMANCE.md](PERFORMANCE.md) for the measured figures).

### Which days get searched

![Which sessions are searched](images/session-window.svg)

The scan looks at the **last three completed sessions**. Today's candle is **excluded until 16:00 IST**, because until the market closes the candle is not finished, and an unfinished candle would give a false reading. The dashboard tells you when this is happening.

### The EMA crossover page

**`/ema-crossover`** answers a different question from the purple setup: which stocks have just had one moving average cross another. You give it two EMA lengths — the **smaller EMA (fast)**, which follows recent prices closely, and the **bigger EMA (slow)**, which lags further behind — and it returns the stocks where the smaller one cut through the bigger one.

**Cross direction** picks which event you want. *Smaller crosses above bigger* fires when the quick average has just overtaken the slow one, which takes a sustained move up. *Smaller crosses below bigger* is the mirror image and normally reads as weakness. A run reports crosses in the one direction you chose, not both.

**Candles** changes the answer, not just the presentation. EMA 20 on daily candles covers about a month of trading; EMA 20 on weekly candles covers about five months, so it crosses far less often and ignores moves the daily version reacts to. Weekly candles are stored separately from daily ones, so use **Sync weekly data** on the page before the first weekly run.

Only **completed** bars are checked, by the same rule as everywhere else: today's candle does not count until 16:00 IST, and this week's candle does not count until Friday 16:00 IST. *Completed sessions to check* — it reads *weeks* on the weekly setting — is how far back the window reaches, and a stock is reported if the cross happened on any bar inside it.

> **It reports the crossing, not the state.** A stock whose fast EMA has sat above its slow EMA for six months does not appear — it crossed long before your window. Only the bar where the two averages actually swapped places counts, and it is judged against the bar immediately before it. Worth knowing if you compare strategies: these are **true exponential** averages, seeded the way TradingView seeds `ta.ema`, while the separate **SMA golden cross** strategy compares **simple** averages, on daily candles only, with lengths taken from settings rather than from your request. The same 50/200 pair will not give you the same dates.

The separate **EMA 20/50 cluster cross** strategy is a fixed daily watchlist. It
requires EMA 20 and EMA 50 to each cross above EMA 200 within seven completed
stock sessions of one another, and keeps the paired signal visible for the
latest ten completed market sessions. Its results table shows how volume on
each crossover changed versus that stock's preceding 20-session average and
the nearest overhead high seen during the prior 60 sessions. These are context
fields, not entry, stop or target rules.

### The rally scanner

**`/rally`** looks for one specific shape, and it is worth stating the whole
sequence before the settings, because every rule exists to catch one step of
it:

> downtrend → base → volatility contraction → higher lows → resistance test →
> volume expansion → breakout

The point of the page is to find a stock **before** the last step. It therefore
reports a symbol at two different moments, and says which one you are looking
at:

| Verdict | What it means |
|---|---|
| **Early** | Still under resistance, but the base has gone quiet, the lows are stepping up, and the stock is already beating the index. This is the watch list. |
| **Breakout** | A completed weekly candle closed above the base's 26-week resistance on at least 1.8× the 20-week average volume, with the trend and entry-quality rules still holding. |

**Everything here is weekly.** A "bar" on this page is a completed NSE week, and
this week does not count until Friday 16:00 IST. Weekly candles are stored
separately from daily ones, so run **Sync weekly data** before the first scan or
every symbol comes back `NO_WEEKLY_DATA`. Each symbol needs **60 completed
weeks** (roughly fourteen months) before the scan can reach a verdict on it,
because the 50-week EMA emits nothing until fifty weeks have passed.

#### The score

Every candidate gets a **rally potential score** out of 100, built from five
buckets:

| Bucket | Points | What earns them |
|---|---|---|
| Base and contraction | 20 | An 8–30 week base, a falling ATR ratio, and volume drying up inside the base |
| Weekly trend | 20 | Close above both the 20W and 50W EMA, 20W rising, 50W flat-to-rising |
| Relative strength | 20 | How far the stock's 12-week return beats the Nifty's |
| Breakout and volume | 25 | The break itself, how much volume expanded, and higher lows |
| Entry quality and liquidity | 15 | How close the entry is to the breakout level, and average turnover |

The score is then banded:

| Score | Band |
|---|---|
| 85–100 | Explosive rally candidate |
| 75–84 | Strong rally candidate |
| 65–74 | Watch before breakout |

**An early setup is never banded "explosive."** A stock still inside its base
can reach 87 points arithmetically, but it has not yet done the one thing that
band is meant to describe. The band is capped at *strong* until the breakout
actually confirms. This is deliberate, and it is the only place in the app where
a displayed number is clamped rather than reported raw.

Anything scoring below **Minimum rally score** is not listed at all, so an empty
table is a real answer — *no qualified rally setups* — and not a failure. The
**Stage** dropdown narrows the report to just the early setups or just the
confirmed breakouts when you only want one of them.

#### Two numbers worth understanding

**ATR contraction ratio** is the current 20-week ATR divided by what it was ten
weeks earlier. Below 0.70 is a strong contraction, 0.70–0.85 is good, 0.85–1.00
is neutral, and above 1.00 means volatility is already expanding — the quiet
part is over. The ideal candidate goes quiet before the break, then expands.

**Relative strength** is the stock's 12-week return minus the Nifty's over the
same weeks. Twelve weeks is the same span as the ~60 trading days the daily form
of this idea uses; expressing it in weeks is what lets the whole strategy run on
one timeframe. A future leader usually starts outperforming before the price
breakout is obvious.

#### The exit plan is not a fixed target

Each row carries an entry, a stop, a **2R partial target** and a **trail
reference** (the weekly EMA 10). The intent is to take part of the position off
around 2R and trail the remainder below the weekly EMA 10, rather than closing
the whole thing at a fixed multiple — a fixed +10% exit is exactly what removes
you from the stock that was about to run 100%.

The stop is anchored to the **recent** pivot low, not the base's deepest point.
A 27-week base can be 15% deep, and anchoring there would make the 2R partial a
+30% target that never fills.

> These are levels the scanner computed, not advice. The app never places an
> order and has no opinion on position size.

### Optional — the daily scheduled scan

On **`/settings`** you can turn on an automatic daily scan. It is **off by default**, and set for 16:30 IST on weekdays.

Before it runs, it checks that a genuinely new completed Nifty 50 session exists — so it does nothing on a holiday rather than assuming every weekday is a trading day. If your Upstox token has expired, the run is marked blocked with `UPSTOX_AUTH_EXPIRED` and shown in the interface. It never loops or retries endlessly.

> **If you run more than one backend process**, only one of them should run the scheduler. Set `RUN_SCHEDULER=0` on the others, or use Windows Task Scheduler instead. There is no distributed lock across processes.

---

## Part 5 — Reading the results

Results are on **`/scans`**. Matching stocks only, by default.

| Column | What it means | How to read it |
|---|---|---|
| **Symbol** | The stock | — |
| **Setup date** | The day the setup fired | Always inside the last three sessions. One stock can have more than one. |
| **Bearish** | Rule 1 passed | Always true for a match — shown so you can confirm it. |
| **Fast count** | Rule 2, how many lanes | `2/3` or `3/3`. `3/3` is a more extreme stretch. |
| **Outside lanes** | Which EMAs were stretched | e.g. `10, 20` |
| **Direction** | Per lane | `UPPER ↑` or `LOWER ↓`. For a bearish setup this is normally `LOWER`. |
| **Stock 248-bar return** | Rule 4, the stock's year | Percentage points, e.g. `+18.40%` |
| **Nifty 248-bar return** | The market's year | Same period, same dates |
| **Alpha** | Rule 4, the difference | Must be positive. `+7.20%` means it beat the index by 7.20%. |
| **Latest data date** | Newest candle stored | If this is old, sync again. |

**Expand any row** to see the raw numbers behind the decision: for each of EMA 10, 20 and 50 you get the distance, the basis, the upper band and the lower band; plus the EMA 200 and 800 distances and the setup candle's open, high, low and close.

That expansion exists so you can **audit the decision** — every match can be checked by hand without re-running anything.

### Filters and export

Filter by setup date, by 2/3 versus 3/3, by direction, by minimum alpha, or by symbol. **Export CSV** saves exactly what you are looking at.

> The export escapes any value starting with `=`, `+`, `-` or `@` so that opening it in Excel cannot execute anything. Because every number is sign-prefixed, most cells legitimately start with `+` and will appear with a leading apostrophe in the raw file. That is the protection working.

### If the scan says PARTIAL

`PARTIAL` means some stocks scanned and some failed — usually a data problem for specific symbols. The banner says so plainly and the failures are listed in diagnostics. **A partial scan is never presented as a success.**

---

## Part 6 — When a stock is skipped

Skipped stocks appear on **`/diagnostics`**, never silently dropped. A stock missing from your results always has a reason attached.

| Code | Meaning | What to do |
|---|---|---|
| `NO_MATCH` | Everything computed fine, no setup fired | Nothing — this is the normal outcome for most stocks. |
| `INSUFFICIENT_HISTORY_EMA800` | Not enough history for an 800-day EMA | Common for recent listings. Nothing to fix; the stock cannot be scanned. |
| `INSUFFICIENT_HISTORY_BANDS` | Fewer than 20 usable distance values | Sync more history. |
| `INSUFFICIENT_HISTORY_COMPARISON` | Less than 248 bars for the alpha comparison | Sync more history. |
| `NO_SESSION_IN_WINDOW` | No candle on any of the three sessions | Often a suspended or illiquid stock. |
| `MISSING_BENCHMARK_ALIGNMENT` | Nifty 50 has no usable close on the anchor date | Sync the benchmark. |
| `NO_DATA` | Nothing stored for this stock | Run a sync. |
| `STALE_LATEST_CANDLE` | Newest candle is older than the window | Run a sync. |
| `DUPLICATE_CANDLES` | Two candles for the same date | A data problem — the stock is failed rather than silently de-duplicated. |
| `INVALID_CANDLE_DATA` | Non-finite or non-positive prices | Bad data from the provider. |
| `INSTRUMENT_NOT_FOUND` | Symbol does not resolve | Refresh instruments, check the spelling. |
| `INSTRUMENT_AMBIGUOUS` | Several stocks match | Pick one explicitly on the watchlist page. |
| `UPSTOX_AUTH_EXPIRED` | Token expired | Reconnect Upstox. |
| `UPSTOX_NOT_CONNECTED` | Never connected | Connect Upstox. |
| `PROVIDER_RATE_LIMITED` | Upstox throttled us | Wait and retry. |
| `PROVIDER_UNAVAILABLE` | Upstox is down or erroring | Wait and retry. |
| `BENCHMARK_NOT_RESOLVED` | Nifty 50 not found in the instrument master | Refresh instruments. |
| `SCAN_ALREADY_RUNNING` | A scan for this watchlist is in flight | Wait for it to finish. |

> **One distinction worth understanding.** `INSUFFICIENT_HISTORY_EMA800` means the EMA 800 **could not be calculated at all**. A stock whose EMA 800 calculated fine but sits above the close simply fails rule 3 and reports `NO_MATCH`. These are kept separate on purpose — one is a data-coverage gap, the other is the strategy working as designed, and conflating them would make a missing-data problem look like a strategy rejection.

---

## Part 7 — How it is built

![Architecture](images/architecture.svg)

The single most important structural decision: **the scanner engine is pure**. It imports nothing from FastAPI, SQLAlchemy or Upstox. It takes candles in and returns verdicts out.

That is why the same code runs against live Upstox data, against an uploaded CSV, and inside unit tests, with no branching between them. There is exactly one implementation of the strategy in the codebase, so live results and CSV results cannot drift apart.

### What happens when you press "Run scan"

![Scan flow](images/scan-flow.svg)

One step in there deserves explanation, because it looks wasteful:

> **Step 5 loads each stock's entire stored history, never a truncated slice.** A TradingView-compatible EMA is seeded once at the start of the series and then computed forward, each value depending on the one before it. Feeding in a shorter series changes the seed, which changes every value after it, which would silently change the EMA 200 and EMA 800 numbers. Loading everything costs memory (about 573 MB for 500 stocks) and buys correctness.

### The layout

| Layer | Where | What lives there |
|---|---|---|
| Frontend | `apps/web/` | Next.js pages, components, typed API client |
| API routes | `services/scanner/app/api/v1/routes/` | One file per resource |
| API contract | `services/scanner/app/api/v1/schemas.py` | The Pydantic models the frontend mirrors |
| Orchestration | `services/scanner/app/services/` | `instrument_service`, `sync_service`, `scan_service`, `scheduler` |
| **Scanner engine** | `services/scanner/app/scans/engine.py` | The four rules |
| Indicators | `services/scanner/app/indicators/` | `ema.py`, `distance.py`, `bollinger.py` |
| Market calendar | `services/scanner/app/scans/calendar.py` | Which sessions are complete |
| Providers | `services/scanner/app/data_providers/` | `upstox.py`, `csv_provider.py`, behind one interface |
| Auth | `services/scanner/app/auth/` | OAuth, token encryption, token store |
| Database | `services/scanner/app/db/` | Models, repositories, session |
| Migrations | `services/scanner/migrations/` | Alembic |
| Settings | `services/scanner/app/core/config.py` | Every tunable value, in one place |
| Error codes | `services/scanner/app/core/errors.py` | The `ErrorCode` list from Part 6 |

### Where your token lives

The Upstox access token is encrypted before it is written to the database, and it never leaves the backend. It is never placed in a URL, a log line, an error message, or anything sent to the browser. The client secret and the one-time authorisation code are handled the same way. There are tests that drive the real login flow with logging turned up to DEBUG and assert that none of the three appear anywhere.

---

## Part 8 — What is deliberately not built

Do not go looking for these — they were intentionally left out, and adding them would change what the tool is.

- **No order placement.** No buy, no sell, no modify, no cancel.
- **No stop-loss, target, or position sizing.**
- **No breakout monitoring** after the setup fires.
- **No bullish version** of the setup.
- **No intraday data.** Daily candles only.
- **No watchlist rename.** The API has no rename endpoint. Renaming by delete-and-recreate would change the watchlist id and break the scheduled-scan link and stored scan history, so it was left out rather than faked.

### Things that are built but unverified

Stated plainly so you know where the edges are:

| Item | Status |
|---|---|
| **Live TradingView chart parity** | **Not verified.** The maths is proven against a hand-derived reference implementation of Pine's documented formulas and a fixture suite. Comparing against a live chart is a manual step — [PARITY.md](PARITY.md) lists exactly what to check. |
| **Whether Upstox daily data is split/bonus adjusted** | **Not verified.** This is the most likely cause of a mismatch against TradingView. See [DATA_NOTES.md](DATA_NOTES.md). |
| **PostgreSQL** | The test suite runs on SQLite; the PostgreSQL DDL is verified by compiling it, and CI runs the migration against a real PostgreSQL. Your `alembic upgrade head` is the first live run on this machine. |

---

## Part 9 — Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `password authentication failed` from `psql` | Wrong PostgreSQL password | Fix the password in `DATABASE_URL` in `.env`. |
| `no such table: ...` at startup | Migrations never ran | `cd services\scanner` then `..\..\.venv\Scripts\python.exe -m alembic upgrade head` |
| Upstox login returns an error | Redirect URL mismatch | It must be exactly `http://localhost:8000/api/v1/auth/upstox/callback` |
| Everything says "Reconnect Upstox" each morning | Working as designed | Tokens die at 03:30 IST; there is no refresh token. Reconnect. |
| Scan returns nothing at all | Usually no data yet | Run **Sync data**, then check `/diagnostics` for the real reason. |
| Lots of `INSUFFICIENT_HISTORY_EMA800` | Not enough history | Needs 800+ sessions. Recent listings can never match. |
| `.ps1` scripts will not run | PowerShell execution policy | `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` |
| Port 8000 or 3000 in use | Something else is running | Stop it, or pass `--port` / set `PORT`. |
| Frontend tests fail with `ERR_MODULE_NOT_FOUND` | Corrupt npm install (a known Windows `EPERM` issue) | Delete `apps/web/node_modules` and `package-lock.json`, then `npm install`. |
| MIXED filter always empty | Expected | See the note in Part 2 — MIXED is effectively unreachable in real data. |

---

## Part 10 — Quick reference

### Commands

| Task | Command | Run from |
|---|---|---|
| Create tables | `..\..\.venv\Scripts\python.exe -m alembic upgrade head` | `services\scanner` |
| Start backend | `..\..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000` | `services\scanner` |
| Start frontend | `npm run dev` | `apps\web` |
| Start both | `.\scripts\run_local.ps1` | repo root |
| Backend tests | `..\..\.venv\Scripts\python.exe -m pytest -q` | `services\scanner` |
| Frontend tests | `npm run test` | `apps\web` |
| Lint / types | `..\..\.venv\Scripts\python.exe -m ruff check .` and `-m mypy app` | `services\scanner` |
| Benchmark | `..\..\.venv\Scripts\python.exe tools\run_benchmark.py --symbols 500 --bars 1500` | `services\scanner` |
| Generate encryption key | `.venv\Scripts\python.exe scripts\generate_key.py` | repo root |
| Export API schema | `..\..\.venv\Scripts\python.exe tools\export_openapi.py openapi.json` | `services\scanner` |

### Pages

| Page | Purpose |
|---|---|
| `/` | Connection status, sync, run scan, data freshness |
| `/watchlists` | Build and edit watchlists, resolve symbols |
| `/scans` | Matches, filters, row detail, CSV export |
| `/backtests` | Replay any registered strategy over stored candles with equity, drawdown, monthly returns and signal metrics |
| `/ema-crossover` | Two-EMA crossover scan on daily or weekly candles |
| `/rally` | Weekly rally setups, scored and ranked, before and after the breakout |
| `/diagnostics` | Skipped stocks and why |
| `/csv` | Offline scan from an uploaded file |
| `/settings` | The optional daily scheduled scan |

### Key settings

All in `services/scanner/app/core/config.py`, overridable in `.env`.

| Setting | Default | What it controls |
|---|---|---|
| `comparison_bars` | 248 | Bars used for the alpha comparison |
| `lookback_sessions` | 3 | How many completed sessions are searched |
| `bb_period` | 20 | Bollinger Band window |
| `bb_stddev` | 2.0 | Band width in standard deviations |
| `minimum_fast_lanes` | 2 | Lanes required outside their bands |
| `backfill_years` | 6 | Initial history depth |
| `market_close_finalization_hhmm` | `16:00` | When today's candle counts as complete |
| `schedule_enabled` | `false` | The daily automatic scan |

### Live API docs

With the backend running, **http://localhost:8000/docs** is the authoritative, always-current API reference.

### The other documents

| Document | Read it when |
|---|---|
| [SETUP.md](SETUP.md) | You want the setup detail this guide summarises |
| [OPERATIONS.md](OPERATIONS.md) | Day-to-day running, backups, scheduling |
| [ARCHITECTURE.md](ARCHITECTURE.md) | You are about to change the code |
| [PARITY.md](PARITY.md) | You want to verify the maths against TradingView |
| [DATA_NOTES.md](DATA_NOTES.md) | A number looks wrong |
| [PERFORMANCE.md](PERFORMANCE.md) | You care about speed and memory at scale |
| [UPSTOX.md](UPSTOX.md) | Anything about the Upstox connection |
