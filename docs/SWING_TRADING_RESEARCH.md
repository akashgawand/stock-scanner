# Purple Scanner swing-trading review

**Implementation update:** the confirmed integrity fixes have now been applied. The
review below records the original findings; section 10 describes the current behavior.

Reviewed 7 September 2026. Scope: all 11 registered strategies, the single-symbol swing scorer, relevant orchestration/data code, stored scan diagnostics, and external research. Database inspection used read-only transactions. Existing application code and settings were not changed. The database was being synced during inspection; counts are observations, not a frozen market snapshot.

**Conclusion:** Fix scan freshness and completed-candle integrity first. Then use a smaller liquid universe, separate candidate discovery from entry confirmation, and measure outcomes. Adding more named strategies or lowering every threshold will not establish a profitable edge. No strategy here has demonstrated superior net swing-trading returns in this review.

Assumption for the proposed workflow: long-only NSE cash equities, approximately 5–20 trading days per position. Weekly rally setups may require substantially longer holds. Capital, acceptable drawdown, and actual trade history were not supplied, so position-risk examples are illustrative.

## 1. What the stored data actually shows

The largest watchlist, `NSE 5000`, contains 3,470 instruments. Other lists contain 2,000, 500 and 100 instruments; the list named `nifty50` contains only one instrument. Names do not establish index membership.

Recent saved runs:

| Strategy | Run date | Evaluated session/week-start | Requested | Scanned | Matches |
|---|---|---|---:|---:|---:|
| Daily EMA pullback | Sep 7 | Sep 1 | 3,470 | 2,925 | 158 |
| Minervini VCP | Sep 7 | Sep 1 | 3,470 | 2,855 | 2 |
| Weekly rally | Sep 7 | Aug 31 | 3,470 | 2,824 | 3 |
| About to Breakout | Sep 4 | Sep 1 | 3,470 | 2,924 | 141 |
| J Law confluence | Sep 4 | Sep 1 | 3,470 | 2,854 | 0 |
| Weekly trendline breakout | Sep 4 | Aug 24 | 3,470 | 3,050 | 200 |

These are different runs and dates, not a controlled strategy comparison. `PARTIAL` does not automatically mean an API outage: insufficient history and other non-scannable results also affect status. Matches are setup detections, not executed or profitable trades.

Daily storage held 3,355,502 candles across 3,470 instruments; 3,364 instruments had data through September 4. Weekly storage held 718,675 candles across 3,471 instruments. Nevertheless, the saved daily scans above ended at September 1.

### Confirmed freshness failure in the workflow

- September 7 daily sync started at 05:47 IST and completed at 06:50:15.
- The September 2–4 Nifty daily candles were fetched at 06:50:11.
- The latest Minervini scan began at 06:47; pullback scans began earlier. Their stored window ended September 1.
- `apps/web/app/champion-lab/champion-lab-client.tsx` explicitly submits `sync: false`.
- `services/scanner/app/services/sync_service.py` appends the benchmark after the requested instruments. A large sync can update many stocks before refreshing the calendar anchor.
- `completed_session_window()` derives expected dates from benchmark candles already in the database. A stale benchmark therefore supplies a stale calendar without an independent freshness check.

The benchmark was current through September 4 by the later inspection. The issue is stale saved results and the workflow that permits them, not a claim that the benchmark remained stale.

**Recommended correction:** prioritize benchmark refresh, wait for the relevant sync to finish, establish the expected completed exchange session independently, and attach both expected and actual dates to scan output. Use a consistent data cutoff for the entire scan. Re-run after successful refresh; do not treat old saved matches as today's entries.

### Confirmed weekly snapshot problem

The Nifty weekly row dated August 31 was fetched September 4 at 07:54 IST, before Friday trading. Its stored close was 23,873.45, matching Thursday's daily close; Friday's daily close was 23,897.70. At inspection that weekly row had not yet been refreshed, and a weekly sync was running.

`latest_completed_weekly_sessions()` considers the week complete once Friday's finalization time has passed. It does not check whether the stored row was fetched after completion. A Thursday snapshot can consequently be treated as a final weekly candle on Monday. The existing weekly overlap refresh is useful, but the scan must wait for it and verify finalization.

