/**
 * CSV export for the scan matches currently on screen.
 *
 * Spreadsheet applications evaluate any cell whose text begins with `=`, `+`,
 * `-`, `@`, TAB or CR as a formula. A symbol such as `=CMD()` would therefore
 * execute when the file is opened. Every cell is neutralised with a leading
 * apostrophe and quoted, so an export can never trigger formula injection.
 */

import type { LaneOut, ScanOut } from "./api/types";
import { formatSessionDate, formatSignedPercent } from "./format";
import { outsideLanesOf, type MatchRow } from "./matches";

/** Characters that make a spreadsheet treat a cell as a formula. */
export const FORMULA_PREFIXES = ["=", "+", "-", "@", "\t", "\r"] as const;

/**
 * Escape one cell for CSV output.
 *
 * - Text starting with a formula trigger is prefixed with `'`.
 * - Embedded `"` is doubled; the cell is always wrapped in quotes, which also
 *   neutralises embedded commas and newlines.
 */
export function escapeCsvCell(value: unknown): string {
  if (value === null || value === undefined) return '""';

  let text = typeof value === "string" ? value : String(value);

  if (FORMULA_PREFIXES.some((prefix) => text.startsWith(prefix))) {
    text = `'${text}`;
  }

  return `"${text.replace(/"/g, '""')}"`;
}

/** Join one row of raw values into an escaped CSV line. */
export function toCsvRow(cells: readonly unknown[]): string {
  return cells.map(escapeCsvCell).join(",");
}

/** Serialise rows (including the header) to a CSV document with CRLF endings. */
export function toCsv(rows: readonly (readonly unknown[])[]): string {
  return rows.map(toCsvRow).join("\r\n");
}

/** Generic fallback for data tables that do not provide a tailored export. */
export function buildObjectCsv(rows: readonly unknown[]): string {
  const objects = rows.map((row) => Object(row) as Record<string, unknown>);
  const headers = [...new Set(objects.flatMap((row) => Object.keys(row)))];
  return toCsv([
    headers,
    ...objects.map((row) =>
      headers.map((header) => {
        const value = row[header];
        return value !== null && typeof value === "object"
          ? JSON.stringify(value)
          : value;
      }),
    ),
  ]);
}

export function tableCsvFilename(label: string): string {
  const slug = label
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/(^-|-$)/g, "");
  return `${slug || "table"}.csv`;
}

function outsideLaneSummary(lanes: readonly LaneOut[]): string {
  if (lanes.length === 0) return "none";
  return lanes.map((lane) => `EMA ${lane.ema}`).join(" | ");
}

function laneDirectionSummary(lanes: readonly LaneOut[]): string {
  if (lanes.length === 0) return "none";
  return lanes
    .map((lane) => `EMA ${lane.ema}: ${lane.direction ?? "UNKNOWN"}`)
    .join(" | ");
}

/** Column order of the export, mirroring the on-screen table. */
export function matchCsvHeaders(comparisonBars: number): string[] {
  return [
    "Symbol",
    "Instrument key",
    "Setup date",
    "Bearish confirmation",
    "Fast count",
    "Outside lanes",
    "Band direction per lane",
    "Lane mix",
    `Stock ${comparisonBars}-bar return (%)`,
    `Nifty ${comparisonBars}-bar return (%)`,
    "Alpha (%)",
    "Latest data date",
  ];
}

/** One CSV row per displayed table row (that is, per setup candle). */
export function buildMatchesCsvRows(
  rows: readonly MatchRow[],
  comparisonBars: number,
): unknown[][] {
  const output: unknown[][] = [matchCsvHeaders(comparisonBars)];

  for (const row of rows) {
    const outside = outsideLanesOf(row.setup);
    output.push([
      row.symbol,
      row.instrumentKey,
      formatSessionDate(row.setup.date),
      row.setup.bearish ? "Yes" : "No",
      `${row.setup.fastCount}/3`,
      outsideLaneSummary(outside),
      laneDirectionSummary(outside),
      row.setup.laneMix,
      formatSignedPercent(row.setup.stockReturn),
      formatSignedPercent(row.setup.niftyReturn),
      formatSignedPercent(row.setup.alpha),
      formatSessionDate(row.latestDataDate),
    ]);
  }

  return output;
}

/** Full CSV document for the currently displayed matches. */
export function buildMatchesCsv(
  rows: readonly MatchRow[],
  comparisonBars: number,
): string {
  return toCsv(buildMatchesCsvRows(rows, comparisonBars));
}

/** Stable, filesystem-safe filename for an export. */
export function matchesCsvFilename(
  scan: Pick<ScanOut, "id" | "asOfSession"> &
    Partial<Pick<ScanOut, "strategyId">>,
): string {
  const session = scan.asOfSession ?? "no-session";
  const shortId = scan.id.slice(0, 8);
  const strategy = (scan.strategyId ?? "purple_setup").replaceAll("_", "-");
  return `${strategy}-matches-${session}-${shortId}.csv`;
}

/**
 * Trigger a browser download. A Blob URL is used because the payload is
 * generated in the page and never round-trips through a server.
 */
export function downloadCsv(filename: string, content: string): void {
  if (typeof document === "undefined") return;

  // The BOM makes Excel read the file as UTF-8.
  const blob = new Blob([`﻿${content}`], {
    type: "text/csv;charset=utf-8;",
  });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.style.display = "none";
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}
