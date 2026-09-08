"use client";
import {
  EnterpriseDataTable,
  type EnterpriseColumn,
} from "@/components/enterprise-data-table";
import { useDeferredValue, useMemo, useState } from "react";

import { ChevronRight, SearchX } from "lucide-react";

import { AlphaValue } from "@/components/alpha-value";
import { EmptyState } from "@/components/empty-state";
import { LaneBadge } from "@/components/lane-badge";
import { MatchRowDetails } from "@/components/match-row-details";
import { SideDrawer } from "@/components/side-drawer";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import type { ScanOut } from "@/lib/api/types";
import { buildMatchesCsv, downloadCsv, matchesCsvFilename } from "@/lib/csv";
import {
  formatSessionDate,
  formatSignedPercent,
  pluralize,
} from "@/lib/format";
import {
  DEFAULT_MATCH_FILTERS,
  DEFAULT_MATCH_SORT,
  hasActiveFilters,
  outsideLanesOf,
  prepareMatchRows,
  setupDatesOf,
  toMatchRows,
  type MatchFilters,
  type MatchRow,
} from "@/lib/matches";

export interface MatchesTableProps {
  scan: ScanOut;
}

/**
 * Sortable, filterable table of scan matches — matches only, one row per
 * qualifying setup candle. Every row expands to the raw EMA, band and OHLC
 * values that produced it.
 */
