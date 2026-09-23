"use client";

import { EnterpriseDataTable } from "@/components/enterprise-data-table";
import type { GapUpMomentumSetupOut, ScanOut } from "@/lib/api/types";
import { formatNumber, formatSessionDate } from "@/lib/format";

const money = (value: number) => `₹${formatNumber(value, 2)}`;
const percent = (value: number) => `${formatNumber(value, 2)}%`;

export function GapUpMomentumTable({ scan }: { scan: ScanOut }) {
  const rows = scan.matches
    .flatMap((match) =>
      match.setups
        .filter(
          (setup): setup is GapUpMomentumSetupOut => "openingGapPct" in setup,
        )
        .map((setup) => ({
          ...setup,
          symbol: match.symbol,
          instrumentKey: match.instrumentKey,
        })),
    )
    .sort((a, b) => a.rank - b.rank);

  return (
    <section className="space-y-4" aria-label="Gap-up momentum candidates">
      <p className="text-sm text-muted-foreground">
        Stocks whose latest completed session opened above the previous close,
        ranked by opening gap percentage.
      </p>
      <EnterpriseDataTable
        rows={rows}
        columns={[
          {
            id: "rank",
            header: "Rank",
            hideable: false,
            sortValue: (row) => row.rank,
            cell: (row) => `#${row.rank}`,
          },
          {
            id: "symbol",
            header: "Symbol",
            hideable: false,
            sortValue: (row) => row.symbol,
            searchValue: (row) => `${row.symbol} ${row.instrumentKey}`,
            cell: (row) => row.symbol,
          },
          {
            id: "date",
            header: "Gap date",
            sortValue: (row) => row.date,
            cell: (row) => formatSessionDate(row.date),
          },
          {
            id: "priorClose",
            header: "Previous close",
            sortValue: (row) => row.priorClose,
            cell: (row) => money(row.priorClose),
          },
          {
            id: "open",
            header: "Open",
            sortValue: (row) => row.open,
            cell: (row) => money(row.open),
          },
          {
            id: "openingGapPct",
            header: "Opening gap",
            sortValue: (row) => row.openingGapPct,
            cell: (row) => percent(row.openingGapPct),
          },
        ]}
        getRowId={(row) => `${row.instrumentKey}-${row.date}`}
        label="Gap-up open stocks"
        searchPlaceholder="Find symbol"
        emptyTitle="No stock opened above its previous close"
      />
    </section>
  );
}
