"use client";

import { useMemo } from "react";
import { SearchX } from "lucide-react";

import {
  EnterpriseDataTable,
  type EnterpriseColumn,
} from "@/components/enterprise-data-table";
import { EmptyState } from "@/components/empty-state";
import type { EmaClusterCrossSetupOut, ScanOut } from "@/lib/api/types";
import { downloadCsv, matchesCsvFilename, toCsv } from "@/lib/csv";
import { formatNumber, formatSessionDate, pluralize } from "@/lib/format";

function isClusterCross(setup: object): setup is EmaClusterCrossSetupOut {
  return "ema20CrossDate" in setup && "ema50CrossDate" in setup;
}

export function EmaClusterCrossTable({ scan }: { scan: ScanOut }) {
  const rows = useMemo(
    () =>
      scan.matches.flatMap((match) =>
        match.setups.filter(isClusterCross).map((setup) => ({
          ...setup,
          instrumentKey: match.instrumentKey,
          symbol: match.symbol,
        })),
      ),
    [scan.matches],
  );
  type Row = (typeof rows)[number];

  function exportRows(exported: readonly Row[]) {
    downloadCsv(
      matchesCsvFilename(scan),
      toCsv([
        [
          "Symbol",
          "EMA 20 cross date",
          "EMA 50 cross date",
          "Cross gap sessions",
          "Signal age sessions",
          "Close",
          "Next resistance",
          "Distance to resistance %",
          "EMA 20 cross volume change %",
          "EMA 50 cross volume change %",
        ],
        ...exported.map((row) => [
          row.symbol,
          row.ema20CrossDate,
          row.ema50CrossDate,
          row.crossGapSessions,
          row.signalAgeSessions,
          row.close,
          row.nextResistance,
          row.distanceToResistancePct,
          row.ema20VolumeChangePct,
          row.ema50VolumeChangePct,
        ]),
      ]),
    );
  }

  if (rows.length === 0) {
    return (
      <EmptyState
        icon={<SearchX className="size-8" />}
        title="No paired EMA crosses found"
        description={`The scanner evaluated ${pluralize(scan.summary.scanned, "symbol")} and found no EMA 20 and EMA 50 crosses above EMA 200 within seven sessions during the latest ten-session window.`}
      />
    );
  }

  const columns: EnterpriseColumn<Row>[] = [
    {
      id: "symbol",
      header: <>Symbol</>,
      label: "Symbol",
      hideable: false,
      sortValue: (row) => row.symbol,
      searchValue: (row) => `${row.symbol} ${row.instrumentKey}`,
      cell: (row) => (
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
      header: <>Pair completed</>,
      label: "Pair completed",
      sortValue: (row) => row.date,
      cell: (row) => (
        <>
          <span className="block font-medium">
            {formatSessionDate(row.date)}
          </span>
          <span className="block text-xs text-muted-foreground">
            {row.signalAgeSessions === 0
              ? "Latest session"
              : `${row.signalAgeSessions} sessions ago`}
          </span>
        </>
      ),
    },
    {
      id: "crosses",
      header: <>Cross dates</>,
      label: "Cross dates",
      sortValue: (row) => row.crossGapSessions,
      cell: (row) => (
        <>
          <span className="block">
            20: {formatSessionDate(row.ema20CrossDate)}
          </span>
          <span className="block text-xs text-muted-foreground">
            50: {formatSessionDate(row.ema50CrossDate)} · {row.crossGapSessions}
            -session gap
          </span>
        </>
      ),
    },
    {
      id: "close",
      header: <>Close</>,
      label: "Close",
      sortValue: (row) => row.close,
      cell: (row) => <NumberCell value={row.close} />,
    },
    {
      id: "resistance",
      header: <>Next resistance</>,
      label: "Next resistance",
      sortValue: (row) =>
        row.distanceToResistancePct ?? Number.POSITIVE_INFINITY,
      cell: (row) =>
        row.nextResistance === null ? (
          <span className="text-success">No overhead high</span>
        ) : (
          <>
            <span className="block font-mono tabular-nums">
              {formatNumber(row.nextResistance)}
            </span>
            <span className="block text-xs text-muted-foreground">
              {formatNumber(row.distanceToResistancePct ?? 0)}% away
            </span>
          </>
        ),
    },
    {
      id: "ema20Volume",
      header: <>EMA 20 cross volume</>,
      label: "EMA 20 cross volume",
      sortValue: (row) => row.ema20VolumeChangePct ?? Number.NEGATIVE_INFINITY,
      cell: (row) => (
        <VolumeCell
          value={row.ema20VolumeChangePct}
          risen={row.ema20VolumeRisen}
        />
      ),
    },
    {
      id: "ema50Volume",
      header: <>EMA 50 cross volume</>,
      label: "EMA 50 cross volume",
      sortValue: (row) => row.ema50VolumeChangePct ?? Number.NEGATIVE_INFINITY,
      cell: (row) => (
        <VolumeCell
          value={row.ema50VolumeChangePct}
          risen={row.ema50VolumeRisen}
        />
      ),
    },
  ];

  return (
    <EnterpriseDataTable
      rows={rows}
      columns={columns}
      getRowId={(row) => `${row.instrumentKey}-${row.date}`}
      label="EMA 20/50 cluster cross matches"
      searchPlaceholder="Find symbol"
      onExport={exportRows}
      itemLabel="signals"
      emptyTitle="No symbols match this search"
      emptyDescription="Clear the filters to see every signal in this run."
    />
  );
}

function NumberCell({ value }: { value: number }) {
  return <span className="font-mono tabular-nums">{formatNumber(value)}</span>;
}

function VolumeCell({
  value,
  risen,
}: {
  value: number | null;
  risen: boolean | null;
}) {
  if (value === null || risen === null) {
    return <span className="text-muted-foreground">Unavailable</span>;
  }
  return (
    <>
      <span
        className={`block font-mono font-semibold tabular-nums ${risen ? "text-success" : "text-destructive"}`}
      >
        {value > 0 ? "+" : ""}
        {formatNumber(value)}%
      </span>
      <span className="block text-xs text-muted-foreground">
        {risen ? "Increased" : "Not increased"} vs prior 20-session average
      </span>
    </>
  );
}
