import { describe, expect, it } from "vitest";

import {
  dedupeByInstrumentKey,
  excludeExisting,
  needsConfirmation,
  parseSymbolBlob,
} from "@/lib/symbols";
import { makeInstrument, makeResolution } from "@/test/fixtures";

describe("parseSymbolBlob", () => {
  it("splits on commas and new lines", () => {
    expect(parseSymbolBlob("RELIANCE, TCS\nINFY").symbols).toEqual([
      "RELIANCE",
      "TCS",
      "INFY",
    ]);
  });

  it("splits on semicolons, tabs and carriage returns", () => {
    expect(parseSymbolBlob("RELIANCE;TCS\tINFY\r\nWIPRO").symbols).toEqual([
      "RELIANCE",
      "TCS",
      "INFY",
      "WIPRO",
    ]);
  });

  it("trims whitespace, strips quotes and upper-cases", () => {
    expect(parseSymbolBlob(' "reliance" ,  tcs ').symbols).toEqual([
      "RELIANCE",
      "TCS",
    ]);
  });

  it("drops blank entries and trailing separators", () => {
    expect(parseSymbolBlob("RELIANCE,,TCS,\n\n").symbols).toEqual([
      "RELIANCE",
      "TCS",
    ]);
  });

  it("reports duplicates instead of adding them twice", () => {
    const parsed = parseSymbolBlob("RELIANCE, reliance, TCS");
    expect(parsed.symbols).toEqual(["RELIANCE", "TCS"]);
    expect(parsed.duplicates).toEqual(["RELIANCE"]);
  });

  it("returns empty results for empty input", () => {
    expect(parseSymbolBlob("").symbols).toEqual([]);
    expect(parseSymbolBlob("   \n  ").symbols).toEqual([]);
  });
});

describe("excludeExisting", () => {
  it("separates new symbols from ones already in the watchlist", () => {
    const existing = [makeInstrument({ symbol: "RELIANCE" })];
    const result = excludeExisting(["RELIANCE", "TCS"], existing);

    expect(result.added).toEqual(["TCS"]);
    expect(result.alreadyPresent).toEqual(["RELIANCE"]);
  });

  it("compares case-insensitively", () => {
    const existing = [makeInstrument({ symbol: "RELIANCE" })];
    expect(excludeExisting(["reliance"], existing).added).toEqual([]);
  });
});

describe("needsConfirmation", () => {
  it("keeps only entries the user must resolve by hand", () => {
    const entries = [
      makeResolution({ input: "GOOD", status: "RESOLVED" }),
      makeResolution({ input: "MISSING", status: "NOT_FOUND" }),
      makeResolution({ input: "TWOWAYS", status: "AMBIGUOUS" }),
    ];

    expect(needsConfirmation(entries).map((entry) => entry.input)).toEqual([
      "MISSING",
      "TWOWAYS",
    ]);
  });
});

describe("dedupeByInstrumentKey", () => {
  it("keys instruments by instrument key, not by display symbol", () => {
    const a = makeInstrument({
      instrumentKey: "NSE_EQ|AAA",
      symbol: "SHARED",
    });
    const b = makeInstrument({
      instrumentKey: "NSE_EQ|BBB",
      symbol: "SHARED",
    });

    // Two distinct securities sharing a ticker must both survive.
    expect(dedupeByInstrumentKey([a, b])).toHaveLength(2);
  });

  it("drops a repeated instrument key", () => {
    const a = makeInstrument({ instrumentKey: "NSE_EQ|AAA" });
    expect(dedupeByInstrumentKey([a, { ...a }])).toHaveLength(1);
  });
});
