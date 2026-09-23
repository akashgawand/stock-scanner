import { describe, expect, it } from "vitest";

import {
  buildObjectCsv,
  buildMatchesCsv,
  buildMatchesCsvRows,
  escapeCsvCell,
  matchesCsvFilename,
  tableCsvFilename,
  toCsvRow,
} from "@/lib/csv";
import { toMatchRows } from "@/lib/matches";
import { makeMatch, makeScan, makeSetup } from "@/test/fixtures";

describe("escapeCsvCell — formula injection", () => {
  it("neutralises a symbol that starts with =", () => {
    expect(escapeCsvCell("=CMD()")).toBe('"\'=CMD()"');
  });

  it("neutralises the full set of formula triggers", () => {
    expect(escapeCsvCell("=1+1")).toBe('"\'=1+1"');
    expect(escapeCsvCell("+1")).toBe('"\'+1"');
    expect(escapeCsvCell("-1")).toBe('"\'-1"');
    expect(escapeCsvCell("@SUM(A1)")).toBe('"\'@SUM(A1)"');
    expect(escapeCsvCell("\tTAB")).toBe('"\'\tTAB"');
    expect(escapeCsvCell("\rCR")).toBe('"\'\rCR"');
  });

  it("neutralises the classic DDE payload", () => {
    const payload = "=cmd|'/C calc'!A0";
    const escaped = escapeCsvCell(payload);
    expect(escaped.startsWith("\"'=")).toBe(true);
    expect(escaped).not.toMatch(/^"=/);
  });

  it("leaves ordinary text alone apart from quoting", () => {
    expect(escapeCsvCell("RELIANCE")).toBe('"RELIANCE"');
    expect(escapeCsvCell("Reliance Industries Ltd")).toBe(
      '"Reliance Industries Ltd"',
    );
  });

  it("doubles embedded quotes so the cell cannot break out", () => {
    expect(escapeCsvCell('He said "buy"')).toBe('"He said ""buy"""');
  });

  it("contains commas and newlines inside the quoted cell", () => {
    expect(escapeCsvCell("a,b")).toBe('"a,b"');
    expect(escapeCsvCell("a\nb")).toBe('"a\nb"');
  });

  it("stringifies non-text values and handles null", () => {
    expect(escapeCsvCell(42)).toBe('"42"');
    expect(escapeCsvCell(true)).toBe('"true"');
    expect(escapeCsvCell(null)).toBe('""');
    expect(escapeCsvCell(undefined)).toBe('""');
  });

  it("neutralises a negative number rendered as text", () => {
    // Sign-prefixed alpha values start with '-' and would otherwise be read
    // as a formula by a spreadsheet.
    expect(escapeCsvCell("-0.1128")).toBe('"\'-0.1128"');
  });
});

describe("toCsvRow", () => {
  it("escapes every cell in the row", () => {
    expect(toCsvRow(["=CMD()", "safe", 3])).toBe('"\'=CMD()","safe","3"');
  });
});

describe("generic table export", () => {
  it("exports every field, including nested strategy evidence", () => {
    const csv = buildObjectCsv([
      { symbol: "RELIANCE", rank: 1, evidence: { score: 92 } },
    ]);

    expect(csv).toBe(
      '"symbol","rank","evidence"\r\n"RELIANCE","1","{\"\"score\"\":92}"',
    );
  });

  it("builds a spreadsheet filename from the table label", () => {
    expect(tableCsvFilename("Ranked AMC 100 candidates")).toBe(
      "ranked-amc-100-candidates.csv",
    );
  });
});

describe("buildMatchesCsv", () => {
  it("exports one row per displayed setup, plus a header", () => {
    const scan = makeScan({
      matches: [
        makeMatch({
          setups: [
            makeSetup({ date: "2026-08-12" }),
            makeSetup({ date: "2026-08-11" }),
          ],
        }),
      ],
    });
    const rows = buildMatchesCsvRows(toMatchRows(scan.matches), 248);

    expect(rows).toHaveLength(3);
    expect(rows[0]?.[0]).toBe("Symbol");
    expect(rows[0]).toContain("Stock 248-bar return (%)");
  });

  it("neutralises a hostile symbol end to end", () => {
    const scan = makeScan({
      matches: [makeMatch({ symbol: "=CMD()", setups: [makeSetup()] })],
    });

    const csv = buildMatchesCsv(toMatchRows(scan.matches), 248);

    expect(csv).toContain('"\'=CMD()"');
    // No cell may begin a formula immediately after a delimiter.
    expect(csv).not.toMatch(/(^|,)"=/);
  });

  it("renders the alpha column sign-prefixed, percent-suffixed and escaped", () => {
    const scan = makeScan({
      matches: [makeMatch({ setups: [makeSetup({ alpha: -2.5 })] })],
    });

    const csv = buildMatchesCsv(toMatchRows(scan.matches), 248);
    // A leading '-' would be read as a formula, so it carries the apostrophe.
    expect(csv).toContain('"\'-2.50%"');
  });

  it("exports returns in percentage points, not rescaled by 100", () => {
    const csv = buildMatchesCsv(toMatchRows(makeScan().matches), 248);

    // Every one is sign-prefixed, so every one is also apostrophe-escaped:
    // a leading '+' is a formula trigger.
    expect(csv).toContain('"\'+18.40%"');
    expect(csv).toContain('"\'+11.20%"');
    expect(csv).toContain('"\'+7.20%"');
    expect(csv).not.toContain("1840.00%");
  });

  it("uses the scan's actual comparison bars in the header", () => {
    const csv = buildMatchesCsv(toMatchRows(makeScan().matches), 100);
    expect(csv).toContain("Stock 100-bar return (%)");
  });

  it("separates records with CRLF", () => {
    const csv = buildMatchesCsv(toMatchRows(makeScan().matches), 248);
    expect(csv.split("\r\n")).toHaveLength(2);
  });
});

describe("matchesCsvFilename", () => {
  it("names the file after the session and a short scan id", () => {
    expect(matchesCsvFilename(makeScan())).toBe(
      "purple-setup-matches-2026-08-13-6f1c8a5e.csv",
    );
  });

  it("copes with a scan that has no as-of session", () => {
    expect(matchesCsvFilename(makeScan({ asOfSession: null }))).toContain(
      "no-session",
    );
  });
});
