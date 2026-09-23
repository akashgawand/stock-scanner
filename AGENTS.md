# Purple Scanner: AI Working Guide

This file is the first source of project instructions for coding agents. Read it before
changing the repository. It maps requests to the files that own the behavior and links to
the detailed human documentation.

## 1. Project purpose and boundaries

Purple Scanner is a local, multi-strategy NSE decision-support application. It uses completed
daily and weekly market candles, Upstox market and fundamental data, and locally stored scan
results. The frontend is a Next.js application and the backend is a FastAPI service backed by
PostgreSQL.

The current strategy catalog is defined in
`services/scanner/app/scans/strategies.py`. Treat that registry as authoritative; some older
introductory prose still focuses on the original purple setup.

Hard product boundaries:

- Never place, modify, or cancel broker orders from this repository.
- Never add paper-trading or portfolio-ledger behavior as an incidental scanner change.
- Use completed NSE sessions. Derive market dates in `Asia/Kolkata`.
- Treat output as scan evidence and a trade-planning aid, never as guaranteed returns.
- Never commit secrets, tokens, credentials, real account identifiers, or `.env` contents.
- Anything named `NEXT_PUBLIC_*` is visible to the browser and cannot contain a secret.

## 2. Source-of-truth order

When code and prose disagree, inspect them in this order:

1. Database migrations and models for persisted structure.
2. Pydantic schemas for the backend API contract.
3. The strategy registry and pure strategy modules for scan behavior.
4. Backend services and routes for orchestration.
5. Frontend API types and endpoint wrappers for browser integration.
6. Tests for expected edge cases and compatibility.
7. Documentation for explanations and operating procedures.

Do not silently preserve a contradiction. Make the behavior and the relevant documentation
agree in the same change.

## 3. Read before working

| Task | Read first |
| --- | --- |
| Set up or run the project | `README.md`, then `docs/SETUP.md` |
| Understand system boundaries and data flow | `docs/ARCHITECTURE.md` |
| Change code or tests | `CONTRIBUTING.md` |
| Work in the Next.js app | This file, then `apps/web/AGENTS.md` |
| Change Upstox behavior | `docs/UPSTOX.md` and `docs/DATA_NOTES.md` |
| Change indicator mathematics | `docs/PARITY.md` and the indicator docstrings |
| Change synchronization, scheduling, presets, or backups | `docs/OPERATIONS.md` |
| Work on performance | `docs/PERFORMANCE.md` |
| Understand the swing-strategy rationale | `docs/SWING_TRADING_RESEARCH.md` |

## 4. Repository map

```text
purple-scanner/
|-- AGENTS.md                         This guide
|-- README.md                         Product overview and quick start
|-- CONTRIBUTING.md                   Coding rules, checks, and change procedures
|-- .env.example                      Backend and frontend setting examples
|-- scripts/                          Windows and Unix setup/run helpers
|-- docs/                             Architecture, setup, operations, parity, and research
|-- apps/web/                         Next.js browser application
|   |-- AGENTS.md                     Next.js-version-specific agent rules
|   |-- app/                          App Router pages and page-specific client components
|   |-- components/                   Shared display and strategy result components
|   |-- components/ui/                Reusable UI primitives
|   |-- lib/api/client.ts             Shared HTTP client and error handling
|   |-- lib/api/endpoints.ts          One typed wrapper per backend endpoint
|   |-- lib/api/types.ts              TypeScript mirror of Pydantic response shapes
|   `-- test/fixtures.ts              Shared frontend test data
`-- services/scanner/                 Python backend; run Python commands here
    |-- app/main.py                   FastAPI assembly, middleware, lifespan
    |-- app/api/v1/router.py          Versioned router composition
    |-- app/api/v1/routes/            Thin HTTP route handlers
    |-- app/api/v1/schemas.py         Public request/response contract
    |-- app/core/config.py            Environment settings and scanner defaults
    |-- app/core/errors.py            Stable ErrorCode vocabulary and AppError classes
    |-- app/data_providers/           Upstox and CSV normalization boundary
    |-- app/db/models.py              SQLAlchemy persisted model definitions
    |-- app/db/repositories.py        Database reads and writes
    |-- app/indicators/               Pure indicator mathematics
    |-- app/scans/types.py            Strategy IDs and pure scan result value objects
    |-- app/scans/strategies.py       Authoritative strategy catalog and metadata
    |-- app/scans/<strategy>.py       Pure strategy evaluators
    |-- app/services/scan_service.py  Scan planning, sync, evaluation, persistence, output
    |-- app/services/sync_service.py  Candle synchronization and session windows
    |-- app/services/analysis_service.py  On-demand multi-symbol analysis
    |-- app/services/market_universe.py  Official NSE universe parsing and selection
    |-- app/services/preset_refresh.py   Preset generation and reconciliation
    |-- app/services/watchlist_seed.py   Validated preset installation
    |-- migrations/versions/          Ordered Alembic schema migrations
    |-- seeds/watchlist_presets.json  Committed preset catalog
    |-- tools/                         OpenAPI, preset, seed, and benchmark commands
    `-- tests/                         Unit, API, DB, provider, parity, and performance tests