**Recommended correction:** track whether a bar was fetched after its completion boundary; exclude provisional bars from final signals. Reconcile weekly OHLCV with completed daily aggregation on representative symbols, including holiday weeks. Do not overwrite vendor data merely because a mismatch exists; investigate endpoint semantics first.

## 2. Where candidates disappear

The latest Minervini run recorded these major vetoes:

| Reason | Instruments |
|---|---:|
| Weekly trend not bullish | 1,925 |
| No fresh daily trigger | 778 |
| Insufficient daily/weekly history | 613 |
| Stale data | 74 |
| Trend template not confirmed | 34 |
| Risk/reward below minimum | 34 |
| Weak liquidity or volume | 30 |
| Stop too wide/invalid | 25 |

Counts overlap at some stages; early returns also mean later conditions are not measured for every stock. They must not be added together as mutually exclusive counts.

This run's main restriction was technical trend/trigger/history qualification, not unavailable fundamentals. For the latest J Law run, one result explicitly reported `FUNDAMENTALS_UNAVAILABLE`; it had zero final matches. Keep unavailable fundamentals distinct from failed fundamentals.

The latest weekly rally run flagged 2,634 instruments as too far below resistance, 2,306 without higher lows, 2,094 outside its RSI range, and 635 with insufficient weekly history. These are unions of reasons across evaluated weeks, with overlap. Reducing `minimumScore` cannot rescue a symbol rejected by these hard conditions before scoring.

## 3. Review of every strategy

Registry: `services/scanner/app/scans/strategies.py`. Strategy implementations are in the same directory.

| Strategy | Actual role and limitation | Suggested use |
|---|---|---|
| Purple setup | Bearish candle, fast distance-band extremes, close above EMA200/800 and positive 248-bar excess return. Upper/lower/mixed extremes all qualify; these are different market situations. EMA800 excludes shorter histories. | Context/watchlist only; test upper/lower/mixed variants separately and require a defined long-entry confirmation. |
| SMA golden cross | Configurable SMA crossover, default 50/200. It is an event, not a continuing trend scan. | Slow trend context; not the primary short swing entry. |
| Daily EMA pullback | EMA50 > EMA200, low touches EMA50, close reclaims it, RSI >50. Next available open entry, one ATR stop, two ATR target. | A useful baseline to evaluate, but misses shallow EMA20 pullbacks and lacks a liquidity gate in this evaluator. |
| About to Breakout | Within 5% below a prior 20-bar high, EMA trend, ATR contraction, volume above average, RSI 50–68, extension cap. | Discovery list. Test whether demanding expansion on the watch day excludes useful quiet bases. |
| Breakout Confirmed | Close above prior 20-bar high, volume strictly above 1.5x, RSI 50–70 and trend/extension filters. Next-open entry; signal-low minus ATR stop. | One of two initial execution hypotheses; test gap handling and structural risk. |
| Weekly trendline breakout | First completed-week break of a descending line with at least three prior pivot touches. | Weekly context. A fitted line alone does not establish liquidity, market leadership or profitable follow-through. |
| Swing Confluence | Daily breakout or EMA50 reclaim plus weekly EMA/SMA trend, trend template, contraction OR positive money flow, liquidity, stop and R/R gates. | Strict entry-confirmation shortlist; too restrictive to be the only discovery list. |
| Minervini VCP | Same technical confluence plus revenue/profit growth and institutional ownership checks. | Fundamental overlay. This is a project proxy, not an independently validated reproduction of a trader's returns. |
| J Law confluence | Same technical confluence plus growth and company/sector ROE and ROCE comparisons. | Another fundamental overlay, not independent technical diversification. |
| EMA crossover | Configurable EMA cross above/below, daily or weekly. Strong stocks that crossed long ago disappear. | Trend-change alert. A bearish cross is not a long entry; add a separate trend-state watch view if needed. |
| Weekly rally | 8–30 week base, weekly trend, relative strength and quality gates; early stage also requires proximity, contraction, drying volume and higher lows. | Longer-horizon discovery. Expect sparse output and avoid interpreting its score as a probability. |

The separate `swing_score.py` already grades trend, momentum, relative strength, volume, volatility and fundamentals. Reuse it for candidate explanation rather than adding another scoring engine. Its weights and verdict bands are hand-authored. **80/100 does not mean an 80% success probability.** Missing factors leave the denominator, so equal scores can reflect different amounts of evidence; display coverage and avoid mixing incomparable reports in one ranking.

