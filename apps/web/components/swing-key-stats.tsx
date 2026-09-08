import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import type { SwingKeyStats as Stats } from "@/lib/api/types";
import {
  formatCount,
  formatInrCompact,
  formatNumber,
  formatSignedPercent,
} from "@/lib/format";
import { cn } from "@/lib/utils";

interface Row {
  label: string;
  value: string;
  /** Colour the number by sign. Only where the sign genuinely carries meaning. */
  signed?: number | null;
}

/**
 * The measurements, separate from the scoring.
 *
 * Nothing here is weighted or judged — it is the raw state of the instrument,
 * so a reader who disagrees with the scoring curve can still work from the
 * same numbers the analyser used.
 */
export function SwingKeyStats({ stats }: { stats: Stats }) {
  const groups: Array<{ title: string; rows: Row[] }> = [
    {
      title: "Price",
      rows: [
        { label: "Close", value: formatNumber(stats.close) },
        {
          label: "Change",
          value: formatSignedPercent(stats.changePct),
          signed: stats.changePct,
        },
        { label: "Day range", value: range(stats.low, stats.high) },
        { label: "52-week high", value: formatNumber(stats.high52Week) },
        {
          label: "From 52-week high",
          value: formatSignedPercent(stats.from52WeekHighPct),
          signed: stats.from52WeekHighPct,
        },
        { label: "52-week low", value: formatNumber(stats.low52Week) },
        {
          label: "From 52-week low",
          value: formatSignedPercent(stats.from52WeekLowPct),
          signed: stats.from52WeekLowPct,
        },
      ],
    },
    {
      title: "Averages",
      rows: [
        { label: "EMA 20", value: formatNumber(stats.ema20) },
        { label: "EMA 50", value: formatNumber(stats.ema50) },
        { label: "EMA 200", value: formatNumber(stats.ema200) },
        {
          label: "EMA 200 slope (21 bars)",
          value: formatSignedPercent(stats.ema200SlopePct),
          signed: stats.ema200SlopePct,
        },
        { label: "Weekly EMA 20", value: formatNumber(stats.weeklyEma20) },
        { label: "Weekly EMA 50", value: formatNumber(stats.weeklyEma50) },
        { label: "Weekly SMA 30", value: formatNumber(stats.weeklySma30) },
      ],
    },
    {
      title: "Momentum and volatility",
      rows: [
        { label: "RSI 14 (daily)", value: formatNumber(stats.rsi14, 1) },
        { label: "RSI 14 (weekly)", value: formatNumber(stats.weeklyRsi14, 1) },
        { label: "ATR 14", value: formatNumber(stats.atr14) },
        { label: "ATR as % of price", value: percent(stats.atrPct) },
        {
          label: "Bollinger width",
          value: percent(stats.bollingerWidthPct),
        },
        {
          label: "Width percentile (1 year)",
          value:
            stats.bollingerWidthPercentile === null
              ? "—"
              : `${formatNumber(stats.bollingerWidthPercentile, 0)}th`,
        },
        {
          label: "Extension above EMA 20",
          value: formatSignedPercent(stats.extensionFromEma20Pct),
          signed:
            stats.extensionFromEma20Pct === null
              ? null
              : -stats.extensionFromEma20Pct,
        },
      ],
    },
    {
      title: "Volume",
      rows: [
        { label: "Latest volume", value: formatCount(stats.volume) },
        {
          label: "20-bar average volume",
          value: formatCount(stats.averageVolume20),
        },
        {
          label: "Volume ratio",
          value:
            stats.volumeRatio === null
              ? "—"
              : `${formatNumber(stats.volumeRatio)}x`,
        },
        {
          label: "20-bar average turnover",
          value: formatInrCompact(stats.averageTurnover20),
        },
        {
          label: "Up / down volume (50 bars)",
          value:
            stats.upDownVolumeRatio === null
              ? "—"
              : `${formatNumber(stats.upDownVolumeRatio)}x`,
        },
        {
          label: "Chaikin money flow",
          value: formatNumber(stats.chaikinMoneyFlow, 3),
          signed: stats.chaikinMoneyFlow,
        },
      ],
    },
    {
      title: "Returns vs Nifty 50",
      rows: [
        {
          label: "21-session return",
          value: formatSignedPercent(stats.return21Pct),
          signed: stats.return21Pct,
        },
        {
          label: "63-session return",
          value: formatSignedPercent(stats.return63Pct),
          signed: stats.return63Pct,
        },
        {
          label: "248-session return",
          value: formatSignedPercent(stats.return248Pct),
          signed: stats.return248Pct,
        },
        {
          label: "Nifty 50 over 248 sessions",
          value: formatSignedPercent(stats.benchmarkReturn248Pct),
          signed: stats.benchmarkReturn248Pct,
        },
        {
          label: "Alpha (248 sessions)",
          value: formatSignedPercent(stats.alpha248Pct),
          signed: stats.alpha248Pct,
        },
        {
          label: "Relative strength (63 sessions)",
          value: formatSignedPercent(stats.relativeStrength63Pct),
          signed: stats.relativeStrength63Pct,
        },
      ],
    },
    {
      title: "Levels",
      rows: [
        { label: "20-session high", value: formatNumber(stats.resistance20) },
        {
          label: "Distance to that high",
          value: formatSignedPercent(stats.distanceToResistancePct),
        },
        { label: "Previous close", value: formatNumber(stats.previousClose) },
        { label: "Open", value: formatNumber(stats.open) },
      ],
    },
  ];

  return (
    <Card>
      <CardHeader className="border-b border-border/70 pb-4">
        <CardTitle>Key statistics</CardTitle>
        <CardDescription>
          The raw measurements the score was built from, unweighted.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-6 pt-5 sm:grid-cols-2 xl:grid-cols-3">
        {groups.map((group) => (
          <section key={group.title} className="min-w-0">
            <h3 className="section-label mb-2">{group.title}</h3>
            <dl className="divide-y divide-border/70 text-sm">
              {group.rows.map((row) => (
                <div
                  key={row.label}
                  className="flex items-baseline justify-between gap-3 py-1.5"
                >
                  <dt className="min-w-0 truncate text-muted-foreground">
                    {row.label}
                  </dt>
                  <dd
                    className={cn(
                      "tabular shrink-0 font-medium",
                      row.signed !== undefined &&
                        row.signed !== null &&
                        (row.signed > 0
                          ? "text-success"
                          : row.signed < 0
                            ? "text-destructive"
                            : undefined),
                    )}
                  >
                    {row.value}
                  </dd>
                </div>
              ))}
            </dl>
          </section>
        ))}
      </CardContent>
    </Card>
  );
}

function range(low: number | null, high: number | null): string {
  if (low === null || high === null) return "—";
  return `${formatNumber(low)} – ${formatNumber(high)}`;
}

function percent(value: number | null): string {
  return value === null ? "—" : `${formatNumber(value)}%`;
}