export function MatchesTable({ scan }: MatchesTableProps) {
  const [filters, setFilters] = useState<MatchFilters>(DEFAULT_MATCH_FILTERS);
  const [selectedMatch, setSelectedMatch] = useState<MatchRow | null>(null);
  const allRows = useMemo(() => toMatchRows(scan.matches), [scan.matches]);
  const deferredFilters = useDeferredValue(filters);
  const rows = useMemo(
    () => prepareMatchRows(scan.matches, deferredFilters, DEFAULT_MATCH_SORT),
    [scan.matches, deferredFilters],
  );
  const availableDates = useMemo(() => setupDatesOf(allRows), [allRows]);
  const comparisonBars = scan.settings.comparisonBars;
  const filtersActive = hasActiveFilters(filters);
  const columns: EnterpriseColumn<MatchRow>[] = [
    {
      id: "inspect",
      header: (
        <>
          <span className="sr-only">Inspect row</span>
        </>
      ),
      label: "Inspect",
      cell: (row: MatchRow) => {
        return (
          <>
            <Button
              variant="ghost"
              size="icon"
              onClick={() => setSelectedMatch(row)}
            >
              <ChevronRight aria-hidden="true" />
              <span className="sr-only">
                Inspect raw EMA and band values for {row.symbol} on{" "}
                {formatSessionDate(row.setup.date)}
              </span>
            </Button>
          </>
        );
      },
    },
    {
      id: "symbol",
      header: "Symbol",
      label: "Symbol",
      sortValue: (row: MatchRow) => row.symbol,
      hideable: false,
      searchValue: (row: MatchRow) => row.symbol + " " + row.instrumentKey,
      cell: (row: MatchRow) => {
        return (
          <>
            {row.symbol}
            {row.setupCount > 1 ? (
              <span className="block text-xs font-normal text-muted-foreground">
                setup {row.setupIndex} of {row.setupCount}
              </span>
            ) : null}
          </>
        );
      },
    },
    {
      id: "setupDate",
      header: "Setup date",
      label: "Setup date",
      sortValue: (row: MatchRow) => row.setup.date,
      cell: (row: MatchRow) => {
        return <>{formatSessionDate(row.setup.date)}</>;
      },
    },
    {
      id: "bearish",
      header: <>Bearish confirmation</>,
      label: "Bearish confirmation",
      sortValue: (row: MatchRow) => row.setup.bearish,
      cell: (row: MatchRow) => {
        return (
          <>
            {row.setup.bearish ? (
              <Badge variant="secondary">Bearish ✓</Badge>
            ) : (
              <Badge variant="outline">Not bearish ✗</Badge>
            )}
          </>
        );
      },
    },
    {
      id: "fastCount",
      header: "Fast count",
      label: "Fast count",
      sortValue: (row: MatchRow) => row.setup.fastCount,
      cell: (row: MatchRow) => {
        return <>{row.setup.fastCount}/3</>;
      },
    },
    {
      id: "outsideLanes",
      header: <>Outside lanes</>,
      label: "Outside lanes",
      sortValue: (row: MatchRow) =>
        outsideLanesOf(row.setup)
          .map((l) => `EMA ${l.ema}`)
          .join(", "),
      cell: (row: MatchRow) => {
        const outside = outsideLanesOf(row.setup);
        return (
          <>
            {outside.length === 0
              ? "—"
              : outside.map((lane) => `EMA ${lane.ema}`).join(", ")}
          </>
        );
      },
    },
    {
      id: "direction",
      header: <>Band direction per lane</>,
      label: "Band direction per lane",
      sortValue: (row: MatchRow) => row.setup.laneMix,
      cell: (row: MatchRow) => {
        const outside = outsideLanesOf(row.setup);
        return (
          <>
            <div className="flex flex-wrap items-center gap-1">
              {outside.map((lane) => (
                <LaneBadge
                  key={lane.ema}
                  ema={lane.ema}
                  direction={lane.direction}
                />
              ))}
              <LaneBadge direction={row.setup.laneMix} />
            </div>
          </>
        );
      },
    },
    {
      id: "stockReturn",
      header: `Stock ${comparisonBars}-bar return (%)`,
      label: `Stock ${comparisonBars}-bar return (%)`,
      sortValue: (row: MatchRow) => row.setup.stockReturn,
      cell: (row: MatchRow) => {
        return <>{formatSignedPercent(row.setup.stockReturn)}</>;
      },
    },
    {
      id: "niftyReturn",
      header: `Nifty ${comparisonBars}-bar return (%)`,
      label: `Nifty ${comparisonBars}-bar return (%)`,
      sortValue: (row: MatchRow) => row.setup.niftyReturn,
      cell: (row: MatchRow) => {
        return <>{formatSignedPercent(row.setup.niftyReturn)}</>;
      },
    },
    {
      id: "alpha",
      header: "Alpha (%)",
      label: "Alpha (%)",
      sortValue: (row: MatchRow) => row.setup.alpha,
      cell: (row: MatchRow) => {
        return (
          <>
            <AlphaValue value={row.setup.alpha} />
          </>
        );
      },
    },
    {
      id: "latestDataDate",
      header: "Latest data date",
      label: "Latest data date",
      sortValue: (row: MatchRow) => row.latestDataDate,
      cell: (row: MatchRow) => {
        return <>{formatSessionDate(row.latestDataDate)}</>;
      },
    },
  ];
  if (allRows.length === 0) {
    return (
      <EmptyState
        icon={<SearchX className="size-8" />}
        title="No matches in this scan"
        description={`The scanner evaluated ${pluralize(
          scan.summary.scanned,
          "symbol",
        )} and none met every rule in the ${
          scan.settings.lookbackSessions
        }-session window. That is a normal outcome — the setup is rare. Open Diagnostics to see why each symbol was excluded.`}
      />
    );
  }
  return (
    <section className="space-y-4" aria-label="Scan matches">
      <MatchFilterControls
        filters={filters}
        onChange={setFilters}
        availableDates={availableDates}
        comparisonBars={comparisonBars}
      />
      {filtersActive && (
        <Button
          variant="ghost"
          onClick={() => setFilters(DEFAULT_MATCH_FILTERS)}
        >
          Clear filters
        </Button>
      )}
      <EnterpriseDataTable
        rows={rows}
        columns={columns}
        getRowId={(row) => row.key}
        label="Scan matches"
        searchPlaceholder="Search match columns"
        itemLabel="matches"
        initialSort={{ columnId: "alpha", direction: "desc" }}
        onExport={(prepared) =>
          downloadCsv(
            matchesCsvFilename(scan),
            buildMatchesCsv(prepared, comparisonBars),
          )
        }
        emptyTitle="No matches fit these filters"
        emptyDescription="Widen the filters or clear them to see all matches from this scan."
      />
      <SideDrawer
        open={selectedMatch !== null}
        onOpenChange={(open) => {
          if (!open) setSelectedMatch(null);
        }}
        title={
          selectedMatch
            ? `${selectedMatch.symbol} setup evidence`
            : "Setup evidence"
        }
        description={
          selectedMatch
            ? `${formatSessionDate(selectedMatch.setup.date)} qualifying candle and indicator values.`
            : undefined
        }
        className="max-w-3xl"
      >
        {selectedMatch ? (
          <MatchRowDetails
            setup={selectedMatch.setup}
            symbol={selectedMatch.symbol}
            comparisonBars={comparisonBars}
          />
        ) : null}
      </SideDrawer>
    </section>
  );
}

