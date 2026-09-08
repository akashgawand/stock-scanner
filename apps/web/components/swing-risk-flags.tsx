import { CircleAlert, CircleCheck, Info, ShieldAlert } from "lucide-react";

import { EmptyState } from "@/components/empty-state";
import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import type { SwingFlagSeverity, SwingReport } from "@/lib/api/types";
import { cn } from "@/lib/utils";

const SEVERITY_ORDER: Record<SwingFlagSeverity, number> = {
  high: 0,
  medium: 1,
  low: 2,
};

const SEVERITY_STYLE: Record<
  SwingFlagSeverity,
  {
    badge: "destructive" | "warning" | "neutral";
    icon: typeof ShieldAlert;
    text: string;
  }
> = {
  high: { badge: "destructive", icon: ShieldAlert, text: "text-destructive" },
  medium: { badge: "warning", icon: CircleAlert, text: "text-warning" },
  low: { badge: "neutral", icon: Info, text: "text-muted-foreground" },
};

/**
 * The two halves of the argument: what the score is resting on, and what
 * argues against acting on it anyway.
 *
 * Flags are shown even when the score is high — a 78 in an illiquid stock is
 * still a 78, and hiding the liquidity warning behind the score would be the
 * one dishonest thing this page could do.
 */
export function SwingRiskFlags({ report }: { report: SwingReport }) {
  const flags = [...report.flags].sort(
    (left, right) =>
      SEVERITY_ORDER[left.severity] - SEVERITY_ORDER[right.severity],
  );
  const highCount = flags.filter((flag) => flag.severity === "high").length;

  return (
    <div className="grid gap-4 xl:grid-cols-2">
      <Card>
        <CardHeader className="border-b border-border/70 pb-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <CardTitle>Risks and caveats</CardTitle>
            {flags.length > 0 ? (
              <Badge variant={highCount > 0 ? "destructive" : "warning"}>
                {highCount > 0
                  ? `${highCount} high severity`
                  : `${flags.length} noted`}
              </Badge>
            ) : null}
          </div>
          <CardDescription>
            Everything true about this symbol that argues against the score.
          </CardDescription>
        </CardHeader>
        <CardContent className="pt-4">
          {flags.length === 0 ? (
            <EmptyState
              icon={<CircleCheck />}
              title="Nothing flagged"
              description="No liquidity, extension, stop-width, history or data-quality problem was detected for this symbol."
            />
          ) : (
            <ul className="space-y-3">
              {flags.map((flag) => {
                const style = SEVERITY_STYLE[flag.severity];
                const Icon = style.icon;
                return (
                  <li key={flag.code} className="flex items-start gap-3">
                    <Icon
                      aria-hidden="true"
                      className={cn("mt-0.5 size-4 shrink-0", style.text)}
                    />
                    <div className="min-w-0">
                      <p className="flex flex-wrap items-center gap-2 text-sm font-medium">
                        {flag.label}
                        <Badge variant={style.badge} className="uppercase">
                          {flag.severity}
                        </Badge>
                      </p>
                      <p className="mt-0.5 text-sm text-muted-foreground">
                        {flag.detail}
                      </p>
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="border-b border-border/70 pb-4">
          <CardTitle>What is carrying the score</CardTitle>
          <CardDescription>
            The strongest and weakest measured factors, in the analyser&rsquo;s
            own words.
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-5 pt-4 sm:grid-cols-2 xl:grid-cols-1">
          <NoteList
            title="Strengths"
            tone="success"
            notes={report.strengths}
            empty="No factor scored in the top quarter of its range."
          />
          <NoteList
            title="Weaknesses"
            tone="warning"
            notes={report.weaknesses}
            empty="No measured factor scored in the bottom two-fifths of its range."
          />
        </CardContent>
      </Card>
    </div>
  );
}

function NoteList({
  title,
  tone,
  notes,
  empty,
}: {
  title: string;
  tone: "success" | "warning";
  notes: readonly string[];
  empty: string;
}) {
  return (
    <section>
      <h3 className="section-label mb-2">{title}</h3>
      {notes.length === 0 ? (
        <p className="text-sm text-muted-foreground">{empty}</p>
      ) : (
        <ul className="space-y-1.5">
          {notes.map((note) => (
            <li key={note} className="flex items-start gap-2 text-sm">
              <span
                aria-hidden="true"
                className={cn(
                  "mt-1.5 size-1.5 shrink-0 rounded-full",
                  tone === "success" ? "bg-success" : "bg-warning",
                )}
              />
              <span className="text-muted-foreground">{note}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
