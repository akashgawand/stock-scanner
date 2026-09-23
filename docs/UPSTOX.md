# Connecting Upstox

The scanner has no market data of its own. Every candle it works with comes
from **Upstox**, an Indian stockbroker whose official API serves historical
daily candles for NSE instruments.

To use that API you need:

1. an Upstox trading account,
2. a **developer app** created inside your Upstox account, which gives you an
   API key and API secret, and
3. a per-session **access token**, which you obtain by logging in through the
   scanner's UI.

This page covers all three, and then the single most surprising fact about
Upstox tokens: **they expire every day at 03:30 IST and cannot be refreshed.**

**Contents**

1. [Vocabulary](#1-vocabulary)
2. [Create an Upstox developer app](#2-create-an-upstox-developer-app)
3. [The redirect URI must match exactly](#3-the-redirect-uri-must-match-exactly)
4. [Put the credentials in .env](#4-put-the-credentials-in-env)
5. [Connect from the UI](#5-connect-from-the-ui)
6. [Daily token expiry](#6-daily-token-expiry)
7. [The instrument master](#7-the-instrument-master)
8. [Rate limits](#8-rate-limits)
9. [Security](#9-security)
10. [When things go wrong](#10-when-things-go-wrong)

---

## 1. Vocabulary

**OAuth** — a standard way to let an application act on your behalf without you
ever giving it your password. You are sent to Upstox's own login page, you
approve, and Upstox hands the application a token.

**API key / client ID** — the public identifier of your developer app. Upstox
calls it the *API key*; the OAuth standard calls it the *client ID*. This
project's setting is named `UPSTOX_CLIENT_ID`. They are the same value.

**API secret / client secret** — the private half. `UPSTOX_CLIENT_SECRET`.
It proves the request really came from your app. It must never leave the
backend, and must never appear in frontend code or in a `NEXT_PUBLIC_*`
variable.

**Redirect URI** — the address Upstox sends the browser back to after you
approve. It carries a one-time authorisation code that the backend exchanges
for an access token.

**Access token** — the short-lived credential the backend attaches to every
data request.

**Refresh token** — a long-lived credential that many OAuth providers issue so
an application can silently obtain a new access token. **Upstox does not issue
one for this flow.** That is why you must reconnect daily.

**Instrument key** — Upstox's unique identifier for a tradable instrument, for
example `NSE_EQ|INE002A01018` for Reliance Industries or
`NSE_INDEX|Nifty 50` for the benchmark index. A ticker symbol like `RELIANCE`
is *not* unique across exchanges and segments; the instrument key is.

---

## 2. Create an Upstox developer app

You do this once. The exact wording of the Upstox portal changes from time to
time; the concepts do not. If a label below does not match what you see, follow
the official documentation at <https://upstox.com/developer/api-documentation/>.

1. Sign in to your Upstox account and open the developer portal
   (<https://account.upstox.com/developer/apps> at the time of writing).
2. Choose to create a new app.
3. Give it any name you like — `purple-scanner-local` is a reasonable choice.
   The name is for your own reference.
4. **Redirect URL**: enter exactly

   ```
   http://localhost:8000/api/v1/auth/upstox/callback
   ```

   Read [section 3](#3-the-redirect-uri-must-match-exactly) before you type
   anything else here.
5. Save the app. Upstox shows you an **API key** and an **API secret**.
6. Copy both immediately. The secret is often shown only once; if you lose it
   you must regenerate it, which invalidates the old one.

---

## 3. The redirect URI must match exactly

Upstox compares the redirect URI in the login request against the one
registered on your app **as an exact string**. If they differ by a single
character, Upstox refuses the login before you ever see a consent screen.

Three values must therefore be identical:

1. the **Redirect URL** registered in the Upstox developer portal,
2. `UPSTOX_REDIRECT_URI` in your `.env`,
3. the URL the backend actually listens on.

For local development all three are:

```
http://localhost:8000/api/v1/auth/upstox/callback
```

Things that break the match, all of which look harmless:

| Wrong | Why |
| --- | --- |
| `https://localhost:8000/...` | Different scheme. |
| `http://127.0.0.1:8000/...` | `127.0.0.1` is not the string `localhost`. |
| `http://localhost:3000/...` | That is the frontend port. The **backend** receives the callback. |
| `http://localhost:8000/api/v1/auth/upstox/callback/` | Trailing slash. |
| `http://localhost:8000/auth/upstox/callback` | Missing the `/api/v1` prefix. |

If you run the backend on a different port (`run_local.ps1 -ApiPort 8080`), the
redirect URI changes with it and you must update the registered URL too.

### In production

A deployed instance **must use HTTPS**:

```
https://scanner.example.com/api/v1/auth/upstox/callback
```

The authorisation code travels back to you inside that URL. Over plain HTTP it
is readable by anything on the network path. Register the HTTPS URL in the
Upstox portal and set the same value in the deployed `UPSTOX_REDIRECT_URI`.
Also set `WEB_ORIGIN` to the HTTPS origin the UI is served from, or the browser
will block the API calls with a CORS error.

---

## 4. Put the credentials in `.env`

Open the `.env` file in the repository root (created for you by
[scripts/setup_backend.ps1](../scripts/setup_backend.ps1)) and fill in:

```dotenv
UPSTOX_CLIENT_ID=your-api-key-here
UPSTOX_CLIENT_SECRET=your-api-secret-here
UPSTOX_REDIRECT_URI=http://localhost:8000/api/v1/auth/upstox/callback
```

Make sure `TOKEN_ENCRYPTION_KEY` is also filled in — the backend cannot store a
token without it. See
[docs/SETUP.md](SETUP.md#5-generate-the-token-encryption-key).

**Restart the backend after editing `.env`.** Settings are read once at startup
and cached; a running server will not notice the change.

Confirm the backend sees them:

```powershell
curl http://localhost:8000/api/v1/auth/upstox/status
```

The response includes `configured`. If it is `false`, the client ID or secret
is still missing, and any attempt to connect will fail with
`UPSTOX_NOT_CONFIGURED`.

---

## 5. Connect from the UI

1. Start both servers — [docs/SETUP.md](SETUP.md#7-run-both-servers).
2. Open <http://localhost:3000>.
3. Click **Connect Upstox**.

What happens next:

1. The browser is sent to `GET /api/v1/auth/upstox/start` on the backend.
2. The backend generates a random one-time **state** value, remembers it, and
   redirects you to Upstox's login page. The state expires after
   `OAUTH_STATE_TTL_SECONDS` (10 minutes by default); its job is to prove that
   the callback which comes back belongs to the login *you* started, and not to
   a request forged by another site.
3. You log in to Upstox and approve access. **You type your credentials on
   Upstox's own page — this application never sees your password.**
4. Upstox redirects your browser to `UPSTOX_REDIRECT_URI` with a one-time
   authorisation code.
5. The backend exchanges that code, plus its client secret, for an access
   token, encrypts the token with your `TOKEN_ENCRYPTION_KEY`, stores it in
   PostgreSQL, and sends you back to the UI.

The UI now shows a connected state, including when the token expires. The same
information is available from `GET /api/v1/auth/upstox/status`:

| Field | Meaning |
| --- | --- |
| `configured` | The server has a client ID and secret. |
| `connected` | A usable token is stored. |
| `expiresAt` | When the stored token stops working. |
| `expiresInSeconds` | Time remaining. |
| `needsReconnect` | True once the token has expired or is about to. |
| `upstoxUserId` | Which Upstox account is connected. |
| `connectedAt` | When you last connected. |

To disconnect deliberately, use the UI's disconnect action
(`DELETE /api/v1/auth/upstox/connection`). It deletes the stored token.

---

## 6. Daily token expiry

> **An Upstox access token expires at 03:30 IST on the day after it was
> issued, and Upstox does not issue a refresh token for this flow. There is no
> way for the application to renew it silently. You must reconnect through the
> UI each day you use the scanner.**

Consequences worth internalising:

- The expiry is a **fixed wall-clock time**, not a duration. A token created at
  09:00 IST lasts about 18 hours; one created at 23:00 IST lasts about
  four and a half. Neither survives past 03:30 IST.
- Nothing the backend can do avoids this. Retrying does not help. Storing the
  token longer does not help.
- Therefore **the app never loops trying to re-authenticate**. It fails fast
  with `UPSTOX_AUTH_EXPIRED` and waits for you.

### What you see

The UI switches to a **Reconnect Upstox** state as soon as the stored token has
expired (or `needsReconnect` becomes true). Any action needing fresh data —
refreshing instruments, syncing candles, running a scan with sync enabled — is
blocked with a clear message rather than silently returning stale or empty
results.

Reconnecting is the same three clicks as the first time. Your watchlists,
stored candles and scan history are untouched — only the token is replaced.

### What still works without a token

Everything that reads already-stored data:

- browsing past scan results,
- viewing and editing watchlists,
- running a scan **with syncing turned off**, over the candles already in your
  database (the results are then as fresh as your last successful sync — check
  `latestDataDate` on each row).

### The daily rhythm

NSE closes at 15:30 IST. This project treats a session as complete after
`MARKET_CLOSE_FINALIZATION_HHMM` (16:00 IST by default). So the natural routine
is:

1. Some time after 16:00 IST, open the UI.
2. Reconnect Upstox (the token from yesterday is gone).
3. Sync data — incremental, and fast.
4. Run the scan.

If you have enabled the built-in scheduled scan, it fires at 16:30 IST — but it
still needs a valid token at that moment, which means you must have reconnected
that day. A scheduled run without a token is **blocked with
`UPSTOX_AUTH_EXPIRED` and does not retry**. See
[docs/OPERATIONS.md](OPERATIONS.md#scheduled-scans).

---

## 7. The instrument master

The **instrument master** is Upstox's catalogue of every tradable instrument:
symbol, company name, exchange, segment, instrument type, ISIN, and the
instrument key the API needs.

The scanner downloads it from `UPSTOX_INSTRUMENTS_URL` and stores it locally, so
that when you type `RELIANCE` it can turn that into the right instrument key.

Refresh it:

- from the UI's instrument refresh action, or
- `POST /api/v1/instruments/refresh`.

Refresh it when:

- you set the project up for the first time (nothing resolves until you do),
- the app reports `INSTRUMENTS_STALE`,
- a stock you expect to find is not there — new listings appear only after a
  refresh,
- a company has changed its ticker symbol.

The download is a few tens of megabytes gzipped and takes some seconds. It is
not part of the daily routine; weekly is plenty.

---

## 8. Rate limits

Upstox limits how many requests you may make in a period. Exceed it and
requests fail; the app reports `PROVIDER_RATE_LIMITED`.

The scanner defends against this in three ways:

- `PROVIDER_MAX_CONCURRENCY` (default **6**) caps how many symbols are fetched
  at once.
- Retryable failures — including rate limiting — are retried with exponential
  backoff, controlled by `HTTP_MAX_RETRIES`, `HTTP_BACKOFF_BASE_SECONDS` and
  `HTTP_BACKOFF_MAX_SECONDS`.
- Finalized incremental daily syncs use OHLC V3 batches of up to 500 instruments,
  so day-to-day traffic is only a handful of requests even for a large universe.
- Initial backfills, weekly candles, and multi-session repairs retain the paced
  historical-candle path.
- Fundamental requests use that same process-wide pacer. Normalized quarterly
  income statements and key ratios are cached by ISIN for seven days by default,
  so repeated Fundamental Growth scans fetch only missing or expired companies.

If you hit rate limits during the initial backfill, **lower**
`PROVIDER_MAX_CONCURRENCY` (to 3, or 2) and try again. Raising it is the usual
way to make things worse. Current published limits are on the
[Upstox API documentation](https://upstox.com/developer/api-documentation/);
they change, so do not hard-code assumptions about them.

Change fundamental freshness with `FUNDAMENTAL_CACHE_TTL_HOURS`; do not raise
request concurrency to force a large uncached universe through more quickly.

---

## 9. Security

- **The client secret never leaves the backend.** It is not in any API
  response and not in any `NEXT_PUBLIC_*` variable. Anything with that prefix
  is compiled into the browser bundle and is effectively public.
- **The access token is encrypted at rest.** It is stored in PostgreSQL
  encrypted with Fernet using `TOKEN_ENCRYPTION_KEY`; the plaintext exists only
  in memory while a request is in flight.
- **`.env` is gitignored** and must stay that way. If a secret is ever
  committed, regenerate it in the Upstox portal — deleting the commit is not
  enough, because history is recoverable.
- **The token grants access to your Upstox account** within the scopes you
  approved. Treat it like a password.
- **In production use HTTPS end to end.** The authorisation code and the token
  both travel over the network.
- **This application is read-only with respect to your broker.** It fetches
  historical candles and instrument metadata. It contains no order-placement
  code path.

---

## 10. When things go wrong

Every failure comes back in the same shape:

```json
{"error": {"code": "UPSTOX_AUTH_EXPIRED", "message": "Reconnect Upstox to fetch current data.", "details": {}}}
```

| Code | What it means | What to do |
| --- | --- | --- |
| `UPSTOX_NOT_CONFIGURED` | The server has no `UPSTOX_CLIENT_ID` / `UPSTOX_CLIENT_SECRET`. | Fill them in `.env` and **restart the backend**. |
| `UPSTOX_NOT_CONNECTED` | Configured, but no token has ever been stored. | Click **Connect Upstox**. |
| `UPSTOX_AUTH_EXPIRED` | The stored token has expired — the normal daily state. | Click **Reconnect Upstox**. |
| `UPSTOX_OAUTH_STATE_INVALID` | The login attempt expired (>10 minutes) or the callback did not match the attempt you started. | Start the connect flow again, and finish it promptly. |
| `UPSTOX_OAUTH_FAILED` | Upstox rejected the authorisation. | Almost always a redirect-URI mismatch — re-read [section 3](#3-the-redirect-uri-must-match-exactly). Also check the secret is current. |
| `PROVIDER_RATE_LIMITED` | Too many requests too quickly. | Wait, then lower `PROVIDER_MAX_CONCURRENCY`. |
| `PROVIDER_UNAVAILABLE` | Upstox is down, unreachable, or timed out. | Check <https://upstox.com>; retry later. |
| `PROVIDER_BAD_RESPONSE` | Upstox answered with something the app could not parse. | Usually an upstream API change. Check the backend logs and the Upstox changelog. |
| `INSTRUMENTS_STALE` | The local instrument master is too old. | Refresh instruments. |
| `INSTRUMENT_NOT_FOUND` | No active NSE instrument matches that symbol. | Check the spelling; refresh instruments; the stock may be delisted. |
| `INSTRUMENT_AMBIGUOUS` | Several instruments match. | Pick one explicitly — see [docs/OPERATIONS.md](OPERATIONS.md#resolving-ambiguous-symbols). |
| `BENCHMARK_NOT_RESOLVED` | Nifty 50 could not be found in the instrument master. | Refresh instruments; verify `BENCHMARK_INSTRUMENT_KEY`. |

### "I reconnected and I still get 401"

Work through these in order:

1. **Is the backend actually restarted** since you last edited `.env`? Settings
   are cached at startup.
2. **Is `UPSTOX_REDIRECT_URI` identical** to the registered URL, including
   scheme, host, port, path and absence of a trailing slash?
3. **Was the secret regenerated** in the Upstox portal? Regenerating
   invalidates the previous one; `.env` must be updated.
4. **Did `TOKEN_ENCRYPTION_KEY` change?** A different key cannot decrypt a token
   stored under the old one. The app reports "not connected"; reconnect once.
5. **Is your system clock correct?** Token expiry is wall-clock based; a badly
   skewed clock makes a valid token look expired, or vice versa.
6. **Is the Upstox account itself in good standing?** An account that is locked
   or requires re-KYC cannot issue tokens.
