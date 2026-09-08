/**
 * Flattening, filtering and sorting for scan matches.
 *
 * The backend returns one `MatchOut` per instrument, each carrying every
 * qualifying setup candle inside the lookback window. The table shows one row
 * per *setup candle*, because every displayed value (fast count, band
 * direction, alpha, OHLC) belongs to a single candle — aggregating them across
 * setups would misrepresent the data.
 */

import type { LaneMix, LaneOut, MatchOut, SetupOut } from "./api/types";

export interface MatchRow {
  /** Stable React key: instrument key plus the setup's session date. */
  key: string;
  instrumentKey: string;
  symbol: string;
  latestDataDate: string | null;
  setup: SetupOut;
  /** 1-based position of this setup among the symbol's setups. */
  setupIndex: number;
  /** How many setups this symbol produced in the window. */
  setupCount: number;
}

export function toMatchRows(matches: readonly MatchOut[]): MatchRow[] {
  const rows: MatchRow[] = [];
  for (const match of matches) {
    const setups = match.setups.filter(
      (setup): setup is SetupOut => "outsideLanes" in setup,
    );
    setups.forEach((setup, index) => {
      rows.push({
        key: `${match.instrumentKey}::${setup.date}`,
        instrumentKey: match.instrumentKey,
        symbol: match.symbol,
        latestDataDate: match.latestDataDate,
        setup,
        setupIndex: index + 1,
        setupCount: setups.length,
      });
    });
  }
  return rows;
}

/** Lanes that sit outside their band, tolerating an empty `outsideLanes`. */
export function outsideLanesOf(setup: SetupOut): LaneOut[] {
  if (setup.outsideLanes.length > 0) return setup.outsideLanes;
  return setup.lanes.filter((lane) => lane.outside);
}

/** Every distinct setup date present in the rows, newest first. */
export function setupDatesOf(rows: readonly MatchRow[]): string[] {
  const dates = new Set(rows.map((row) => row.setup.date));
  return [...dates].sort((a, b) => b.localeCompare(a));
}

export type FastCountFilter = "ALL" | "2" | "3";
export type DirectionFilter = "ALL" | LaneMix;

export interface MatchFilters {
  /** Exact session date, or `ALL`. */
  setupDate: string;
  fastCount: FastCountFilter;
  direction: DirectionFilter;
  /** Rows with `alpha` strictly below this are hidden. Empty string disables. */
  minAlpha: string;
  /** Case-insensitive substring match on the symbol. */
  symbolQuery: string;
}

export const DEFAULT_MATCH_FILTERS: MatchFilters = {
  setupDate: "ALL",
  fastCount: "ALL",
  direction: "ALL",
  minAlpha: "",
  symbolQuery: "",
};

export function hasActiveFilters(filters: MatchFilters): boolean {
  return (
    filters.setupDate !== "ALL" ||
    filters.fastCount !== "ALL" ||
    filters.direction !== "ALL" ||
    filters.minAlpha.trim() !== "" ||
    filters.symbolQuery.trim() !== ""
  );
}

export function filterMatchRows(
  rows: readonly MatchRow[],
  filters: MatchFilters,
): MatchRow[] {
  const query = filters.symbolQuery.trim().toLowerCase();
  const parsedMinAlpha = Number.parseFloat(filters.minAlpha);
  const minAlpha = Number.isFinite(parsedMinAlpha) ? parsedMinAlpha : null;

  return rows.filter((row) => {
    if (filters.setupDate !== "ALL" && row.setup.date !== filters.setupDate) {
      return false;
    }
    if (
      filters.fastCount !== "ALL" &&
      row.setup.fastCount !== Number(filters.fastCount)
    ) {
      return false;
    }
    if (
      filters.direction !== "ALL" &&
      row.setup.laneMix !== filters.direction
    ) {
      return false;
    }
    if (minAlpha !== null && row.setup.alpha < minAlpha) {
      return false;
    }
    if (query && !row.symbol.toLowerCase().includes(query)) {
      return false;
    }
    return true;
  });
}

export type SortColumn =
  | "symbol"
  | "setupDate"
  | "fastCount"
  | "stockReturn"
  | "niftyReturn"
  | "alpha"
  | "latestDataDate";

export type SortDirection = "asc" | "desc";

export interface MatchSort {
  column: SortColumn;
  direction: SortDirection;
}

export const DEFAULT_MATCH_SORT: MatchSort = {
  column: "alpha",
  direction: "desc",
};

function compareStrings(a: string | null, b: string | null): number {
  if (a === b) return 0;
  if (a === null) return -1;
  if (b === null) return 1;
  return a.localeCompare(b);
}

function valueFor(row: MatchRow, column: SortColumn): string | number | null {
  switch (column) {
    case "symbol":
      return row.symbol;
    case "setupDate":
      return row.setup.date;
    case "fastCount":
      return row.setup.fastCount;
    case "stockReturn":
      return row.setup.stockReturn;
    case "niftyReturn":
      return row.setup.niftyReturn;
    case "alpha":
      return row.setup.alpha;
    case "latestDataDate":
      return row.latestDataDate;
  }
}

export function sortMatchRows(
  rows: readonly MatchRow[],
  sort: MatchSort,
): MatchRow[] {
  const multiplier = sort.direction === "asc" ? 1 : -1;

  return [...rows].sort((left, right) => {
    const a = valueFor(left, sort.column);
    const b = valueFor(right, sort.column);

    let result: number;
    if (typeof a === "number" && typeof b === "number") {
      result = a - b;
    } else {
      result = compareStrings(
        a === null ? null : String(a),
        b === null ? null : String(b),
      );
    }

    if (result !== 0) return result * multiplier;
    // Stable, predictable tiebreak so equal values never reshuffle.
    return (
      left.symbol.localeCompare(right.symbol) ||
      left.setup.date.localeCompare(right.setup.date)
    );
  });
}

export function prepareMatchRows(
  matches: readonly MatchOut[],
  filters: MatchFilters,
  sort: MatchSort,
): MatchRow[] {
  return sortMatchRows(filterMatchRows(toMatchRows(matches), filters), sort);
}
