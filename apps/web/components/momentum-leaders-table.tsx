"use client";

import { EnterpriseDataTable } from "@/components/enterprise-data-table";
import { Badge } from "@/components/ui/badge";
import type { MomentumLeaderSetupOut, ScanOut } from "@/lib/api/types";
import { formatNumber, formatSessionDate } from "@/lib/format";

const money = (value: number) => `₹${formatNumber(value, 2)}`;
const percent = (value: number) => `${formatNumber(value, 2)}%`;

export function MomentumLeadersTable({ scan }: { scan: ScanOut }) {
  const rows = scan.matches
    .flatMap((match) =>
      match.setups
        .filter(
          (setup): setup is MomentumLeaderSetupOut => "momentumScore" in setup,
        )
        .map((setup) => ({
          ...setup,
          symbol: match.symbol,
          instrumentKey: match.instrumentKey,
        })),
    )
    .sort((a, b) => a.rank - b.rank);

  return (
    <section className="space-y-4" aria-label="Momentum leaders">
      <p className="text-sm text-muted-foreground">
        Ranked research candidates for a 20–40 session holding window. Entry,
        stop and target are references from the latest completed close, not an
        order or a profit forecast.
      </p>
      <EnterpriseDataTable
        rows={rows}
        columns={[
          {
            id: "symbol",
            header: "Symbol",
            hideable: false,
            sortValue: (row) => row.symbol,
            searchValue: (row) => `${row.symbol} ${row.instrumentKey}`,
            cell: (row) => row.symbol,
          },
          {
            id: "verdict",
            header: "State",
            sortValue: (row) => row.verdict,
            cell: (row) => (
              <Badge
                variant={
                  row.verdict === "NEW_52_WEEK_HIGH" ? "default" : "secondary"
                }
              >
                {row.verdict === "NEW_52_WEEK_HIGH"
                  ? "New 52-week high"
                  : "Momentum rally"}
              </Badge>
            ),
          },
          {
            id: "date",
            header: "Signal date",
            sortValue: (row) => row.date,
            cell: (row) => formatSessionDate(row.date),
          },
          {
            id: "rank",
            header: "Rank",
            sortValue: (row) => row.rank,
            cell: (row) => row.rank,
          },
          {
            id: "return1mPct",
            header: "1M return",
            sortValue: (row) => row.return1mPct,
            cell: (row) => percent(row.return1mPct),
          },
          {
            id: "return3mPct",
            header: "3M return",
            sortValue: (row) => row.return3mPct,
            cell: (row) => percent(row.return3mPct),
          },
          {
            id: "return6mPct",
            header: "6M return",
            sortValue: (row) => row.return6mPct,
            cell: (row) => percent(row.return6mPct),
          },
          {
            id: "relativeStrength3mPct",
            header: "3M vs Nifty",
            sortValue: (row) => row.relativeStrength3mPct,
            cell: (row) => `${formatNumber(row.relativeStrength3mPct, 2)} pp`,
          },
          {
            id: "distanceFrom52WeekHighPct",
            header: "From 52W high",
            sortValue: (row) => row.distanceFrom52WeekHighPct,
            cell: (row) => percent(row.distanceFrom52WeekHighPct),
          },
          {
            id: "rsi14",
            header: "RSI 14",
            sortValue: (row) => row.rsi14,
            cell: (row) => formatNumber(row.rsi14, 1),
          },
          {
            id: "volumeRatio",
            header: "Volume ratio",
            sortValue: (row) => row.volumeRatio,
            cell: (row) => `${formatNumber(row.volumeRatio, 2)}×`,
          },
          {
            id: "entry",
            header: "Close reference",
            sortValue: (row) => row.entry,
            cell: (row) => money(row.entry),
          },
          {
            id: "stopLoss",
            header: "Structural stop",
            sortValue: (row) => row.stopLoss,
            cell: (row) =>
              `${money(row.stopLoss)} (${percent(row.riskPct)} risk)`,
          },
          {
            id: "referenceTarget",
            header: "2R reference",
            sortValue: (row) => row.referenceTarget,
            cell: (row) => money(row.referenceTarget),
          },
          {
            id: "holding",
            header: "Review window",
            sortValue: (row) => row.minimumHoldingSessions,
            cell: (row) =>
              `${row.minimumHoldingSessions}–${row.maximumHoldingSessions} sessions`,
          },
        ]}
        getRowId={(row) => `${row.instrumentKey}-${row.date}`}
        label="Ranked momentum leaders"
        searchPlaceholder="Find symbol"
        emptyTitle="No qualifying momentum leaders in this scan"
      />
    </section>
  );
}
