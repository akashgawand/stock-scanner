"use client";

import { useCallback, useEffect, useState } from "react";
import type { ReactNode } from "react";

import Link from "next/link";

import {
  Activity,
  CalendarDays,
  ClipboardList,
  History,
  Layers3,
  Loader2,
  Play,
  RefreshCw,
  SlidersHorizontal,
  Target,
} from "lucide-react";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { PageHeader } from "@/components/page-header";
import { ScanResultView } from "@/components/scan-result-view";
import { StrategySummary } from "@/components/strategy-summary";
import { TablePagination } from "@/components/table-pagination";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { SkeletonBlock } from "@/components/ui/skeleton";
import { Select } from "@/components/ui/select";
import { errorMessage, isApiError } from "@/lib/api/client";
import {
  createScan,
  getLatestScan,
  getScan,
  listScans,
} from "@/lib/api/endpoints";
import {
  isTerminalScanStatus,
  type ScanListItem,
  type ScanOut,
} from "@/lib/api/types";
import { formatIst, formatSessionDate, pluralize } from "@/lib/format";
import { useAsync } from "@/lib/hooks/use-async";

const SCAN_HISTORY_PAGE_SIZE = 10;

function scanIdFromLocation(): string | null {
  if (typeof window === "undefined") return null;
  return new URLSearchParams(window.location.search).get("scanId");
}

function replaceScanInUrl(scanId: string) {
  const url = new URL(window.location.href);
  url.searchParams.set("scanId", scanId);
  window.history.replaceState(null, "", url);
}

