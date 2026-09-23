import type { ScanOut } from "@/lib/api/types";
import { formatIst, formatSessionDate, formatSessionDates } from "@/lib/format";

export interface ScanMetaStripProps {
  scan: ScanOut;
}

/**
 * The provenance of a result set: which session it is anchored to, which
 * sessions were evaluated, and the settings the engine actually used — not the
 * defaults, but the values echoed back on the scan.
 */
export function ScanMetaStrip({ scan }: ScanMetaStripProps) {
  const { settings } = scan;
  const averageType = settings.averageType ?? "EMA";
  const barLabel = scan.timeframe === "week" ? "week" : "session";
  const crossDirection = settings.crossDirection ?? "above";
  const rallyStageLabel =
    settings.rallyStage === "early"
      ? "Early only"
      : settings.rallyStage === "confirmed"
        ? "Confirmed only"
        : "Early and confirmed";
  const isSwingConfluence =
    scan.strategyId === "swing_confluence" ||
    scan.strategyId === "minervini_vcp" ||
    scan.strategyId === "j_law_confluence";
  const fundamentalGate =
    scan.strategyId === "minervini_vcp"
      ? "Growth + institutional ownership"
      : scan.strategyId === "j_law_confluence"
        ? "Growth + sector ROE / ROCE"
        : null;

  return (
    <section
      aria-label="Scan metadata"
      className="rounded-lg border border-border bg-muted/40 p-4"
    >
      <dl className="grid gap-x-6 gap-y-3 sm:grid-cols-2 lg:grid-cols-4">
        <MetaItem
          label="As-of session"
          value={formatSessionDate(scan.asOfSession)}
        />
        <MetaItem
          label={`Sessions checked (${scan.sessionsChecked.length})`}
          value={formatSessionDates(scan.sessionsChecked)}
        />
        <MetaItem label="Source" value={scan.source} mono />
        <MetaItem
          label="Completed"
          value={formatIst(scan.completedAt ?? scan.startedAt)}
        />

        <MetaItem label="Strategy" value={scan.strategyName} />
        {scan.strategyId === "gap_up_momentum" ? (
          <>
            <MetaItem
              label="Universe"
              value={scan.watchlistName ?? "Selected instruments"}
            />
            <MetaItem label="Rule" value="Open > previous close" />
            <MetaItem label="Ranking" value="Largest opening gap first" />
          </>
        ) : scan.strategyId === "alpha_momentum_compounder" ? (
          <>
            <MetaItem
              label="Universe"
              value={scan.watchlistName ?? "Selected instruments"}
            />
            <MetaItem label="Minimum score" value="80 / 100" />
            <MetaItem
              label="Catalyst"
              value="Upstox revenue / net-profit growth"
            />
          </>
        ) : scan.strategyId === "relative_strength_breakout" ? (
          <>
            <MetaItem label="Trend" value="Close > SMA 50 > SMA 200" />
            <MetaItem
              label="Leadership"
              value="Top 20% of eligible selected equities"
            />
            <MetaItem label="Market" value="Nifty 50 > SMA 200" />
          </>
        ) : isSwingConfluence ? (
          <>
            <MetaItem label="Timeframes" value="Daily + weekly" />
            <MetaItem label="Framework gate" value="4 of 5 (strong: 5 of 5)" />
            <MetaItem label="Minimum R:R" value="1:1.8" mono />
            {fundamentalGate ? (
              <MetaItem label="Fundamental gate" value={fundamentalGate} />
            ) : null}
          </>
        ) : scan.strategyId === "weekly_trendline_breakout" ? (
          <>
            <MetaItem label="Timeframe" value="Weekly" />
            <MetaItem label="Line" value="Descending pivot highs" />
            <MetaItem label="Minimum touches" value="3" mono />
          </>
        ) : scan.strategyId === "about_to_breakout" ||
          scan.strategyId === "breakout_confirmed" ? (
          <>
            <MetaItem label="Trend" value="Close > EMA 50 > EMA 200" mono />
            <MetaItem label="Resistance" value="Previous 20-session high" />
            <MetaItem
              label="Volume"
              value={
                scan.strategyId === "breakout_confirmed"
                  ? "> 1.5x average"
                  : "> 1.0x average"
              }
              mono
            />
          </>
        ) : scan.strategyId === "daily_ema_pullback" ? (
          <>
            <MetaItem label="Trend" value="EMA 50 > EMA 200" mono />
            <MetaItem label="Momentum" value="RSI 14 > 50" mono />
            <MetaItem label="Risk / reward" value="1 ATR / 2 ATR" mono />
          </>
        ) : scan.strategyId === "ema_golden_cross" ? (
          <>
            <MetaItem
              label={`Fast ${averageType}`}
              value={`${settings.fastEma} sessions`}
              mono
            />
            <MetaItem
              label={`Slow ${averageType}`}
              value={`${settings.slowEma} sessions`}
              mono
            />
            <MetaItem label="Signal" value="Crosses from below" />
          </>
        ) : scan.strategyId === "weekly_rally_setup" ? (
          <>
            <MetaItem
              label="Minimum score"
              value={String(settings.rallyMinimumScore)}
              mono
            />
            <MetaItem label="Stage" value={rallyStageLabel} />
            <MetaItem label="Trend filter" value="Weekly EMA 20 / 50" />
          </>
        ) : scan.strategyId === "ema_cluster_cross" ? (
          <>
            <MetaItem label="EMA pair" value="20 / 50 over 200" mono />
            <MetaItem label="Maximum cross gap" value="7 sessions" mono />
            <MetaItem label="Signal history" value="10 sessions" mono />
          </>
        ) : scan.strategyId === "ema_crossover" ? (
          <>
            <MetaItem
              label="Fast EMA"
              value={`${settings.fastEma} ${barLabel}s`}
              mono
            />
            <MetaItem
              label="Slow EMA"
              value={`${settings.slowEma} ${barLabel}s`}
              mono
            />
            <MetaItem
              label="Signal"
              value={
                crossDirection === "above"
                  ? "Crosses from below"
                  : "Crosses from above"
              }
            />
          </>
        ) : (
          <>
            <MetaItem
              label="Comparison bars"
              value={String(settings.comparisonBars)}
              mono
            />
            <MetaItem
              label="Bollinger period / std dev"
              value={`${settings.bbPeriod} / ${settings.bbStdDev}`}
              mono
            />
            <MetaItem
              label="Minimum fast lanes"
              value={`${settings.minimumFastLanes} of 3`}
              mono
            />
            <MetaItem
              label="EMA lengths"
              value={settings.emaLengths.join(", ")}
              mono
            />
          </>
        )}
      </dl>

      <p className="mt-4 border-t border-border pt-3 text-xs text-muted-foreground">
        {scan.strategyId === "gap_up_momentum" ? (
          <>
            Completed daily candles only. There are no price, volume, trend,
            market, score or gap-hold filters.
          </>
        ) : scan.strategyId === "relative_strength_breakout" ? (
          <>
            Previous 20-session resistance and volume exclude the signal candle.
            Ranking is calculated across the selected eligible universe as of
            each signal. Entry and exits are independent paper replays through
            this scan date.
          </>
        ) : isSwingConfluence ? (
          <>
            Stage 2, a technical trend template, VCP-style contraction, Chaikin
            accumulation and a fresh trigger are checked separately. Mandatory
            risk and liquidity vetoes still override the agreement score.
            {fundamentalGate
              ? ` ${fundamentalGate} is then verified from live Upstox data.`
              : ""}
          </>
        ) : scan.strategyId === "weekly_trendline_breakout" ? (
          <>
            Rules applied: at least three weekly pivot highs, separated by at
            least three weeks, must sit within 1.5% of a descending resistance
            line. The latest completed week must be the first close above it.
            Entry is the next weekly open when available and stop loss is the
            breakout week low; no take-profit rule is assumed.
          </>
        ) : scan.strategyId === "about_to_breakout" ? (
          <>
            Technical-only watch rules: close remains at or below, but within 5%
            of, the prior 20-session high; ATR 14 is below its value 10 sessions
            earlier; volume exceeds its prior 20-session average; RSI 14 is 50
            through 68; and price is no more than 15% above EMA 50. Fundamental
            filters are not applied.
          </>
        ) : scan.strategyId === "breakout_confirmed" ? (
          <>
            Technical-only confirmation rules: close exceeds the prior
            20-session high and volume exceeds 1.5 times its prior 20-session
            average, with RSI 14 from 50 through 70 and price no more than 15%
            above EMA 50. Entry is the next open; stop is one ATR below the
            signal low; target is 2R. Fundamental filters are not applied.
          </>
        ) : scan.strategyId === "daily_ema_pullback" ? (
          <>
            Rules applied: the signal candle trades at or below EMA 50 and
            closes above it while EMA 50 is above EMA 200 and RSI 14 is above
            50. Entry is the next session open; stop is 1 ATR below entry,
            target is 2 ATR above entry, and a daily close below EMA 50 is the
            early-exit condition.
          </>
        ) : scan.strategyId === "ema_golden_cross" ? (
          <>
            Rules applied: on the previous completed stock session {averageType}{" "}
            {settings.fastEma} was at or below {averageType} {settings.slowEma};
            on the matching session {averageType} {settings.fastEma} is above{" "}
            {averageType} {settings.slowEma}. Only completed NSE sessions are
            checked.
          </>
        ) : scan.strategyId === "weekly_rally_setup" ? (
          <>
            Rules applied: completed NSE weeks only. A symbol is reported either
            as an early setup — still under its 26-week resistance, with range
            and volume contracting inside the base — or as a confirmed breakout
            above that resistance on at least 1.8x the 20-week average volume.
            Anything scoring below {settings.rallyMinimumScore} is not listed at
            all, so an empty table means nothing qualified rather than nothing
            was checked.
          </>
        ) : scan.strategyId === "ema_cluster_cross" ? (
          <>
            Both bullish EMA crosses must occur no more than seven completed
            stock sessions apart and inside the latest ten-session scan window.
            Volume change compares each cross with its prior 20-session average;
            next resistance is the nearest overhead high from the prior 60
            sessions.
          </>
        ) : scan.strategyId === "ema_crossover" ? (
          <>
            Rules applied: on the previous completed {barLabel} EMA{" "}
            {settings.fastEma} was at or{" "}
            {crossDirection === "above" ? "below" : "above"} EMA{" "}
            {settings.slowEma}; on the matching {barLabel} EMA{" "}
            {settings.fastEma} is{" "}
            {crossDirection === "above" ? "above" : "below"} EMA{" "}
            {settings.slowEma}. Only completed{" "}
            {scan.timeframe === "week" ? "NSE weeks" : "daily NSE sessions"} are
            checked.
          </>
        ) : (
          <>
            Rules applied: bearish candle{" "}
            {settings.requireBearishCandle ? "required" : "not required"};
            positive alpha{" "}
            {settings.requirePositiveAlpha ? "required" : "not required"}; EMA
            200 and EMA 800 distances both required to be above zero, so the
            close sits above both slow EMAs; lookback window{" "}
            {settings.lookbackSessions} completed sessions. Lanes may sit
            outside the upper or the lower band — direction agreement is not
            required, so a MIXED setup is valid.
          </>
        )}
      </p>
    </section>
  );
}

function MetaItem({
  label,
  value,
  mono = false,
}: {
  label: string;
  value: string;
  mono?: boolean;
}) {
  return (
    <div>
      <dt className="text-xs uppercase text-muted-foreground">{label}</dt>
      <dd
        className={
          mono ? "tabular font-mono text-sm font-medium" : "text-sm font-medium"
        }
      >
        {value}
      </dd>
    </div>
  );
}