Other material code findings:

- Confluence calls its framework checks independent, but several reuse the same price trend/averages. Agreement is correlated evidence, not independent confirmation.
- The Minervini route can pass without volatility contraction if money flow is positive. Its VCP label is therefore broader than a required contraction pattern.
- Confluence has no benchmark argument in its combined evaluator; it does not itself measure market/sector-relative leadership despite the rich stock-level trend checks.
- Confluence/rally/swing analysis plan entries at a completed close, whereas other strategies use the next available open. An after-close plan cannot assume a fill at that close. Recalculate risk and target room at the actionable entry.
- A target constructed as `entry + 2 * risk` supplies arithmetic, not evidence that price is likely to reach it.
- Rally liquidity uses weekly volume times weekly close. Its INR20 million threshold is weekly turnover, unlike the daily threshold in confluence. Normalize turnover to a comparable daily basis before comparing candidates.
- `analysis_service.py` loads stored candles without a completed-session cutoff, and `swing_score.analyze()` selects the last row. This path needs explicit provisional-bar exclusion and freshness validation.
- Confluence loads only 260 daily bars and 110 weekly bars, while the analyzer loads 600/160. Recursive EMA warmup differs. Compare indicators at identical dates/history policies before expecting agreement across surfaces.
- A historical replay must cut daily and weekly inputs at information actually available at the decision time; the current confluence API evaluates a latest-time plan and is not directly an as-of backtester.

## 4. Universe and data quality

The large watchlist includes 2,646 EQ, 448 SM, 232 BE, 116 ST and 28 BZ instrument-type records. It also includes instruments such as ETFs and a rights-entitlement symbol among sync failures. It is not a curated list of comparable liquid ordinary shares.

Start research with verified Nifty 500 ordinary equities, and a Nifty 200 subset for comparison. Verify membership instead of trusting the local watchlist name. Exclude products and trading categories your execution model does not support. Use actual traded-value/spread/participation constraints; a bigger universe is not automatically a better opportunity set.

The latest daily sync reported six failures, including invalid candle data and provider bad responses. Diagnose these separately from valid non-matches.

