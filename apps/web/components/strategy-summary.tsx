import type { ReactNode } from "react";
import type { StrategyId } from "@/lib/api/types";
import { RelativeStrengthRules } from "@/components/relative-strength-rules";

import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  ChevronDown,
  ScanSearch,
} from "lucide-react";

export interface StrategySummaryProps {
  strategyId?: StrategyId;
  comparisonBars?: number;
  minimumFastLanes?: number;
  lookbackSessions?: number;
  fastEma?: number;
  slowEma?: number;
  averageType?: "EMA" | "SMA";
  crossDirection?: "above" | "below";
  timeframe?: "day" | "week";
  className?: string;
}

export function StrategySummary({
  strategyId = "purple_setup",
  comparisonBars = 248,
  minimumFastLanes = 2,
  lookbackSessions = 3,
  fastEma = 50,
  slowEma = 200,
  averageType = "SMA",
  crossDirection = "above",
  timeframe = "day",
  className,
}: StrategySummaryProps) {
  const isMinervini = strategyId === "minervini_vcp";
  const isLaw = strategyId === "j_law_confluence";
  if (strategyId === "ema_cluster_cross") {
    return (
      <details className={className ?? "rounded-lg border p-4"}>
        <summary className="cursor-pointer font-medium">
          EMA 20/50 cluster cross rules
        </summary>
        <ol className="mt-4 grid gap-5 text-sm lg:grid-cols-2">
          <Rule number={1} title="Two bullish crosses">
            EMA 20 and EMA 50 must each move from at-or-below EMA 200 to above
            it.
          </Rule>
          <Rule number={2} title="Seven-session cluster">
            The two crossover sessions may be no more than seven completed stock
            sessions apart.
          </Rule>
          <Rule number={3} title="Ten-session recency">
            Both events must remain inside the latest ten completed market
            sessions.
          </Rule>
          <Rule number={4} title="Context, not a trade plan">
            Results show volume change and overhead resistance but do not define
            entry, stop or target.
          </Rule>
        </ol>
      </details>
    );
  }
  if (strategyId === "alpha_momentum_compounder") {
    return (
      <details className={className ?? "rounded-lg border p-4"}>
        <summary className="cursor-pointer font-medium">
          Alpha Momentum Compounder — AMC 100 rules
        </summary>
        <ol className="mt-4 grid gap-5 text-sm lg:grid-cols-2">
          <Rule number={1} title="Nifty 500 leadership">
            Require liquidity, ordered SMA 50/100/200, proximity to the 52-week
            high, and positive 3/6-month excess return.
          </Rule>
          <Rule number={2} title="Current earnings catalyst">
            Revenue growth must reach 20% or net-profit growth 25%; acceleration
            adds points.
          </Rule>
          <Rule number={3} title="Confirmed entry">
            Use a contracted 3–10 session breakout or a low-volume EMA 10/20
            pullback reclaim.
          </Rule>
          <Rule number={4} title="Asymmetric risk">
            Reject stops beyond 7%, expected reward below 1.8R, and total scores
            below 80.
          </Rule>
        </ol>
      </details>
    );
  }
  if (strategyId === "fundamental_growth") {
    return (
      <details className={className ?? "rounded-lg border p-4"}>
        <summary className="cursor-pointer font-medium">
          Fundamental Growth Rank rules
        </summary>
        <ol className="mt-4 grid gap-5 text-sm lg:grid-cols-2">
          <Rule number={1} title="Business growth">
            Revenue and net profit must both have positive reported growth;
            acceleration improves the score.
          </Rule>
          <Rule number={2} title="Profitable capital">
            ROA, ROE and ROCE must be positive and earn more points when they
            meet or exceed sector benchmarks.
          </Rule>
          <Rule number={3} title="Relative valuation">
            Positive P/E, P/B and EV/EBITDA earn points when they are no higher
            than their sector benchmarks.
          </Rule>
          <Rule number={4} title="Research shortlist">
            Scores of 60 or more appear. No chart, price target, entry or future
            profit forecast is part of the result.
          </Rule>
        </ol>
      </details>
    );
  }
  if (strategyId === "momentum_leaders") {
    return (
      <details className={className ?? "rounded-lg border p-4"}>
        <summary className="cursor-pointer font-medium">
          Momentum leaders (1–2 months) rules
        </summary>
        <ol className="mt-4 grid gap-5 text-sm lg:grid-cols-2">
          <Rule number={1} title="Liquid market leaders">
            Rank eligible NSE shares by weighted 1, 3 and 6-month performance
            versus Nifty 50, then keep only the top 20%.
          </Rule>
          <Rule number={2} title="Healthy trend and structure">
            Nifty 50 must be above SMA 200. The stock must close above SMA 20,
            50 and 200 in order, with higher 20-session highs and lows.
          </Rule>
          <Rule number={3} title="Near the 52-week high">
            Price must be within 5% of, or close above, the prior 52-week high.
            All 1, 3 and 6-month returns must remain positive.
          </Rule>
          <Rule number={4} title="Avoid chasing and define risk">
            Price may be at most 2.5 ATR above SMA 20 and RSI may not exceed 85.
            The 10-session low is the stop, capped at 8% risk; 2R is a reference
            target for a 20–40 session review window.
          </Rule>
        </ol>
      </details>
    );
  }
  if (strategyId === "relative_strength_breakout") {
    return (
      <details className={className ?? "rounded-lg border p-4"}>
        <summary className="cursor-pointer font-medium">
          Relative-strength breakout rules
        </summary>
        <div className="mt-3">
          <RelativeStrengthRules />
        </div>
      </details>
    );
  }
  if (strategyId === "swing_confluence" || isMinervini || isLaw) {
    const name = isMinervini
      ? "Minervini VCP confluence"
      : isLaw
        ? "J Law fundamental confluence"
        : "Swing Confluence";
    return (
      <details
        className={
          className ??
          "group overflow-hidden rounded-lg border border-border bg-card"
        }
      >
        <summary className="flex min-h-16 cursor-pointer list-none items-center justify-between gap-4 px-4 py-3 marker:hidden sm:px-6 [&::-webkit-details-marker]:hidden">
          <span className="flex items-center gap-3">
            <span className="flex size-9 shrink-0 items-center justify-center rounded-md bg-secondary text-secondary-foreground">
              <ScanSearch aria-hidden="true" className="size-4" />
            </span>
            <span>
              <span className="block text-sm font-semibold">{name}</span>
              <span className="block text-xs text-muted-foreground">
                {isMinervini || isLaw
                  ? "Weekly trend, daily entry, live fundamentals and trade risk"
                  : "Weekly trend, daily entry, volume and trade risk"}
              </span>
            </span>
          </span>
          <span className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
            View definition
            <ChevronDown
              aria-hidden="true"
              className="size-4 transition-transform group-open:rotate-180"
            />
          </span>
        </summary>
        <section
          aria-label="How this scan works"
          className="border-t border-border px-4 py-5 sm:px-6"
        >
          <h2 className="text-base font-semibold">How this scan works</h2>
          <ol className="mt-4 grid gap-5 text-sm lg:grid-cols-2">
            <Rule number={1} title="Weekly trend">
              Weekly price and moving-average structure must support a long
              trade. Bearish or conflicting weekly trends are rejected.
            </Rule>
            <Rule number={2} title="Fresh daily setup">
              A recent confirmed breakout or EMA pullback must provide a valid
              entry. Old or overextended signals are rejected.
            </Rule>
            <Rule number={3} title="Participation">
              A price-only trend template, Stage 2 weekly trend, VCP-style
              contraction and positive Chaikin accumulation are checked
              separately.
            </Rule>
            <Rule number={4} title="Trade quality">
              The structural stop and realistic target must offer at least 1.8
              reward for each unit of risk without nearby resistance blocking
              the target.
            </Rule>
            {isMinervini ? (
              <Rule number={5} title="Fundamental gate">
                Current Upstox data must show positive quarterly revenue and
                net-profit growth with stable or rising FII, DII and mutual-fund
                ownership.
              </Rule>
            ) : isLaw ? (
              <Rule number={5} title="Fundamental gate">
                Current Upstox data must show positive quarterly revenue and
                net-profit growth, with ROE and ROCE at or above their sector
                values.
              </Rule>
            ) : null}
          </ol>
          <p className="mt-5 max-w-prose text-xs text-muted-foreground">
            At least four of five framework checks must agree. All five are
            required for a strong candidate, and a high score cannot override a
            failed mandatory check. The scan may correctly return no trades.
          </p>
        </section>
      </details>
    );
  }

  if (strategyId === "weekly_trendline_breakout") {
    return (
      <details
        className={
          className ??
          "group overflow-hidden rounded-lg border border-border bg-card"
        }
      >
        <summary className="flex min-h-16 cursor-pointer list-none items-center justify-between gap-4 px-4 py-3 marker:hidden sm:px-6 [&::-webkit-details-marker]:hidden">
          <span className="flex items-center gap-3">
            <span className="flex size-9 shrink-0 items-center justify-center rounded-md bg-secondary text-secondary-foreground">
              <ScanSearch aria-hidden="true" className="size-4" />
            </span>
            <span>
              <span className="block text-sm font-semibold">
                Weekly Trendline Breakout
              </span>
              <span className="block text-xs text-muted-foreground">
                Descending resistance with three prior touches
              </span>
            </span>
          </span>
          <span className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
            View definition
            <ChevronDown
              aria-hidden="true"
              className="size-4 transition-transform group-open:rotate-180"
            />
          </span>
        </summary>
        <section
          aria-label="How this scan works"
          className="border-t border-border px-4 py-5 sm:px-6"
        >
          <h2 className="text-base font-semibold">How this scan works</h2>
          <ol className="mt-4 grid gap-5 text-sm lg:grid-cols-2">
            <Rule number={1} title="Weekly pivot highs">
              A touch is a weekly high above the two weeks on either side.
              Touches must be at least three weeks apart.
            </Rule>
            <Rule number={2} title="Descending resistance">
              At least three prior pivots sit within 1.5% of one falling line,
              with no material high or close through it beforehand.
            </Rule>
            <Rule number={3} title="Fresh breakout">
              The latest completed weekly close is strictly above the projected
              line while the prior weekly close is at or below it.
            </Rule>
            <Rule number={4} title="Execution and risk">
              Entry uses the following week open when available. Stop loss is
              the breakout week low; no take-profit rule is assumed.
            </Rule>
          </ol>
          <p className="mt-5 max-w-prose text-xs text-muted-foreground">
            The line search uses up to 104 weekly candles and requires at least
            30. A forming week is stored but never scanned as a signal.
          </p>
        </section>
      </details>
    );
  }

  if (
    strategyId === "about_to_breakout" ||
    strategyId === "breakout_confirmed"
  ) {
    const confirmed = strategyId === "breakout_confirmed";
    return (
      <details
        className={
          className ??
          "group overflow-hidden rounded-lg border border-border bg-card"
        }
      >
        <summary className="flex min-h-16 cursor-pointer list-none items-center justify-between gap-4 px-4 py-3 marker:hidden sm:px-6 [&::-webkit-details-marker]:hidden">
          <span className="flex items-center gap-3">
            <span className="flex size-9 shrink-0 items-center justify-center rounded-md bg-secondary text-secondary-foreground">
              <ScanSearch aria-hidden="true" className="size-4" />
            </span>
            <span>
              <span className="block text-sm font-semibold">
                {confirmed ? "Breakout Confirmed" : "About to Breakout"}
              </span>
              <span className="block text-xs text-muted-foreground">
                Trend, resistance, volume and momentum
              </span>
            </span>
          </span>
          <span className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
            View definition
            <ChevronDown
              aria-hidden="true"
              className="size-4 transition-transform group-open:rotate-180"
            />
          </span>
        </summary>
        <section
          aria-label="How this scan works"
          className="border-t border-border px-4 py-5 sm:px-6"
        >
          <h2 className="text-base font-semibold">How this scan works</h2>
          <ol className="mt-4 grid gap-5 text-sm lg:grid-cols-2">
            <Rule number={1} title="Trend without extension">
              Close is above EMA 50, EMA 50 is above EMA 200, and close is no
              more than 15% above EMA 50.
            </Rule>
            <Rule
              number={2}
              title={confirmed ? "Resistance break" : "Near resistance"}
            >
              {confirmed
                ? "Close is strictly above the highest high of the previous 20 sessions."
                : "Close is between 95% and 100% of the highest high of the previous 20 sessions."}
            </Rule>
            <Rule number={3} title="Volume confirmation">
              {confirmed
                ? "Volume is strictly above 1.5 times the previous 20-session average."
                : "Volume is strictly above the previous 20-session average."}
            </Rule>
            <Rule number={4} title="Momentum">
              RSI 14 is from 50 through {confirmed ? "70" : "68"}, inclusive.
            </Rule>
            {confirmed ? (
              <Rule number={5} title="Next-open execution">
                Entry uses the following session open. Stop is one ATR 14 below
                the signal low; target is two times the entry risk.
              </Rule>
            ) : (
              <Rule number={5} title="Volatility compression">
                ATR 14 is lower than it was 10 sessions earlier.
              </Rule>
            )}
          </ol>
          <p className="mt-5 max-w-prose text-xs text-muted-foreground">
            This scan currently applies technical rules only. Fundamental value
            filters are not applied because no point-in-time fundamentals source
            is configured.
          </p>
        </section>
      </details>
    );
  }

  if (strategyId === "daily_ema_pullback") {
    return (
      <details
        className={
          className ??
          "group overflow-hidden rounded-lg border border-border bg-card"
        }
      >
        <summary className="flex min-h-16 cursor-pointer list-none items-center justify-between gap-4 px-4 py-3 marker:hidden sm:px-6 [&::-webkit-details-marker]:hidden">
          <span className="flex items-center gap-3">
            <span className="flex size-9 shrink-0 items-center justify-center rounded-md bg-secondary text-secondary-foreground">
              <ScanSearch aria-hidden="true" className="size-4" />
            </span>
            <span>
              <span className="block text-sm font-semibold">
                Daily EMA pullback
              </span>
              <span className="block text-xs text-muted-foreground">
                EMA trend, RSI confirmation, ATR risk
              </span>
            </span>
          </span>
          <span className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
            View definition
            <ChevronDown
              aria-hidden="true"
              className="size-4 transition-transform group-open:rotate-180"
            />
          </span>
        </summary>
        <section
          aria-label="How this scan works"
          className="border-t border-border px-4 py-5 sm:px-6"
        >
          <h2 className="text-base font-semibold">How this scan works</h2>
          <ol className="mt-4 grid gap-5 text-sm lg:grid-cols-2">
            <Rule number={1} title="Established uptrend">
              EMA 50 is strictly above EMA 200 on the signal session.
            </Rule>
            <Rule number={2} title="EMA 50 pullback">
              The candle trades at or below EMA 50, then closes back above EMA
              50.
            </Rule>
            <Rule number={3} title="Momentum confirmation">
              Wilder RSI 14 is strictly above 50.
            </Rule>
            <Rule number={4} title="Next-open entry">
              Entry uses the following session open. A newest-session signal
              waits for that open instead of estimating it.
            </Rule>
            <Rule number={5} title="Risk and exits">
              Stop loss is entry minus 1 ATR 14, take profit is entry plus 2 ATR
              14, and a daily close below EMA 50 exits early.
            </Rule>
          </ol>
          <p className="mt-5 max-w-prose text-xs text-muted-foreground">
            Only completed daily candles are evaluated. At least 201 valid daily
            candles are required.
          </p>
        </section>
      </details>
    );
  }

  if (strategyId === "ema_golden_cross" || strategyId === "ema_crossover") {
    const crossover = strategyId === "ema_crossover";
    const average = crossover ? "EMA" : averageType;
    const barLabel = timeframe === "week" ? "week" : "session";
    const crossesAbove = crossDirection === "above";
    return (
      <details
        className={
          className ??
          "group overflow-hidden rounded-lg border border-border bg-card"
        }
      >
        <summary className="flex min-h-16 cursor-pointer list-none items-center justify-between gap-4 px-4 py-3 marker:hidden sm:px-6 [&::-webkit-details-marker]:hidden">
          <span className="flex items-center gap-3">
            <span className="flex size-9 shrink-0 items-center justify-center rounded-md bg-secondary text-secondary-foreground">
              <ScanSearch aria-hidden="true" className="size-4" />
            </span>
            <span>
              <span className="block text-sm font-semibold">
                {crossover
                  ? `EMA ${fastEma} / ${slowEma} crossover`
                  : `${averageType} ${fastEma} / ${slowEma} golden cross`}
              </span>
              <span className="block text-xs text-muted-foreground">
                Two-{barLabel} crossover confirmation · {lookbackSessions}{" "}
                completed {barLabel}s
              </span>
            </span>
          </span>
          <span className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
            View definition
            <ChevronDown
              aria-hidden="true"
              className="size-4 transition-transform group-open:rotate-180"
            />
          </span>
        </summary>
        <section
          aria-label="How this scan works"
          className="border-t border-border px-4 py-5 sm:px-6"
        >
          <h2 className="text-base font-semibold">How this scan works</h2>
          <p className="mt-2 max-w-prose text-sm leading-6 text-muted-foreground">
            A stock matches only on the completed {barLabel} where its {average}{" "}
            {fastEma} moves {crossesAbove ? "above" : "below"} its {average}{" "}
            {slowEma}. The previous stock trading {barLabel} must have the fast{" "}
            {average} at or {crossesAbove ? "below" : "above"} the slow{" "}
            {average}, so an established{" "}
            {crossesAbove ? "uptrend" : "downtrend"} is not repeatedly listed.
          </p>
          <ol className="mt-5 grid gap-5 text-sm lg:grid-cols-2">
            <Rule
              number={1}
              title={`Previous ${barLabel} ${crossesAbove ? "below" : "above"}`}
            >
              {average} {fastEma} is {crossesAbove ? "less" : "greater"} than or
              equal to {average} {slowEma} on the previous available stock
              trading {barLabel}.
            </Rule>
            <Rule
              number={2}
              title={`Current ${barLabel} ${crossesAbove ? "above" : "below"}`}
            >
              {average} {fastEma} is {crossesAbove ? "greater" : "less"} than{" "}
              {average} {slowEma} on the completed {barLabel} being evaluated.
            </Rule>
          </ol>
          <p className="mt-5 max-w-prose text-xs text-muted-foreground">
            At least {slowEma + 1} valid{" "}
            {timeframe === "week" ? "weekly" : "daily"} closes are required to
            establish both averages and compare consecutive {barLabel}s.
            Intraday candles are excluded.
          </p>
        </section>
      </details>
    );
  }

  return (
    <details
      className={
        className ??
        "group overflow-hidden rounded-lg border border-border bg-card"
      }
    >
      <summary className="flex min-h-16 cursor-pointer list-none items-center justify-between gap-4 px-4 py-3 marker:hidden sm:px-6 [&::-webkit-details-marker]:hidden">
        <span className="flex items-center gap-3">
          <span className="flex size-9 shrink-0 items-center justify-center rounded-md bg-secondary text-secondary-foreground">
            <ScanSearch aria-hidden="true" className="size-4" />
          </span>
          <span>
            <span className="block text-sm font-semibold">Strategy rules</span>
            <span className="block text-xs text-muted-foreground">
              Four conditions · {lookbackSessions} completed sessions
            </span>
          </span>
        </span>
        <span className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
          View definition
          <ChevronDown
            aria-hidden="true"
            className="size-4 transition-transform group-open:rotate-180"
          />
        </span>
      </summary>

      <section
        aria-label="How this scan works"
        className="border-t border-border px-4 py-5 sm:px-6"
      >
        <h2 className="text-base font-semibold">How this scan works</h2>
        <p className="mt-2 max-w-prose text-sm text-muted-foreground">
          A symbol matches when a single daily candle in the latest{" "}
          {lookbackSessions} completed NSE sessions satisfies every rule. The
          stock remains above its 200-day and 800-day EMAs while stretched
          bearishly away from its fast EMAs and outperforming the Nifty 50.
        </p>

        <ol className="mt-5 grid gap-5 text-sm lg:grid-cols-2">
          <Rule number={1} title="Bearish candle">
            The candle closes below its open.
          </Rule>

          <Rule number={2} title="Stretched fast EMAs">
            At least {minimumFastLanes} of the 3 fast EMA-distance lanes (EMA
            10, 20 and 50) sit outside their Bollinger Bands. A lane may be
            outside the upper{" "}
            <ArrowUp aria-hidden="true" className="inline size-3" /> or lower{" "}
            <ArrowDown aria-hidden="true" className="inline size-3" /> band.
            Direction agreement is not required, so a mixed{" "}
            <ArrowUpDown aria-hidden="true" className="inline size-3" /> setup
            is valid.
          </Rule>

          <Rule number={3} title="Long-term uptrend intact">
            EMA 200 and EMA 800 distances are both <strong>above zero</strong>,
            meaning the close sits above both slow EMAs.
          </Rule>

          <Rule number={4} title="Positive alpha">
            Over the last {comparisonBars} bars the stock return exceeds the
            Nifty 50 return. Returns and alpha are reported in percentage
            points.
          </Rule>
        </ol>

        <p className="mt-5 max-w-prose text-xs text-muted-foreground">
          Only completed daily sessions are evaluated. The current day candle is
          excluded until the session finalises at 16:00 IST.
        </p>
      </section>
    </details>
  );
}

function Rule({
  number,
  title,
  children,
}: {
  number: number;
  title: string;
  children: ReactNode;
}) {
  return (
    <li className="flex gap-3">
      <span
        aria-hidden="true"
        className="mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-md bg-secondary text-xs font-semibold text-secondary-foreground"
      >
        {number}
      </span>
      <div>
        <p className="font-medium">{title}</p>
        <p className="mt-0.5 leading-6 text-muted-foreground">{children}</p>
      </div>
    </li>
  );
}
