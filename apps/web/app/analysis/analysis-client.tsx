"use client";

import { useMemo, useState } from "react";

import Link from "next/link";

import { AlertTriangle, Download, Gauge, Loader2, X } from "lucide-react";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { PageHeader } from "@/components/page-header";
import { SwingReportView } from "@/components/swing-report";
import { scoreTone } from "@/components/swing-score-summary";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { SkeletonBlock } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { errorMessage } from "@/lib/api/client";
import { analyzeSwing, getScan, listScans } from "@/lib/api/endpoints";
import {
  MAX_ANALYSIS_SYMBOLS,
  type SwingAnalysisResponse,
} from "@/lib/api/types";
import { formatSessionDate, pluralize } from "@/lib/format";
import { useAsync } from "@/lib/hooks/use-async";
import { parseSymbolBlob } from "@/lib/symbols";
import { cn } from "@/lib/utils";

interface ImportedSymbol {
  instrumentKey: string;
  symbol: string;
}

/**
 * The single-symbol swing analyser.
 *
 * Two ways in, because the two ways you arrive at a symbol are different: you
 * either already have one in mind and type it, or you have just run a scan and
 * want to work through what it matched. The second path imports by
 * `instrumentKey` rather than by ticker, so a scan result can never be
 * re-resolved onto a different listing that happens to share a symbol.
 */
