# Purple Setup Scanner

A local web application that scans a list of NSE (National Stock Exchange of
India) equities you choose, using official **Upstox** daily candle data, and
shows you only the stocks that produced a qualifying **bearish purple setup**
in the **latest three completed NSE trading sessions**.

It is a **decision-support tool**. You read the output and decide what to do
next. Nothing more.

---

## What it does NOT do — read this first

This application **never places, modifies or cancels an order**. It has no
connection to any order-placement API, and no code path that could reach one.

It also deliberately does not implement:

| Not implemented | Why you might have expected it |
| --- | --- |
| Order placement / execution | Common in "trading" apps. Absent here by design. |
| Breakout monitoring or intraday alerts | The scanner reads **completed daily candles** only. |
| Bullish / long setups | Only the bearish purple setup is defined. |
| Stop-loss or target calculation | This tool has no opinion on risk. |
| Position sizing | Same. |
| Backtesting or performance statistics | It reports the current state, not history. |
| Paper trading or a portfolio ledger | It does not track what you own. |

If you want any of those, they are separate projects. Do not read a scanner
match as a recommendation to trade.

---

## What a "bearish purple setup" is

Some vocabulary first, because the rest of this section depends on it.

- **Candle** — one trading day's `open`, `high`, `low`, `close` for one stock.
- **EMA (Exponential Moving Average)** of length *N* — a smoothed average of
  the last *N* closes that weights recent days more heavily.
- **Distance lane** — how far today's close sits above or below an EMA, as a
  percentage: `distance_N = ((close − EMA_N) / EMA_N) × 100`. Positive means
  the price is above that EMA, negative means below.
- **Bollinger Bands** — a band drawn around a series: the 20-period simple
  average of the series (the *basis*), plus and minus 2 standard deviations.
  Here the bands are drawn around each **distance lane**, not around price.
- **Fast lanes** — the distance lanes for EMA 10, EMA 20 and EMA 50.
- **Alpha** — how much a stock out-performed the Nifty 50 index over a window.

A candle qualifies as a bearish purple setup when **all four** conditions hold
on that one candle:

1. **The candle is bearish.** `close < open`. A doji (`close == open`) does
   **not** qualify.

2. **At least 2 of the 3 fast lanes are outside their own Bollinger Bands.**
   Each of the three fast lanes has its own independent 20-period, 2.0-sigma
   band set. A lane is *outside* when `distance_N > upper_N` or
   `distance_N < lower_N`. The comparison is **strict** — a value sitting
   exactly on a band counts as inside. This is a **state**, not a crossover
   event: if a lane stays outside for five sessions, it is outside on all five.
   Lanes may be outside in different directions; `UPPER`, `LOWER` and `MIXED`
   combinations all qualify.

