import { CalendarDays, Fingerprint, Layers } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import type { SwingPillar, SwingReport, SwingVerdict } from "@/lib/api/types";
import { formatSessionDate } from "@/lib/format";
import { cn } from "@/lib/utils";

type Tone = "success" | "info" | "neutral" | "warning" | "danger";

/**
 * Verdict styling. The labels describe the weight of evidence, not an action —
 * nothing here says buy, and the tone is deliberately calm at the top end.
 */
const VERDICT_TONE: Record<SwingVerdict, Tone> = {
  HIGH_CONVICTION: "success",
  CONSTRUCTIVE: "info",
  NEUTRAL: "neutral",
  WEAK: "warning",
  AVOID: "danger",
};

const TONE_TEXT: Record<Tone, string> = {
  success: "text-success",
  info: "text-info",
  neutral: "text-muted-foreground",
  warning: "text-warning",
  danger: "text-destructive",
};

const TONE_BADGE = {
  success: "success",
  info: "info",
  neutral: "neutral",
  warning: "warning",
  danger: "destructive",
} as const;

export function scoreTone(score: number): Tone {
  if (score >= 80) return "success";
  if (score >= 68) return "info";
  if (score >= 55) return "neutral";
  if (score >= 40) return "warning";
  return "danger";
}

/**
 * Identity, score and the six pillars it was built from.
 *
 * The "measured out of N" line is load-bearing rather than decoration: the
 * analyser drops unmeasurable factors from the denominator, so a symbol with
 * two years of history and one with two months can both score 74 while meaning
 * very different things. The reader has to be able to see which they have.
 */
export function SwingScoreSummary({ report }: { report: SwingReport }) {
  const tone = scoreTone(report.score);
  const partial = report.availablePoints < 100;

  return (
    <section
      className="data-surface"
      aria-label={`${report.symbol} swing score`}
    >
      <div className="grid gap-5 p-4 sm:p-5 lg:grid-cols-[auto_minmax(0,1fr)]">
        <div className="flex items-center gap-5">
          <ScoreDial score={report.score} tone={tone} />
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="truncate text-xl font-semibold">
                {report.symbol}
              </h2>
              <Badge variant={TONE_BADGE[VERDICT_TONE[report.verdict]]}>
                {report.verdictLabel}
              </Badge>
            </div>
            <p className="mt-0.5 truncate text-sm text-muted-foreground">
              {report.name}
            </p>
            <dl className="mt-3 space-y-1 text-xs text-muted-foreground">
              <div className="flex items-center gap-1.5">
                <CalendarDays
                  aria-hidden="true"
                  className="size-3.5 shrink-0"
                />
                <dt className="sr-only">Latest session</dt>
                <dd>{formatSessionDate(report.asOfDate)}</dd>
              </div>
              <div className="flex items-center gap-1.5">
                <Layers aria-hidden="true" className="size-3.5 shrink-0" />
                <dt className="sr-only">History</dt>
                <dd>
                  {report.dataQuality.dailyBars} daily ·{" "}
                  {report.dataQuality.weeklyBars} weekly bars
                </dd>
              </div>
              {report.isin ? (
                <div className="flex items-center gap-1.5">
                  <Fingerprint
                    aria-hidden="true"
                    className="size-3.5 shrink-0"
                  />
                  <dt className="sr-only">ISIN</dt>
                  <dd className="font-mono">{report.isin}</dd>
                </div>
              ) : null}
            </dl>
          </div>
        </div>

        <div className="min-w-0 space-y-3 border-t border-border pt-4 lg:border-l lg:border-t-0 lg:pl-6 lg:pt-0">
          <p className="text-sm leading-relaxed">{report.summary}</p>
          <p
            className={cn(
              "text-xs",
              partial ? "font-medium text-warning" : "text-muted-foreground",
            )}
          >
            {partial
              ? `Measured out of ${report.availablePoints} of the 100 available points — the rest could not be calculated from the stored data.`
              : "Measured on all 100 available points."}
          </p>
        </div>
      </div>

      <div className="border-t border-border px-4 py-4 sm:px-5">
        <h3 className="section-label mb-3">Where the score came from</h3>
        <ul className="grid gap-x-8 gap-y-3 sm:grid-cols-2 xl:grid-cols-3">
          {report.pillars.map((pillar) => (
            <PillarBar key={pillar.key} pillar={pillar} />
          ))}
        </ul>
      </div>
    </section>
  );
}

/** A half-ring that reads as a score even before the number is parsed. */
function ScoreDial({ score, tone }: { score: number; tone: Tone }) {
  const radius = 46;
  const sweep = Math.PI * radius;
  const filled = sweep * (Math.max(0, Math.min(100, score)) / 100);

  return (
    <div className="relative shrink-0">
      <svg
        viewBox="0 0 120 68"
        className={cn("h-[4.25rem] w-[7.5rem]", TONE_TEXT[tone])}
        role="img"
        aria-label={`Swing score ${score} out of 100`}
      >
        <path
          d="M 14 60 A 46 46 0 0 1 106 60"
          fill="none"
          stroke="hsl(var(--muted))"
          strokeWidth="10"
          strokeLinecap="round"
        />
        <path
          d="M 14 60 A 46 46 0 0 1 106 60"
          fill="none"
          stroke="currentColor"
          strokeWidth="10"
          strokeLinecap="round"
          strokeDasharray={`${filled} ${sweep}`}
        />
      </svg>
      <div className="pointer-events-none absolute inset-x-0 bottom-0 text-center">
        <span
          className={cn("tabular text-3xl font-semibold", TONE_TEXT[tone])}
          aria-hidden="true"
        >
          {score}
        </span>
        <span
          className="ml-0.5 text-xs text-muted-foreground"
          aria-hidden="true"
        >
          /100
        </span>
      </div>
    </div>
  );
}

function PillarBar({ pillar }: { pillar: SwingPillar }) {
  const tone = pillar.available ? scoreTone(pillar.score) : "neutral";
  const width = pillar.available ? Math.max(2, Math.round(pillar.score)) : 0;

  return (
    <li className="min-w-0">
      <div className="flex items-baseline justify-between gap-2">
        <span
          className="truncate text-xs font-medium"
          title={pillar.description}
        >
          {pillar.label}
        </span>
        <span className="tabular shrink-0 text-xs text-muted-foreground">
          {pillar.available
            ? `${pillar.points.toFixed(1)} / ${pillar.maxPoints}`
            : "not measured"}
        </span>
      </div>
      <div
        className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-muted"
        role="meter"
        aria-valuenow={pillar.available ? Math.round(pillar.score) : 0}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label={`${pillar.label} pillar score`}
      >
        <div
          className={cn(
            "h-full rounded-full transition-[width] duration-300 motion-reduce:transition-none",
            tone === "success" && "bg-success",
            tone === "info" && "bg-info",
            tone === "neutral" && "bg-muted-foreground/60",
            tone === "warning" && "bg-warning",
            tone === "danger" && "bg-destructive",
          )}
          style={{ width: `${width}%` }}
        />
      </div>
    </li>
  );
}