export function AnalysisClient() {
  const [symbolText, setSymbolText] = useState("");
  const [imported, setImported] = useState<ImportedSymbol[]>([]);
  const [sync, setSync] = useState(true);
  const [includeFundamentals, setIncludeFundamentals] = useState(true);
  const [scanId, setScanId] = useState("");
  const [importing, setImporting] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<SwingAnalysisResponse | null>(null);
  const [selected, setSelected] = useState<string | null>(null);

  const scans = useAsync((signal) => listScans({ signal }), []);
  const completedScans = (scans.data?.scans ?? []).filter(
    (scan) => scan.symbolsMatched > 0,
  );

  const parsed = useMemo(() => parseSymbolBlob(symbolText), [symbolText]);
  const importedKeys = imported.map((entry) => entry.instrumentKey);
  const total = parsed.symbols.length + importedKeys.length;
  const overLimit = total > MAX_ANALYSIS_SYMBOLS;
  const canRun = total > 0 && !overLimit && !running;

  const reports = result?.reports ?? [];
  const active =
    reports.find((report) => report.instrumentKey === selected) ??
    reports[0] ??
    null;

  async function handleImport() {
    if (!scanId) return;
    setImporting(true);
    setImportError(null);
    try {
      const scan = await getScan(scanId);
      const next = scan.matches.map((match) => ({
        instrumentKey: match.instrumentKey,
        symbol: match.symbol,
      }));
      setImported((current) => {
        const seen = new Set(current.map((entry) => entry.instrumentKey));
        return [
          ...current,
          ...next.filter((entry) => !seen.has(entry.instrumentKey)),
        ];
      });
    } catch (caught) {
      setImportError(errorMessage(caught));
    } finally {
      setImporting(false);
    }
  }

  async function handleRun() {
    if (!canRun) return;
    setRunning(true);
    setError(null);
    try {
      const response = await analyzeSwing({
        symbols: parsed.symbols,
        instrumentKeys: importedKeys,
        sync,
        includeFundamentals,
      });
      setResult(response);
      setSelected(response.reports[0]?.instrumentKey ?? null);
    } catch (caught) {
      setError(errorMessage(caught));
      setResult(null);
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="workspace">
      <PageHeader
        title="Swing analyser"
        description="Score one symbol — or a shortlist carried over from a scan — on trend, momentum, relative strength, volume, setup quality and fundamentals. Every symbol gets a full report, including the ones that score badly."
        actions={
          <>
            <Button asChild variant="outline" size="sm">
              <Link href="/strategy-library">Strategy guide</Link>
            </Button>
            <Button asChild variant="outline" size="sm">
              <Link href="/scans">Scan history</Link>
            </Button>
          </>
        }
      />

      <Card className="border-primary/40">
        <CardHeader className="border-b border-border/70 pb-4">
          <CardTitle>What to analyse</CardTitle>
          <CardDescription>
            Up to {MAX_ANALYSIS_SYMBOLS} symbols per run. Anything the scanner
            cannot pin to exactly one NSE instrument is reported back rather
            than guessed at.
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-6 pt-5 lg:grid-cols-[minmax(0,1fr)_20rem]">
          <div className="space-y-5">
            <div className="space-y-1.5">
              <Label htmlFor="analysis-symbols">Symbols</Label>
              <Textarea
                id="analysis-symbols"
                value={symbolText}
                onChange={(event) => setSymbolText(event.target.value)}
                placeholder={"RELIANCE, TCS\nINFY"}
                aria-describedby="analysis-symbols-hint"
                spellCheck={false}
                disabled={running}
              />
              <p
                id="analysis-symbols-hint"
                className="text-xs text-muted-foreground"
              >
                Separate with commas, semicolons or new lines.
                {parsed.duplicates.length > 0
                  ? ` ${pluralize(parsed.duplicates.length, "repeated entry", "repeated entries")} ignored.`
                  : ""}
              </p>
            </div>

            <ImportFromScan
              scanId={scanId}
              onScanIdChange={setScanId}
              scans={completedScans}
              loading={scans.loading}
              loadError={scans.error}
              onReloadScans={() => void scans.reload()}
              importing={importing}
              importError={importError}
              onImport={() => void handleImport()}
              disabled={running}
            />

            {imported.length > 0 ? (
              <div className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <p className="section-label">
                    Imported from a scan ({imported.length})
                  </p>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => setImported([])}
                    disabled={running}
                  >
                    <X aria-hidden="true" />
                    Clear all
                  </Button>
                </div>
                <ul className="flex flex-wrap gap-1.5">
                  {imported.map((entry) => (
                    <li key={entry.instrumentKey}>
                      <Badge variant="secondary" className="font-mono">
                        {entry.symbol}
                        <button
                          type="button"
                          aria-label={`Remove ${entry.symbol}`}
                          className="rounded-sm hover:text-destructive focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                          onClick={() =>
                            setImported((current) =>
                              current.filter(
                                (item) =>
                                  item.instrumentKey !== entry.instrumentKey,
                              ),
                            )
                          }
                        >
                          <X aria-hidden="true" className="size-3" />
                        </button>
                      </Badge>
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}

            <div className="space-y-4 border-t border-border pt-4">
              <ToggleRow
                id="analysis-sync"
                label="Fetch fresh candles first"
                description="Pulls daily and weekly candles from Upstox for any symbol whose stored data is missing or behind the latest completed session. Turn off to score only what is already stored."
                checked={sync}
                onCheckedChange={setSync}
                disabled={running}
              />
              <ToggleRow
                id="analysis-fundamentals"
                label="Include fundamentals"
                description="Pulls revenue, net profit, shareholding, ROE and ROCE by ISIN. When Upstox has none, the score is measured on the 85 technical points instead."
                checked={includeFundamentals}
                onCheckedChange={setIncludeFundamentals}
                disabled={running}
              />
            </div>

            <div className="flex flex-wrap items-center gap-3 border-t border-border pt-4">
              <Button
                onClick={() => void handleRun()}
                disabled={!canRun}
                className="min-w-32"
              >
                {running ? (
                  <Loader2 aria-hidden="true" className="animate-spin" />
                ) : (
                  <Gauge aria-hidden="true" />
                )}
                {running ? "Analysing…" : "Analyse"}
              </Button>
              <p className="text-sm text-muted-foreground" aria-live="polite">
                {total === 0
                  ? "Nothing selected yet."
                  : pluralize(total, "symbol") + " ready"}
              </p>
            </div>

            {overLimit ? (
              <Alert variant="warning" role="alert">
                <AlertTriangle aria-hidden="true" />
                <AlertTitle>Too many symbols</AlertTitle>
                <AlertDescription>
                  {total} selected; the limit is {MAX_ANALYSIS_SYMBOLS} per run
                  so the analysis can always answer without polling. Remove some
                  and run again.
                </AlertDescription>
              </Alert>
            ) : null}

            {error ? (
              <ErrorState title="Analysis failed" message={error} />
            ) : null}
          </div>

          <aside className="border-t border-border pt-5 lg:border-l lg:border-t-0 lg:pl-6 lg:pt-0">
            <p className="section-label">How the score works</p>
            <dl className="mt-4 space-y-3 text-sm">
              {[
                ["Trend", "22 pts"],
                ["Relative strength", "18 pts"],
                ["Momentum", "15 pts"],
                ["Volume", "15 pts"],
                ["Setup quality", "15 pts"],
                ["Fundamentals", "15 pts"],
              ].map(([label, weight]) => (
                <div
                  key={label}
                  className="flex items-baseline justify-between gap-2"
                >
                  <dt className="text-muted-foreground">{label}</dt>
                  <dd className="tabular font-medium">{weight}</dd>
                </div>
              ))}
            </dl>
            <p className="mt-4 border-t border-border pt-3 text-xs leading-relaxed text-muted-foreground">
              Factors that cannot be measured from the stored history — a
              248-bar alpha on six months of data, say — leave the denominator
              instead of scoring zero. Every report says what it was measured
              out of.
            </p>
          </aside>
        </CardContent>
      </Card>

      {running ? (
        <Card>
          <CardContent className="pt-5">
            <SkeletonBlock lines={6} label="Analysing symbols" />
          </CardContent>
        </Card>
      ) : null}

      {result ? (
        <ResultSection
          result={result}
          selected={active?.instrumentKey ?? null}
          onSelect={setSelected}
        />
      ) : null}

      {result && active ? <SwingReportView report={active} /> : null}
    </div>
  );
}

function ResultSection({
  result,
  selected,
  onSelect,
}: {
  result: SwingAnalysisResponse;
  selected: string | null;
  onSelect: (instrumentKey: string) => void;
}) {
  const { reports, unresolved, failures } = result;

  return (
    <div className="space-y-4">
      <section className="data-surface" aria-label="Analysis run summary">
        <dl className="grid gap-px bg-border/80 sm:grid-cols-2 xl:grid-cols-4">
          <Summary label="Requested" value={String(result.requested)} />
          <Summary label="Analysed" value={String(result.analyzed)} />
          <Summary
            label="Latest completed session"
            value={formatSessionDate(result.latestCompletedSession)}
          />
          <Summary
            label="Data"
            value={
              result.synced ? "Refreshed from Upstox" : "Stored candles only"
            }
          />
        </dl>
      </section>

      {failures.length > 0 ? (
        <Alert variant="warning" role="alert">
          <AlertTriangle aria-hidden="true" />
          <AlertTitle>
            {pluralize(failures.length, "symbol")} could not be refreshed
          </AlertTitle>
          <AlertDescription>
            <p>
              These were still scored on whatever history is stored, so their
              readings may be behind the market.
            </p>
            <ul className="mt-2 space-y-1">
              {failures.map((failure) => (
                <li key={`${failure.code}-${failure.message}`}>
                  <span className="font-mono text-xs">{failure.code}</span> —{" "}
                  {failure.message}
                </li>
              ))}
            </ul>
          </AlertDescription>
        </Alert>
      ) : null}

      {unresolved.length > 0 ? (
        <Alert variant="warning" role="alert">
          <AlertTriangle aria-hidden="true" />
          <AlertTitle>
            {pluralize(unresolved.length, "entry", "entries")} could not be
            resolved
          </AlertTitle>
          <AlertDescription>
            <ul className="mt-1 space-y-2">
              {unresolved.map((entry) => (
                <li key={`${entry.input}-${entry.status}`}>
                  <span className="font-mono font-semibold">{entry.input}</span>{" "}
                  —{" "}
                  {entry.status === "AMBIGUOUS"
                    ? `matches ${entry.candidates.length} instruments. Paste one of these keys instead: ${entry.candidates
                        .map((candidate) => candidate.instrumentKey)
                        .join(", ")}`
                    : "no active NSE instrument matches this. Check the spelling, or refresh the instrument master."}
                </li>
              ))}
            </ul>
          </AlertDescription>
        </Alert>
      ) : null}

      {reports.length === 0 ? (
        <EmptyState
          title="Nothing was analysed"
          description="None of the entries resolved to an NSE instrument, so there is nothing to score."
        />
      ) : reports.length > 1 ? (
        <section className="data-surface p-3" aria-label="Ranked results">
          <h2 className="section-label mb-2 px-1">
            Ranked — best evidence first
          </h2>
          <ul className="flex flex-wrap gap-2">
            {reports.map((report) => {
              const tone = scoreTone(report.score);
              const isSelected = report.instrumentKey === selected;
              return (
                <li key={report.instrumentKey}>
                  <button
                    type="button"
                    aria-pressed={isSelected}
                    onClick={() => onSelect(report.instrumentKey)}
                    className={cn(
                      "flex min-h-11 items-center gap-2.5 rounded-md border px-3 py-2 text-sm transition-colors hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                      isSelected
                        ? "border-primary bg-accent"
                        : "border-border bg-card",
                    )}
                  >
                    <span className="font-semibold">{report.symbol}</span>
                    <span
                      className={cn(
                        "tabular font-semibold",
                        tone === "success" && "text-success",
                        tone === "info" && "text-info",
                        tone === "neutral" && "text-muted-foreground",
                        tone === "warning" && "text-warning",
                        tone === "danger" && "text-destructive",
                      )}
                    >
                      {report.score}
                    </span>
                    <span className="text-xs text-muted-foreground">
                      {report.verdictLabel}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        </section>
      ) : null}
    </div>
  );
}

function ImportFromScan({
  scanId,
  onScanIdChange,
  scans,
  loading,
  loadError,
  onReloadScans,
  importing,
  importError,
  onImport,
  disabled,
}: {
  scanId: string;
  onScanIdChange: (value: string) => void;
  scans: ReadonlyArray<{
    id: string;
    strategyName: string;
    symbolsMatched: number;
    asOfSession: string | null;
  }>;
  loading: boolean;
  loadError: string | null;
  onReloadScans: () => void;
  importing: boolean;
  importError: string | null;
  onImport: () => void;
  disabled: boolean;
}) {
  return (
    <section
      className="space-y-2 border-t border-border pt-4"
      aria-label="Import from a scan"
    >
      <Label htmlFor="analysis-scan">
        Or pull a shortlist from a past scan
      </Label>
      {loading ? (
        <SkeletonBlock lines={2} label="Loading scan history" />
      ) : loadError ? (
        <ErrorState
          title="Could not load scan history"
          message={loadError}
          onRetry={onReloadScans}
        />
      ) : scans.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          No completed scan has matched anything yet.{" "}
          <Link href="/" className="underline underline-offset-2">
            Run one
          </Link>{" "}
          and its matches will be importable here.
        </p>
      ) : (
        <div className="flex flex-wrap items-end gap-2">
          <div className="min-w-64 flex-1 space-y-1.5">
            <Select
              id="analysis-scan"
              value={scanId}
              onChange={(event) => onScanIdChange(event.target.value)}
              disabled={disabled || importing}
              aria-describedby="analysis-scan-hint"
            >
              <option value="">Choose a scan…</option>
              {scans.map((scan) => (
                <option key={scan.id} value={scan.id}>
                  {scan.strategyName} ·{" "}
                  {pluralize(scan.symbolsMatched, "match", "matches")}
                  {scan.asOfSession
                    ? ` · ${formatSessionDate(scan.asOfSession)}`
                    : ""}
                </option>
              ))}
            </Select>
          </div>
          <Button
            variant="outline"
            onClick={onImport}
            disabled={disabled || importing || !scanId}
          >
            {importing ? (
              <Loader2 aria-hidden="true" className="animate-spin" />
            ) : (
              <Download aria-hidden="true" />
            )}
            Import matches
          </Button>
        </div>
      )}
      <p id="analysis-scan-hint" className="text-xs text-muted-foreground">
        Imported symbols are carried by instrument key, so two listings sharing
        a ticker stay distinct.
      </p>
      {importError ? (
        <ErrorState title="Could not import that scan" message={importError} />
      ) : null}
    </section>
  );
}

function ToggleRow({
  id,
  label,
  description,
  checked,
  onCheckedChange,
  disabled,
}: {
  id: string;
  label: string;
  description: string;
  checked: boolean;
  onCheckedChange: (value: boolean) => void;
  disabled: boolean;
}) {
  return (
    <div className="flex items-start justify-between gap-4">
      <div className="min-w-0">
        <Label htmlFor={id}>{label}</Label>
        <p className="mt-0.5 text-xs leading-relaxed text-muted-foreground">
          {description}
        </p>
      </div>
      <Switch
        id={id}
        checked={checked}
        onCheckedChange={onCheckedChange}
        disabled={disabled}
        className="mt-1 shrink-0"
      />
    </div>
  );
}

function Summary({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0 bg-card px-4 py-3">
      <dt className="section-label truncate">{label}</dt>
      <dd className="tabular mt-1 truncate text-sm font-semibold">{value}</dd>
    </div>
  );
}
