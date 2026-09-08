"use client";

import {
  useDeferredValue,
  useEffect,
  useMemo,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from "react";

import { AlertTriangle, Check, Loader2, Plus, Search, X } from "lucide-react";

import { ErrorState } from "@/components/error-state";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { SkeletonBlock } from "@/components/ui/skeleton";
import { errorMessage } from "@/lib/api/client";
import { searchInstruments } from "@/lib/api/endpoints";
import type { InstrumentOut, SymbolResolution } from "@/lib/api/types";
import { useDebouncedValue } from "@/lib/hooks/use-debounced-value";
import { pluralize } from "@/lib/format";
import { parseSymbolBlob } from "@/lib/symbols";

export const SEARCH_DEBOUNCE_MS = 300;

export interface SymbolPickerProps {
  /** Instruments already in the watchlist, keyed by `instrumentKey`. */
  selected: readonly InstrumentOut[];
  /** Entries the backend could not resolve, awaiting explicit confirmation. */
  unresolved: readonly SymbolResolution[];
  /** Add one or more instruments, already de-duplicated by the caller. */
  onAddInstruments: (instruments: InstrumentOut[]) => void | Promise<void>;
  /** Submit a pasted blob of raw symbols for server-side resolution. */
  onSubmitSymbols: (symbols: string[]) => void | Promise<void>;
  /** Drop an unresolved entry the user has decided to skip. */
  onDismissUnresolved: (input: string) => void;
  busy?: boolean;
}

/**
 * Two ways to add instruments to a watchlist: incremental server-side search,
 * and a pasted blob of symbols.
 *
 * Anything the backend reports as NOT_FOUND or AMBIGUOUS is surfaced for the
 * user to resolve by hand. The UI never silently substitutes a different
 * security, and it always tracks instruments by `instrumentKey`.
 */
export function SymbolPicker({
  selected,
  unresolved,
  onAddInstruments,
  onSubmitSymbols,
  onDismissUnresolved,
  busy = false,
}: SymbolPickerProps) {
  const selectedKeys = new Set(selected.map((item) => item.instrumentKey));

  return (
    <div className="space-y-8">
      <InstrumentSearch
        selectedKeys={selectedKeys}
        onAdd={(instrument) => onAddInstruments([instrument])}
        busy={busy}
      />
      <SymbolBlobEntry
        selected={selected}
        onSubmitSymbols={onSubmitSymbols}
        busy={busy}
      />
      <UnresolvedList
        unresolved={unresolved}
        selectedKeys={selectedKeys}
        onAddInstruments={onAddInstruments}
        onDismissUnresolved={onDismissUnresolved}
        busy={busy}
      />
    </div>
  );
}

function InstrumentSearch({
  selectedKeys,
  onAdd,
  busy,
}: {
  selectedKeys: Set<string>;
  onAdd: (instrument: InstrumentOut) => void | Promise<void>;
  busy: boolean;
}) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<InstrumentOut[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [searched, setSearched] = useState(false);
  const [open, setOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);

  const debouncedQuery = useDebouncedValue(query, SEARCH_DEBOUNCE_MS);

  useEffect(() => {
    const trimmed = debouncedQuery.trim();
    if (trimmed.length < 2) {
      setResults([]);
      setError(null);
      setLoading(false);
      setSearched(false);
      setOpen(false);
      setActiveIndex(-1);
      return;
    }

    const controller = new AbortController();
    setLoading(true);
    setError(null);

    searchInstruments(trimmed, 20, { signal: controller.signal })
      .then((response) => {
        if (controller.signal.aborted) return;
        setResults(response.results);
        setSearched(true);
        setOpen(true);
        setActiveIndex(response.results.length > 0 ? 0 : -1);
      })
      .catch((caught: unknown) => {
        if (controller.signal.aborted) return;
        setResults([]);
        setError(errorMessage(caught));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });

    return () => controller.abort();
  }, [debouncedQuery]);

  async function addInstrument(instrument: InstrumentOut) {
    if (selectedKeys.has(instrument.instrumentKey) || busy) return;
    await onAdd(instrument);
    setQuery("");
    setResults([]);
    setSearched(false);
    setOpen(false);
    setActiveIndex(-1);
  }

  function handleKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Escape") {
      setOpen(false);
      return;
    }
    if (results.length === 0) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      setOpen(true);
      setActiveIndex((current) => {
        const direction = event.key === "ArrowDown" ? 1 : -1;
        return (current + direction + results.length) % results.length;
      });
      return;
    }
    if (event.key === "Enter" && open && activeIndex >= 0) {
      event.preventDefault();
      void addInstrument(results[activeIndex]!);
    }
  }

  return (
    <section aria-label="Instrument search" className="space-y-3">
      <div className="space-y-1.5">
        <Label htmlFor="instrument-search">Search NSE instruments</Label>
        <div
          className="relative"
          onBlur={(event) => {
            if (!event.currentTarget.contains(event.relatedTarget)) {
              setOpen(false);
            }
          }}
        >
          <Search
            aria-hidden="true"
            className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground"
          />
          <Input
            id="instrument-search"
            type="search"
            className="pl-9"
            placeholder="Type at least two characters, e.g. RELI"
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setOpen(true);
            }}
            onFocus={() => {
              if (query.trim().length >= 2) setOpen(true);
            }}
            onKeyDown={handleKeyDown}
            role="combobox"
            aria-autocomplete="list"
            aria-expanded={open}
            aria-controls="instrument-search-results"
            aria-activedescendant={
              open && activeIndex >= 0
                ? `instrument-option-${activeIndex}`
                : undefined
            }
            aria-describedby="instrument-search-hint"
            autoComplete="off"
          />
          {open && query.trim().length >= 2 ? (
            <div
              id="instrument-search-results"
              role="listbox"
              aria-label="Matching NSE instruments"
              aria-live="polite"
              aria-busy={loading}
              className="absolute inset-x-0 top-full z-30 mt-1 max-h-80 overflow-y-auto rounded-md border border-border bg-popover shadow-lg"
            >
              {loading ? (
                <div className="p-3">
                  <SkeletonBlock lines={3} label="Searching instruments" />
                </div>
              ) : error ? (
                <div className="p-3">
                  <ErrorState
                    title="Instrument search failed"
                    message={error}
                  />
                </div>
              ) : searched && results.length === 0 ? (
                <p className="px-4 py-6 text-center text-sm text-muted-foreground">
                  No active NSE instrument matches &ldquo;
                  {debouncedQuery.trim()}&rdquo;.
                </p>
              ) : (
                results.map((instrument, index) => {
                  const already = selectedKeys.has(instrument.instrumentKey);
                  return (
                    <button
                      id={`instrument-option-${index}`}
                      role="option"
                      aria-selected={index === activeIndex}
                      aria-label={
                        already
                          ? `${instrument.symbol} already added`
                          : `Add ${instrument.symbol}`
                      }
                      key={instrument.instrumentKey}
                      type="button"
                      disabled={already || busy}
                      onMouseEnter={() => setActiveIndex(index)}
                      onClick={() => void addInstrument(instrument)}
                      className={`flex w-full items-center justify-between gap-3 border-b border-border px-3 py-3 text-left last:border-b-0 disabled:cursor-not-allowed disabled:opacity-60 ${
                        index === activeIndex ? "bg-accent" : "hover:bg-muted"
                      }`}
                    >
                      <span className="min-w-0">
                        <span className="block font-semibold">
                          {instrument.symbol}
                        </span>
                        <span className="block truncate text-sm text-muted-foreground">
                          {instrument.name}
                        </span>
                        <span className="block font-mono text-xs text-muted-foreground">
                          {instrument.instrumentKey}
                        </span>
                      </span>
                      <span className="flex shrink-0 items-center gap-1.5 text-xs font-medium">
                        {already ? (
                          <>
                            <Check aria-hidden="true" className="size-4" />
                            In universe
                          </>
                        ) : (
                          <>
                            <Plus aria-hidden="true" className="size-4" />
                            Add
                          </>
                        )}
                      </span>
                    </button>
                  );
                })
              )}
            </div>
          ) : null}
        </div>
        <p
          id="instrument-search-hint"
          className="text-xs text-muted-foreground"
        >
          Results come from the scanner&rsquo;s instrument master and are
          identified by instrument key, so two listings sharing a ticker stay
          distinct.
        </p>
      </div>
    </section>
  );
}