export function ScansClient() {
  const history = useAsync((signal) => listScans({ signal }), []);

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [scan, setScan] = useState<ScanOut | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [bbPeriod, setBbPeriod] = useState("20");
  const [bbStdDev, setBbStdDev] = useState(2.5);
  const [refining, setRefining] = useState(false);
  const [refinementNotice, setRefinementNotice] = useState<string | null>(null);
  const [refinementError, setRefinementError] = useState<string | null>(null);
  const [historyPage, setHistoryPage] = useState(1);

  const load = useCallback(async (scanId: string | null) => {
    setLoading(true);
    setError(null);
    try {
      const result = scanId ? await getScan(scanId) : await getLatestScan();
      setScan(result);
      setSelectedId(result.id);
      replaceScanInUrl(result.id);
      setBbPeriod(String(result.settings.bbPeriod));
      setBbStdDev((current) => Math.max(current, result.settings.bbStdDev));
    } catch (caught) {
      // 404 from `/scans/latest` simply means nothing has been scanned yet.
      if (!scanId && isApiError(caught) && caught.status === 404) {
        setScan(null);
      } else {
        setError(errorMessage(caught));
        setScan(null);
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load(scanIdFromLocation());
  }, [load]);

  const scanRunning = Boolean(scan && !isTerminalScanStatus(scan.status));
  const scans = history.data?.scans ?? [];
  const historyPageCount = Math.max(
    1,
    Math.ceil(scans.length / SCAN_HISTORY_PAGE_SIZE),
  );
  const currentHistoryPage = Math.min(historyPage, historyPageCount);
  const visibleScans = scans.slice(
    (currentHistoryPage - 1) * SCAN_HISTORY_PAGE_SIZE,
    currentHistoryPage * SCAN_HISTORY_PAGE_SIZE,
  );

  const refineMatches = useCallback(async () => {
    if (!scan || scan.matches.length === 0) return;
    const deviation = Math.max(bbStdDev, scan.settings.bbStdDev);
    const period = Number(bbPeriod);
    if (!Number.isInteger(period) || period < 2 || period > 500) return;
    setRefining(true);
    setRefinementError(null);
    setRefinementNotice(null);
    try {
      const result = await createScan({
        strategyId: scan.strategyId,
        instrumentKeys: scan.matches.map((match) => match.instrumentKey),
        sync: false,
        lookbackSessions: scan.settings.lookbackSessions,
        comparisonBars: scan.settings.comparisonBars,
        bbPeriod: period,
        bbStdDev: deviation,
        minimumFastLanes: scan.settings.minimumFastLanes,
      });
      if (result.accepted) {
        await load(result.pending.id);
        setRefinementNotice(
          "Refinement is running from stored candles. Refresh results when it completes.",
        );
      } else {
        setScan(result.scan);
        setSelectedId(result.scan.id);
        replaceScanInUrl(result.scan.id);
        setRefinementNotice(
          `${result.scan.summary.matched} of ${result.scan.summary.scanned} candidates remain at ${deviation.toFixed(1)} sigma and a ${period}-session band.`,
        );
      }
      void history.reload();
    } catch (caught) {
      setRefinementError(errorMessage(caught));
    } finally {
      setRefining(false);
    }
  }, [bbPeriod, bbStdDev, history, load, scan]);

  return (
    <div className="workspace">
      <PageHeader
        title="Scan explorer"
        description="Compare completed runs, refine qualifying setups and inspect the evidence behind every match."
        actions={
          <div className="flex items-center gap-2">
            {scanRunning ? (
              <Badge
                variant="outline"
                className="gap-1.5 border-primary/30 text-primary"
              >
                <Loader2 aria-hidden="true" className="size-3 animate-spin" />
                Live scan
              </Badge>
            ) : null}
            <Button asChild>
              <Link href="/">
                <Play aria-hidden="true" />
                Run new scan
              </Link>
            </Button>
          </div>
        }
      />

      <ScanOverview scan={scan} loading={loading} />

      <div className="grid items-start gap-4 xl:grid-cols-[17rem_minmax(0,1fr)]">
        <Card className="max-h-[22rem] overflow-y-auto xl:sticky xl:top-20 xl:max-h-[calc(100dvh-6rem)]">
          <CardHeader>
            <div className="flex items-center justify-between gap-3">
              <div>
                <CardTitle>Activity ledger</CardTitle>
                <CardDescription className="mt-1">
                  {scans.length > 0
                    ? `${pluralize(scans.length, "run")} available`
                    : "No stored runs"}
                </CardDescription>
              </div>
              <History
                aria-hidden="true"
                className="size-5 text-muted-foreground"
              />
            </div>
          </CardHeader>
          <CardContent className="border-t border-border pt-4">
            {history.loading ? (
              <SkeletonBlock lines={5} label="Loading scan history" />
            ) : history.error ? (
              <ErrorState
                message={history.error}
                onRetry={() => void history.reload()}
              />
            ) : scans.length === 0 ? (
              <EmptyState
                icon={<History className="size-8" />}
                title="No scans stored"
                description="Run a scan from the dashboard, or upload a CSV, and it will appear here."
                action={
                  <Button asChild>
                    <Link href="/">Run a scan</Link>
                  </Button>
                }
              />
            ) : (
              <div className="space-y-3">
                <ul className="space-y-1.5">
                  {visibleScans.map((item) => (
                    <li key={item.id}>
                      <ScanHistoryButton
                        item={item}
                        active={item.id === selectedId}
                        onSelect={() => void load(item.id)}
                      />
                    </li>
                  ))}
                </ul>
                <TablePagination
                  page={currentHistoryPage}
                  totalItems={scans.length}
                  pageSize={SCAN_HISTORY_PAGE_SIZE}
                  onPageChange={setHistoryPage}
                  itemLabel="runs"
                />
              </div>
            )}
          </CardContent>
        </Card>

        <div className="min-w-0 space-y-4">
          {loading ? (
            <Card>
              <CardContent className="pt-6">
                <SkeletonBlock lines={8} label="Loading scan results" />
              </CardContent>
            </Card>
          ) : error ? (
            <ErrorState
              title="Could not load this scan"
              message={error}
              onRetry={() => void load(selectedId)}
            />
          ) : scan ? (
            <>
              <section
                className="data-surface flex flex-wrap items-center justify-between gap-3 p-3"
                aria-label="Selected scan actions"
              >
                <div className="min-w-0">
                  <p className="text-xs font-medium uppercase text-muted-foreground">
                    Selected run
                  </p>
                  <p className="mt-0.5 truncate text-sm font-semibold">
                    {scan.strategyName} · {formatSessionDate(scan.asOfSession)}
                  </p>
                </div>
                <div className="flex flex-wrap gap-2">
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => {
                      void load(scan.id);
                      void history.reload();
                    }}
                  >
                    <RefreshCw aria-hidden="true" />
                    Refresh selected
                  </Button>
                  <Button asChild variant="outline" size="sm">
                    <Link href={`/diagnostics?scanId=${scan.id}`}>
                      <ClipboardList aria-hidden="true" />
                      Audit exclusions
                    </Link>
                  </Button>
                </div>
              </section>
              {scan.strategyId === "purple_setup" ? (
                <MatchRefinement
                  scan={scan}
                  bbPeriod={bbPeriod}
                  bbStdDev={bbStdDev}
                  refining={refining}
                  notice={refinementNotice}
                  error={refinementError}
                  onPeriodChange={setBbPeriod}
                  onDeviationChange={setBbStdDev}
                  onRefine={() => void refineMatches()}
                />
              ) : null}
              <ScanResultView scan={scan} />
            </>
          ) : (
            <EmptyState
              icon={<History className="size-8" />}
              title="No scan has run yet"
              description="Run a scan from the dashboard to populate this page, or upload a combined CSV on the CSV fallback page."
              action={
                <Button asChild>
                  <Link href="/">Run a scan</Link>
                </Button>
              }
            />
          )}

          {scan ? (
            <details className="group border-y border-border">
              <summary className="cursor-pointer px-1 py-3 text-sm font-semibold marker:text-primary hover:text-primary">
                Strategy rules and assumptions
              </summary>
              <div className="border-t border-border pt-4">
                <StrategySummary
                  key={scan.strategyId}
                  strategyId={scan.strategyId}
                  comparisonBars={scan.settings.comparisonBars}
                  minimumFastLanes={scan.settings.minimumFastLanes}
                  lookbackSessions={scan.settings.lookbackSessions}
                  fastEma={scan.settings.fastEma}
                  slowEma={scan.settings.slowEma}
                  averageType={scan.settings.averageType}
                />
              </div>
            </details>
          ) : null}
        </div>
      </div>
    </div>
  );
}

function MatchRefinement({
  scan,
  bbPeriod,
  bbStdDev,
  refining,
  notice,
  error,
  onPeriodChange,
  onDeviationChange,
  onRefine,
}: {
  scan: ScanOut;
  bbPeriod: string;
  bbStdDev: number;
  refining: boolean;
  notice: string | null;
  error: string | null;
  onPeriodChange: (value: string) => void;
  onDeviationChange: (value: number) => void;
  onRefine: () => void;
}) {
  const availableDeviations = Array.from(
    new Set([scan.settings.bbStdDev, 2.5, 3, 3.5]),
  )
    .filter((value) => value >= scan.settings.bbStdDev)
    .sort((left, right) => left - right);
  const effectiveDeviation = availableDeviations.includes(bbStdDev)
    ? bbStdDev
    : availableDeviations[0];
  const parsedPeriod = Number(bbPeriod);
  const periodIsValid =
    bbPeriod.trim() !== "" &&
    Number.isInteger(parsedPeriod) &&
    parsedPeriod >= 2 &&
    parsedPeriod <= 500;
  const canRefine =
    scan.matches.length > 0 &&
    isTerminalScanStatus(scan.status) &&
    scan.status !== "FAILED";

  if (!canRefine) return null;

  return (
    <section
      className="border-y border-border bg-secondary/35 px-5 py-4"
      aria-label="Match refinement"
    >
      <div className="flex flex-col gap-4 xl:flex-row xl:items-end xl:justify-between">
        <div className="min-w-0">
          <div className="flex items-center gap-2 text-sm font-semibold">
            <SlidersHorizontal
              aria-hidden="true"
              className="size-4 text-primary"
            />
            Refine matched symbols
          </div>
          <p className="mt-1 text-xs text-muted-foreground">
            {pluralize(scan.matches.length, "candidate")} from this run. Wider
            bands keep only larger extensions; period controls the band
            lookback.
          </p>
        </div>
        <div className="flex flex-wrap items-end gap-3">
          <label
            className="grid gap-1.5 text-xs font-medium text-muted-foreground"
            htmlFor="refinement-period"
          >
            Band period
            <input
              id="refinement-period"
              type="number"
              min={2}
              max={500}
              step={1}
              inputMode="numeric"
              value={bbPeriod}
              onChange={(event) => onPeriodChange(event.target.value)}
              aria-invalid={!periodIsValid}
              disabled={refining}
              className="h-11 w-28 rounded-md border border-input bg-background px-3 text-sm font-medium text-foreground shadow-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
            />
          </label>
          <label
            className="grid gap-1.5 text-xs font-medium text-muted-foreground"
            htmlFor="refinement-deviation"
          >
            Bollinger deviation
            <Select
              id="refinement-deviation"
              value={effectiveDeviation}
              onChange={(event) =>
                onDeviationChange(Number(event.target.value))
              }
              disabled={refining}
              className="h-11 min-w-32 rounded-md border border-input bg-background px-3 text-sm font-medium text-foreground shadow-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              {availableDeviations.map((value) => (
                <option key={value} value={value}>
                  {value.toFixed(1)} sigma
                </option>
              ))}
            </Select>
          </label>
          <Button onClick={onRefine} disabled={refining || !periodIsValid}>
            {refining ? (
              <Loader2 aria-hidden="true" className="animate-spin" />
            ) : (
              <Target aria-hidden="true" />
            )}
            {refining ? "Refining" : "Recheck matches"}
          </Button>
        </div>
      </div>
      {notice ? (
        <p className="mt-3 text-xs font-medium text-success">{notice}</p>
      ) : null}
      {error ? (
        <p className="mt-3 text-xs font-medium text-destructive">{error}</p>
      ) : null}
    </section>
  );
}

