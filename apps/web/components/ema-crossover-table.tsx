"use client";

import {
  EnterpriseDataTable,
  type EnterpriseColumn,
} from "@/components/enterprise-data-table";
import { useMemo } from "react";

import { SearchX } from "lucide-react";

import { EmptyState } from "@/components/empty-state";
import type { EmaCrossoverSetupOut, ScanOut } from "@/lib/api/types";
import { downloadCsv, matchesCsvFilename, toCsv } from "@/lib/csv";
import { formatNumber, formatSessionDate, pluralize } from "@/lib/format";

// `GoldenCrossSetupOut` carries `fastEmaValue`; this one carries `fastValue`,
// so the two setup shapes cannot be confused for each other.
function isEmaCrossover(setup: object): setup is EmaCrossoverSetupOut {
  return "fastValue" in setup && "separationPct" in setup;
}

export function EmaCrossoverTable({ scan }: { scan: ScanOut }) {
  const direction = scan.settings.crossDirection ?? "above";
  const barLabel = scan.timeframe === "week" ? "week" : "session";
  const allRows = useMemo(
    () =>
      scan.matches.flatMap((match) =>
        match.setups.filter(isEmaCrossover).map((setup) => ({
          ...setup,
          instrumentKey: match.instrumentKey,
          symbol: match.symbol,
          latestDataDate: match.latestDataDate,
        })),
      ),
    [scan.matches],
  );
  const fast = allRows[0]?.fastLength ?? scan.settings.fastEma;
  const slow = allRows[0]?.slowLength ?? scan.settings.slowEma;
  function exportRows(rows: readonly Row[]) {
    const data = [
      [
        "Symbol",
        "Instrument key",
        "Cross date",
        "Direction",
        "Close",
        `EMA ${fast}`,
        `EMA ${slow}`,
        "Separation %",
        `Previous ${barLabel}`,
        `Previous EMA ${fast}`,
        `Previous EMA ${slow}`,
        "Latest data date",
      ],
      ...rows.map((row) => [
        row.symbol,
        row.instrumentKey,
        row.date,
        row.direction,
        row.close,
        row.fastValue,
        row.slowValue,
        row.separationPct,
        row.previousDate,
        row.previousFastValue,
        row.previousSlowValue,
        row.latestDataDate,
      ]),
    ];
    downloadCsv(matchesCsvFilename(scan), toCsv(data));
  }
  if (allRows.length === 0) {
    return (
      <EmptyState
        icon={<SearchX className="size-8" />}
        title="No crossovers found"
        description={`The scanner evaluated ${pluralize(scan.summary.scanned, "symbol")} and found no ${barLabel} where EMA ${fast} crossed ${direction} EMA ${slow} in the selected window.`}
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
      header: <>Cross {barLabel === "week" ? "week" : "date"} </>,
      label: ["Cross", barLabel === "week" ? "week" : "date"]
        .join(" ")
        .replace(/\s+/g, " ")
        .trim(),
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
      id: "fastValue",
      header: <>EMA {fast}</>,
      label: ["EMA", fast].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.fastValue,
      cell: (row: Row) => <NumberCell value={row.fastValue} emphasis />,
    },
    {
      id: "slowValue",
      header: <>EMA {slow}</>,
      label: ["EMA", slow].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.slowValue,
      cell: (row: Row) => <NumberCell value={row.slowValue} />,
    },
    {
      id: "separationPct",
      header: <>Separation</>,
      label: ["Separation"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.separationPct,
      cell: (row: Row) => (
        <NumberCell
          value={row.separationPct}
          suffix="%"
          tone={row.direction === "above" ? "up" : "down"}
        />
      ),
    },
    {
      id: "previousDate",
      header: <>Previous {barLabel === "week" ? "week" : "session"} </>,
      label: ["Previous", barLabel === "week" ? "week" : "session"]
        .join(" ")
        .replace(/\s+/g, " ")
        .trim(),
      sortValue: (row: Row) => row.previousDate,
      cell: (row: Row) => <>{formatSessionDate(row.previousDate)}</>,
    },
    {
      id: "previousFastValue",
      header: <>Previous EMA {fast} </>,
      label: ["Previous EMA", fast].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.previousFastValue,
      cell: (row: Row) => <NumberCell value={row.previousFastValue} />,
    },
    {
      id: "previousSlowValue",
      header: <>Previous EMA {slow} </>,
      label: ["Previous EMA", slow].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.previousSlowValue,
      cell: (row: Row) => <NumberCell value={row.previousSlowValue} />,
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
  suffix = "",
  tone,
}: {
  value: number;
  emphasis?: boolean;
  suffix?: string;
  tone?: "up" | "down";
}) {
  const toneClass =
    tone === "up"
      ? "font-semibold text-success"
      : tone === "down"
        ? "font-semibold text-destructive"
        : emphasis
          ? "font-semibold text-success"
          : "";
  return (
    <span className={`text-right font-mono tabular-nums ${toneClass}`}>
      {formatNumber(value)}
      {suffix}
    </span>
  );
}