function SymbolBlobEntry({
  selected,
  onSubmitSymbols,
  busy,
}: {
  selected: readonly InstrumentOut[];
  onSubmitSymbols: (symbols: string[]) => void | Promise<void>;
  busy: boolean;
}) {
  const [blob, setBlob] = useState("");
  const [notice, setNotice] = useState<string | null>(null);

  const deferredBlob = useDeferredValue(blob);
  const parsed = useMemo(() => parseSymbolBlob(deferredBlob), [deferredBlob]);
  const existingSymbols = useMemo(
    () => new Set(selected.map((item) => item.symbol.toUpperCase())),
    [selected],
  );
  const newSymbols = parsed.symbols.filter(
    (symbol) => !existingSymbols.has(symbol),
  );
  const alreadyPresent = parsed.symbols.filter((symbol) =>
    existingSymbols.has(symbol),
  );

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (newSymbols.length === 0) return;
    await onSubmitSymbols(newSymbols);
    setNotice(
      `Submitted ${pluralize(newSymbols.length, "symbol")} for resolution.`,
    );
    setBlob("");
  }

  return (
    <section aria-label="Bulk symbol entry" className="space-y-3">
      <form onSubmit={handleSubmit} className="space-y-3">
        <div className="space-y-1.5">
          <Label htmlFor="symbol-blob">Paste symbols</Label>
          <Textarea
            id="symbol-blob"
            value={blob}
            onChange={(event) => {
              setBlob(event.target.value);
              setNotice(null);
            }}
            placeholder={"RELIANCE, TCS, INFY\nHDFCBANK"}
            aria-describedby="symbol-blob-hint"
            spellCheck={false}
          />
          <p id="symbol-blob-hint" className="text-xs text-muted-foreground">
            Separate with commas, semicolons or new lines. Symbols are resolved
            on the server; anything not found or ambiguous is listed below for
            you to confirm.
          </p>
        </div>

        {parsed.symbols.length > 0 ? (
          <div className="space-y-2 text-sm" aria-live="polite">
            <p>
              <span className="font-medium">
                {pluralize(parsed.symbols.length, "unique symbol")}
              </span>{" "}
              parsed
              {parsed.duplicates.length > 0
                ? `, ${parsed.duplicates.length} repeated entry ignored`
                : ""}
              .
            </p>
            {alreadyPresent.length > 0 ? (
              <p className="text-muted-foreground">
                Already in this watchlist and skipped:{" "}
                {alreadyPresent.join(", ")}.
              </p>
            ) : null}
            <div className="flex flex-wrap gap-1.5">
              {newSymbols.map((symbol) => (
                <Badge key={symbol} variant="secondary" className="font-mono">
                  {symbol}
                </Badge>
              ))}
            </div>
          </div>
        ) : null}

        <Button type="submit" disabled={busy || newSymbols.length === 0}>
          {busy ? (
            <Loader2 aria-hidden="true" className="animate-spin" />
          ) : (
            <Plus aria-hidden="true" />
          )}
          Add {newSymbols.length > 0 ? newSymbols.length : ""} pasted{" "}
          {newSymbols.length === 1 ? "symbol" : "symbols"}
        </Button>

        {notice ? (
          <p role="status" className="text-sm text-muted-foreground">
            {notice}
          </p>
        ) : null}
      </form>
    </section>
  );
}