function ScanOverview({
  scan,
  loading,
}: {
  scan: ScanOut | null;
  loading: boolean;
}) {
  const status = scan?.status ?? "NO RUN";
  const statusTone =
    status === "COMPLETED"
      ? "success"
      : status === "PARTIAL"
        ? "warning"
        : status === "FAILED"
          ? "destructive"
          : "outline";

  return (
    <section aria-label="Selected scan overview" className="data-surface">
      <div className="grid divide-y divide-border sm:grid-cols-2 sm:divide-x sm:divide-y-0 xl:grid-cols-4">
        <ScanMetric
          icon={<Activity aria-hidden="true" />}
          label="Run status"
          value={loading ? "Loading" : status}
          detail={scan?.watchlistName ?? "No watchlist selected"}
          tone={statusTone}
        />
        <ScanMetric
          icon={<Target aria-hidden="true" />}
          label="Qualified setups"
          value={scan ? pluralize(scan.summary.matched, "match") : "-"}
          detail={
            scan
              ? `Across ${pluralize(scan.summary.scanned, "symbol")} evaluated`
              : "Awaiting a scan run"
          }
          tone={scan?.summary.matched ? "success" : "neutral"}
        />
        <ScanMetric
          icon={<Layers3 aria-hidden="true" />}
          label="Coverage"
          value={
            scan ? `${scan.summary.scanned} / ${scan.summary.requested}` : "-"
          }
          detail={
            scan
              ? `${pluralize(scan.summary.invalid, "symbol")} invalid or skipped`
              : "Requested / scanned"
          }
          tone={scan?.summary.invalid ? "warning" : "neutral"}
        />
        <ScanMetric
          icon={<CalendarDays aria-hidden="true" />}
          label="As-of session"
          value={scan ? formatSessionDate(scan.asOfSession) : "-"}
          detail={
            scan
              ? formatIst(scan.completedAt ?? scan.startedAt)
              : "No completed scan"
          }
        />
      </div>
    </section>
  );
}

