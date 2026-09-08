Done — here's what you have and how to use it
765 tests passing (633 backend, 132 frontend), ruff clean, mypy clean, production build clean, zero dependency vulnerabilities.

One-time setup

# 1. Create the database (needs your postgres password)
psql -U postgres -h localhost -c "CREATE DATABASE purple_scanner;"

# 2. Config
copy .env.example .env
.venv\Scripts\python.exe scripts\generate_key.py    # paste into TOKEN_ENCRYPTION_KEY
Then edit .env and add your Upstox app's UPSTOX_CLIENT_ID / UPSTOX_CLIENT_SECRET, plus your postgres password in DATABASE_URL.

In your Upstox developer app, set the redirect URL to exactly:
http://localhost:8000/api/v1/auth/upstox/callback


# 3. Create the tables
cd services\scanner
..\..\.venv\Scripts\python.exe -m alembic upgrade head
Running it

.\scripts\run_local.ps1          # starts both, or run them separately:

# backend  (from services\scanner)
..\..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
# frontend (from apps\web)
npm run dev
Open http://localhost:3000

Daily use
Connect Upstox on the dashboard → approve → you're back
Refresh instruments (once a day, gets the NSE symbol list)
Watchlists → paste your symbols (comma or newline separated) → confirm any ambiguous ones
Sync data → first run downloads 6 years and takes a while; after that it only fetches new days
Run scan → results appear on /scans
Expand any row to see the raw numbers behind the decision. Skipped stocks and why are on /diagnostics. Export what you see to CSV from the results page.

Want to try it right now without Upstox? Go to /csv and upload a file with date,symbol,open,high,low,close,volume — same scanner, no login.

Three things to know
You must reconnect Upstox daily. Tokens die at 3:30 AM IST and Upstox gives no refresh token. The UI shows a clear "Reconnect" state — that's expected, not a bug.
Today's candle is excluded until 4:00 PM IST, because it isn't finished yet. The dashboard says so when it applies.
500 stocks scan in ~20 seconds once data is cached (measured, docs/PERFORMANCE.md).
What I did not verify — worth your attention
Postgres. You picked "I'll paste the password" but it never came through, so everything is proven on SQLite instead. The models are written for both and the Postgres DDL is verified by compiling it, but step 3 above is the first real Postgres run. It should just work — tell me if it doesn't.
Live TradingView parity. The maths is proven against a hand-derived reference implementation of Pine's documented formulas, and docs/PARITY.md lists the manual chart checks a human still has to do. I didn't claim parity nobody checked.
Whether Upstox daily data is split/bonus-adjusted. Documented as unverified in docs/DATA_NOTES.md — this is the most likely cause of any mismatch against a TradingView chart.
One change I made to your spec
Your EMA 200/800 rule (> 0 instead of != 0) is applied everywhere. I kept "EMA 800 can't be computed" as a separate diagnostic from "computed but failed the filter" — otherwise a data-coverage gap would look like a strategy rejection. Say the word if you'd rather they merge.

Also: I ran git init but haven't committed anything — say the word and I'll make the initial commit.