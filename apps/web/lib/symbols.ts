/**
 * Parsing for the pasted symbol blob on the watchlist page.
 *
 * Users paste comma- and/or newline-separated tickers, often with stray
 * whitespace, quotes and blank lines. Parsing is deliberately conservative: it
 * only splits, trims and upper-cases. It never guesses which security a symbol
 * refers to — that is the backend's job, and any `NOT_FOUND` / `AMBIGUOUS`
 * outcome is surfaced to the user for explicit confirmation.
 */

import type { InstrumentOut, SymbolResolution } from "./api/types";

export interface ParsedSymbolBlob {
  /** Unique, upper-cased symbols in first-seen order. */
  symbols: string[];
  /** Symbols that appeared more than once in the pasted text. */
  duplicates: string[];
}

const SEPARATORS = /[,;\n\r\t]+/;

export function parseSymbolBlob(input: string): ParsedSymbolBlob {
  const seen = new Set<string>();
  const symbols: string[] = [];
  const duplicates: string[] = [];

  for (const rawToken of input.split(SEPARATORS)) {
    const token = rawToken
      .trim()
      .replace(/^["']+|["']+$/g, "")
      .trim();
    if (!token) continue;

    const symbol = token.toUpperCase();
    if (seen.has(symbol)) {
      if (!duplicates.includes(symbol)) duplicates.push(symbol);
      continue;
    }
    seen.add(symbol);
    symbols.push(symbol);
  }

  return { symbols, duplicates };
}

/** Symbols not already present in the watchlist, compared case-insensitively. */
export function excludeExisting(
  symbols: readonly string[],
  existing: readonly InstrumentOut[],
): { added: string[]; alreadyPresent: string[] } {
  const existingSymbols = new Set(
    existing.map((instrument) => instrument.symbol.toUpperCase()),
  );

  const added: string[] = [];
  const alreadyPresent: string[] = [];

  for (const symbol of symbols) {
    if (existingSymbols.has(symbol.toUpperCase())) alreadyPresent.push(symbol);
    else added.push(symbol);
  }

  return { added, alreadyPresent };
}

/** Entries the user must resolve by hand before they can be added. */
export function needsConfirmation(
  resolutions: readonly SymbolResolution[],
): SymbolResolution[] {
  return resolutions.filter((entry) => entry.status !== "RESOLVED");
}

export function isAmbiguous(resolution: SymbolResolution): boolean {
  return resolution.status === "AMBIGUOUS";
}

export function isNotFound(resolution: SymbolResolution): boolean {
  return resolution.status === "NOT_FOUND";
}

/**
 * De-duplicate instruments by `instrumentKey`.
 *
 * Instruments are always keyed by `instrumentKey`, never by display symbol —
 * two listings can share a symbol, and the user's explicit choice must win.
 */
export function dedupeByInstrumentKey(
  instruments: readonly InstrumentOut[],
): InstrumentOut[] {
  const seen = new Set<string>();
  const result: InstrumentOut[] = [];
  for (const instrument of instruments) {
    if (seen.has(instrument.instrumentKey)) continue;
    seen.add(instrument.instrumentKey);
    result.push(instrument);
  }
  return result;
}
