# Architecture

Read this before changing the code. It explains what the layers are, which
direction dependencies are allowed to point, and why the scanner engine is kept
deliberately ignorant of everything around it.

**Contents**

1. [The one rule](#1-the-one-rule)
2. [The layers](#2-the-layers)
3. [Why the engine has no framework dependencies](#3-why-the-engine-has-no-framework-dependencies)
4. [The market data provider interface](#4-the-market-data-provider-interface)
5. [The scan request flow](#5-the-scan-request-flow)
6. [Database schema overview](#6-database-schema-overview)
7. [The error contract](#7-the-error-contract)
8. [The API surface](#8-the-api-surface)
9. [The frontend](#9-the-frontend)

---

## 1. The one rule

> **Dependencies point inwards. The innermost layer — the scanner engine —
> depends on nothing but Python, NumPy and pandas.**

Everything else in this document follows from that.

---

## 2. The layers

```
        ┌─────────────────────────────────────────────┐
        │  apps/web            Next.js UI             │  knows: HTTP + JSON
        └────────────────────┬────────────────────────┘
                             │ fetch()
        ┌────────────────────▼────────────────────────┐
        │  app/api/v1         FastAPI routers,        │  knows: HTTP, schemas,
        │                     Pydantic schemas        │         services
        └────────────────────┬────────────────────────┘
                             │ function calls
        ┌────────────────────▼────────────────────────┐
        │  app/services       sync, scan orchestration│  knows: db, providers,
        │                     scheduler               │         engine
        └───────┬───────────────────────┬─────────────┘
                │                       │
    ┌───────────▼──────────┐  ┌─────────▼──────────────┐
    │ app/db               │  │ app/data_providers     │
    │ models, session,     │  │ Upstox, CSV,           │
    │ repositories         │  │ instrument master      │
    │ app/auth             │  │ (behind one interface) │
    └───────────┬──────────┘  └─────────┬──────────────┘
                │                       │
        ┌───────▼───────────────────────▼─────────────┐
        │  app/scans          the pure engine          │  knows: nothing
        │  app/indicators     EMA, distance, Bollinger │  but numpy/pandas
        │  app/core           config, error codes      │
        └─────────────────────────────────────────────┘
```

| Layer | Directory | Responsibility | May import |
| --- | --- | --- | --- |
| **Engine** | [app/scans](../services/scanner/app/scans), [app/indicators](../services/scanner/app/indicators) | Evaluate a selected strategy over candles. Pure functions over pandas objects. | `numpy`, `pandas`, `app.core` |
| **Core** | [app/core](../services/scanner/app/core) | Configuration ([config.py](../services/scanner/app/core/config.py)) and error codes ([errors.py](../services/scanner/app/core/errors.py)). | stdlib, pydantic |
| **Persistence** | [app/db](../services/scanner/app/db) | SQLAlchemy models, session handling, repositories. | `app.core`, SQLAlchemy |
| **Providers** | [app/data_providers](../services/scanner/app/data_providers) | Talk to Upstox / parse CSVs; normalise into `NormalizedCandle`. | `app.core`, httpx |
| **Auth** | [app/auth](../services/scanner/app/auth) | Upstox OAuth, Fernet encryption, token storage. | `app.core`, `app.db`, cryptography |
| **Services** | [app/services](../services/scanner/app/services) | Orchestration: fetch → store → scan → persist. The only layer that combines the ones below it. | everything below |
| **API** | [app/api/v1](../services/scanner/app/api/v1) | HTTP routing, request validation, response serialisation, error rendering. | services, schemas |
| **UI** | [apps/web](../apps/web) | Presentation. Talks to the API over HTTP and nothing else. | — |

A layer may import from the layers **below** it. It may never import from the
layers above. If you find yourself wanting `app/indicators` to import
`app/db`, the design has gone wrong — pass the data in as an argument instead.

---

## 3. Why the engine has no framework dependencies

### Strategy architecture

Market-data sync resolves instruments and stores candles in the timeframe
declared by the selected strategy. Daily and weekly rows live in separate
tables and repositories. A later scan selects an evaluator from
`app/scans/strategies.py` and reads only that strategy's timeframe without
another provider request. The registry is the single backend catalog used by
manual scans, CSV scans, scheduled scans, and `GET /api/v1/strategies`.

Each `scan_runs` row stores `strategy_id` and a snapshot of its fixed strategy
configuration. Result payloads store the values that caused each decision, so
historical results are rendered from persisted evidence rather than recomputed
with whichever strategy is current. The frontend mirrors the strategy ID union
and chooses its result table from the ID stored on the run.

The available evaluators are:

| Strategy ID | Evaluator | Match rule |
| --- | --- | --- |
| `purple_setup` | `app/scans/engine.py` | The four Purple Setup conditions below. |
| `ema_golden_cross` | `app/scans/golden_cross.py` | Previous stock bar `fast SMA <= slow SMA`, current completed bar `fast SMA > slow SMA`; the averages are simple, not exponential, despite the strategy id. Defaults are 50/200 and each run stores its selected periods. |
| `daily_ema_pullback` | `app/scans/ema_pullback.py` | EMA 50 pullback inside an EMA 50/200 uptrend with RSI and ATR risk levels. |
| `about_to_breakout` / `breakout_confirmed` | `app/scans/breakout.py` | Daily technical watch and confirmed 20-session breakout stages. |
| `weekly_trendline_breakout` | `app/scans/weekly_trendline.py` | Latest completed weekly close breaks a descending line supported by at least three prior pivot-high touches. |
| `ema_crossover` | `app/scans/ema_crossover.py` | The completed bar on which the fast EMA first sits strictly above (or, for `below`, strictly under) the slow one; both lengths, the direction and a daily or weekly timeframe come from the request, and the averages are true exponential ones from `app/indicators/ema.py`, not the simple averages `ema_golden_cross` compares. |
| `ema_cluster_cross` | `app/scans/ema_cluster_cross.py` | EMA 20 and EMA 50 each cross above EMA 200 no more than seven completed stock sessions apart, with both events inside the latest ten-session window. Results persist crossover-volume changes versus the prior 20-session average and the nearest overhead high from the prior 60 sessions. |
| `weekly_rally_setup` | `app/scans/rally.py` | A weekly Stage-2 base, reported at two points: `RALLY_SETUP_EARLY` while price is still within 3% under its 26-week resistance with range and volume contracting, and `RALLY_BREAKOUT_CONFIRMED` once a weekly close clears that resistance on at least 1.8x the 20-week average volume. Both carry a 0-100 score; anything under `rally_minimum_score` is not reported at all. |
| `alpha_momentum_compounder` | `app/scans/amc.py` | Leaders in the selected universe with a confirmed daily breakout or EMA 10/20 reclaim, ranked on a fixed 100-point technical, industry and Upstox earnings score. Only scores of 80 or higher are reported. |
| `gap_up_momentum` | `app/scans/gap_up_momentum.py` | Stocks whose latest completed session opened above the previous close, ranked by opening-gap percentage. |

### What the engine decides

For reference while reading the code, a candle qualifies when **all four** of
these hold on that one daily bar:

| # | Condition | Precisely |
| --- | --- | --- |
| 1 | Bearish candle | `close < open`. A doji does not qualify. |
| 2 | Fast lanes stretched | At least `minimum_fast_lanes` (2) of `distance_10 / distance_20 / distance_50` sit **strictly** outside their own 20-bar, 2.0-sigma bands. `UPPER`, `LOWER` and `MIXED` all qualify; it is a per-bar state, not a crossover. |
| 3 | **Long-term uptrend** | **`distance_200 > 0` AND `distance_800 > 0`** — the close is **above** both the 200-period and the 800-period EMA. Strict, so exactly zero fails; a close below *either* slow EMA disqualifies. |
| 4 | Out-performing the index | `alpha = stock_return − nifty_return > 0` over `comparison_bars` (248) of the **stock's own** trading bars. |

Rules 3 and 4 are the trend and relative-strength filters: together they
restrict matches to a short-term pullback inside a strong long-term uptrend in
a market-beating stock, rather than one more down day in something already
falling.

The parameters behind those thresholds are `ScannerSettings` in
[config.py](../services/scanner/app/core/config.py) — the engine reads them, it
does not hard-code them.

### The dependency rule

[app/scans/engine.py](../services/scanner/app/scans/engine.py) imports
`numpy`, `pandas`, `app.core.config`, `app.core.errors`, `app.indicators` and
`app.scans.types`. It imports **no FastAPI, no SQLAlchemy, no httpx, no Upstox
client**. That is enforced by review, and it buys four concrete things.

**1. It is testable without infrastructure.** A unit test builds a list of
`Candle` dataclasses in memory and calls the engine. No database, no HTTP
mocking, no event loop, no fixtures that need PostgreSQL running. Tests run in
milliseconds, which means they get run.

**2. It is provable against TradingView.** A parity test can load a CSV of
known candles, run the engine, and compare against values read off a
TradingView chart. If the engine needed a database session to run, that test
would be an integration test and nobody would write it.

**3. Data source and decision are separable.** The same engine evaluates
candles that came from Upstox, from a CSV upload, or from a fixture file. Only
the code that *fetches* candles differs.

**4. The decision logic stays auditable.** When a match looks wrong, there is
exactly one file to read, and it contains no I/O to reason about. Every
`SetupCandle` also carries the raw values used to decide — every lane's
distance, basis, upper band, lower band and direction, plus both returns and
the anchor date — so a match can be re-checked by hand without re-running
anything.

The engine's contract is in
[app/scans/types.py](../services/scanner/app/scans/types.py): it consumes
`Candle` sequences and returns `SymbolScanResult` objects. Both are frozen
dataclasses with no framework types in them.

A related discipline lives in the indicators: they reproduce Pine Script's
`ta.ema` seeding and Pine's population (`ddof=0`) standard deviation by hand,
rather than using `pandas.Series.ewm` or `Series.std`, because those defaults
are subtly different functions and the difference is large enough to move a
histogram across a band. The reasoning is written out in the docstrings of
[ema.py](../services/scanner/app/indicators/ema.py) and
[bollinger.py](../services/scanner/app/indicators/bollinger.py).

---

## 4. The market data provider interface

Everything provider-specific — Upstox URL shapes, response quirks, CSV column
parsing — lives behind one abstract class in
[app/data_providers/base.py](../services/scanner/app/data_providers/base.py):

```python
class MarketDataProvider(abc.ABC):
    name: ProviderName

    @abc.abstractmethod
    async def fetch_instruments(self) -> list[InstrumentRecord]: ...

    @abc.abstractmethod
    async def fetch_daily_candles(
        self, instrument_key: str, symbol: str, from_date: date, to_date: date
    ) -> list[NormalizedCandle]: ...

    async def fetch_daily_candles_many(
        self, requests: Sequence[DailyCandleRequest], *, max_concurrency: int
    ) -> list[DailyCandleResult]: ...

    async def fetch_weekly_candles(
        self, instrument_key: str, symbol: str, from_date: date, to_date: date
    ) -> list[NormalizedCandle]: ...

    async def aclose(self) -> None: ...
```

Two data types cross the boundary:

- **`InstrumentRecord`** — one row of an instrument master: provider,
  instrument key, exchange, segment, symbol, name, instrument type, ISIN,
  active flag, plus the untouched provider payload in `raw_metadata`.
- **`NormalizedCandle`** — one normalized OHLCV candle. `session_date` is the
  NSE trading date derived from `timestamp` in `Asia/Kolkata`; `timestamp` is
  always timezone-aware.

The sync service depends on this interface, never on `UpstoxProvider`. The
multi-instrument method defaults to the existing per-symbol method, so CSV and
test providers need no bulk implementation. Upstox overrides it with OHLC V3
batches for finalized incremental daily syncs.

### Contract every provider must honour

`fetch_daily_candles` must return candles that are:

1. within `[from_date, to_date]`,
2. **sorted ascending** by `session_date`,
3. **free of duplicate** session dates,
4. daily rows are completed sessions; weekly sync may retain the forming week,
   but the weekly completion window excludes it until Friday finalization.

It must raise `ProviderError` for transport and provider failures (with
`retryable` set correctly, since that drives the backoff policy) and
`AuthExpiredError` when the access token is no longer valid.

### Adding a provider

1. Create `app/data_providers/<name>.py` with a class subclassing
   `MarketDataProvider`, and add a member to `ProviderName`.
2. Map the provider's response onto `NormalizedCandle` and `InstrumentRecord`.
   **Do all normalisation here.** No layer above may contain an
   `if provider == "X"` branch — the moment one appears, the abstraction has
   failed.
3. Convert every provider-specific failure into `ProviderError` /
   `AuthExpiredError` with the right `ErrorCode`.
4. Derive `session_date` in `Asia/Kolkata`, not in UTC and not in the server's
   local zone. Getting this wrong shifts every candle by a day near midnight.
5. Add tests under `tests/provider/` using `respx` to fake the HTTP layer —
   never hit the real API in a test.
6. Wire it into whatever selects the active provider, and document its settings
   in [docs/SETUP.md](SETUP.md#8-environment-variable-reference).

The existing [csv_provider.py](../services/scanner/app/data_providers/csv_provider.py)
is a working second implementation and the best template to copy.

---

## 5. The scan request flow

```mermaid
sequenceDiagram
    participant UI as Next.js UI
    participant API as FastAPI router
    participant SVC as Scan service
    participant DB as PostgreSQL
    participant UP as Upstox

    UI->>API: POST /api/v1/scans {watchlistId, strategyId, sync}
    API->>SVC: run_scan(...)

    opt sync = true
        SVC->>DB: read stored token (decrypt)
        alt token expired
            SVC-->>API: AuthExpiredError
            API-->>UI: 401 UPSTOX_AUTH_EXPIRED
        else token valid
            SVC->>UP: fetch finalized daily OHLC batches (historical fallback for gaps)
            UP-->>SVC: candles
            SVC->>DB: upsert candles
        end
    end

    SVC->>DB: load benchmark sessions -> scan window
    SVC->>DB: load candles for each instrument + Nifty 50
    SVC->>SVC: resolve strategy from registry
    Note over SVC: strategy evaluator - pure, no I/O
    SVC->>DB: persist ScanRun strategy + ScanResult evidence
    SVC-->>API: ScanOut
    API-->>UI: 200 ScanOut (or 202 + pollUrl if backgrounded)
```

Reading the diagram in words:

1. The UI posts a scan request naming a watchlist.
2. If `sync` is true, the service fetches fresh candles from Upstox and upserts
   them. An expired token stops the request here with a `401` —
   deliberately, rather than silently scanning stale data.
3. The **scan window** is derived from the *benchmark's* completed sessions.
   Nifty 50 traded on exactly the days the market was open, so weekends,
   holidays and unplanned closures fall out for free without a holiday table.
   See [app/scans/calendar.py](../services/scanner/app/scans/calendar.py).
4. Candles for each instrument, plus the benchmark, are loaded from PostgreSQL.
5. The engine evaluates them. **This step touches nothing external** — no
   database handle, no HTTP client. It is a function from candles to verdicts.
6. Results are persisted so a scan can be re-read later without recomputation,
   and returned.

Fundamental Growth scans also persist normalized quarterly income statements
and key ratios by ISIN. Snapshots younger than `FUNDAMENTAL_CACHE_TTL_HOURS`
are reused; missing or expired snapshots are refreshed through the provider's
process-wide request pacer before scoring. Scan-result evidence remains the
historical record of the values used for each completed run.

A scan that finishes quickly is returned inline as `200`. A longer one returns
`202` with a `pollUrl` the client polls until the status leaves `PENDING` /
`RUNNING`.

---

## 6. Database schema overview

Ten tables, defined in
[app/db/models.py](../services/scanner/app/db/models.py) and created by the
migrations in [migrations/versions](../services/scanner/migrations/versions).
That file is the authority; this table is the map.

| Table | Holds | Notes |
| --- | --- | --- |
| `instruments` | The local copy of the provider's instrument master. | Unique on `instrument_key`. Indexed on `symbol`, on `isin`, and on `(symbol, exchange, active)` — the three ways a symbol gets resolved. |
| `daily_candles` | Every completed daily candle for every instrument you follow. | Unique per instrument per session date, which is what makes sync an **upsert** rather than an append. The bulk of the database by far. |
| `weekly_candles` | Upstox one-week OHLCV rows, including the currently forming provider week. | Kept separate from daily candles. Weekly strategies only evaluate a week after Friday's configured 16:00 IST finalization. |
| `watchlists` | Named universes. | Unique name. |
| `watchlist_instruments` | Which instruments are in which watchlist. | The join table; unique per `(watchlist, instrument)`. |
| `scan_runs` | One row per scan: strategy identity/config, status, source, timings, the settings used, summary counts. | Indexed by strategy, watchlist and by `(status, created_at)` so history queries stay cheap. |
| `scan_results` | One row per instrument per scan: matched or not, the setups found, the diagnostic code if not. | Unique per `(scan_run, instrument)`. |
| `upstox_tokens` | The encrypted Upstox access token. | One row per provider. The ciphertext is Fernet, keyed by `TOKEN_ENCRYPTION_KEY`; plaintext exists only in memory. |
| `oauth_states` | Short-lived one-time state values for in-flight OAuth logins. | Expire after `OAUTH_STATE_TTL_SECONDS`. Their job is to prove a callback belongs to a login this server started. |
| `schedule_config` | The scheduled-scan settings and the outcome of the last run. | Read `last_run_error_code` — it is how a silently-blocked scheduler is discovered. |
| `provider_sync_state` | Bookkeeping such as when the instrument master was last refreshed. | Keyed by a string `key`. |

Two structural points worth internalising:

- **Candles are stored per instrument key, not per ticker symbol.** Symbols get
  reused and renamed; instrument keys do not. See
  [docs/DATA_NOTES.md](DATA_NOTES.md#symbol-changes-and-isin-reconciliation).
- **Scan results are stored, not recomputed.** A scan is a record of what the
  engine decided at a moment in time, including the settings it used. Re-reading
  an old scan never re-runs the engine, so history stays stable even after you
  change a parameter.

Schema changes are made **only** through Alembic migrations — see
[docs/SETUP.md](SETUP.md#9-database-migrations-and-resets) and
[CONTRIBUTING.md](../CONTRIBUTING.md#adding-a-database-migration).

---

## 7. The error contract

Every deliberate, client-visible failure is an `AppError` carrying a **stable
machine-readable code**, and is rendered in exactly one shape:

```json
{
  "error": {
    "code": "INSUFFICIENT_HISTORY_EMA800",
    "message": "Not enough completed daily history for EMA 800.",
    "details": {}
  }
}
```

| Field | Contract |
| --- | --- |
| `code` | A member of `ErrorCode`. **Stable** — clients may branch on it. Changing or removing one is a breaking API change. |
| `message` | Human-readable, safe to show a user. May be reworded freely; never parse it. |
| `details` | Optional structured context (which symbol, how many bars were found). Shape varies by code. |

The same codes do double duty as **scan diagnostics**: a symbol that produced
no match gets a `DiagnosticOut` with the same `code` vocabulary, so
"why did this request fail" and "why did this symbol not match" are one
vocabulary rather than two.

Defined in
[app/core/errors.py](../services/scanner/app/core/errors.py), which also holds
`DIAGNOSTIC_MESSAGES`, the single source of the human-readable text.

Exception classes and their HTTP status codes:

| Class | Status | Default code |
| --- | --- | --- |
| `AppError` | 400 | `INTERNAL_ERROR` |
| `NotFoundError` | 404 | `NOT_FOUND` |
| `ConflictError` | 409 | `CONFLICT` |
| `ValidationError` | 422 | `VALIDATION_ERROR` |
| `RateLimitedError` | 429 | `RATE_LIMITED` |
| `AuthExpiredError` | 401 | `UPSTOX_AUTH_EXPIRED` |
| `NotConnectedError` | 401 | `UPSTOX_NOT_CONNECTED` |
| `ProviderError` | 502 | `PROVIDER_UNAVAILABLE` (also carries `retryable` and `retry_after`, which drive the backoff policy) |

**Rules when adding a failure mode:** add a code to `ErrorCode` rather than
raising a bare `HTTPException`; add its text to `DIAGNOSTIC_MESSAGES`; never
put a secret, a token or a raw provider payload in `message` or `details`.

---

## 8. The API surface

Everything is under `/api/v1` except `/health`. Request and response bodies are
**camelCase**; requests also accept snake_case. The Pydantic contract is
[app/api/v1/schemas.py](../services/scanner/app/api/v1/schemas.py), and the
typed client the UI actually uses is
[apps/web/lib/api/endpoints.ts](../apps/web/lib/api/endpoints.ts).

The live, generated, always-correct list is at
**<http://localhost:8000/docs>** while the backend is running.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/health` | Liveness plus a database check. |
| `GET` | `/api/v1/auth/upstox/status` | Whether Upstox is configured/connected, and when the token expires. |
| `GET` | `/api/v1/auth/upstox/start` | Redirects the browser to Upstox's consent page. |
| `GET` | `/api/v1/auth/upstox/callback` | Where Upstox returns. **Must equal `UPSTOX_REDIRECT_URI`.** |
| `DELETE` | `/api/v1/auth/upstox/connection` | Delete the stored token. |
| `POST` | `/api/v1/instruments/refresh` | Re-download the instrument master. |
| `GET` | `/api/v1/instruments/search?q=&limit=` | Resolve a symbol; returns candidates. |
| `GET`/`POST` | `/api/v1/watchlists` | List / create watchlists. |
| `GET`/`DELETE` | `/api/v1/watchlists/{id}` | Read / delete one. |
| `PUT` | `/api/v1/watchlists/{id}/symbols` | Replace the symbol set (accepts symbols and/or instrument keys). |
| `POST` | `/api/v1/data/sync` | Fetch and upsert candles. `{"full": true}` triggers the six-year backfill. |
| `GET` | `/api/v1/data/status` | Per-instrument data freshness, benchmark session, latest completed session. |
| `POST` | `/api/v1/scans` | Run a scan. `200` with the result, or `202` with a `pollUrl`. |
| `GET` | `/api/v1/scans` | Scan history. |
| `GET` | `/api/v1/scans/latest` | The most recent scan. |
| `GET` | `/api/v1/scans/{id}` | One scan, including matches and diagnostics. |
| `POST` | `/api/v1/scans/csv` | Scan an uploaded CSV instead of Upstox data (multipart). |
| `POST` | `/api/v1/backtests` | Replay one registered strategy over stored history and return standardized signal outcomes, metrics and chart series. |
| `GET`/`PUT` | `/api/v1/schedule` | Read / change the scheduled-scan settings. |

---

## 9. The frontend

[apps/web](../apps/web) is a **Next.js 15** application (App Router) in
**TypeScript**, styled with **Tailwind CSS**, using shadcn-style components
built on Radix primitives, and **SWR** for data fetching and revalidation.
Tests run under **Vitest** with Testing Library.

The routes, all client-rendered against the API:

| Path | Page |
| --- | --- |
| `/` | Dashboard — connection state, sync, run a scan. |
| `/watchlists` | Build and edit the universe. |
| `/scans` | Scan history and matches. |
| `/backtests` | Historical strategy replay, KPI charts and signal ledger. |
| `/ema-crossover` | Configurable EMA crossover scan, daily or weekly. |
| `/rally` | Weekly rally-setup scan: score, stage filter, ranked shortlist. |
| `/diagnostics` | Why symbols did not match. |
| `/csv` | Scan an uploaded CSV, no Upstox token required. |
| `/settings` | Scheduled-scan settings. |

Two conventions matter:

**All backend access goes through [lib/api](../apps/web/lib/api).** `client.ts`
holds the fetch wrapper (base URL, timeouts, error unwrapping); `endpoints.ts`
holds exactly one typed function per backend endpoint; `types.ts` mirrors the
Pydantic schemas. Components call those functions and never build a URL or call
`fetch` themselves. When the API contract changes, the diff is confined to
those three files.

**The frontend holds no secrets.** Its only configuration is
`NEXT_PUBLIC_API_BASE_URL`. Anything prefixed `NEXT_PUBLIC_` is compiled into
the browser bundle and is public. The Upstox client secret and the token
encryption key exist only in the backend `.env`, and the access token never
leaves the backend — the browser only ever sees whether a connection exists and
when it expires.
