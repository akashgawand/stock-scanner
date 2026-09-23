"use client";

import Link from "next/link";

import { AlertTriangle, ClipboardList, XCircle } from "lucide-react";

import { Disclaimer } from "@/components/disclaimer";
import { BreakoutTable } from "@/components/breakout-table";
import { AmcTable } from "@/components/amc-table";
import { EmaCrossoverTable } from "@/components/ema-crossover-table";
import { EmaClusterCrossTable } from "@/components/ema-cluster-cross-table";
import { EmaPullbackTable } from "@/components/ema-pullback-table";
import { FundamentalGrowthTable } from "@/components/fundamental-growth-table";
import { GapUpMomentumTable } from "@/components/gap-up-momentum-table";
import { GoldenCrossTable } from "@/components/golden-cross-table";
import { MatchesTable } from "@/components/matches-table";
import { MomentumLeadersTable } from "@/components/momentum-leaders-table";
import { RallyTable } from "@/components/rally-table";
import { RelativeStrengthBreakoutTable } from "@/components/relative-strength-breakout-table";
import { WeeklyTrendlineTable } from "@/components/weekly-trendline-table";
import { ScanMetaStrip } from "@/components/scan-meta-strip";
import { StatusBadge } from "@/components/status-badge";
import { SwingConfluenceTable } from "@/components/swing-confluence-table";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { ScanOut } from "@/lib/api/types";
import { pluralize } from "@/lib/format";

export interface ScanResultViewProps {
  scan: ScanOut;
  /** Link to the full diagnostics page (hidden for the CSV flow). */
  showDiagnosticsLink?: boolean;
}

/**
 * Everything about one scan: status banner, provenance strip and the matches
 * table. Shared by `/scans` and `/csv` so both render results identically.
 */
export function ScanResultView({
  scan,
  showDiagnosticsLink = true,
}: ScanResultViewProps) {
  return (
    <div className="space-y-4">
      <ScanStatusBanner scan={scan} showDiagnosticsLink={showDiagnosticsLink} />
      <ScanSummaryStrip scan={scan} />
      <ScanMetaStrip scan={scan} />
      {scan.strategyId === "gap_up_momentum" ? (
        <GapUpMomentumTable scan={scan} />
      ) : scan.strategyId === "fundamental_growth" ? (
        <FundamentalGrowthTable scan={scan} />
      ) : scan.strategyId === "alpha_momentum_compounder" ? (
        <AmcTable scan={scan} />
      ) : scan.strategyId === "momentum_leaders" ? (
        <MomentumLeadersTable scan={scan} />
      ) : scan.strategyId === "relative_strength_breakout" ? (
        <RelativeStrengthBreakoutTable scan={scan} />
      ) : scan.strategyId === "weekly_rally_setup" ? (
        <RallyTable scan={scan} />
      ) : scan.strategyId === "swing_confluence" ||
        scan.strategyId === "minervini_vcp" ||
        scan.strategyId === "j_law_confluence" ? (
        <SwingConfluenceTable scan={scan} />
      ) : scan.strategyId === "daily_ema_pullback" ? (
        <EmaPullbackTable scan={scan} />
      ) : scan.strategyId === "weekly_trendline_breakout" ? (
        <WeeklyTrendlineTable scan={scan} />
      ) : scan.strategyId === "about_to_breakout" ||
        scan.strategyId === "breakout_confirmed" ? (
        <BreakoutTable scan={scan} />
      ) : scan.strategyId === "ema_golden_cross" ? (
        <GoldenCrossTable scan={scan} />
      ) : scan.strategyId === "ema_crossover" ? (
        <EmaCrossoverTable scan={scan} />
      ) : scan.strategyId === "ema_cluster_cross" ? (
        <EmaClusterCrossTable scan={scan} />
      ) : (
        <MatchesTable scan={scan} />
      )}
      <Disclaimer />
    </div>
  );
}

/**
 * Status banner.
 *
 * A PARTIAL scan is never presented as a success: the banner says so, states
 * how many symbols were missed, and points at the diagnostics.
 */