`docs/DATA_NOTES.md` correctly leaves corporate-action adjustment unresolved. The official [Upstox V3 historical-candle documentation](https://upstox.com/developer/api-documentation/v3/get-historical-candle-data/) reviewed here does not establish an adjustment guarantee. Check split/bonus events empirically and normalize prices and volumes consistently. Unadjusted corporate actions can corrupt returns, EMAs, ATR and volume comparisons for long periods. Also check duplicate rows, impossible OHLC, missing sessions, symbol/ISIN changes and stale benchmark forward-fills.

## 5. What the external evidence supports

The official [Nifty200 Momentum 30 description](https://www.niftyindices.com/indices/equity/strategy-indices/nifty200-momentum-30) uses six- and twelve-month returns adjusted for volatility. This supports investigating medium-term leadership as a ranking input in Indian equities. It does **not** validate an EMA20 entry, a 20-day breakout, or a 5–20 day holding period.

[AQR's trading-cost research](https://www.aqr.com/Insights/Research/Working-Paper/Trading-Costs-of-Asset-Pricing-Anomalies) finds materially different cost sensitivity across anomaly strategies and emphasizes implementation. Its evidence is not an NSE retail execution guarantee. The practical implication is to evaluate turnover, liquidity and net results, not just attractive charts or gross returns.

[Bailey and coauthors' backtest-overfitting research](https://www.davidhbailey.com/dhbpapers/backtest-prob.pdf) explains why searching many strategy variants can produce misleading historical winners. A single holdout does not account for all the trials. Log every attempted variant, constrain the search, evaluate across time blocks and preserve genuinely untouched forward observations.

Use [NSE corporate filings](https://www.nseindia.com/companies-listing/corporate-filings-application?id=eqCorpAnnouncementsNav) for announced financial results, meetings and corporate events. An event calendar can make overnight gap exposure explicit. Whether to exclude an event window is a strategy hypothesis, not a universal profitable rule.

## 6. Proposed swing workflow

These are testable design choices, not optimized parameters or promised profits.

1. **Data ready:** finalized daily/weekly stock and benchmark data agree on the intended cutoff. Otherwise label the run stale/incomplete.
2. **Eligible universe:** ordinary shares with sufficient history and executable liquidity. Preserve exclusions and reasons.
3. **Market context:** record broad-index trend and universe breadth. Compare performance by favorable, sideways and weak conditions before making a regime filter mandatory.
4. **Leadership ranking:** rank 63/126/252-session stock excess returns, volatility-adjusted momentum and sector-relative strength. Treat the shorter horizons and sector overlay as hypotheses to validate. The existing scorer already contains part of this information.
5. **Two setup families:** a controlled pullback in a leader, or a tight base/breakout in a leader. Start with the existing EMA50 pullback and confirmed breakout; compare an EMA20 pullback variant only as a small predefined experiment.
6. **Separate states:** `WATCHING`, `TRIGGERED`, `EXPIRED`, `INVALIDATED`. A watch candidate need not already satisfy an entry trigger. Maintain it until its setup expires or fails rather than losing it after a two-day signal window.
7. **Actionable trade plan:** trigger, earliest fill time, gap limit, structural invalidation, position size, plausible target room, time exit and scheduled events. Do not promote an old signal that already hit its stop or target.
8. **Rank only eligible entries:** show a manageable shortlist, but allow zero entries. A top-ranked stock can still be unsuitable.

A candidate row should show symbol, setup/state, data-as-of date, trigger/expiry, structural stop, risk percentage, R/R at proposed fill, volume ratio, liquidity, market/sector-relative rank, upcoming events, score coverage and measured historical outcomes for that setup family.

For a hypothetical INR100,000 account and 0.5% planned risk, the risk budget is INR500. At an INR500 entry and INR480 stop, the unadjusted size is `floor(500 / 20) = 25` shares. Include costs in sizing, cap portfolio/sector exposure, and account for gaps: the stop does not guarantee that maximum loss. These numbers illustrate arithmetic, not a personal risk recommendation.

## 7. How to find which strategy actually deserves capital

Build an outcomes ledger before introducing another named strategy. Reuse the pure indicator and signal functions, but provide explicit historical cutoffs and consistent execution semantics.

- Generate signals from completed bars; simulate entries only when the information was tradable. For a close-based signal, use next-session execution or a separately specified future trigger.
- Use historically available universe membership and fundamentals publication timestamps. If only today's survivors/current fundamentals exist, label the study exploratory; do not call it unbiased.
- Record a unique symbol/setup/trigger event. Overlapping 2–3-session windows must not count the same opportunity repeatedly.
- Include brokerage, applicable exchange/statutory charges, delivery charges where relevant, spread and slippage from the intended broker's current schedule. Stress worse costs and gap fills; do not invent a universal fee rate.
- Define gap-through-stop and unfilled-entry behavior. If daily OHLC touches both stop and target with unknown order, use a conservative convention or finer data rather than assuming the favorable path.
- Define maximum holding periods and portfolio capacity. Compare fixed targets versus a simple trailing/time exit with a small prespecified experiment list.
- Evaluate chronological walk-forward periods with separation for overlapping holding windows. Keep a trial ledger; avoid repeatedly tuning on the same test set. Use forward paper observations as a further check, not proof.
- Report net expectancy in R, number of unique trades, win rate, average win/loss, profit factor, drawdown, time in market, turnover, sector concentration and uncertainty. Compare portfolio returns with an appropriate total-return benchmark under comparable exposure.
- Check whether a few names, one sector or one month explain the result. Require robustness across periods and nearby reasonable parameters; no arbitrary trade count by itself establishes significance.

For example, 40% winners averaging +2R and 60% losers averaging -1R yield +0.2R gross expectancy. Costs and execution shortfalls can remove that edge. Increasing hit rate or match count alone does not answer the profitability question.

## 8. Implementation priority

| Priority | Work | Completion evidence |
|---|---|---|
| P0 | Freshness/finalization checks, benchmark-first sync, scan cutoff | A stale benchmark or pre-Friday weekly snapshot cannot produce a current final signal. |
| P0 | Data-quality diagnostics and corporate-action verification | Reconciled sample series; unresolved instruments visibly excluded. |
| P1 | Daily-normalized liquidity and verified ordinary-equity universe | Explainable eligibility counts on consistent units. |
| P1 | Discovery/trigger separation and reuse of swing analysis | Watchlist persists appropriately; expired/invalidated entries cannot be promoted. |
| P1 | Consistent entry/stop/gap semantics and outcomes ledger | Every evaluated trade can be replayed without future information. |
| P2 | Small walk-forward comparison of pullback and breakout families | Net performance and drawdown with trial/uncertainty reporting. |
| P2 | Market/sector ranking and score calibration | Incremental out-of-sample improvement over the simpler baseline. |

Relevant file map: `app/services/sync_service.py` for synchronization; `app/scans/calendar.py` for completion windows; `app/services/scan_service.py` for loading/running/persisting scans; `app/services/analysis_service.py` for analysis freshness; `app/scans/confluence.py`, `rally.py`, `breakout.py`, `ema_pullback.py`, and `swing_score.py` for rule behavior. Backend paths are relative to `services/scanner/`.

Validation performed: `../../.venv/Scripts/python.exe -m pytest tests/unit -q` from `services/scanner`, exit code 0, all 229 tests passed. Read-only database diagnostics and source tracing support the findings above. No performance backtest, current-stock recommendation, order execution or live provider re-sync was performed by this review. Consequently no expected return, winning strategy or profit guarantee is claimed.

## 9. Follow-up: code correctness versus strategy quality

The follow-up review on September 7 used small synthetic examples to distinguish reproducible implementation problems from untested strategy choices. Application behavior was not changed.

### Confirmed implementation and reporting issues

1. **Invalid stop marked viable — high priority.** `swing_score.py::_trade_plan()` checks `risk > 0`, but not `0 < stop_loss < entry`. Seventy valid-shaped candles with open/close 10, high 100 and low 1 produce ATR 99, a stop of -8.9 and `viable=True`, with risk 189% of entry. This is an extreme synthetic example, not evidence that a live stock had those candles. The analyzer does issue a wide-stop flag, but an impossible negative stop must not be called viable. Define separately whether viability means a valid price geometry or satisfaction of risk-policy limits.

2. **Impossible OHLC passes shared validation — high priority.** `engine.py::validated_candles()` accepts open=100, high=90, low=110, close=100 because each price is independently positive and finite. `swing_score.py::_clean()` retains the same row. Both need `low <= min(open, close) <= max(open, close) <= high`. The Upstox parser already has some upstream validation; this reproduction establishes a shared-validator gap, not that the live database is populated with impossible prices.

3. **Analyzer has no completed-bar cutoff — high priority.** `analysis_service.py` calculates `latest_completed` for response metadata but does not use it to filter loaded candles before calling `analyze()`. That function selects the last daily and weekly rows. In a synthetic reproduction, appending one purported provisional daily bar advanced the report's as-of date from June 30 to July 1 and changed the price used for analysis. Its rounded score happened to remain 76; a stable score does not prove stable inputs. Fix at the orchestration boundary for both timeframes, and also verify fetch-after-finalization for weekly snapshots as described above.

4. **Coverage metadata overstates partial fundamental evidence — medium priority.** `_rescale()` gives a pillar its whole available weight when any factor is available. Supplying only revenue growth, with the other four fundamental factors absent, marks all 15 fundamental points available. This is deliberate score normalization, but it does not measure actual factor coverage. Keep normalized scoring separate from completeness; show one-of-five available rather than implying complete fundamental evidence.

5. **Daily and weekly turnover units differ — medium priority.** Rally's mean of weekly volume times weekly close is a weekly metric; confluence's matching numerical threshold is daily. This is a comparability defect if both are intended to enforce the same liquidity policy. Use daily traded value or divide each weekly measure by its actual included trading-session count, with clear approximation labels.

The scan/sync and pre-finalization weekly issues in section 1 remain the highest operational priorities.

### Indicators: what is and is not established

- **Distance:** the reviewed percentage-distance formula is correct for its stated definition, including zero/non-finite denominator handling.
- **Bollinger Bands:** clean-input SMA and population-standard-deviation arithmetic matches the stated specification. This does not establish full Pine parity for missing values or the original indicator's drawing transforms.
- **RSI and ATR:** the ordinary Wilder formulas look consistent. Independent clean-input examples reproduced RSI=75 for closes [10,11,10,12] at length 3, and ATR=25/9 after the fourth example candle at length 3. See TradingView's [RSI calculation](https://www.tradingview.com/support/solutions/43000502338-relative-strength-index-rsi/) and [ATR definition](https://www.tradingview.com/support/solutions/43000501823-average-true-range-atr/). Flat-series and missing-value behavior still require direct platform fixtures; the local RSI deliberately returns 50 when both smoothed gain and loss are zero.
- **EMA:** the implementation is a valid SMA-seeded EMA. Its general claim of current TradingView parity is unproven. The official [older Pine v3 reference](https://fr.tradingview.com/pine-script-reference/v3/) includes an SMA-seeded example, so it would be wrong to declare SMA seeding universally erroneous. No current TradingView chart export was available in this review. For length 3 and [10,11,12,13,14], the project returns [NaN,NaN,11,12,13], while first-observation seeding returns [10,10.5,11.25,12.125,13.0625]. This demonstrates sensitivity, not which behavior the user's original Pine indicator requires. Verify identical symbol, adjusted data, timeframe, history start, Pine version and source before changing it.
- **Existing tests:** the local EMA reference loop repeats the same seeding premise as production code. Agreement proves internal consistency, not external platform agreement. The earlier 229 passing tests therefore do not settle these new integrity cases.

### Strategy choices that should not be confused with coding errors

The golden-cross implementation computes SMA and is labelled SMA in the registry; the legacy EMA naming is confusing, not proof of incorrect SMA arithmetic. An RSI ceiling, EMA800 requirement or two-session freshness rule is a design choice unless it contradicts an agreed specification. Their profitability must be tested.

The VCP-labelled route permits positive Chaikin money flow to substitute for contraction. Either require contraction for that named variant or label it as broader confluence. Likewise, correlated trend conditions should not be described as independent framework evidence.

### One challenger worth testing: relative-strength breakout

This is a concrete starting experiment, not a claim of superiority. Use the existing breakout evaluator as the baseline and change only a small, recorded set of rules:

| Component | Initial experiment |
|---|---|
| Universe | Verified Nifty 500 ordinary shares with sufficient history and executable liquidity. |
| Market condition | Benchmark close above its SMA200; compare this gate against the same strategy without it. |
| Leadership | Top 20% by 126-session excess return versus the benchmark, calculated from information available at signal time. |
| Stock trend | Close > SMA50 > SMA200, all on daily data. |
| Trigger | Completed close above the previous 20 sessions' highest high; volume at least 1.5x the previous 20-session mean. Exclude the signal bar from both reference windows. |
| Entry | Next-session open; skip if it is below the breakout level or over signal close + 0.5 ATR14. Do not assume yesterday's closing fill. |
| Stop | Signal low minus 0.25 ATR14; require a positive stop below entry and no more than 6% initial risk distance. |
| Exit | Implemented version: initial stop; sell half at 2R; then trail the remainder using highest completed close since entry minus 2 ATR14, effective next session and never lowered. Exit at the next open after 20 completed holding sessions. |

The 20%, 126/20-day windows, volume multiple, gap allowance, stop cap and time exit are unoptimized hypotheses. Medium-term leadership has a relevant Indian-market precedent in the Nifty momentum methodology cited earlier, but that methodology does not validate these swing-entry/exit settings.

Compare this challenger against existing pullback and breakout rules using the same point-in-time universe, data, capital constraints, costs and evaluation periods. Examine the incremental effect of leadership ranking and market filtering separately. Promote it only if net out-of-sample results and drawdown justify the added rules; do not select whichever had the highest historical headline return.

## 10. Implemented integrity fixes

- Shared scanner validation and analyzer cleanup reject impossible OHLC ranges. Upstox and CSV ingestion also reject them before storage.
- Repository reads for scans and analysis accept a fixed completion cutoff. They exclude bars fetched before their completion boundary, and filter before taking the history limit. A pre-Friday weekly snapshot cannot become final merely because time passed.
- Sync prioritizes the benchmark. Provisional daily candles are fetched again; finalized daily candles retain incremental caching. Weekly refresh continues to overlap the latest week.
- Scans and analysis reject requests while a relevant queued/running candle sync exists. A benchmark behind newer finalized stored market data raises `DATA_NOT_READY`.
- Scan evaluation uses finalized data through its selected session windows. Stale symbol data and failed symbol syncs cannot produce matches. Missing weekly history remains a distinct diagnostic.
- Single-stock analysis uses only finalized daily/weekly rows. Its weekly cutoff cannot extend beyond the daily decision date. Failed refreshes and stale symbol histories are reported explicitly; missing finalized daily benchmark data prevents analysis.
- Trade-plan viability requires a positive stop below entry, at most 8% planned stop distance, and at least 1.8R to the first target. These are eligibility constraints, not a forecast of returns. Breakout/pullback plans also suppress non-positive stops. Browser position sizing rejects invalid/non-finite entry, stop and risk values.
- Partial pillar coverage is scaled by the factors actually available. A single fundamental factor no longer marks the entire fundamental pillar available.
- The Minervini VCP route requires contraction before fundamental checks. Technical framework agreement is described as overlapping evidence. Confluence history limits now match the analyzer's 600 daily / 160 weekly bars.
- Rally liquidity is explicitly weekly: INR100 million average weekly traded-value proxy (INR10 crore), with weekly units in exported column labels and strategy metadata. This is a stated weekly policy, approximately INR2 crore/day over a five-session week; it does not claim an exact holiday-adjusted daily conversion.

Regression coverage includes invalid candles, negative/wide stops, partial fundamental
coverage, mandatory VCP contraction, finalized daily/weekly repository loading,
provisional analysis tails, a stale benchmark and active sync rejection. Existing tests
whose fixtures relied on missing contraction or impossible OHLC were corrected.

Verification: backend unit, database, API and provider checks were exercised, with
affected suites re-run after correcting the remaining fixtures. Python type checking
passes for all 64 application modules; backend lint, frontend TypeScript checking,
targeted ESLint/formatting and all 13 swing-report/position-sizing UI tests pass.

Remaining evidence-dependent work: actual TradingView export parity, corporate-action
adjustment verification and net performance comparisons. No EMA formula was replaced,
no challenger was promoted as profitable, and no live stored candles were rewritten.
If the entire cached market is stale, comparing it with itself cannot certify today's
exchange session: read the reported as-of date and run a provider sync. Weekly completion
uses the existing conservative Friday boundary; exchange-specific holiday finalization
still needs an authoritative calendar.

## 11. Relative-strength breakout implementation

The dashboard now includes **Relative-strength breakout** (`relative_strength_breakout`).
Select the **Nifty 500** preset watchlist, sync daily candles after finalization,
select the strategy, and run the scan. The default evaluates the latest completed
session. Choose **Last 30 sessions with paper trade replay** to inspect historical
signals and their subsequent entry/exit events through the current scan date.
Saved scans are immutable snapshots; rerun to update the replay.

The implementation uses the signal, regime, leadership, entry and stop rules in
section 9 and the revised partial-profit / 20-session exit plan above. Leadership
is ranked across the entire eligible selected universe before any batching; it is
not ranked among breakout matches. Ties use instrument key order and the eligible
top count is rounded up. At least five eligible stocks are required. Ranking uses
only information through each signal date. The previous 200 benchmark sessions
must be present in the stock history. The turnover test estimates daily traded
value using close × volume, with the signal excluded from its 20-session average.

Only active NSE EQ company shares with an INE ISIN are eligible. Fund units and
unknown classifications are excluded. The existing watchlist preset supplies the
intended Nifty 500 list, but the strategy does not certify membership or rebuild
historical constituents. Custom watchlists produce rankings within their own
eligible members; missing data reduces coverage and is reported in diagnostics.
CSV execution is disabled because this rule requires instrument classification.

Each signal shows the breakout level, maximum opening price (also capped by the
6% stop-distance rule), initial stop, RS rank and volume ratio. The next opening
execution must be **strictly above** the breakout level and at or below the cap.
No next-session data means `PENDING_OPEN`, with no invented entry or target.
An invalid next opening price produces `SKIPPED_OPEN`; later prices do not revive
the opportunity. Pending means pending **at the snapshot date**, not permission to
enter an old signal today.

Historical replay uses the next market session's observed open, not the next
available stock candle after a data gap. Missing required replay bars are diagnosed.
It sells half at entry + 2R, rounds quantity down, and exits a one-share position
fully at that target. The initial stop remains active for the rest of the partial
exit session. Evening trail updates use completed closes and Wilder ATR14 and
become effective next session; rising ATR never lowers an existing stop. On an
ambiguous daily candle the stop wins; a stop gap fills at the worse opening price,
and a gap above the target conservatively fills at the target. After 20 completed
holding sessions, any remainder exits at the next open.

The browser calculates quantities using 0.5% account risk, a 20% position capital
cap and the remaining room under 2% combined open risk. Enter account capital,
existing open risk in rupees and a round-trip per-share cost/slippage allowance.
A zero allowance excludes costs. Every row is an independent sizing scenario:
capital is not reserved between rows and no portfolio ledger or order is created.
For a pending signal, the opening-price field is explicitly hypothetical. For
historical replay, quantities apply to the observed paper entry. Broker fills,
tick-size normalization, partial fills and liquidity at the open are not modeled.

Implementation:

- `services/scanner/app/scans/relative_strength_breakout.py`: as-of ranking, signal rules and paper lifecycle.
- `services/scanner/app/services/scan_service.py`: equity classification, full-universe evaluation and saved API results.
- `apps/web/components/relative-strength-breakout-table.tsx`: ranked results and interactive plan.
- `apps/web/lib/relative-strength-plan.ts`: cost-aware risk sizing and whole-share event quantities.

Regression checks cover full-universe ranking across the existing batch boundary,
future-return isolation, volume reference windows, regime/liquidity/history gates,
entry expiry, same-bar ambiguity, stop gaps, trail timing, a non-decreasing trail,
the 20-session exit, odd lots, one-share exits, cost and capital constraints, API
serialization/persistence, and browser plan interaction.

This is a research strategy with independent paper replays, **not a validated
portfolio backtest or a demonstrated improvement in profits**. Corporate-action
adjustment verification, point-in-time constituents and net out-of-sample
performance comparisons remain necessary before claiming an edge.

## 12. Gap-up momentum implementation

The daily `gap_up_momentum` scan is intentionally a simple opening-gap list. A
stock matches when its latest completed session opened strictly above the
previous completed session's close. Matches are ranked by that percentage gap.
There are no price, liquidity, volume, trend, market, gap-hold, score or risk
filters.

The included read-only evaluator reports subsequent 3- and 5-session movement
from the signal open. Those observations do not establish an executable fill
or predictive edge; daily bars cannot prove intraday execution, and provider
adjustment policy remains subject to the limitations in `DATA_NOTES.md`.

## 13. Fundamental Growth Rank

The separate `fundamental_growth` strategy combines three fundamental
questions instead of pretending one ratio predicts a trade:

1. **Is the business improving?** Latest reported revenue and net profit must
   both have positive period-over-period growth. Growth contributes up to 40
   points, including acceleration bonuses for both series.
2. **Is profitability healthy?** ROA, ROE and ROCE must all be positive. ROE,
   ROCE and ROA earn quality points when they meet or exceed the provider's
   sector benchmark. This is consistent with the profitability/growth/safety
   framing in [Quality Minus Junk](https://research.cbs.dk/files/60211462/lasse_heje_pedersen_et_al_quality_minus_junk_publishersversion.pdf)
   and the high-ROE/low-leverage/stable-growth approach documented in the
   [Nifty200 Quality 30 methodology](https://www.niftyindices.com/Methodology/Method_NIFTY200_Quality30.pdf).
3. **Is valuation reasonable relative to the sector?** P/E, P/B and EV/EBITDA
   are compared with the provider's current sector benchmarks. This is context,
   not a forecast or a blanket rule that lower multiples are always better.

The final 100-point score reserves 40 points for growth, 35 for quality and 25
for valuation. P/E, P/B and EV/EBITDA receive points when positive and no higher
than their sector benchmark. A premium valuation is not an automatic veto;
users can set a stricter maximum P/E in the result table. All company and sector
values come from the current [Upstox Key Ratios API](https://upstox.com/developer/api-documentation/get-key-ratios/),
while reported growth comes from the [Upstox Income Statement API](https://upstox.com/developer/api-documentation/get-income-statement/).

Rows are ordered by total score and ROCE. No price, momentum, volume, entry,
stop or target contributes to eligibility or ranking. This ranks the strength
of currently observed evidence; it is not a probability or a forecast of the
most profitable stock. Fundamentals are current snapshots rather than
point-in-time historical records, so this strategy cannot be honestly backtested
until publication-dated fundamental history is stored. Follow
the general [SEBI investor guidance](https://investor.sebi.gov.in/investment-thingsbeforeinv.html):
past performance does not guarantee future returns, and risk controls and
diversification still matter.