function UnresolvedList({
  unresolved,
  selectedKeys,
  onAddInstruments,
  onDismissUnresolved,
  busy,
}: {
  unresolved: readonly SymbolResolution[];
  selectedKeys: Set<string>;
  onAddInstruments: (instruments: InstrumentOut[]) => void | Promise<void>;
  onDismissUnresolved: (input: string) => void;
  busy: boolean;
}) {
  if (unresolved.length === 0) return null;

  return (
    <section aria-label="Symbols needing confirmation" className="space-y-3">
      <Alert variant="warning" role="alert">
        <AlertTriangle aria-hidden="true" />
        <AlertTitle>
          {unresolved.length === 1
            ? "1 symbol needs your confirmation"
            : `${unresolved.length} symbols need your confirmation`}
        </AlertTitle>
        <AlertDescription>
          These were not added. The scanner will never pick a security on your
          behalf, so choose the intended instrument or skip the entry.
        </AlertDescription>
      </Alert>

      <ul className="space-y-3">
        {unresolved.map((entry) => (
          <li
            key={`${entry.input}-${entry.status}`}
            className="rounded-lg border border-border p-4"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono font-semibold">{entry.input}</span>
                <Badge
                  variant={
                    entry.status === "AMBIGUOUS" ? "warning" : "destructive"
                  }
                >
                  {entry.status === "AMBIGUOUS" ? "Ambiguous" : "Not found"}
                </Badge>
              </div>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => onDismissUnresolved(entry.input)}
              >
                <X aria-hidden="true" />
                Skip
              </Button>
            </div>

            {entry.status === "NOT_FOUND" ? (
              <p className="mt-2 text-sm text-muted-foreground">
                No active NSE instrument matches this symbol. Correct the
                spelling and add it again, or refresh the instrument master from
                the dashboard if the listing is new.
              </p>
            ) : (
              <>
                <p className="mt-2 text-sm text-muted-foreground">
                  {entry.candidates.length} instruments match this symbol. Pick
                  the one you meant:
                </p>
                <ul className="mt-2 divide-y divide-border rounded-md border border-border">
                  {entry.candidates.map((candidate) => {
                    const already = selectedKeys.has(candidate.instrumentKey);
                    return (
                      <li
                        key={candidate.instrumentKey}
                        className="flex flex-wrap items-center justify-between gap-3 p-3"
                      >
                        <div className="min-w-0">
                          <p className="font-semibold">{candidate.symbol}</p>
                          <p className="truncate text-sm text-muted-foreground">
                            {candidate.name}
                          </p>
                          <p className="font-mono text-xs text-muted-foreground">
                            {candidate.instrumentKey} · {candidate.exchange} ·{" "}
                            {candidate.instrumentType}
                          </p>
                        </div>
                        <Button
                          variant="outline"
                          size="sm"
                          disabled={already || busy}
                          onClick={() => void onAddInstruments([candidate])}
                        >
                          {already ? "Already added" : "Use this one"}
                        </Button>
                      </li>
                    );
                  })}
                </ul>
              </>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
