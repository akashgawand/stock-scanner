"use client";

import {
  EnterpriseDataTable,
  type EnterpriseColumn,
} from "@/components/enterprise-data-table";
import { useMemo } from "react";

import { SearchX } from "lucide-react";

import { EmptyState } from "@/components/empty-state";
import { Badge } from "@/components/ui/badge";
import type { EmaPullbackSetupOut, ScanOut } from "@/lib/api/types";
import { downloadCsv, matchesCsvFilename, toCsv } from "@/lib/csv";
import { formatNumber, formatSessionDate, pluralize } from "@/lib/format";

function isEmaPullback(setup: object): setup is EmaPullbackSetupOut {
  return "rsi14" in setup && "atr14" in setup;
}

export function EmaPullbackTable({ scan }: { scan: ScanOut }) {
  const allRows = useMemo(
    () =>
      scan.matches.flatMap((match) =>
        match.setups.filter(isEmaPullback).map((setup) => ({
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
          "Low",
          "Close",
          "EMA 50",
          "EMA 200",
          "RSI 14",
          "ATR 14",
          "Entry date",
          "Entry",
          "Stop loss",
          "Take profit",
          "Latest data date",
        ],
        ...rows.map((row) => [
          row.symbol,
          row.instrumentKey,
          row.date,
          row.low,
          row.close,
          row.ema50,
          row.ema200,
          row.rsi14,
          row.atr14,
          row.entryDate,
          row.entry,
          row.stopLoss,
          row.takeProfit,
          row.latestDataDate,
        ]),
      ]),
    );
  }
  if (allRows.length === 0) {
    return (
      <EmptyState
        icon={<SearchX className="size-8" />}
        title="No EMA pullbacks found"
        description={`The scanner evaluated ${pluralize(scan.summary.scanned, "symbol")} and found no EMA50 reclaim with EMA50 above EMA200 and RSI14 above 50.`}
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
      cell: (row: Row) => <NumberCell value={row.close} />,
    },
    {
      id: "ema50",
      header: <>EMA 50</>,
      label: ["EMA 50"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.ema50,
      cell: (row: Row) => <NumberCell value={row.ema50} emphasis />,
    },
    {
      id: "ema200",
      header: <>EMA 200</>,
      label: ["EMA 200"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.ema200,
      cell: (row: Row) => <NumberCell value={row.ema200} />,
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
      id: "entry",
      header: <>Entry</>,
      label: ["Entry"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.entry,
      cell: (row: Row) => (
        <>
          {row.entry === null ? (
            <Badge variant="outline">Awaiting next open</Badge>
          ) : (
            <span className="block whitespace-nowrap font-mono tabular-nums">
              {formatNumber(row.entry)}
              <span className="block text-xs text-muted-foreground">
                {formatSessionDate(row.entryDate)}
              </span>
            </span>
          )}
        </>
      ),
    },
    {
      id: "stopLoss",
      header: <>Stop loss</>,
      label: ["Stop loss"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.stopLoss,
      cell: (row: Row) => <NumberCell value={row.stopLoss} />,
    },
    {
      id: "takeProfit",
      header: <>Take profit</>,
      label: ["Take profit"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.takeProfit,
      cell: (row: Row) => <NumberCell value={row.takeProfit} emphasis />,
    },
    {
      id: "latestDataDate",
      header: <>Latest data</>,
      label: ["Latest data"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.latestDataDate,
      cell: (row: Row) => <>{formatSessionDate(row.latestDataDate)}</>,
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

function NumberCell({
  value,
  emphasis = false,
}: {
  value: number | null;
  emphasis?: boolean;
}) {
  return (
    <span
      className={`text-right font-mono tabular-nums ${emphasis ? "font-semibold text-success" : ""}`}
    >
      {value === null ? "-" : formatNumber(value)}
    </span>
  );
}