```

## 5. Architecture rules

Keep the direction of dependencies simple:

```text
browser page/component
        -> frontend endpoint wrapper
        -> FastAPI route
        -> service/orchestrator
        -> repository/provider

service supplies normalized data
        -> pure scan/indicator function
        -> typed result
        -> service persists and serializes it
```

Rules:

- `app/scans` and `app/indicators` contain decision logic and accept data as arguments. They
  do not import FastAPI, SQLAlchemy, HTTP clients, or provider implementations.
- Routes validate HTTP input and delegate. Put workflows in services, not route functions.
- Repositories own database access. Do not query SQLAlchemy models from scan algorithms.
- Provider-specific payload parsing stays under `app/data_providers`.
- All browser API calls go through `apps/web/lib/api/endpoints.ts`. Components do not call
  `fetch` or construct API URLs.
- `apps/web/lib/api/types.ts` mirrors `app/api/v1/schemas.py`; update both together.
- Client-visible failures use an `AppError` subclass and stable `ErrorCode`. Do not raise a
  bare `HTTPException` for a deliberate domain failure.
- Database changes require an Alembic migration. Never rely on manually edited local data.
- Existing uncommitted work may belong to the user. Inspect `git status` and the relevant
  diff first, preserve unrelated changes, and never reset or rewrite them.

## 6. Main runtime flows

### Scan flow

1. A browser page calls a function in `apps/web/lib/api/endpoints.ts`.
2. `POST /api/v1/scans` reaches `app/api/v1/routes/scans.py`.
3. `scan_service.plan_scan` validates the strategy, universe, timeframe, and current work.
4. Optional synchronization obtains normalized candles through the provider layer and stores
   them through repositories.
5. The service loads benchmark and symbol histories and calls the strategy evaluator from
   `app/scans/strategies.py`.
6. Fundamental strategies receive Upstox company data in the service layer; the normalized
   values are passed to a pure scoring/filter function.
7. Every symbol result, including non-match diagnostics, is persisted.
8. `scan_service.build_scan_out` reconstructs the typed API response. Historical scans are
   read from stored evidence and are not recomputed.
9. `apps/web/components/scan-result-view.tsx` selects the strategy-specific result view.

### Market-data flow

```text
Upstox/CSV -> data provider -> NormalizedCandle -> repository -> Candle -> strategy
```

The provider must return ascending, duplicate-free rows in the requested range. Daily rows
must be completed sessions. Weekly strategies use the configured Friday-finalization rule.

### Preset-universe flow

Official NSE files are parsed in `market_universe.py`, reconciled in `preset_refresh.py`,
written to `seeds/watchlist_presets.json`, and installed by `watchlist_seed.py`. The watchlist
model stores `preset_slug`; strategies such as AMC can require a specific seeded universe.

## 7. Request-to-file guide

| User asks for | Start here | Usually also change |
| --- | --- | --- |
| Add or change a strategy | `app/scans/strategies.py`, matching module in `app/scans/` | `types.py`, `scan_service.py`, schemas, frontend types/view, tests, docs |
| Change a score or indicator rule | Strategy module or `app/indicators/` | Unit boundary tests, evidence fields, parity docs if applicable |
| Add a result column/card | Strategy setup schema and `apps/web/components/*-table.tsx` | Frontend types, fixture, rendering test |
| Add an API endpoint | `app/api/v1/routes/` and `router.py` | Schema, service/repository, frontend endpoint/type, API test |
| Change an API field | `app/api/v1/schemas.py` | `apps/web/lib/api/types.ts`, fixtures, contract and UI tests |
| Add a page | `apps/web/app/<route>/page.tsx` | Client component, navigation, endpoint wrapper, tests |
| Change shared tables | `apps/web/components/enterprise-data-table.tsx` | Table toolbar/pagination and their tests |
| Change Upstox requests | `app/data_providers/upstox.py` | Base provider contract, provider tests, `docs/UPSTOX.md` |
| Change data sync/freshness | `app/services/sync_service.py` | Data routes/schemas, repositories, status UI, operations docs |
| Add or change DB data | `app/db/models.py`, `app/db/repositories.py` | New migration plus DB/API tests |
| Change watchlist presets | `market_universe.py`, `preset_refresh.py`, `watchlist_seed.py` | Seed JSON, tools, watchlist routes/UI, tests, operations docs |
| Change scheduled scans | `app/services/scheduler.py` | Schedule route/schema/model, operations docs, tests |
| Change symbol analysis | `app/services/analysis_service.py` | Analysis schemas/route/page/tests |
| Add a configuration setting | `app/core/config.py` | `.env.example`, `docs/SETUP.md`, tests |
| Add an error condition | `app/core/errors.py` | Raising code, frontend error handling if special, tests |

Paths in the table under `app/` are relative to `services/scanner`.

## 8. Complete strategy-change checklist

Use this checklist for a new strategy or a material change to an existing one:

1. Define or update the `StrategyId` and a frozen setup dataclass in
   `app/scans/types.py`. Its `as_dict()` output is persisted, so treat field names as a
   compatibility contract.
2. Implement the evaluator in `app/scans/<strategy>.py`. Keep it deterministic and free of
   I/O. Return a diagnostic code and useful message for every non-match.
3. Register metadata, history requirements, timeframe, CSV support, whole-universe behavior,
   and fundamental playbook in `app/scans/strategies.py`.
4. Wire special orchestration in `app/services/scan_service.py` only when the generic path
   cannot supply required inputs. This includes fundamental filters, industry cohorts, and
   stored-output reconstruction.
5. Add the Pydantic output type to `app/api/v1/schemas.py` and its setup union.
6. Mirror the contract in `apps/web/lib/api/types.ts`.
7. Add or update the strategy result component and route it through
   `apps/web/components/scan-result-view.tsx`.
8. Add it to the appropriate launch page and `apps/web/app/strategy-library/strategies.ts`.
9. Update shared metadata components such as `strategy-summary.tsx` and
   `scan-meta-strip.tsx` if they branch by strategy.
10. Add pure unit tests, API/persistence tests, API catalog contract expectations, frontend
    fixtures, and a rendering test.
11. Update `docs/ARCHITECTURE.md` and any user/operations guide affected by the behavior.
12. Run backend and frontend checks relevant to every changed layer.

Whole-universe strategies evaluate the cohort together to calculate percentiles or medians.
Do not accidentally call them once per symbol. Fundamental data is fetched and normalized by
the service; do not put Upstox calls inside the strategy module.

## 9. Current strategy locations

The exact catalog and flags live in `app/scans/strategies.py`. The implementation files are:

| Strategy family | Module |
| --- | --- |
| Purple setup | `app/scans/engine.py` |
| SMA golden cross | `app/scans/golden_cross.py` |
| EMA crossover | `app/scans/ema_crossover.py` |
| Daily EMA pullback | `app/scans/ema_pullback.py` |
| About-to-breakout and confirmed breakout | `app/scans/breakout.py` |
| Weekly trendline breakout | `app/scans/weekly_trendline.py` |
| Swing, Minervini, and J Law confluence | `app/scans/confluence.py`, `fundamentals.py` |
| Weekly rally setup | `app/scans/rally.py` |
| Relative-strength breakout | `app/scans/relative_strength_breakout.py` |
| Momentum leaders | `app/scans/momentum_leaders.py` |
| Alpha Momentum Compounder (AMC 100) | `app/scans/amc.py` |

For AMC specifically, the selected-universe industry map is in `scan_service.py`, earnings
are applied by `amc.apply_earnings`, sizing is in `apps/web/lib/amc-plan.ts`, and results are
shown by `apps/web/components/amc-table.tsx`.

## 10. Database and API change rules

For a schema change:

1. Change `app/db/models.py`.
2. Add the next ordered migration under `migrations/versions/`.
3. Review autogenerated SQL manually.
4. Test upgrade, downgrade, and upgrade again when the change is reversible.
5. Test a clean database, because incremental local state can hide broken migration chains.
6. Update repositories, schemas, and tests.

The API uses camelCase responses while accepting snake_case requests. The backend schema is
authoritative. Renaming/removing a field or error code is breaking. Adding an optional field
is normally compatible, but the frontend mirror and fixtures still need updating.

Use the running API documentation at `http://localhost:8000/docs` and export the OpenAPI file
with `services/scanner/tools/export_openapi.py` when a checked-in artifact is required.

## 11. Tests and where they belong

```text
services/scanner/tests/unit/      Pure indicators and strategy decisions
services/scanner/tests/api/       FastAPI contracts and persisted scan reconstruction
services/scanner/tests/db/        Models/repositories with a database
services/scanner/tests/provider/  Provider behavior with HTTP mocked by respx
services/scanner/tests/perf/      Scanner benchmarks
services/scanner/tests/fixtures/  Shared builders and reference data
apps/web/**/*.test.ts(x)          Vitest and Testing Library tests near their feature
apps/web/test/fixtures.ts         Shared typed browser fixtures
```

Test rules:

- Network access is forbidden in automated tests; mock at the provider boundary.
- Hand-compute indicator boundary expectations. Do not assert values copied from the current
  implementation without an independent reason.
- Test strict thresholds on both sides and exactly at the boundary.
- Test non-match diagnostics, persistence, rehydration, and the browser rendering path for a
  new setup type.
- Prefer the smallest relevant test during iteration, then run the complete affected suite.

## 12. Commands

Run backend commands from `services/scanner`.

### Windows PowerShell

```powershell
# API
..\..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000

