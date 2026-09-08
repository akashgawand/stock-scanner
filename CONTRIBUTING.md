# Contributing

Thanks for working on the Purple Setup Scanner. This page covers how to get set
up, the rules the codebase holds itself to, and what has to be green before a
change is merged.

**Contents**

1. [Before you start](#1-before-you-start)
2. [The rules that are not negotiable](#2-the-rules-that-are-not-negotiable)
3. [Backend development](#3-backend-development)
4. [Frontend development](#4-frontend-development)
5. [Adding a database migration](#5-adding-a-database-migration)
6. [Adding a data provider](#6-adding-a-data-provider)
7. [Changing the strategy](#7-changing-the-strategy)
8. [Changing the API contract](#8-changing-the-api-contract)
9. [Tests](#9-tests)
10. [Continuous integration](#10-continuous-integration)
11. [Pull request checklist](#11-pull-request-checklist)

---

## 1. Before you start

Work through [docs/SETUP.md](docs/SETUP.md) so you have a working local
environment, then read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) so you know
which layer your change belongs in.

Branch off the default branch, keep one logical change per branch, and write
commit messages that say **why** rather than restating the diff.

A conventional-commit style prefix is helpful and encouraged:

```
feat(scanner): allow bb_std_dev override per scan
fix(provider): derive session_date in IST, not UTC
docs(setup): document the token encryption key
test(indicators): pin population stdev expectations
chore(ci): cache pip downloads
```

---

## 2. The rules that are not negotiable

These are the ones that will get a pull request sent back.

**1. The scanner engine imports no framework.**
[app/scans](services/scanner/app/scans) and
[app/indicators](services/scanner/app/indicators) may import `numpy`, `pandas`
and `app.core` — nothing else. No FastAPI, no SQLAlchemy, no httpx, no
provider. If your change needs data from the database inside the engine, pass
it in as an argument. The reasoning is in
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#3-why-the-engine-has-no-framework-dependencies).

**2. No provider-specific branching above the provider layer.**
The moment `if provider == "UPSTOX"` appears in a service, router or the
engine, the `MarketDataProvider` abstraction has failed. Normalise inside the
provider.

**3. No secrets in the repository, ever.**
Not in code, not in tests, not in a fixture, not in a docstring. `.env` is
gitignored. If a secret is committed, **regenerate it at the source** — Upstox
portal, or a new Fernet key — because deleting the commit does not remove it
from history.

**4. Nothing prefixed `NEXT_PUBLIC_` may be a secret.**
Those values are compiled into the browser bundle and are public.

**5. Failures raise `AppError` subclasses with a stable `ErrorCode`.**
Not bare `HTTPException`, not `ValueError` leaking to the client. Add the code
to [app/core/errors.py](services/scanner/app/core/errors.py) and its text to
`DIAGNOSTIC_MESSAGES`. Never put a token or a raw provider payload in a
`message` or `details`.

**6. Schema changes go through Alembic.** Never hand-edit a database.

**7. Session dates are derived in `Asia/Kolkata`.** Not UTC, not the server's
local zone.

**8. Tests never touch the network.** Use `respx` to fake HTTP.

**9. The scanner does not place orders.** It has no order-placement code path
and must not gain one. If a change would give it the ability to act on a
broker account, it belongs in a different project.

---

## 3. Backend development

Everything runs from `services/scanner` using the repository-root virtualenv.

```powershell
cd services\scanner
..\..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

```bash
cd services/scanner
../../.venv/bin/python -m uvicorn app.main:app --reload --port 8000
```

Run all four checks before you push — they are exactly what CI runs:

```powershell
..\..\.venv\Scripts\python.exe -m ruff check .            # lint
..\..\.venv\Scripts\python.exe -m ruff format --check .   # formatting
..\..\.venv\Scripts\python.exe -m mypy app                # static types
..\..\.venv\Scripts\python.exe -m pytest -q               # tests
```

To fix issues automatically:

```powershell
..\..\.venv\Scripts\python.exe -m ruff check . --fix
..\..\.venv\Scripts\python.exe -m ruff format .
```

Configuration lives in
[services/scanner/pyproject.toml](services/scanner/pyproject.toml): ruff at
line length 100 targeting `py312` with the `E, F, I, B, UP, C4, SIM, RUF` rule
sets; mypy with the pydantic plugin, excluding `migrations/`; pytest in
`asyncio_mode = "auto"` with `--strict-markers`.

### Style

Follow what is already there. In particular:

- **Module docstrings explain the *why*.** Read
  [ema.py](services/scanner/app/indicators/ema.py) — it does not describe what
  an EMA is, it explains why `pandas.ewm` is rejected. That is the bar.
- Full type annotations on anything public, with `from __future__ import
  annotations` at the top.
- Frozen `@dataclass(slots=True)` for value objects.
- Never use a bare `except:`.

---

## 4. Frontend development

From `apps/web`:

```bash
npm run dev        # http://localhost:3000
npm run lint       # eslint
npm run typecheck  # tsc --noEmit
npm run test       # vitest run
npm run build      # next build
npm run format     # prettier --write .
```

Conventions:

- **All backend calls go through [lib/api](apps/web/lib/api).** Add a typed
  function to `endpoints.ts`; never call `fetch` from a component and never
  build an API URL inline.
- `types.ts` mirrors [schemas.py](services/scanner/app/api/v1/schemas.py). When
  the backend contract changes, update both in the same pull request.
- TypeScript runs in `strict` mode with `noUncheckedIndexedAccess`. Do not
  reach for `any` — model the shape properly.
- UI components follow the shadcn pattern over Radix primitives, styled with
  Tailwind. Match the existing components rather than introducing a new idiom.

---

## 5. Adding a database migration

The database URL is **not** in
[alembic.ini](services/scanner/alembic.ini) — `migrations/env.py` reads it from
`Settings`, so there is one source of truth (`DATABASE_URL`) and no credentials
in a committed file.

All commands run from `services/scanner`.

**1. Change the models** in
[app/db/models.py](services/scanner/app/db/models.py).

**2. Generate the migration:**

```powershell
..\..\.venv\Scripts\python.exe -m alembic revision --autogenerate -m "add scan_results.lane_mix"
```

**3. Read the generated file.** Autogenerate is a first draft, not an answer.
It routinely misses index renames, server defaults, enum changes and column
type changes, and it sometimes proposes dropping something it simply could not
see. Edit it until it says what you mean.

**4. Test it in both directions:**

```powershell
..\..\.venv\Scripts\python.exe -m alembic upgrade head
..\..\.venv\Scripts\python.exe -m alembic downgrade -1
..\..\.venv\Scripts\python.exe -m alembic upgrade head
```

A migration that cannot be reversed should say so explicitly in its
`downgrade()` rather than silently doing nothing.

**5. Test it from a genuinely empty database.** This is the case CI checks and
the one that catches migrations which only work because your local database
already had the table.

```powershell
psql -U postgres -h localhost -c "CREATE DATABASE purple_scanner_test;"
```

then point `DATABASE_URL` at it for one command, or use Alembic's override:

```powershell
..\..\.venv\Scripts\python.exe -m alembic -x db_url=postgresql+psycopg://postgres:postgres@localhost:5432/purple_scanner_test upgrade head
```

**6. Adding a column to `daily_candles` deserves extra care.** It is by far the
largest table. Prefer nullable columns with no default over a rewrite of every
row.

---

## 6. Adding a data provider

The full contract is in
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#adding-a-provider). The short
version:

1. Subclass `MarketDataProvider` in `app/data_providers/<name>.py`; add a
   `ProviderName` member.
2. Return candles that are in range, ascending, duplicate-free, and
   **completed only**.
3. Derive `session_date` in `Asia/Kolkata`.
4. Convert every provider failure into `ProviderError` (with `retryable` set
   correctly) or `AuthExpiredError`.
5. Test with `respx`; never hit the real API.
6. Document any new settings in
   [docs/SETUP.md](docs/SETUP.md#8-environment-variable-reference).

[csv_provider.py](services/scanner/app/data_providers/csv_provider.py) is a
complete second implementation — copy its shape.

---

## 7. Changing the strategy

The `SCANNER_*` defaults in
[config.py](services/scanner/app/core/config.py) **are the strategy**. Changing
one is not tuning; it is defining a different scanner.

If you have a genuine reason to change one:

1. Say why, in the pull request description, in terms of the indicator
   definition — not in terms of "it finds more stocks".
2. Update `docs/PARITY.md`, because any existing parity claim no longer holds.
3. Update the affected unit tests with **hand-computed** expectations. Do not
   paste in whatever the code now produces; that tests nothing.
4. Update [README.md](README.md#what-a-bearish-purple-setup-is) and
   [docs/OPERATIONS.md](docs/OPERATIONS.md#7-reading-the-results) so the
   documentation still describes reality.

The same applies to the indicator maths. The EMA seeding, the population
standard deviation and the strict band comparisons are all deliberate,
documented and tested. If you think one is wrong, open an issue with the
arithmetic before opening a pull request with a fix.

---

## 8. Changing the API contract

[app/api/v1/schemas.py](services/scanner/app/api/v1/schemas.py) is the contract
between backend and frontend. Responses are camelCase; requests accept either
case.

- **Adding** an optional field is backwards compatible.
- **Renaming or removing** a field, or changing its type, is **breaking**.
  Update [apps/web/lib/api/types.ts](apps/web/lib/api/types.ts) in the same
  pull request, or the UI breaks at runtime with no compile error to warn you.
- **Adding** an `ErrorCode` is compatible. **Removing or renaming** one is
  breaking — clients branch on those strings.

---

## 9. Tests

```
services/scanner/tests/
├── unit/        pure engine and indicator maths - no I/O, milliseconds
├── db/          repositories and models against a real database
├── provider/    provider behaviour with respx faking the HTTP layer
├── api/         endpoint behaviour through the FastAPI test client
└── fixtures/    shared builders and sample data
```

Where a test belongs is decided by what it needs, not by what it is about. A
test that needs a database goes in `db/`, even if it is nominally about a
service.

Two custom markers are registered in `pyproject.toml`:

| Marker | Use |
| --- | --- |
| `parity` | Fixture-based checks against TradingView-derived values. |
| `e2e` | End-to-end acceptance flow. |

```powershell
..\..\.venv\Scripts\python.exe -m pytest -q                          # everything
..\..\.venv\Scripts\python.exe -m pytest tests/unit -q               # one directory
..\..\.venv\Scripts\python.exe -m pytest -m parity -q                # one marker
..\..\.venv\Scripts\python.exe -m pytest -q --cov=app                # with coverage
..\..\.venv\Scripts\python.exe -m pytest tests/unit/test_ema.py -q -k seed   # one test
```

Guidelines:

- **Hand-compute expected values** for indicator tests. A test asserting
  whatever the code currently returns is a change-detector, not a test.
- **Never call the network.** `respx` intercepts httpx.
- **Cover the boundaries**, because they are the rule: a value exactly on a
  Bollinger Band is *inside*; a doji (`close == open`) does **not** qualify;
  `alpha == 0` does **not** qualify.
- **Test the diagnostics too.** A non-match must always carry a code; assert
  the right one.

---

## 10. Continuous integration

[.github/workflows/ci.yml](.github/workflows/ci.yml) runs on every push and
pull request:

| Job | What it does |
| --- | --- |
| **backend** | Python **3.12 and 3.13**, against a `postgres:16` service container. `ruff check`, `ruff format --check`, `mypy app`, `alembic upgrade head` **against a clean database**, then `pytest -q --cov=app`. |
| **frontend** | Node 20. `npm ci` (falling back to `npm install` without a lockfile), then `npm run lint`, `typecheck`, `test`, `build`. |
| **audit** | `pip-audit` over `requirements.txt` and `npm audit --omit=dev --audit-level=high`. **Advisory** — it runs on every push but `continue-on-error` keeps a new upstream advisory from blocking an unrelated change. Read its log anyway. |

The migration step deliberately runs against an **empty** database. Your local
database has been migrated incrementally and can therefore hide a broken
migration chain that a fresh install would hit immediately.

If CI fails and you cannot reproduce it locally, the usual causes are: a
missing file that only exists on your machine, a test depending on execution
order, a path assumption that only holds on Windows, or a migration that
depends on pre-existing data.

---

## 11. Pull request checklist

Before requesting review:

- [ ] `ruff check .`, `ruff format --check .`, `mypy app` and `pytest -q` all pass in `services/scanner`.
- [ ] `npm run lint`, `npm run typecheck`, `npm run test` and `npm run build` all pass in `apps/web` (if you touched the frontend).
- [ ] New behaviour has tests; fixed bugs have a regression test.
- [ ] Any schema change ships with a migration that has been applied **and** reversed, and tested from an empty database.
- [ ] Any API change is reflected in both `schemas.py` and `apps/web/lib/api/types.ts`.
- [ ] Any new setting is documented in [docs/SETUP.md](docs/SETUP.md#8-environment-variable-reference) and added to [.env.example](.env.example) if a developer needs to set it.
- [ ] No secrets, tokens, credentials or real account identifiers anywhere in the diff.
- [ ] The engine still imports no framework.
- [ ] Documentation updated where the change makes it wrong — including [README.md](README.md) if the behaviour a user sees has changed.
- [ ] The pull request description says **why**, not just what.
