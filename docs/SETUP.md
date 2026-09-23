# Local development setup

This page takes a machine with nothing installed and ends with the Purple Setup
Scanner running at <http://localhost:3000>.

Every command is copy-pasteable. Where Windows and Unix differ, both are given.

**Contents**

1. [Prerequisites](#1-prerequisites)
2. [Get the code](#2-get-the-code)
3. [Create the database](#3-create-the-database)
4. [Set up the backend](#4-set-up-the-backend)
5. [Generate the token encryption key](#5-generate-the-token-encryption-key)
6. [Set up the frontend](#6-set-up-the-frontend)
7. [Run both servers](#7-run-both-servers)
8. [Environment variable reference](#8-environment-variable-reference)
9. [Database migrations and resets](#9-database-migrations-and-resets)
10. [Running the checks](#10-running-the-checks)
11. [Troubleshooting](#11-troubleshooting)

---

## 1. Prerequisites

You need three things installed natively. **There is no Docker in this
project** — see [No Docker](../README.md#no-docker) in the README.

| Tool | Version this project is developed on | Minimum | Where to get it |
| --- | --- | --- | --- |
| Node.js | **v20.20.1** (npm **11.16.0**) | Node 20 | <https://nodejs.org> — take the 20 LTS installer |
| Python | **3.13.7**, launched as `py -3.13` | 3.12 | <https://www.python.org/downloads/> |
| PostgreSQL | **18.3**, listening on `localhost:5432` | 14 | <https://www.postgresql.org/download/windows/> |

### A note about the Python version

`services/scanner/pyproject.toml` declares `requires-python = ">=3.12"`.
The reference development machine has **Python 3.13.7 only — 3.12 is not
installed on it**, so 3.13 is what everything is actually run on. Continuous
integration exercises both 3.12 and 3.13, so either works.

On Windows, `py` is the **Python launcher**: a small dispatcher installed
alongside Python that lets you pick a version explicitly. `py -3.13` means
"run Python 3.13". Check what you have:

```powershell
py --list          # every Python the launcher can see
py -3.13 --version # should print: Python 3.13.x
node --version     # should print: v20.x
npm --version
```

### Shells

The reference machine is **Windows 11** with **PowerShell** as the primary
shell and **Git Bash** also available. Everything in this repository works in
both. Pick one and stay in it for a given session, because the path separators
differ (`\` vs `/`).

**PowerShell refuses to run unsigned `.ps1` files by default.** Before running
any script in [scripts/](../scripts), run this once per PowerShell window:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

`-Scope Process` means the relaxation applies to **this window only** and
disappears when you close it. It changes nothing system-wide and needs no
administrator rights.

### PostgreSQL on PATH

The PostgreSQL installer does not always add its `bin` folder to `PATH`. On the
reference machine `psql` lives at:

```
C:\Program Files\PostgreSQL\18\bin\psql.exe
```

Test it:

```powershell
& "C:\Program Files\PostgreSQL\18\bin\psql.exe" --version
```

To type just `psql` for the rest of your session:

```powershell
$env:Path += ";C:\Program Files\PostgreSQL\18\bin"
```

To make that permanent, add the same folder through
*Settings → System → About → Advanced system settings → Environment Variables*.

You also need the **`postgres` superuser password** you chose during
installation. It is not stored anywhere in this repository, and it never
should be.

---

## 2. Get the code

```powershell
git clone <repository-url> purple-scanner
cd purple-scanner
```

Every path in this document is relative to that repository root.

---

## 3. Create the database

The application stores instruments, daily candles, watchlists, scans and your
encrypted Upstox token in a PostgreSQL database called `purple_scanner`.

**The one-liner** (it will prompt for the `postgres` password):

```powershell
psql -U postgres -h localhost -c "CREATE DATABASE purple_scanner;"
```

On Windows, with the full path:

```powershell
& "C:\Program Files\PostgreSQL\18\bin\psql.exe" -U postgres -h localhost -c "CREATE DATABASE purple_scanner;"
```

**Or use the script**, which is safe to run twice (it checks first):

```powershell
psql -U postgres -h localhost -d postgres -f scripts\create_db.sql
```

```bash
psql -U postgres -h localhost -d postgres -f scripts/create_db.sql
```

[scripts/create_db.sql](../scripts/create_db.sql) creates **only the database**,
not the tables. Tables are created by Alembic migrations in step 4.

The file also contains a commented-out block that creates a dedicated,
non-superuser role. For a laptop the default `postgres` superuser is fine; for
anything shared, use the role.

Confirm it worked:

```powershell
psql -U postgres -h localhost -l
```

You should see `purple_scanner` in the list. Press `q` to exit the pager.

---

## 4. Set up the backend

The script does everything: virtualenv, dependencies, `.env`, migrations. It is
**idempotent** — running it again is harmless, and it will never overwrite an
existing `.env`.

```powershell
.\scripts\setup_backend.ps1
```

```bash
./scripts/setup_backend.sh
```

If PostgreSQL is not running yet, skip the migration step and come back later:

```powershell
.\scripts\setup_backend.ps1 -SkipMigrations
```

```bash
./scripts/setup_backend.sh --skip-migrations
```

<details>
<summary>What the script does, as manual commands</summary>

```powershell
# From the repository root
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r services\scanner\requirements-dev.txt
Copy-Item .env.example .env        # only if .env does not already exist

cd services\scanner
..\..\.venv\Scripts\python.exe -m alembic upgrade head
```

</details>

**What a virtualenv is:** a private folder (`.venv/`) holding its own Python
interpreter and its own installed packages, so this project's dependencies
never collide with another project's. You do not need to "activate" it — every
command in this repository calls the interpreter inside it by full path, which
is unambiguous and works identically in PowerShell and Bash.

`requirements-dev.txt` includes everything in `requirements.txt` plus the test
and lint tooling (`pytest`, `ruff`, `mypy`, `pip-audit`). Install the dev file
locally; a production deployment installs `requirements.txt` only.

---

## 5. Generate the token encryption key

Your Upstox access token is stored in PostgreSQL **encrypted**, never in plain
text. The encryption uses **Fernet**, a symmetric-encryption recipe from the
`cryptography` package, and it needs a secret key.

A Fernet key is 32 random bytes written as URL-safe base64 — 44 characters
ending in `=`. You cannot invent one by typing; it must be generated.

```powershell
.venv\Scripts\python.exe scripts\generate_key.py
```

```bash
.venv/Scripts/python.exe scripts/generate_key.py    # Git Bash on Windows
.venv/bin/python scripts/generate_key.py            # Linux / macOS
```

It prints something like:

```
gAAAAA...=   (44 characters)
```

Open `.env` in the repository root and paste it in:

```dotenv
TOKEN_ENCRYPTION_KEY=<the printed value>
```

**If you later change this key**, every already-stored token becomes
undecryptable. The application treats that as "not connected" — you just
reconnect Upstox once. Nothing else is lost.

`.env` is listed in [.gitignore](../.gitignore) and must never be committed.

---

## 6. Set up the frontend

```powershell
.\scripts\setup_frontend.ps1
```

```bash
./scripts/setup_frontend.sh
```

This runs `npm ci` in [apps/web](../apps/web) when a `package-lock.json` exists
(and `npm install` when it does not), then creates `apps/web/.env.local` from
`apps/web/.env.example` if it is missing. It never overwrites an existing
`.env.local`.

<details>
<summary>The manual equivalent</summary>

```powershell
cd apps\web
npm install
Copy-Item .env.example .env.local
```

</details>

**Why two env files?** The backend reads the repository-root `.env`. The Next.js
frontend reads `apps/web/.env.local`, which holds exactly one variable:
`NEXT_PUBLIC_API_BASE_URL`. Anything prefixed `NEXT_PUBLIC_` is **compiled into
the JavaScript bundle and visible to anyone using the site**, so no secret may
ever be given that prefix. Upstox credentials live only in the backend `.env`.

---

## 7. Run both servers

The scanner is two processes: the FastAPI backend on port **8000** and the
Next.js dev server on port **3000**. The run script starts both and stops both
on Ctrl-C.

```powershell
.\scripts\run_local.ps1
```

```bash
./scripts/run_local.sh
```

```
API    http://localhost:8000
Docs   http://localhost:8000/docs
UI     http://localhost:3000
```

Each process logs to its own file under `tmp/logs/` (`backend.log`,
`frontend.log`) so the two output streams stay readable. `tmp/` is already
gitignored. If a process dies, the script prints the tail of its log and exits.

Useful options:

```powershell
.\scripts\run_local.ps1 -ApiPort 8080 -WebPort 3001
.\scripts\run_local.ps1 -BackendOnly
.\scripts\run_local.ps1 -FrontendOnly
```

```bash
./scripts/run_local.sh --api-port 8080 --web-port 3001
./scripts/run_local.sh --backend-only
./scripts/run_local.sh --frontend-only
```

### Or run them in two terminals

Sometimes you want each server's output live in its own window.

Terminal 1 — backend:

```powershell
cd services\scanner
..\..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

Terminal 2 — frontend:

```powershell
cd apps\web
npm run dev
```

`--reload` makes uvicorn restart automatically whenever you save a Python file.
Never use it in production.

### Confirm it is alive

```powershell
curl http://localhost:8000/health
```

A healthy backend answers with `status`, `version`, `database` and `time`. If
`database` is `false`, the API is running but cannot reach PostgreSQL — check
`DATABASE_URL`.

<http://localhost:8000/docs> gives you FastAPI's interactive API explorer,
generated from the code, and is the authoritative list of endpoints.

---

## 8. Environment variable reference

### How settings are loaded

All backend settings live in one file,
[services/scanner/app/core/config.py](../services/scanner/app/core/config.py).
Every field there can be overridden by an environment variable **of the same
name in upper case**.

The settings loader looks for a `.env` file at `.env` *and* at `../../.env`,
relative to the current working directory. That means:

- running from the repository root finds `./.env`;
- running from `services/scanner` finds `../../.env` — **the same file**.

There is one backend `.env`, at the repository root. Unknown variables in it
are ignored rather than rejected, which is why the frontend's
`NEXT_PUBLIC_API_BASE_URL` can safely sit in the same file.

Real environment variables always beat values in `.env`.

### Required — the app will not work without these

| Variable | Purpose | Default |
| --- | --- | --- |
| `DATABASE_URL` | PostgreSQL connection string. Must use the `postgresql+psycopg://` scheme (SQLAlchemy 2 with the psycopg 3 driver, which is what `requirements.txt` pins). Format: `postgresql+psycopg://USER:PASSWORD@HOST:PORT/DBNAME`. | `postgresql+psycopg://postgres:postgres@localhost:5432/purple_scanner` |
| `TOKEN_ENCRYPTION_KEY` | Fernet key used to encrypt the Upstox token at rest. Generate with [scripts/generate_key.py](../scripts/generate_key.py). No default — **blank means tokens cannot be stored**. | *(empty)* |

### Required to connect Upstox

Without these the UI can still start, but "Connect Upstox" will fail with
`UPSTOX_NOT_CONFIGURED`. See [docs/UPSTOX.md](UPSTOX.md).

| Variable | Purpose | Default |
| --- | --- | --- |
| `UPSTOX_CLIENT_ID` | The API key of your Upstox developer app. | *(empty)* |
| `UPSTOX_CLIENT_SECRET` | The API secret of your Upstox developer app. Backend only — never sent to the browser. | *(empty)* |
| `UPSTOX_REDIRECT_URI` | Where Upstox sends the user back after they approve access. **Must match the redirect URL registered in the Upstox developer portal character for character.** | `http://localhost:8000/api/v1/auth/upstox/callback` |

### Frontend

| Variable | Purpose | Default | Lives in |
| --- | --- | --- | --- |
| `NEXT_PUBLIC_API_BASE_URL` | Base URL of the backend, as seen **by the browser**. Compiled into the bundle at build time, so changing it requires a restart or rebuild. | `http://localhost:8000` | `apps/web/.env.local` |

### Core

| Variable | Purpose | Default | Required |
| --- | --- | --- | --- |
| `APP_NAME` | Display name in API metadata. | `Purple Setup Scanner` | No |
| `ENVIRONMENT` | `development`, `test` or `production`. Values `production`/`prod` flip the app into production mode (stricter defaults). | `development` | No |
| `LOG_LEVEL` | `DEBUG`, `INFO`, `WARNING`, `ERROR`. | `INFO` | No |
| `API_PREFIX` | Path prefix for the versioned API. Changing it breaks the frontend and your registered redirect URI. | `/api/v1` | No |
| `WEB_ORIGIN` | Origin allowed by CORS, i.e. where the browser loads the UI from. Must match the address you actually open. | `http://localhost:3000` | No |
| `OAUTH_STATE_TTL_SECONDS` | How long an in-flight Upstox login attempt stays valid. Expired attempts fail with `UPSTOX_OAUTH_STATE_INVALID`. | `600` (10 minutes) | No |

### Upstox endpoints

Change these only if Upstox itself changes. They exist so the URLs are not
hard-coded in the provider.

| Variable | Purpose | Default |
| --- | --- | --- |
| `UPSTOX_API_BASE` | Base URL for Upstox REST calls. | `https://api.upstox.com` |
| `UPSTOX_AUTH_BASE` | The OAuth authorisation dialog URL the user is sent to. | `https://api.upstox.com/v2/login/authorization/dialog` |
| `UPSTOX_INSTRUMENTS_URL` | Gzipped JSON dump of the complete instrument master. | `https://assets.upstox.com/market-quote/instruments/exchange/complete.json.gz` |

### HTTP client behaviour

| Variable | Purpose | Default |
| --- | --- | --- |
| `HTTP_TIMEOUT_SECONDS` | Overall timeout for one provider request. | `30.0` |
| `HTTP_CONNECT_TIMEOUT_SECONDS` | Timeout for establishing the TCP/TLS connection. | `10.0` |
| `HTTP_MAX_RETRIES` | How many times a retryable provider failure is retried. | `4` |
| `HTTP_BACKOFF_BASE_SECONDS` | First retry delay; grows exponentially. | `0.5` |
| `HTTP_BACKOFF_MAX_SECONDS` | Ceiling on the retry delay. | `20.0` |
| `PROVIDER_MAX_CONCURRENCY` | How many symbols are fetched from Upstox in parallel. Raising this makes backfills faster **and makes rate limiting far more likely**. | `6` |
| `FUNDAMENTAL_CACHE_TTL_HOURS` | How long normalized income statements and key ratios are reused before refresh. | `168` (7 days) |

### Data sync

| Variable | Purpose | Default |
| --- | --- | --- |
| `BACKFILL_YEARS` | Calendar years of daily history fetched on a first (full) sync. Six years is the minimum that reliably clears EMA 800 plus warm-up — see [docs/OPERATIONS.md](OPERATIONS.md#the-initial-six-year-backfill). Lowering it will cause `INSUFFICIENT_HISTORY_EMA800`. | `6` |
| `CANDLE_CHUNK_DAYS` | Size of each date range requested from Upstox during a backfill. The 3650-day default fits the supported daily-history window in one request. | `3650` |

### Market calendar

| Variable | Purpose | Default |
| --- | --- | --- |
| `MARKET_CLOSE_FINALIZATION_HHMM` | IST time of day after which the current session is treated as **complete** and eligible to be scanned. NSE closes at 15:30 IST; the buffer allows for settlement of the official daily candle. | `16:00` |
| `BENCHMARK_SYMBOL` | Human-readable benchmark name used for the alpha comparison. | `NIFTY 50` |
| `BENCHMARK_INSTRUMENT_KEY` | The benchmark's Upstox instrument key. Changing it changes what "alpha" means. | `NSE_INDEX\|Nifty 50` |

### Scheduling

| Variable | Purpose | Default |
| --- | --- | --- |
| `SCHEDULE_ENABLED` | Turn the built-in daily scheduled scan on. **Off by default.** Read [docs/OPERATIONS.md](OPERATIONS.md#scheduled-scans) before enabling it — it must not run inside multiple web workers. | `false` |
| `SCHEDULE_HHMM` | Time of day (IST, weekdays) the scheduled scan fires. | `16:30` |
| `SCAN_STALE_TIMEOUT_MINUTES` | A scan still marked `RUNNING` after this long is considered dead, so a new scan is not blocked forever by `SCAN_ALREADY_RUNNING`. | `60` |

### Limits

| Variable | Purpose | Default |
| --- | --- | --- |
| `CSV_MAX_BYTES` | Largest CSV accepted by the CSV scan endpoint. | `26214400` (25 MiB) |
| `CSV_MAX_ROWS` | Largest row count accepted from a CSV. | `2000000` |
| `MAX_SYMBOLS_PER_WATCHLIST` | Cap on watchlist size. | `5000` |
| `RATE_LIMIT_SCAN_PER_MINUTE` | Scan requests allowed per minute. | `6` |
| `RATE_LIMIT_SYNC_PER_MINUTE` | Sync requests allowed per minute. | `6` |
| `RATE_LIMIT_AUTH_PER_MINUTE` | Auth requests allowed per minute. | `20` |

### Strategy parameters (`SCANNER_` prefix)

These define **what a purple setup is**. The defaults are the authoritative
values reproduced from the original Pine indicator.

> **Do not change these to "tune" results.** A different value is a different
> strategy, and any parity claim in `docs/PARITY.md` no longer applies. If you
> do change one, record why.

Because these are structured values, list-valued ones must be written as JSON
arrays, e.g. `SCANNER_FAST_EMA_LENGTHS=[10,20,50]`.

| Variable | Purpose | Default |
| --- | --- | --- |
| `SCANNER_EMA_LENGTHS` | Every EMA computed. | `[10,20,50,200,800]` |
| `SCANNER_FAST_EMA_LENGTHS` | The lanes that get Bollinger Bands and are counted for the 2-of-3 rule. | `[10,20,50]` |
| `SCANNER_SLOW_EMA_LENGTHS` | The long-term trend filter: the close must be strictly **above** every one of these EMAs (each distance `> 0`). | `[200,800]` |
| `SCANNER_BB_PERIOD` | Bollinger look-back, in bars. Must be >= 2. | `20` |
| `SCANNER_BB_STDDEV` | Band width in standard deviations. Must be > 0. | `2.0` |
| `SCANNER_MINIMUM_FAST_LANES` | How many fast lanes must be outside their bands. | `2` |
| `SCANNER_COMPARISON_BARS` | Look-back for the stock-vs-Nifty return comparison. Must be >= 1. | `248` |
| `SCANNER_LOOKBACK_SESSIONS` | How many completed sessions back a qualifying candle may be. | `3` |
| `SCANNER_REQUIRE_BEARISH_CANDLE` | Enforce `close < open`. | `true` |
| `SCANNER_REQUIRE_POSITIVE_ALPHA` | Enforce `alpha > 0`. | `true` |

---

## 9. Database migrations and resets

### What a migration is

A **migration** is a versioned script that changes the database schema — adds a
table, adds a column, adds an index. This project uses **Alembic**, which keeps
migrations in [services/scanner/migrations](../services/scanner/migrations) and
records the version currently applied in a table called `alembic_version`.

You never write `CREATE TABLE` by hand. You never edit the database structure
directly. You write a migration.

All Alembic commands run **from `services/scanner`**, because that is where
`alembic.ini` lives.

### Apply all pending migrations

```powershell
cd services\scanner
..\..\.venv\Scripts\python.exe -m alembic upgrade head
```

```bash
cd services/scanner
../../.venv/bin/python -m alembic upgrade head
```

`head` means "the newest revision". Run this after every `git pull`.

### See where you are

```powershell
..\..\.venv\Scripts\python.exe -m alembic current   # revision currently applied
..\..\.venv\Scripts\python.exe -m alembic history   # every revision, newest first
```

### Step back one revision

```powershell
..\..\.venv\Scripts\python.exe -m alembic downgrade -1
```

Downgrades can drop columns. **They lose data.** Back up first (see
[docs/OPERATIONS.md](OPERATIONS.md#backup-and-recovery)).

### Reset the database completely

This throws away **everything**: all candles, watchlists and scan history, and
your stored Upstox token. You will re-run the six-year backfill afterwards,
which takes a while. Only do this when the schema is genuinely wedged.

**Option A — drop and recreate the database (cleanest):**

```powershell
psql -U postgres -h localhost -c "DROP DATABASE IF EXISTS purple_scanner;"
psql -U postgres -h localhost -c "CREATE DATABASE purple_scanner;"
cd services\scanner
..\..\.venv\Scripts\python.exe -m alembic upgrade head
```

If `DROP DATABASE` reports that the database is being accessed by other users,
stop the backend first — uvicorn holds open connections. If something else
still holds one:

```powershell
psql -U postgres -h localhost -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = 'purple_scanner';"
```

**Option B — empty the schema but keep the database:**

```powershell
psql -U postgres -h localhost -d purple_scanner -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"
cd services\scanner
..\..\.venv\Scripts\python.exe -m alembic upgrade head
```

Use Option B when you lack permission to drop the database itself.

---

## 10. Running the checks

These are exactly what CI runs, so a green local run means a green pipeline.

Backend, from `services/scanner`:

```powershell
..\..\.venv\Scripts\python.exe -m ruff check .          # lint
..\..\.venv\Scripts\python.exe -m ruff format --check . # formatting
..\..\.venv\Scripts\python.exe -m mypy app              # static types
..\..\.venv\Scripts\python.exe -m pytest -q             # tests
```

Frontend, from `apps/web`:

```powershell
npm run lint
npm run typecheck
npm run test
npm run build
```

More detail, including how to add a migration or a data provider, is in
[CONTRIBUTING.md](../CONTRIBUTING.md).

---

## 11. Troubleshooting

### `psql: error: connection to server ... FATAL: password authentication failed for user "postgres"`

The password you typed does not match the one set when PostgreSQL was
installed, **or** `DATABASE_URL` in `.env` carries the wrong password.

- Check the password by connecting by hand:
  `psql -U postgres -h localhost -d postgres`
- If it is right there but the app still fails, the password inside
  `DATABASE_URL` is wrong. Note that special characters must be
  **percent-encoded** in a URL: `@` becomes `%40`, `#` becomes `%23`,
  `:` becomes `%3A`, `/` becomes `%2F`.
- Forgotten it? Reset it as an administrator:
  ```powershell
  psql -U postgres -h localhost -c "ALTER USER postgres WITH PASSWORD 'newpassword';"
  ```
  (You need to be able to connect to run that. Otherwise, temporarily set the
  local method to `trust` in PostgreSQL's `pg_hba.conf`, restart the service,
  change the password, and set it back to `scram-sha-256`.)

### `psql` is not recognised as a command

`psql.exe` is not on your `PATH`. Use the full path, or add the folder — see
[PostgreSQL on PATH](#postgresql-on-path).

### `could not connect to server: Connection refused`

PostgreSQL is not running. On Windows:

```powershell
Get-Service -Name postgresql*
Start-Service -Name postgresql-x64-18   # name may differ by version
```

### Port already in use

`[Errno 10048] ... only one usage of each socket address` (Windows) or
`Address already in use` (Unix) means something already holds port 8000 or 3000
— usually a server you forgot to stop.

Find and stop it:

```powershell
Get-NetTCPConnection -LocalPort 8000 -State Listen | Select-Object OwningProcess
Get-Process -Id <the process id>
Stop-Process -Id <the process id>
```

```bash
netstat -ano | grep :8000        # Git Bash
lsof -i :8000                    # Linux / macOS
```

Or just use different ports:

```powershell
.\scripts\run_local.ps1 -ApiPort 8080 -WebPort 3001
```

If you change the API port you must also change `NEXT_PUBLIC_API_BASE_URL` in
`apps/web/.env.local`, and — if you change the redirect URI — the registered
redirect URL in the Upstox developer portal.

### `TOKEN_ENCRYPTION_KEY` is missing or invalid

Symptoms: the backend refuses to start, or connecting Upstox fails at the point
where the token would be saved. A Fernet key must be exactly 32 bytes encoded
as URL-safe base64 — 44 characters ending in `=`. A hand-typed string will not
work.

Generate a proper one and paste it into `.env`:

```powershell
.venv\Scripts\python.exe scripts\generate_key.py
```

Restart the backend afterwards — settings are read once at startup and cached.

### Upstox returns 401

Access tokens issued by Upstox **expire at 03:30 IST the next day, and there is
no refresh token**. You must reconnect through the UI every day you use the
tool. The API surfaces this as the error code `UPSTOX_AUTH_EXPIRED`, and the UI
shows a **Reconnect Upstox** state.

If you have just reconnected and still get 401, see
[docs/UPSTOX.md](UPSTOX.md#when-things-go-wrong).

### A scan returns no results

That is frequently the correct answer — the setup is meant to be rare. Before
assuming a bug, open the **diagnostics** list in the scan result. Every scanned
symbol that did not match carries a code explaining why. The common ones:

| Code | Meaning |
| --- | --- |
| `NO_MATCH` | Scanned successfully; no qualifying setup in the window. Nothing is wrong. |
| `NO_DATA` | No candles stored for this instrument. Run a data sync. |
| `INSUFFICIENT_HISTORY_EMA800` | Fewer than ~800 sessions of history plus warm-up. Run a **full** backfill. |
| `INSUFFICIENT_HISTORY_BANDS` | Fewer than 20 bars of distance history, so no Bollinger Bands. |
| `INSUFFICIENT_HISTORY_COMPARISON` | Fewer than 248 bars, so no alpha. |
| `NO_SESSION_IN_WINDOW` | The symbol has no candle in the latest three sessions — often a suspended or newly listed stock. |
| `STALE_LATEST_CANDLE` | Stored data is older than the scan window. Sync. |
| `MISSING_BENCHMARK_ALIGNMENT` | Nifty 50 has no usable close on a required date. Sync the benchmark. |

The full list is in
[services/scanner/app/core/errors.py](../services/scanner/app/core/errors.py),
and how to read them is in
[docs/OPERATIONS.md](OPERATIONS.md#reading-the-diagnostics).

### `INSUFFICIENT_HISTORY_EMA800`

An EMA of length 800 needs more than 800 daily bars before it produces a value
at all, and then needs more bars still before that value stops being dominated
by its seed. NSE trades roughly 245–250 sessions a year, so 800 sessions is
already more than three years, and the scanner defaults to **six** years to
leave real warm-up room.

Fix it by running a **full** sync rather than an incremental one (in the UI:
the full-resync option; via the API: `POST /api/v1/data/sync` with
`{"full": true}`), and confirm `BACKFILL_YEARS` is still `6`.

A genuinely young listing simply cannot satisfy this rule, and never will until
it has traded long enough.

### PowerShell: "cannot be loaded because running scripts is disabled on this system"

PowerShell's execution policy blocks unsigned local scripts. Allow them for the
current window only:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

Then re-run your script. Nothing permanent changes and no admin rights are
needed. Alternatively invoke a single script with a bypass:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup_backend.ps1
```

### `npm ci` fails with a lockfile error

`npm ci` requires `package-lock.json` to be exactly in sync with
`package.json`. After changing dependencies, run `npm install` once to refresh
the lockfile and commit the result. The setup script already falls back to
`npm install` automatically.

### `ModuleNotFoundError` when running a backend command

You are almost certainly using the system Python instead of the virtualenv one.
Every backend command must go through `.venv\Scripts\python.exe` (Windows) or
`.venv/bin/python` (Unix). Confirm which interpreter you have:

```powershell
.venv\Scripts\python.exe -c "import sys; print(sys.executable)"
```

### Alembic: "Can't locate revision identified by ..."

Your database records a migration revision that no longer exists in the code —
usually after switching branches. Bring the code back in sync (`git pull`), or,
if the data is disposable, [reset the database](#reset-the-database-completely).
