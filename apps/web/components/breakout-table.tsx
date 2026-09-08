"use client";

import {
  EnterpriseDataTable,
  type EnterpriseColumn,
} from "@/components/enterprise-data-table";
import { useMemo } from "react";

import { SearchX } from "lucide-react";

import { EmptyState } from "@/components/empty-state";
import { Badge } from "@/components/ui/badge";
import type { BreakoutSetupOut, ScanOut } from "@/lib/api/types";
import { downloadCsv, matchesCsvFilename, toCsv } from "@/lib/csv";
import { formatNumber, formatSessionDate, pluralize } from "@/lib/format";

function isBreakout(setup: object): setup is BreakoutSetupOut {
  return "resistance20" in setup && "volumeRatio" in setup;
}

export function BreakoutTable({ scan }: { scan: ScanOut }) {
  const confirmed = scan.strategyId === "breakout_confirmed";
  const allRows = useMemo(
    () =>
      scan.matches.flatMap((match) =>
        match.setups.filter(isBreakout).map((setup) => ({
          ...setup,
          instrumentKey: match.instrumentKey,
          symbol: match.symbol,
          latestDataDate: match.latestDataDate,
        })),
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
          "Signal date",
          "Close",
          "20-session resistance",
          "Volume",
          "20-session average volume",
          "Volume ratio",
          "EMA 50",
          "EMA 200",
          "RSI 14",
          "ATR 14",
          "ATR 14 ten sessions ago",
          "Extension %",
          "Entry date",
          "Entry",
          "Stop loss",
          "Take profit",
        ],
        ...rows.map((row) => [
          row.symbol,
          row.instrumentKey,
          row.date,
          row.close,
          row.resistance20,
          row.volume,
          row.averageVolume20,
          row.volumeRatio,
          row.ema50,
          row.ema200,
          row.rsi14,
          row.atr14,
          row.priorAtr14,
          row.extensionPct,
          row.entryDate,
          row.entry,
          row.stopLoss,
          row.takeProfit,
        ]),
      ]),
    );
  }
  if (allRows.length === 0) {
    return (
      <EmptyState
        icon={<SearchX className="size-8" />}
        title={
          confirmed
            ? "No confirmed breakouts found"
            : "No breakout watches found"
        }
        description={`The scanner evaluated ${pluralize(scan.summary.scanned, "symbol")} and found no qualifying technical setup.`}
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
      cellClassName: "font-medium",
    },
    {
      id: "close",
      header: <>Close</>,
      label: ["Close"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.close,
      cell: (row: Row) => <NumberCell value={row.close} emphasis />,
    },
    {
      id: "resistance20",
      header: <>Resistance 20</>,
      label: ["Resistance 20"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.resistance20,
      cell: (row: Row) => <NumberCell value={row.resistance20} />,
    },
    {
      id: "volume",
      header: <>Volume</>,
      label: ["Volume"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.volume,
      cell: (row: Row) => <NumberCell value={row.volume} />,
    },
    {
      id: "volumeRatio",
      header: <>Volume x</>,
      label: ["Volume x"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.volumeRatio,
      cell: (row: Row) => (
        <NumberCell value={row.volumeRatio} suffix="x" emphasis />
      ),
    },
    {
      id: "rsi14",
      header: <>RSI 14</>,
      label: ["RSI 14"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.rsi14,
      cell: (row: Row) => <NumberCell value={row.rsi14} />,
    },
    {
      id: "atr14",
      header: <>ATR 14</>,
      label: ["ATR 14"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.atr14,
      cell: (row: Row) => <NumberCell value={row.atr14} />,
    },
    {
      id: "extensionPct",
      header: <>Extension</>,
      label: ["Extension"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.extensionPct,
      cell: (row: Row) => <NumberCell value={row.extensionPct} suffix="%" />,
    },
    ...(confirmed
      ? [
          {
            id: "entry",
            header: <>Entry</>,
            label: ["Entry"].join(" ").replace(/\s+/g, " ").trim(),
            sortValue: (row: Row) => row.entry,
            cell: (row: Row) => (
              <>
                {row.entry === null ? (
                  <Badge variant="outline">Awaiting next open</Badge>
                ) : (
                  <span className="whitespace-nowrap font-mono tabular-nums">
                    {formatNumber(row.entry)}
                    <span className="block text-xs text-muted-foreground">
                      {formatSessionDate(row.entryDate)}
                    </span>
                  </span>
                )}
              </>
            ),
          },
        ]
      : []),
    ...(confirmed
      ? [
          {
            id: "stopLoss",
            header: <>Stop</>,
            label: ["Stop"].join(" ").replace(/\s+/g, " ").trim(),
            sortValue: (row: Row) => row.stopLoss,
            cell: (row: Row) => <NumberCell value={row.stopLoss} />,
          },
        ]
      : []),
    ...(confirmed
      ? [
          {
            id: "takeProfit",
            header: <>Target</>,
            label: ["Target"].join(" ").replace(/\s+/g, " ").trim(),
            sortValue: (row: Row) => row.takeProfit,
            cell: (row: Row) => <NumberCell value={row.takeProfit} emphasis />,
          },
        ]
      : []),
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

function NumberCell({
  value,
  suffix = "",
  emphasis = false,
}: {
  value: number | null;
  suffix?: string;
  emphasis?: boolean;
}) {
  return (
    <span
      className={`text-right font-mono tabular-nums ${emphasis ? "font-semibold text-success" : ""}`}
    >
      {value === null ? "-" : `${formatNumber(value)}${suffix}`}
    </span>
  );
}