export function ScanStatusBanner({
  scan,
  showDiagnosticsLink = true,
}: ScanResultViewProps) {
  if (scan.status === "FAILED") {
    return (
      <Alert variant="destructive" role="alert">
        <XCircle aria-hidden="true" />
        <AlertTitle>This scan failed</AlertTitle>
        <AlertDescription className="space-y-2">
          <p>
            {scan.errorSummary ??
              "The scan stopped before producing results. No conclusions can be drawn from it."}
          </p>
          {showDiagnosticsLink ? <DiagnosticsLink scanId={scan.id} /> : null}
        </AlertDescription>
      </Alert>
    );
  }

  if (scan.status === "PARTIAL") {
    const missed = scan.summary.requested - scan.summary.scanned;
    return (
      <Alert variant="warning" role="alert">
        <AlertTriangle aria-hidden="true" />
        <AlertTitle>Partial scan — these results are incomplete</AlertTitle>
        <AlertDescription className="space-y-2">
          <p>
            {scan.summary.scanned} of {scan.summary.requested} requested symbols
            were evaluated
            {missed > 0
              ? `, so ${pluralize(missed, "symbol")} produced no verdict at all`
              : ""}
            . {pluralize(scan.summary.invalid, "symbol")} were flagged invalid
            or skipped. Treat the matches below as a subset — a symbol missing
            here was not necessarily a non-match.
          </p>
          {scan.errorSummary ? <p>{scan.errorSummary}</p> : null}
          {showDiagnosticsLink ? <DiagnosticsLink scanId={scan.id} /> : null}
        </AlertDescription>
      </Alert>
    );
  }

  if (scan.status === "PENDING" || scan.status === "RUNNING") {
    return (
      <Alert variant="info" role="status">
        <AlertTriangle aria-hidden="true" />
        <AlertTitle>This scan is still running</AlertTitle>
        <AlertDescription>
          Results below are whatever the scanner has produced so far and will
          change when it finishes.
        </AlertDescription>
      </Alert>
    );
  }

  if (scan.summary.invalid > 0) {
    return (
      <Alert variant="info" role="status">
        <ClipboardList aria-hidden="true" />
        <AlertTitle>
          Scan complete — {pluralize(scan.summary.invalid, "symbol")} skipped
        </AlertTitle>
        <AlertDescription className="space-y-2">
          <p>
            Every requested symbol was processed.{" "}
            {pluralize(scan.summary.invalid, "symbol")} could not be evaluated
            and {scan.summary.matched === 0 ? "no" : scan.summary.matched}{" "}
            {scan.summary.matched === 1 ? "match was" : "matches were"} found.
          </p>
          {showDiagnosticsLink ? <DiagnosticsLink scanId={scan.id} /> : null}
        </AlertDescription>
      </Alert>
    );
  }

  return null;
}

function DiagnosticsLink({ scanId }: { scanId: string }) {
  return (
    <Button asChild variant="outline" size="sm" className="mt-1">
      <Link href={`/diagnostics?scanId=${scanId}`}>
        <ClipboardList aria-hidden="true" />
        Open diagnostics
      </Link>
    </Button>
  );
}

function ScanSummaryStrip({ scan }: { scan: ScanOut }) {
  const items: { label: string; value: string }[] = [
    { label: "Requested", value: String(scan.summary.requested) },
    { label: "Scanned", value: String(scan.summary.scanned) },
    { label: "Matched", value: String(scan.summary.matched) },
    { label: "Invalid / skipped", value: String(scan.summary.invalid) },
  ];

  return (
    <section className="data-surface flex flex-wrap items-center gap-3 px-3 py-2.5">
      <StatusBadge status={scan.status} />
      {scan.watchlistName ? (
        <Badge variant="secondary">{scan.watchlistName}</Badge>
      ) : null}
      <Badge variant="outline">{scan.strategyName}</Badge>
      <dl className="flex flex-wrap gap-x-6 gap-y-1">
        {items.map((item) => (
          <div key={item.label} className="flex items-baseline gap-1.5">
            <dt className="text-sm text-muted-foreground">{item.label}</dt>
            <dd className="tabular text-sm font-semibold">{item.value}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
