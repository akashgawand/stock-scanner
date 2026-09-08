import { describe, expect, it } from "vitest";

import {
  DEFAULT_MATCH_FILTERS,
  filterMatchRows,
  hasActiveFilters,
  outsideLanesOf,
  prepareMatchRows,
  setupDatesOf,
  sortMatchRows,
  toMatchRows,
} from "@/lib/matches";
import {
  makeLane,
  makeMatch,
  makeMultiMatchScan,
  makeSetup,
} from "@/test/fixtures";

const scan = makeMultiMatchScan();
const rows = toMatchRows(scan.matches);

describe("toMatchRows", () => {
  it("produces one row per setup candle", () => {
    const multi = [
      makeMatch({
        setups: [
          makeSetup({ date: "2026-08-13" }),
          makeSetup({ date: "2026-08-12" }),
        ],
      }),
    ];

    const result = toMatchRows(multi);
    expect(result).toHaveLength(2);
    expect(result[0]?.setupIndex).toBe(1);
    expect(result[0]?.setupCount).toBe(2);
    expect(result[1]?.setupIndex).toBe(2);
  });

  it("keys each row by instrument key and session date", () => {
    expect(rows[0]?.key).toBe("NSE_EQ|INE002A01018::2026-08-12");
  });
});

describe("outsideLanesOf", () => {
  it("uses outsideLanes when the backend supplies it", () => {
    expect(outsideLanesOf(makeSetup())).toHaveLength(2);
  });

  it("falls back to filtering lanes when outsideLanes is empty", () => {
    const setup = makeSetup({
      outsideLanes: [],
      lanes: [
        makeLane({ ema: 10, outside: true }),
        makeLane({ ema: 20, outside: false, direction: null }),
      ],
    });
    expect(outsideLanesOf(setup)).toHaveLength(1);
  });
});

describe("setupDatesOf", () => {
  it("lists distinct dates newest first", () => {
    expect(setupDatesOf(rows)).toEqual([
      "2026-08-13",
      "2026-08-12",
      "2026-08-11",
    ]);
  });
});

describe("filterMatchRows", () => {
  it("returns everything by default", () => {
    expect(filterMatchRows(rows, DEFAULT_MATCH_FILTERS)).toHaveLength(3);
  });

  it("filters by setup date", () => {
    const result = filterMatchRows(rows, {
      ...DEFAULT_MATCH_FILTERS,
      setupDate: "2026-08-13",
    });
    expect(result.map((row) => row.symbol)).toEqual(["TCS"]);
  });

  it("filters by fast count", () => {
    expect(
      filterMatchRows(rows, { ...DEFAULT_MATCH_FILTERS, fastCount: "2" }).map(
        (row) => row.symbol,
      ),
    ).toEqual(["RELIANCE"]);

    expect(
      filterMatchRows(rows, { ...DEFAULT_MATCH_FILTERS, fastCount: "3" }),
    ).toHaveLength(2);
  });

  it("filters by band direction, including MIXED", () => {
    expect(
      filterMatchRows(rows, {
        ...DEFAULT_MATCH_FILTERS,
        direction: "MIXED",
      }).map((row) => row.symbol),
    ).toEqual(["TCS"]);

    expect(
      filterMatchRows(rows, {
        ...DEFAULT_MATCH_FILTERS,
        direction: "LOWER",
      }).map((row) => row.symbol),
    ).toEqual(["INFY"]);
  });

  it("filters by minimum alpha, compared in percentage points", () => {
    // Alphas are 7.20 (RELIANCE), 2.12 (TCS) and 34.01 (INFY).
    const result = filterMatchRows(rows, {
      ...DEFAULT_MATCH_FILTERS,
      minAlpha: "5",
    });
    expect(result.map((row) => row.symbol).sort()).toEqual([
      "INFY",
      "RELIANCE",
    ]);
  });

  it("ignores a non-numeric minimum alpha rather than hiding everything", () => {
    expect(
      filterMatchRows(rows, { ...DEFAULT_MATCH_FILTERS, minAlpha: "abc" }),
    ).toHaveLength(3);
  });

  it("filters by symbol substring, case-insensitively", () => {
    expect(
      filterMatchRows(rows, {
        ...DEFAULT_MATCH_FILTERS,
        symbolQuery: "inf",
      }).map((row) => row.symbol),
    ).toEqual(["INFY"]);
  });

  it("combines filters", () => {
    expect(
      filterMatchRows(rows, {
        ...DEFAULT_MATCH_FILTERS,
        fastCount: "3",
        direction: "LOWER",
      }).map((row) => row.symbol),
    ).toEqual(["INFY"]);
  });
});

describe("hasActiveFilters", () => {
  it("is false for the defaults and true once any filter is set", () => {
    expect(hasActiveFilters(DEFAULT_MATCH_FILTERS)).toBe(false);
    expect(
      hasActiveFilters({ ...DEFAULT_MATCH_FILTERS, symbolQuery: "x" }),
    ).toBe(true);
    expect(hasActiveFilters({ ...DEFAULT_MATCH_FILTERS, minAlpha: "0" })).toBe(
      true,
    );
  });
});

describe("sortMatchRows", () => {
  it("sorts by alpha descending", () => {
    expect(
      sortMatchRows(rows, { column: "alpha", direction: "desc" }).map(
        (row) => row.symbol,
      ),
    ).toEqual(["INFY", "RELIANCE", "TCS"]);
  });

  it("sorts by alpha ascending", () => {
    expect(
      sortMatchRows(rows, { column: "alpha", direction: "asc" }).map(
        (row) => row.symbol,
      ),
    ).toEqual(["TCS", "RELIANCE", "INFY"]);
  });

  it("sorts by symbol", () => {
    expect(
      sortMatchRows(rows, { column: "symbol", direction: "asc" }).map(
        (row) => row.symbol,
      ),
    ).toEqual(["INFY", "RELIANCE", "TCS"]);
  });

  it("sorts by setup date", () => {
    expect(
      sortMatchRows(rows, { column: "setupDate", direction: "desc" }).map(
        (row) => row.setup.date,
      ),
    ).toEqual(["2026-08-13", "2026-08-12", "2026-08-11"]);
  });

  it("sorts by fast count with a stable symbol tiebreak", () => {
    expect(
      sortMatchRows(rows, { column: "fastCount", direction: "desc" }).map(
        (row) => row.symbol,
      ),
    ).toEqual(["INFY", "TCS", "RELIANCE"]);
  });

  it("does not mutate the input array", () => {
    const original = [...rows];
    sortMatchRows(rows, { column: "symbol", direction: "asc" });
    expect(rows).toEqual(original);
  });
});

describe("prepareMatchRows", () => {
  it("filters and then sorts", () => {
    const result = prepareMatchRows(
      scan.matches,
      { ...DEFAULT_MATCH_FILTERS, fastCount: "3" },
      { column: "alpha", direction: "asc" },
    );
    expect(result.map((row) => row.symbol)).toEqual(["TCS", "INFY"]);
  });
});
