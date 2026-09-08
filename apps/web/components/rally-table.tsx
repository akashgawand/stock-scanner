"use client";

import {
  EnterpriseDataTable,
  type EnterpriseColumn,
} from "@/components/enterprise-data-table";
import { SearchX } from "lucide-react";
import { useMemo } from "react";

import { EmptyState } from "@/components/empty-state";
import { Badge } from "@/components/ui/badge";
import type { RallyBand, RallySetupOut, ScanOut } from "@/lib/api/types";
import { downloadCsv, matchesCsvFilename, toCsv } from "@/lib/csv";
import {
  formatNumber,
  formatSessionDate,
  formatSignedPercent,
  pluralize,
} from "@/lib/format";

function isRally(setup: object): setup is RallySetupOut {
  return "atrContractionRatio" in setup && "band" in setup;
}

export function RallyTable({ scan }: { scan: ScanOut }) {
  const allRows = useMemo(
    () =>
      scan.matches
        .flatMap((match) =>
          match.setups.filter(isRally).map((setup) => ({
            ...setup,
            instrumentKey: match.instrumentKey,
            symbol: match.symbol,
            latestDataDate: match.latestDataDate,
          })),
        )
        // The strategy exists to produce a ranked shortlist, so the highest
        // score leads; equal scores fall back to the more recent base date.
        .sort(
          (left, right) =>
            right.score - left.score || right.date.localeCompare(left.date),
        ),
    [scan.matches],
  );
  function exportRows(rows: readonly Row[]) {
    downloadCsv(
      matchesCsvFilename(scan),
      toCsv([
        [
          "Symbol",
          "Instrument key",
          "Base date",
          "Score",
          "Band",
          "Verdict",
          "Base weeks",
          "Resistance weeks",
          "ATR contraction ratio",
          "ATR",
          "Relative strength %",
          "Stock return %",
          "Benchmark return %",
          "Volume ratio",
          "Base volume ratio",
          "Average volume",
          "Average weekly turnover",
          "RSI",
          "Higher lows",
          "Resistance",
          "Close",
          "Distance to resistance %",
          "EMA fast",
          "EMA slow",
          "EMA trail",
          "EMA fast slope %",
          "EMA slow slope %",
          "Extension (ATR)",
          "Entry",
          "Stop loss",
          "Risk %",
          "2R target",
          "Partial exit %",
          "Trail reference",
          "Latest data",
          "Reasons",
        ],
        ...rows.map((row) => [
          row.symbol,
          row.instrumentKey,
          row.date,
          row.score,
          row.band,
          row.verdict,
          row.baseWeeks,
          row.resistanceWeeks,
          row.atrContractionRatio,
          row.atr,
          row.relativeStrengthPct,
          row.stockReturnPct,
          row.benchmarkReturnPct,
          row.volumeRatio,
          row.baseVolumeRatio,
          row.averageVolume,
          row.averageTurnover,
          row.rsi,
          row.higherLows,
          row.resistance,
          row.close,
          row.distanceToResistancePct,
          row.emaFast,
          row.emaSlow,
          row.emaTrail,
          row.emaFastSlopePct,
          row.emaSlowSlopePct,
          row.extensionAtr,
          row.entry,
          row.stopLoss,
          row.riskPct,
          row.partialTarget,
          row.partialExitPct,
          row.trailReference,
          row.latestDataDate,
          row.reasons.join("; "),
        ]),
      ]),
    );
  }
  if (allRows.length === 0) {
    return (
      <EmptyState
        icon={<SearchX className="size-8" />}
        title="No qualified rally setups"
        description={`The scanner evaluated ${pluralize(scan.summary.scanned, "symbol")} and found no weekly base scoring at least ${scan.settings.rallyMinimumScore}. That is a result, not an error — the setup simply is not present in this universe right now.`}
      />
    );
  }
  type Row = (typeof allRows)[number];
  const columns: EnterpriseColumn<Row>[] = [
    {
      id: "symbol",
      header: <>Symbol</>,
      label: ["Symbol"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.symbol,
      hideable: false,
      searchValue: (row: Row) => row.symbol + " " + row.instrumentKey,
      cell: (row: Row) => (
        <>
          <span className="block font-semibold">{row.symbol}</span>
          <span className="block font-mono text-xs text-muted-foreground">
            {row.instrumentKey}
          </span>
        </>
      ),
    },
    {
      id: "score",
      header: <>Score</>,
      label: ["Score"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.score,
      cell: (row: Row) => <>{formatNumber(row.score)}</>,
      cellClassName:
        "text-right font-mono text-base font-semibold tabular-nums text-success",
    },
    {
      id: "band",
      header: <>Band</>,
      label: ["Band"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.band,
      cell: (row: Row) => (
        <>
          <Badge variant={bandVariant(row.band)}>{bandLabel(row.band)}</Badge>
        </>
      ),
    },
    {
      id: "verdict",
      header: <>Verdict</>,
      label: ["Verdict"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.verdict,
      cell: (row: Row) => (
        <>
          <Badge
            variant={
              row.verdict === "RALLY_BREAKOUT_CONFIRMED" ? "success" : "outline"
            }
          >
            {row.verdict === "RALLY_BREAKOUT_CONFIRMED" ? "Breakout" : "Early"}
          </Badge>
        </>
      ),
    },
    {
      id: "baseWeeks",
      header: <>Base weeks</>,
      label: ["Base weeks"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.baseWeeks,
      cell: (row: Row) => <NumberCell value={row.baseWeeks} digits={0} />,
    },
    {
      id: "atrContractionRatio",
      header: <>ATR ratio</>,
      label: ["ATR ratio"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.atrContractionRatio,
      cell: (row: Row) => <>{formatNumber(row.atrContractionRatio)}</>,
      cellClassName: (row) =>
        `whitespace-nowrap text-right font-mono font-semibold tabular-nums ${atrContractionClass(row.atrContractionRatio)}`,
    },
    {
      id: "relativeStrengthPct",
      header: <>Rel. strength %</>,
      label: ["Rel. strength %"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.relativeStrengthPct,
      cell: (row: Row) => <>{formatSignedPercent(row.relativeStrengthPct)}</>,
      cellClassName: (row) =>
        `whitespace-nowrap text-right font-mono font-semibold tabular-nums ${relativeStrengthClass(row.relativeStrengthPct)}`,
    },
    {
      id: "volumeRatio",
      header: <>Volume ratio</>,
      label: ["Volume ratio"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.volumeRatio,
      cell: (row: Row) => <NumberCell value={row.volumeRatio} />,
    },
    {
      id: "rsi",
      header: <>RSI</>,
      label: ["RSI"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.rsi,
      cell: (row: Row) => <NumberCell value={row.rsi} />,
    },
    {
      id: "resistance",
      header: <>Resistance</>,
      label: ["Resistance"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.resistance,
      cell: (row: Row) => <NumberCell value={row.resistance} />,
    },
    {
      id: "close",
      header: <>Close</>,
      label: ["Close"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.close,
      cell: (row: Row) => <NumberCell value={row.close} />,
    },
    {
      id: "distanceToResistancePct",
      header: <>Distance to resistance %</>,
      label: ["Distance to resistance %"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.distanceToResistancePct,
      cell: (row: Row) => <NumberCell value={row.distanceToResistancePct} />,
    },
    {
      id: "entry",
      header: <>Entry</>,
      label: ["Entry"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.entry,
      cell: (row: Row) => <NumberCell value={row.entry} emphasis />,
    },
    {
      id: "stopLoss",
      header: <>Stop</>,
      label: ["Stop"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.stopLoss,
      cell: (row: Row) => <NumberCell value={row.stopLoss} />,
    },
    {
      id: "riskPct",
      header: <>Risk %</>,
      label: ["Risk %"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.riskPct,
      cell: (row: Row) => <NumberCell value={row.riskPct} />,
    },
    {
      id: "partialTarget",
      header: <>2R target</>,
      label: ["2R target"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.partialTarget,
      cell: (row: Row) => <NumberCell value={row.partialTarget} emphasis />,
    },
    {
      id: "trailReference",
      header: <>Trail (EMA10)</>,
      label: ["Trail (EMA10)"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.trailReference,
      cell: (row: Row) => <NumberCell value={row.trailReference} />,
    },
    {
      id: "latestDataDate",
      header: <>Latest data</>,
      label: ["Latest data"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.latestDataDate,
      cell: (row: Row) => <>{formatSessionDate(row.latestDataDate)}</>,
      cellClassName: "whitespace-nowrap",
    },
    {
      id: "reasons",
      header: <>Evidence</>,
      label: ["Evidence"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.reasons.join("; "),
      cell: (row: Row) => (
        <>
          <span className="block text-sm">
            {row.reasons[0] ?? "All mandatory checks passed."}
          </span>
          <span className="mt-0.5 block text-xs text-muted-foreground">
            Base {formatSessionDate(row.date)} · Extension{" "}
            {formatNumber(row.extensionAtr)} ATR
          </span>
        </>
      ),
      cellClassName: "min-w-64",
    },
  ];
  return (
    <EnterpriseDataTable
      rows={allRows}
      columns={columns}
      getRowId={(row) => row.instrumentKey + "-" + row.date}
      label={scan.strategyName + " matches"}
      searchPlaceholder="Find symbol"
      onExport={exportRows}
      itemLabel="signals"
      emptyTitle="No symbols match this search"
      emptyDescription="Clear the filters to see every signal in this run."
    />
  );
}

function bandVariant(band: RallyBand): "success" | "secondary" | "warning" {
  if (band === "EXPLOSIVE_RALLY_CANDIDATE") return "success";
  if (band === "STRONG_RALLY_CANDIDATE") return "secondary";
  return "warning";
}

function bandLabel(band: RallyBand): string {
  if (band === "EXPLOSIVE_RALLY_CANDIDATE") return "Explosive";
  if (band === "STRONG_RALLY_CANDIDATE") return "Strong";
  return "Watch";
}

/**
 * The strategy's own volatility-contraction tiers: below 0.70 is a strong
 * squeeze, 0.70–0.85 is a good one, 0.85–1.00 is neutral, and above 1.00 means
 * range is already expanding — the base has stopped tightening.
 */
function atrContractionClass(ratio: number): string {
  if (!Number.isFinite(ratio)) return "text-muted-foreground";
  if (ratio < 0.7) return "text-success";
  if (ratio < 0.85) return "text-success";
  if (ratio <= 1) return "text-muted-foreground";
  return "text-destructive";
}

function relativeStrengthClass(value: number): string {
  if (!Number.isFinite(value) || value === 0) return "text-muted-foreground";
  return value > 0 ? "text-success" : "text-destructive";
}

function NumberCell({
  value,
  digits = 2,
  prefix = "",
  emphasis = false,
}: {
  value: number;
  digits?: number;
  prefix?: string;
  emphasis?: boolean;
}) {
  return (
    <span
      className={`whitespace-nowrap text-right font-mono tabular-nums ${emphasis ? "font-semibold" : ""}`}
    >
      {prefix}
      {formatNumber(value, digits)}
    </span>
  );
}
