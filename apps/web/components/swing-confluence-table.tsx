"use client";

import {
  EnterpriseDataTable,
  type EnterpriseColumn,
} from "@/components/enterprise-data-table";
import { SearchX } from "lucide-react";
import { useMemo } from "react";

import { EmptyState } from "@/components/empty-state";
import { Badge } from "@/components/ui/badge";
import type {
  FundamentalCheckOut,
  ScanOut,
  SwingConfluenceSetupOut,
} from "@/lib/api/types";
import { downloadCsv, matchesCsvFilename, toCsv } from "@/lib/csv";
import { formatNumber, formatSessionDate, pluralize } from "@/lib/format";

function isSwingConfluence(setup: object): setup is SwingConfluenceSetupOut {
  return (
    "date" in setup &&
    typeof setup.date === "string" &&
    "verdict" in setup &&
    typeof setup.verdict === "string" &&
    "score" in setup &&
    typeof setup.score === "number" &&
    "setupType" in setup &&
    typeof setup.setupType === "string" &&
    "stopLoss" in setup &&
    typeof setup.stopLoss === "number" &&
    "target1" in setup &&
    typeof setup.target1 === "number" &&
    "target2" in setup &&
    typeof setup.target2 === "number" &&
    "riskReward" in setup &&
    "reasons" in setup &&
    Array.isArray(setup.reasons)
  );
}

export function SwingConfluenceTable({ scan }: { scan: ScanOut }) {
  const allRows = useMemo(
    () =>
      scan.matches
        .flatMap((match) =>
          match.setups.filter(isSwingConfluence).map((setup) => ({
            ...setup,
            instrumentKey: match.instrumentKey,
            symbol: match.symbol,
            fundamentals: match.fundamentals,
          })),
        )
        .sort((left, right) => right.score - left.score),
    [scan.matches],
  );
  function exportRows(rows: readonly Row[]) {
    downloadCsv(
      matchesCsvFilename(scan),
      toCsv([
        [
          "Symbol",
          "Instrument key",
          "Signal date",
          "Score",
          "Verdict",
          "Setup",
          "Entry",
          "Stop loss",
          "Target 1",
          "Target 2",
          "Risk/reward",
          "Risk %",
          "Volume ratio",
          "RSI 14",
          "ATR 14",
          "EMA 20",
          "EMA 50",
          "EMA 200",
          "Weekly EMA 20",
          "Weekly EMA 50",
          "Weekly trendline breakout",
          "Framework agreement",
          "Frameworks",
          "Chaikin money flow",
          "Reasons",
          "Fundamental evidence",
          "Fundamentals fetched at",
        ],
        ...rows.map((row) => [
          row.symbol,
          row.instrumentKey,
          row.date,
          row.score,
          row.verdict,
          row.setupType,
          row.entry,
          row.stopLoss,
          row.target1,
          row.target2,
          row.riskReward,
          row.riskPct,
          row.volumeRatio,
          row.rsi14,
          row.atr14,
          row.ema20,
          row.ema50,
          row.ema200,
          row.weeklyEma20,
          row.weeklyEma50,
          row.weeklyTrendlineBreakout,
          `${row.agreementCount}/5`,
          row.frameworks.join("; "),
          row.chaikinMoneyFlow,
          row.reasons.join("; "),
          row.fundamentals?.checks.map(fundamentalCheckLabel).join("; ") ??
            "Technical only",
          row.fundamentals?.fetchedAt ?? "",
        ]),
      ]),
    );
  }
  if (allRows.length === 0) {
    return (
      <EmptyState
        icon={<SearchX className="size-8" />}
        title="No qualified swing trades today"
        description={`All ${pluralize(scan.summary.scanned, "scanned symbol")} were rejected because the required trend, setup, volume and risk conditions did not agree.`}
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
      id: "date",
      header: <>Signal date</>,
      label: ["Signal date"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.date,
      cell: (row: Row) => <>{formatSessionDate(row.date)}</>,
      cellClassName: "whitespace-nowrap font-medium",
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
      id: "verdict",
      header: <>Verdict</>,
      label: ["Verdict"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.verdict,
      cell: (row: Row) => (
        <>
          <Badge variant={verdictVariant(row.verdict)}>
            {displayLabel(row.verdict)}
          </Badge>
        </>
      ),
    },
    {
      id: "setupType",
      header: <>Setup</>,
      label: ["Setup"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.setupType,
      cell: (row: Row) => <>{displayLabel(row.setupType)}</>,
      cellClassName: "whitespace-nowrap font-medium",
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
      id: "target1",
      header: <>Target 1</>,
      label: ["Target 1"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.target1,
      cell: (row: Row) => <NumberCell value={row.target1} emphasis />,
    },
    {
      id: "target2",
      header: <>Target 2</>,
      label: ["Target 2"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.target2,
      cell: (row: Row) => <NumberCell value={row.target2} emphasis />,
    },
    {
      id: "riskReward",
      header: <>R:R</>,
      label: ["R:R"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.riskReward,
      cell: (row: Row) => (
        <NumberCell value={row.riskReward} prefix="1:" emphasis />
      ),
    },
    {
      id: "agreementCount",
      header: <>Confirmation</>,
      label: ["Confirmation"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.agreementCount,
      cell: (row: Row) => (
        <>
          <span className="block whitespace-nowrap text-sm font-medium">
            Agreement: {row.agreementCount}/5
          </span>
          <span className="block whitespace-nowrap text-xs text-muted-foreground">
            {row.frameworks.map(displayLabel).join(" · ")}
          </span>
        </>
      ),
    },
    {
      id: "fundamentals",
      header: <>Fundamentals</>,
      label: ["Fundamentals"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) =>
        row.fundamentals?.checks.map(fundamentalCheckLabel).join("; ") ??
        "Technical only",
      cell: (row: Row) => (
        <>
          {row.fundamentals ? (
            <div className="space-y-1.5">
              <div className="flex flex-wrap items-center gap-2">
                <Badge variant="success">Passed</Badge>
                <span className="font-mono text-xs text-muted-foreground">
                  {row.fundamentals.isin}
                </span>
              </div>
              <ul className="space-y-0.5 text-xs text-muted-foreground">
                {row.fundamentals.checks.map((check) => (
                  <li key={check.key}>{fundamentalCheckLabel(check)}</li>
                ))}
              </ul>
            </div>
          ) : (
            <span className="text-xs text-muted-foreground">
              Technical only
            </span>
          )}
        </>
      ),
      cellClassName: "min-w-72",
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
            Risk {formatNumber(row.riskPct)}% · ATR {formatNumber(row.atr14)}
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

function fundamentalCheckLabel(check: FundamentalCheckOut): string {
  const operator = check.comparison === "gt" ? ">" : ">=";
  return `${check.label}: ${formatNumber(check.actual)}% ${operator} ${formatNumber(check.benchmark)}%`;
}

function verdictVariant(verdict: string): "success" | "warning" | "outline" {
  const normalized = verdict.toUpperCase();
  if (normalized.includes("STRONG")) return "success";
  if (normalized.includes("WATCH")) return "warning";
  return "outline";
}

function displayLabel(value: string): string {
  return value.replaceAll("_", " ");
}

function NumberCell({
  value,
  prefix = "",
  emphasis = false,
}: {
  value: number;
  prefix?: string;
  emphasis?: boolean;
}) {
  return (
    <span
      className={`whitespace-nowrap text-right font-mono tabular-nums ${emphasis ? "font-semibold" : ""}`}
    >
      {prefix}
      {formatNumber(value)}
    </span>
  );
}