function ScanMetric({
  icon,
  label,
  value,
  detail,
  tone = "neutral",
}: {
  icon: ReactNode;
  label: string;
  value: string;
  detail: string;
  tone?: "neutral" | "success" | "warning" | "destructive" | "outline";
}) {
  const toneClass =
    tone === "success"
      ? "text-success"
      : tone === "warning"
        ? "text-warning"
        : tone === "destructive"
          ? "text-destructive"
          : tone === "outline"
            ? "text-primary"
            : "text-muted-foreground";

  return (
    <div className="min-w-0 px-4 py-3">
      <div
        className={`mb-3 flex items-center gap-2 text-xs font-medium uppercase ${toneClass}`}
      >
        <span className="flex size-7 items-center justify-center rounded-md bg-muted">
          {icon}
        </span>
        {label}
      </div>
      <p className="tabular truncate text-lg font-semibold">{value}</p>
      <p className="mt-1 truncate text-xs text-muted-foreground">{detail}</p>
    </div>
  );
}

function ScanHistoryButton({
  item,
  active,
  onSelect,
}: {
  item: ScanListItem;
  active: boolean;
  onSelect: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-current={active ? "true" : undefined}
      className={`w-full border-l-2 px-3 py-2.5 text-left text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 ${
        active
          ? "border-primary bg-secondary text-secondary-foreground"
          : "border-transparent hover:bg-accent hover:text-accent-foreground"
      }`}
    >
      <span className="flex flex-wrap items-center gap-2">
        <span className="tabular font-medium">
          {formatSessionDate(item.asOfSession)}
        </span>
        <Badge
          variant={
            item.status === "COMPLETED"
              ? "success"
              : item.status === "PARTIAL"
                ? "warning"
                : item.status === "FAILED"
                  ? "destructive"
                  : "outline"
          }
        >
          {item.status}
        </Badge>
      </span>
      <span className="mt-0.5 block text-xs text-muted-foreground">
        {item.symbolsMatched} matched of {item.symbolsScanned} scanned ·{" "}
        {item.source}
      </span>
      <span className="block text-xs font-medium text-foreground/80">
        {item.strategyName}
      </span>
      <span className="block text-xs text-muted-foreground">
        {formatIst(item.completedAt ?? item.startedAt)}
      </span>
      {item.watchlistName ? (
        <span className="block text-xs text-muted-foreground">
          {item.watchlistName}
        </span>
      ) : null}
    </button>
  );
}