function MatchFilterControls({
  filters,
  onChange,
  availableDates,
  comparisonBars,
}: {
  filters: MatchFilters;
  onChange: (next: MatchFilters) => void;
  availableDates: string[];
  comparisonBars: number;
}) {
  function update<K extends keyof MatchFilters>(
    key: K,
    value: MatchFilters[K],
  ) {
    onChange({ ...filters, [key]: value });
  }

  return (
    <div className="grid w-full gap-3 sm:grid-cols-2 lg:w-auto lg:grid-cols-5">
      <div className="space-y-1.5">
        <Label htmlFor="filter-symbol">Symbol</Label>
        <Input
          id="filter-symbol"
          type="search"
          placeholder="e.g. RELIANCE"
          value={filters.symbolQuery}
          onChange={(event) => update("symbolQuery", event.target.value)}
        />
      </div>

      <div className="space-y-1.5">
        <Label htmlFor="filter-setup-date">Setup date</Label>
        <Select
          id="filter-setup-date"
          value={filters.setupDate}
          onChange={(event) => update("setupDate", event.target.value)}
        >
          <option value="ALL">All sessions</option>
          {availableDates.map((date) => (
            <option key={date} value={date}>
              {formatSessionDate(date)}
            </option>
          ))}
        </Select>
      </div>

      <div className="space-y-1.5">
        <Label htmlFor="filter-fast-count">Fast lanes outside</Label>
        <Select
          id="filter-fast-count"
          value={filters.fastCount}
          onChange={(event) =>
            update("fastCount", event.target.value as MatchFilters["fastCount"])
          }
        >
          <option value="ALL">2/3 and 3/3</option>
          <option value="2">2/3 only</option>
          <option value="3">3/3 only</option>
        </Select>
      </div>

      <div className="space-y-1.5">
        <Label htmlFor="filter-direction">Band direction</Label>
        <Select
          id="filter-direction"
          value={filters.direction}
          onChange={(event) =>
            update("direction", event.target.value as MatchFilters["direction"])
          }
        >
          <option value="ALL">Any direction</option>
          <option value="UPPER">UPPER ↑ only</option>
          <option value="LOWER">LOWER ↓ only</option>
          <option value="MIXED">MIXED ↕ only</option>
        </Select>
      </div>

      <div className="space-y-1.5">
        <Label htmlFor="filter-min-alpha">Minimum alpha (%)</Label>
        <Input
          id="filter-min-alpha"
          type="number"
          inputMode="decimal"
          step="0.1"
          placeholder="0.0"
          value={filters.minAlpha}
          onChange={(event) => update("minAlpha", event.target.value)}
          aria-describedby="filter-min-alpha-hint"
        />
        <p id="filter-min-alpha-hint" className="text-xs text-muted-foreground">
          Alpha in percentage points, e.g. 5 = 5%. It is the {comparisonBars}
          -bar stock return minus the Nifty 50 return.
        </p>
      </div>
    </div>
  );
}