# Backend checks
..\..\.venv\Scripts\python.exe -m ruff check .
..\..\.venv\Scripts\python.exe -m ruff format --check .
..\..\.venv\Scripts\python.exe -m mypy app
..\..\.venv\Scripts\python.exe -m pytest -q

# Migrations
..\..\.venv\Scripts\python.exe -m alembic upgrade head
..\..\.venv\Scripts\python.exe -m alembic current

# Presets
..\..\.venv\Scripts\python.exe tools\refresh_presets.py
..\..\.venv\Scripts\python.exe tools\seed_watchlists.py
```

Run frontend commands from `apps/web`:

```powershell
npm run dev
npm run lint
npm run typecheck
npm run test
npm run format:check
npm run build
```

From the repository root, `scripts/run_local.ps1` starts the local application. Unix versions
of the setup and run scripts sit beside the PowerShell files.

## 13. Definition of done

Before reporting completion:

- Inspect the final diff and ensure unrelated user work remains untouched.
- Confirm the implementation lives in the correct architectural layer.
- Run focused tests while developing and all checks for affected packages at the end.
- Report any existing unrelated failures separately and identify their files.
- Update API mirrors, persisted serializers, fixtures, and docs when their contract changes.
- Apply and verify migrations if the task changed persisted structure.
- State what changed, how it was tested, and any real remaining limitation.

Do not claim completion after changing only the strategy algorithm when the API and frontend
must expose it. Do not stop after writing a plan when the request authorizes implementation.