3. **The close is above both slow EMAs.** The EMA 200 and EMA 800 distances
   must both be **greater than zero** — `distance_200 > 0` **and**
   `distance_800 > 0` — which means the closing price sits above both the
   200-period and the 800-period EMA. A close below *either* slow EMA
   disqualifies the setup, and the comparison is **strict**, so a distance of
   exactly zero disqualifies too.

   This is the **long-term trend filter**: the setup only fires on a stock that
   is still in a longer-term uptrend. It is also what forces the long history
   requirement — see [the six-year backfill](docs/OPERATIONS.md#the-initial-six-year-backfill).

4. **Positive 248-bar alpha versus Nifty 50.**
   `alpha = stock_return − nifty_return`, measured over the last 248 bars, must
   be greater than zero. The stock's own trading-date index is the anchor
   calendar; Nifty closes are aligned onto it (sorted, de-duplicated, and
   forward-filled only where a date is genuinely missing).

A stock appears in the results if **any** candle in the latest three completed
sessions satisfied all four.

### What the four rules are looking for, together

Read as a whole, the conditions describe **a short-term pullback inside a
strong long-term uptrend, in a stock that is beating the market**:

| Rule | Its job |
| --- | --- |
| 1 — bearish candle | The **short-term weakness**. The day closed down. |
| 2 — 2 of 3 fast lanes outside their bands | The **stretch**. Price is statistically unusually far from its fast EMAs, so this is not an ordinary down day. |
| 3 — close above both EMA 200 and EMA 800 | The **long-term trend filter**. The stock is still in a longer-term uptrend; a stock below either slow EMA is excluded outright. |
| 4 — positive 248-bar alpha vs Nifty 50 | The **relative-strength filter**. Over roughly the last year it has out-performed the index. |

Rules 3 and 4 exist to keep the scanner away from stocks that are simply
falling. Without them, a bearish stretched candle in a persistent downtrend
would match just as readily as a pullback in a market leader — and those are
entirely different situations.

The exact arithmetic — including why Pine Script's EMA seeding is reproduced by
hand rather than using `pandas.ewm`, and why the standard deviation is the
population (`ddof=0`) form — is documented in `docs/PARITY.md` and in the
docstrings of [services/scanner/app/indicators](services/scanner/app/indicators).

---

## Documentation map

| Document | Read it when you want to |
| --- | --- |
| [AGENTS.md](AGENTS.md) | Give a coding agent the authoritative repository map, change workflows, file ownership, and validation checklist. |
| [docs/SETUP.md](docs/SETUP.md) | Install everything and get it running locally. Includes the **complete environment-variable reference** and a troubleshooting section. |
| [docs/UPSTOX.md](docs/UPSTOX.md) | Create an Upstox developer app, connect it, and understand the **daily token expiry**. |
| **[docs/GUIDE.md](docs/GUIDE.md)** | **Start here.** The complete illustrated guide — what it does, every term defined, setup, daily use, reading results, diagrams. |
| [docs/OPERATIONS.md](docs/OPERATIONS.md) | Build a watchlist, run the first backfill, run a scan, **read the results**, schedule scans, and back up the database. |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Understand how the code is laid out and why, before changing it. |
| [docs/DATA_NOTES.md](docs/DATA_NOTES.md) | Understand the known data limitations — splits, bonuses, adjusted vs unadjusted prices — before trusting a number. |
| [docs/PARITY.md](docs/PARITY.md) | See how the indicator maths is proven against TradingView. *(Maintained separately.)* |
| [docs/PERFORMANCE.md](docs/PERFORMANCE.md) | Measured runtime and memory for a 500-symbol, six-year scan, and how to re-run the benchmark yourself. |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Make a change and get it merged. |

---

## Repository layout

```
purple-scanner/
├── apps/web/                  Next.js 15 + TypeScript + Tailwind UI
├── services/scanner/          FastAPI backend
│   ├── app/
│   │   ├── api/v1/            HTTP routers and the Pydantic request/response contract
│   │   ├── auth/              Upstox OAuth, Fernet token encryption, token storage
│   │   ├── core/              config.py (every setting), errors.py (every error code)
│   │   ├── data_providers/    Upstox provider, CSV provider, instrument master
│   │   ├── db/                SQLAlchemy models, session handling, repositories
│   │   ├── indicators/        TradingView-compatible EMA, distance, Bollinger maths
│   │   ├── scans/             The pure scanner engine and the NSE market calendar
│   │   ├── services/          Sync, scan orchestration, scheduler
│   │   └── main.py            Application entry point
│   ├── migrations/            Alembic database migrations
│   ├── tests/                 unit / db / provider / api tests
│   └── requirements.txt, requirements-dev.txt, pyproject.toml, alembic.ini
├── docs/                      This documentation
├── scripts/                   Setup and run helpers (PowerShell and Bash)
├── .github/workflows/ci.yml   Continuous integration
└── .env.example               Template for your local .env
```

---

## Quick start

Full detail, including every prerequisite, is in [docs/SETUP.md](docs/SETUP.md).
This is the short version for a machine that already has Node 20, Python 3.12+
and PostgreSQL installed.

### Windows PowerShell

```powershell
# PowerShell blocks unsigned scripts by default. This allows them for this
# window only; it changes nothing permanently.
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass

# 1. Create the database (you will be prompted for the postgres password)
& "C:\Program Files\PostgreSQL\18\bin\psql.exe" -U postgres -h localhost -c "CREATE DATABASE purple_scanner;"

# 2. Backend: virtualenv, dependencies, .env, migrations
.\scripts\setup_backend.ps1

# 3. Generate the token-encryption key and paste it into .env
.venv\Scripts\python.exe scripts\generate_key.py

# 4. Frontend: npm install and apps/web/.env.local
.\scripts\setup_frontend.ps1

# 5. Run both servers together (Ctrl-C stops both)
.\scripts\run_local.ps1
```

### Git Bash / Linux / macOS

```bash
psql -U postgres -h localhost -c "CREATE DATABASE purple_scanner;"

./scripts/setup_backend.sh
.venv/Scripts/python.exe scripts/generate_key.py   # .venv/bin/python on Linux/macOS
./scripts/setup_frontend.sh
./scripts/run_local.sh
```

Then open:

- **UI** — <http://localhost:3000>
- **API docs** (interactive, generated by FastAPI) — <http://localhost:8000/docs>

Before your first scan you still need to connect Upstox and load some history.
Follow [docs/UPSTOX.md](docs/UPSTOX.md), then
[docs/OPERATIONS.md](docs/OPERATIONS.md#your-first-scan-start-to-finish).

---

## Command cheat sheet

All backend commands assume you are in `services/scanner` and use the
repository-root virtualenv. On Windows that interpreter is
`..\..\.venv\Scripts\python.exe`; on Linux/macOS it is `../../.venv/bin/python`.

| Task | Command (Windows, from `services\scanner`) |
| --- | --- |
| Run the API with auto-reload | `..\..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000` |
| Run the tests | `..\..\.venv\Scripts\python.exe -m pytest -q` |
| Lint | `..\..\.venv\Scripts\python.exe -m ruff check .` |
| Check formatting | `..\..\.venv\Scripts\python.exe -m ruff format --check .` |
| Type check | `..\..\.venv\Scripts\python.exe -m mypy app` |
| Apply migrations | `..\..\.venv\Scripts\python.exe -m alembic upgrade head` |

| Task | Command (from `apps/web`) |
| --- | --- |
| Run the UI in dev mode | `npm run dev` → <http://localhost:3000> |
| Lint | `npm run lint` |
| Type check | `npm run typecheck` |
| Run the tests | `npm run test` |
| Production build | `npm run build` |
| Format | `npm run format` / `npm run format:check` |

---

## No Docker

This project uses **no Docker, no Docker Compose and no dev containers**. You
install PostgreSQL, Python and Node directly on your machine. That is a
deliberate choice, not an omission: the app is a single-developer local tool,
and a native install removes a whole layer of networking and volume-mount
problems from the setup path.

The one exception is continuous integration: `.github/workflows/ci.yml` uses a
GitHub Actions *service container* to get a throwaway PostgreSQL 16 for the
test run. That is runner infrastructure, not local tooling, and you never
interact with it.

---

## Licence and data

Market data comes from Upstox under your own Upstox account and their terms of
service. This repository contains no market data. Read
[docs/DATA_NOTES.md](docs/DATA_NOTES.md) before relying on any number this tool
prints.
