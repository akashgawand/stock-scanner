"use client";

import { useState } from "react";

import { EnterpriseDataTable } from "@/components/enterprise-data-table";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { FundamentalGrowthSetupOut, ScanOut } from "@/lib/api/types";
import { formatNumber, formatSessionDate } from "@/lib/format";

const number = (value: string) =>
  value.trim() === "" ? Number.NaN : Number(value);
const ratio = (value: number) => formatNumber(value, 2);
const percent = (value: number) => `${formatNumber(value, 2)}%`;

export function FundamentalGrowthTable({ scan }: { scan: ScanOut }) {
  const [minimumScore, setMinimumScore] = useState("60");
  const [minimumRevenue, setMinimumRevenue] = useState("0");
  const [minimumProfit, setMinimumProfit] = useState("0");
  const [minimumRoce, setMinimumRoce] = useState("");
  const [maximumPe, setMaximumPe] = useState("");
  const rows = scan.matches
    .flatMap((match) =>
      match.setups
        .filter(
          (setup): setup is FundamentalGrowthSetupOut =>
            "reportingPeriod" in setup && "watchouts" in setup,
        )
        .map((setup) => ({
          ...setup,
          symbol: match.symbol,
          instrumentKey: match.instrumentKey,
        })),
    )
    .sort((a, b) => b.score - a.score || b.rocePct - a.rocePct);

  return (
    <section className="space-y-4" aria-label="Fundamental growth ranking">
      <div className="data-surface flex flex-wrap items-start justify-between gap-4 p-4">
        <div>
          <div className="flex items-center gap-2">
            <Badge variant="outline">Fundamentals only</Badge>
            <Badge variant="secondary">Current snapshot</Badge>
          </div>
          <p className="mt-2 max-w-3xl text-sm text-muted-foreground">
            Ranked only from reported growth, profitability and sector-relative
            valuation. Price, momentum, volume and chart patterns do not affect
            this score.
          </p>
        </div>
        <p className="max-w-sm text-xs leading-5 text-muted-foreground">
          A high rank means stronger current evidence, not guaranteed future
          returns. Verify new filings, debt, cash flow and management context
          before making an investment decision.
        </p>
      </div>

      <EnterpriseDataTable
        rows={rows}
        columns={[
          {
            id: "symbol",
            header: "Company",
            hideable: false,
            sortValue: (row) => row.symbol,
            searchValue: (row) => row.symbol,
            cell: (row) => (
              <div>
                <p className="font-semibold">{row.symbol}</p>
                <p className="text-xs text-muted-foreground">
                  Rank #{rows.indexOf(row) + 1}
                </p>
              </div>
            ),
          },
          {
            id: "score",
            header: "Fundamental score",
            hideable: false,
            sortValue: (row) => row.score,
            cell: (row) => (
              <Badge>
                {row.score}/100 · {row.grade}
              </Badge>
            ),
          },
          {
            id: "growth",
            header: "Growth",
            sortValue: (row) => row.revenueGrowthPct + row.profitGrowthPct,
            cell: (row) => (
              <div className="text-xs leading-5">
                <p>Revenue {percent(row.revenueGrowthPct)}</p>
                <p>Net profit {percent(row.profitGrowthPct)}</p>
                <p>{row.reportingPeriod}</p>
              </div>
            ),
          },
          {
            id: "quality",
            header: "Returns vs sector",
            sortValue: (row) => row.rocePct,
            cell: (row) => (
              <div className="text-xs leading-5">
                <p>
                  ROE {ratio(row.roePct)} / {ratio(row.sectorRoePct)}
                </p>
                <p>
                  ROCE {ratio(row.rocePct)} / {ratio(row.sectorRocePct)}
                </p>
                <p>
                  ROA {ratio(row.roaPct)} / {ratio(row.sectorRoaPct)}
                </p>
              </div>
            ),
          },
          {
            id: "valuation",
            header: "Valuation vs sector",
            sortValue: (row) => row.peRatio,
            cell: (row) => (
              <div className="text-xs leading-5">
                <p>
                  P/E {ratio(row.peRatio)} / {ratio(row.sectorPeRatio)}
                </p>
                <p>
                  P/B {ratio(row.pbRatio)} / {ratio(row.sectorPbRatio)}
                </p>
                <p>
                  EV/EBITDA {ratio(row.evEbitda)} / {ratio(row.sectorEvEbitda)}
                </p>
              </div>
            ),
          },
          {
            id: "breakdown",
            header: "Score breakdown",
            sortValue: (row) => row.score,
            cell: (row) => (
              <p className="text-xs leading-5">
                Growth {row.scoreBreakdown.growth}/40 · Quality{" "}
                {row.scoreBreakdown.quality}/35 · Valuation{" "}
                {row.scoreBreakdown.valuation}/25
              </p>
            ),
          },
          {
            id: "expectation",
            header: "What to expect",
            cellClassName: "min-w-72",
            cell: (row) => (
              <div className="text-xs leading-5">
                <p>{row.expectation}</p>
                {row.watchouts.map((watchout) => (
                  <p key={watchout} className="text-muted-foreground">
                    {watchout}
                  </p>
                ))}
              </div>
            ),
          },
          {
            id: "date",
            header: "Snapshot date",
            sortValue: (row) => row.date,
            cell: (row) => formatSessionDate(row.date),
          },
        ]}
        getRowId={(row) => `${row.instrumentKey}-${row.date}`}
        label="Ranked fundamental growth companies"
        searchPlaceholder="Find a company"
        initialSort={{ columnId: "score", direction: "desc" }}
        filterRow={(row) =>
          row.score >= (number(minimumScore) || 0) &&
          row.revenueGrowthPct >= (number(minimumRevenue) || 0) &&
          row.profitGrowthPct >= (number(minimumProfit) || 0) &&
          (Number.isNaN(number(minimumRoce)) ||
            row.rocePct >= number(minimumRoce)) &&
          (Number.isNaN(number(maximumPe)) || row.peRatio <= number(maximumPe))
        }
        filters={
          <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-5">
            <Filter
              label="Min score"
              value={minimumScore}
              onChange={setMinimumScore}
            />
            <Filter
              label="Min revenue growth %"
              value={minimumRevenue}
              onChange={setMinimumRevenue}
            />
            <Filter
              label="Min profit growth %"
              value={minimumProfit}
              onChange={setMinimumProfit}
            />
            <Filter
              label="Min ROCE %"
              value={minimumRoce}
              onChange={setMinimumRoce}
            />
            <Filter label="Max P/E" value={maximumPe} onChange={setMaximumPe} />
          </div>
        }
        emptyTitle="No company meets these fundamental filters"
        emptyDescription="Relax a filter or inspect exclusions for unavailable and failed fundamentals."
      />
    </section>
  );
}

function Filter({
  label,
  value,
  onChange,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <Label className="space-y-1 text-xs">
      {label}
      <Input
        aria-label={label}
        className="h-8"
        type="number"
        step="any"
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
    </Label>
  );
}
