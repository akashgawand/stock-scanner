"use client";

import {
  EnterpriseDataTable,
  type EnterpriseColumn,
} from "@/components/enterprise-data-table";
import { useMemo } from "react";

import { SearchX } from "lucide-react";

import { EmptyState } from "@/components/empty-state";
import type { GoldenCrossSetupOut, ScanOut } from "@/lib/api/types";
import { downloadCsv, matchesCsvFilename, toCsv } from "@/lib/csv";
import { formatNumber, formatSessionDate, pluralize } from "@/lib/format";

function isGoldenCross(setup: object): setup is GoldenCrossSetupOut {
  return "fastEmaValue" in setup && "previousFastEmaValue" in setup;
}

export function GoldenCrossTable({ scan }: { scan: ScanOut }) {
  const { fastEma, slowEma } = scan.settings;
  const averageType = scan.settings.averageType ?? "EMA";
  const allRows = useMemo(
    () =>
      scan.matches.flatMap((match) =>
        match.setups.filter(isGoldenCross).map((setup) => ({
          ...setup,
          instrumentKey: match.instrumentKey,
          symbol: match.symbol,
          latestDataDate: match.latestDataDate,
        })),
      ),
    [scan.matches],
  );
  function exportRows(rows: readonly Row[]) {
    const data = [
      [
        "Symbol",
        "Instrument key",
        "Cross date",
        "Close",
        `${averageType} ${fastEma}`,
        `${averageType} ${slowEma}`,
        "Previous date",
        `Previous ${averageType} ${fastEma}`,
        `Previous ${averageType} ${slowEma}`,
        "Latest data date",
      ],
      ...rows.map((row) => [
        row.symbol,
        row.instrumentKey,
        row.date,
        row.close,
        row.fastEmaValue,
        row.slowEmaValue,
        row.previousDate,
        row.previousFastEmaValue,
        row.previousSlowEmaValue,
        row.latestDataDate,
      ]),
    ];
    downloadCsv(matchesCsvFilename(scan), toCsv(data));
  }
  if (allRows.length === 0) {
    return (
      <EmptyState
        icon={<SearchX className="size-8" />}
        title="No golden crosses found"
        description={`The scanner evaluated ${pluralize(scan.summary.scanned, "symbol")} and found no session where ${averageType} ${fastEma} crossed above ${averageType} ${slowEma} in the selected window.`}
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
      header: <>Cross date</>,
      label: ["Cross date"].join(" ").replace(/\s+/g, " ").trim(),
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
      id: "fastEmaValue",
      header: (
        <>
          {" "}
          {averageType} {fastEma}{" "}
        </>
      ),
      label: [averageType, fastEma].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.fastEmaValue,
      cell: (row: Row) => <NumberCell value={row.fastEmaValue} emphasis />,
    },
    {
      id: "slowEmaValue",
      header: (
        <>
          {" "}
          {averageType} {slowEma}{" "}
        </>
      ),
      label: [averageType, slowEma].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.slowEmaValue,
      cell: (row: Row) => <NumberCell value={row.slowEmaValue} />,
    },
    {
      id: "previousDate",
      header: <>Previous session</>,
      label: ["Previous session"].join(" ").replace(/\s+/g, " ").trim(),
      sortValue: (row: Row) => row.previousDate,
      cell: (row: Row) => <>{formatSessionDate(row.previousDate)}</>,
    },
    {
      id: "previousFastEmaValue",
      header: (
        <>
          Previous {averageType} {fastEma}{" "}
        </>
      ),
      label: ["Previous", averageType, fastEma]
        .join(" ")
        .replace(/\s+/g, " ")
        .trim(),
      sortValue: (row: Row) => row.previousFastEmaValue,
      cell: (row: Row) => <NumberCell value={row.previousFastEmaValue} />,
    },
    {
      id: "previousSlowEmaValue",
      header: (
        <>
          Previous {averageType} {slowEma}{" "}
        </>
      ),
      label: ["Previous", averageType, slowEma]
        .join(" ")
        .replace(/\s+/g, " ")
        .trim(),
      sortValue: (row: Row) => row.previousSlowEmaValue,
      cell: (row: Row) => <NumberCell value={row.previousSlowEmaValue} />,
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
  value: number;
  emphasis?: boolean;
}) {
  return (
    <span
      className={`text-right font-mono tabular-nums ${emphasis ? "font-semibold text-success" : ""}`}
    >
      {formatNumber(value)}
    </span>
  );
}
