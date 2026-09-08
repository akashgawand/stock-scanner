"use client";

import {
  EnterpriseDataTable,
  type EnterpriseColumn,
} from "@/components/enterprise-data-table";
import { SearchX } from "lucide-react";
import { useMemo, useState } from "react";

import { EmptyState } from "@/components/empty-state";
import { Badge } from "@/components/ui/badge";
import { Select } from "@/components/ui/select";
import type { ScanOut, WeeklyTrendlineBreakoutSetupOut } from "@/lib/api/types";
import { downloadCsv, matchesCsvFilename, toCsv } from "@/lib/csv";
import { formatNumber, formatSessionDate, pluralize } from "@/lib/format";

type BreakoutRecency = "0" | "1" | "2" | "all";
const WEEK_MS = 7 * 24 * 60 * 60 * 1000;

function isWeeklyTrendline(
  setup: object,
): setup is WeeklyTrendlineBreakoutSetupOut {
  return "trendlineValue" in setup && "touches" in setup;
}

export function WeeklyTrendlineTable({ scan }: { scan: ScanOut }) {
  const [recency, setRecency] = useState<BreakoutRecency>("0");
  const allRows = useMemo(
    () =>
      scan.matches.flatMap((match) =>
        match.setups.filter(isWeeklyTrendline).map((setup) => ({
          ...setup,
          instrumentKey: match.instrumentKey,
          symbol: match.symbol,
          candlesAgo: weeklyCandlesAgo(setup.date, scan.asOfSession),
        })),
      ),
    [scan.asOfSession, scan.matches],
  );
  function exportRows(rows: readonly Row[]) {
    downloadCsv(
      matchesCsvFilename(scan),
      toCsv([
        [
          "Symbol",
          "Instrument key",
          "Breakout week",
          "Weekly candles ago",
          "Close",
          "Trendline value",
          "Slope per week",
          "Touch count",
          "Touches",
          "Entry week",
          "Entry",
          "Stop loss",
        ],
        ...rows.map((row) => [
          row.symbol,
          row.instrumentKey,
          row.date,
          row.candlesAgo,
          row.close,
          row.trendlineValue,
          row.slopePerWeek,
          row.touchCount,
          row.touches.map((touch) => `${touch.date}: ${touch.high}`).join("; "),
          row.entryDate,
          row.entry,
          row.stopLoss,
        ]),
      ]),
    );
  }
  if (allRows.length === 0) {
    return (
      <EmptyState
        icon={<SearchX className="size-8" />}
        title="No weekly trendline breakouts found"
        description={`The scanner evaluated ${pluralize(scan.summary.scanned, "symbol")} on the latest completed week and found no qualifying breakout.`}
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
      header: <>Breakout week</>,
      label: ["Breakout week"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.date,
      cell: (row: Row) => <>{formatSessionDate(row.date)}</>,
      cellClassName: "font-medium",
    },
    {
      id: "candlesAgo",
      header: <>Candles ago</>,
      label: ["Candles ago"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.candlesAgo,
      cell: (row: Row) => <>{row.candlesAgo}</>,
      cellClassName: "text-right font-mono tabular-nums",
    },
    {
      id: "close",
      header: <>Close</>,
      label: ["Close"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.close,
      cell: (row: Row) => <NumberCell value={row.close} emphasis />,
    },
    {
      id: "trendlineValue",
      header: <>Trendline</>,
      label: ["Trendline"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.trendlineValue,
      cell: (row: Row) => <NumberCell value={row.trendlineValue} />,
    },
    {
      id: "touchCount",
      header: <>Prior touches</>,
      label: ["Prior touches"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.touchCount,
      cell: (row: Row) => (
        <>
          <span className="block font-medium">{row.touchCount} touches</span>
          <span className="block whitespace-nowrap text-xs text-muted-foreground">
            {row.touches
              .map(
                (touch) =>
                  `${formatSessionDate(touch.date)} @ ${formatNumber(touch.high)}`,
              )
              .join(" · ")}
          </span>
        </>
      ),
    },
    {
      id: "slopePerWeek",
      header: <>Slope / week</>,
      label: ["Slope / week"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.slopePerWeek,
      cell: (row: Row) => <NumberCell value={row.slopePerWeek} />,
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
    {
      id: "stopLoss",
      header: <>Stop</>,
      label: ["Stop"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.stopLoss,
      cell: (row: Row) => <NumberCell value={row.stopLoss} emphasis />,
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
      filterRow={(row) =>
        recency === "all" || row.candlesAgo === Number(recency)
      }
      filters={
        <label>
          Breakout recency
          <Select
            aria-label="Breakout recency"
            value={recency}
            onChange={(e) => setRecency(e.target.value as BreakoutRecency)}
          >
            <option value="0">Latest completed candle</option>
            <option value="1">1 candle before latest</option>
            <option value="2">2 candles before latest</option>
            <option value="all">All returned breakouts</option>
          </Select>
        </label>
      }
    />
  );
}

function weeklyCandlesAgo(
  signalDate: string,
  latestDate: string | null,
): number {
  if (!latestDate) return 0;
  return Math.max(
    0,
    Math.round(
      (Date.parse(`${latestDate}T00:00:00Z`) -
        Date.parse(`${signalDate}T00:00:00Z`)) /
        WEEK_MS,
    ),
  );
}

function NumberCell({
  value,
  emphasis = false,
}: {
  value: number;
  emphasis?: boolean;
}) {
  return (
    <span
      className={`text-right font-mono tabular-nums ${emphasis ? "font-semibold" : ""}`}
    >
      {formatNumber(value)}
    </span>
  );
}
