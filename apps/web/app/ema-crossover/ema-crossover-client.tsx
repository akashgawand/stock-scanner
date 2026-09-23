"use client";

import { useState } from "react";

import Link from "next/link";

import { CalendarDays, Database, Loader2, Play } from "lucide-react";

import {
  DEFAULT_CROSSOVER_FAST,
  DEFAULT_CROSSOVER_SLOW,
  EmaCrossoverSettings,
  emaCrossoverSettingsError,
} from "@/components/ema-crossover-settings";
import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { PageHeader } from "@/components/page-header";
import { ScanProgress } from "@/components/scan-progress";
import { ScanResultView } from "@/components/scan-result-view";
import { SessionWarning } from "@/components/session-warning";
import { StrategySummary } from "@/components/strategy-summary";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { SkeletonBlock } from "@/components/ui/skeleton";
import { errorMessage } from "@/lib/api/client";
import {
  getDataStatus,
  listWatchlistSummaries,
  syncData,
} from "@/lib/api/endpoints";
import type { CrossDirection } from "@/lib/api/types";
import { formatSessionDate, pluralize } from "@/lib/format";
import { useAsync } from "@/lib/hooks/use-async";
import { useScanRunner } from "@/lib/hooks/use-scan-runner";
import { useSelectedWatchlist } from "@/lib/hooks/use-selected-watchlist";

/** Backend bounds for `lookbackSessions`. */
const MIN_LOOKBACK = 1;
const MAX_LOOKBACK = 30;
const DEFAULT_LOOKBACK = "5";

function lookbackError(value: string): string | null {
  const parsed = Number(value);
  if (
    !Number.isInteger(parsed) ||
    parsed < MIN_LOOKBACK ||
    parsed > MAX_LOOKBACK
  ) {
    return `The window must be a whole number from ${MIN_LOOKBACK} to ${MAX_LOOKBACK}.`;
  }
  return null;
}

/**
 * A dedicated page for one strategy: pick two EMA lengths, a direction and a
 * timeframe, and get back the symbols that crossed inside the window.
 *
 * It deliberately does not reuse the command centre's strategy dropdown. The
 * whole point is that every control on this page belongs to this one scan, so
 * nothing has to be disabled or explained away.
 */
export function EmaCrossoverClient() {
  const { watchlistId, setWatchlistId, hydrated } = useSelectedWatchlist();
  const [fastEma, setFastEma] = useState(DEFAULT_CROSSOVER_FAST);
  const [slowEma, setSlowEma] = useState(DEFAULT_CROSSOVER_SLOW);
  const [direction, setDirection] = useState<CrossDirection>("above");
  const [timeframe, setTimeframe] = useState<"day" | "week">("day");
  const [lookback, setLookback] = useState(DEFAULT_LOOKBACK);
  const [syncing, setSyncing] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionNotice, setActionNotice] = useState<string | null>(null);

  const watchlists = useAsync(
    (signal) => listWatchlistSummaries({ signal }),
    [],
  );
  const allWatchlists = watchlists.data?.watchlists ?? [];
  const selected =
    allWatchlists.find((entry) => entry.id === watchlistId) ??
    allWatchlists[0] ??
    null;
  const effectiveWatchlistId = selected?.id ?? null;
  const dataStatus = useAsync(
    (signal) => getDataStatus(effectiveWatchlistId, timeframe, { signal }),
    [effectiveWatchlistId, hydrated, timeframe],
    hydrated && effectiveWatchlistId !== null,
  );

  const scanRunner = useScanRunner({
    onComplete: () => void dataStatus.reload(),
  });

  const settingsError = emaCrossoverSettingsError(fastEma, slowEma);
  const windowError = lookbackError(lookback);
  const inputsValid = settingsError === null && windowError === null;
  const barLabel = timeframe === "week" ? "week" : "session";
  const busy = scanRunner.isRunning || syncing;

  const dataAvailable = Boolean(
    dataStatus.data?.latestCompletedSession &&
    dataStatus.data.instruments.some((instrument) => !instrument.stale),
  );

  async function handleSyncData() {
    setSyncing(true);
    setActionError(null);
    setActionNotice(null);
    try {
      const result = await syncData({
        watchlistId: effectiveWatchlistId,
        timeframe,
      });
      await dataStatus.reload();
      setActionNotice(
        result.accepted
          ? `The ${timeframe === "week" ? "weekly" : "daily"} sync is running in the background. Watch its progress on the command centre.`
          : `Synced ${result.sync.synced} of ${result.sync.requested} symbols and upserted ${result.sync.candlesUpserted} candles.`,
      );
    } catch (error) {
      setActionError(errorMessage(error));
    } finally {
      setSyncing(false);
    }
  }

  async function handleRunScan() {
    if (!inputsValid || !effectiveWatchlistId) return;
    setActionError(null);
    setActionNotice(null);
    await scanRunner.start({
      watchlistId: effectiveWatchlistId,
      strategyId: "ema_crossover",
      sync: false,
      timeframe,
      crossDirection: direction,
      fastEma: Number(fastEma),
      slowEma: Number(slowEma),
      lookbackSessions: Number(lookback),
    });
  }

  const scan = scanRunner.state.scan;

  return (
    <div className="workspace">
      <PageHeader
        title="EMA crossover"
        description="Configure, validate and run a daily or weekly EMA cross from one compact workspace."
        actions={
          <>
            <Button asChild variant="outline" size="sm">
              <Link href="/strategy-library#ema_crossover">Strategy guide</Link>
            </Button>
            <Button asChild variant="outline" size="sm">
              <Link href="/scans">Scan history</Link>
            </Button>
          </>
        }
      />

      <SessionWarning status={dataStatus.data} />

      <section
        className="data-surface grid divide-y divide-border sm:grid-cols-2 sm:divide-x sm:divide-y-0 xl:grid-cols-4"
        aria-label="EMA crossover run summary"
      >
        <OperationalMetric
          label="Universe"
          value={selected?.name ?? "Not selected"}
          detail={
            selected
              ? pluralize(selected.instrumentCount, "symbol")
              : "Choose a universe"
          }
        />
        <OperationalMetric
          label="Signal"
          value={direction === "above" ? "Bullish cross" : "Bearish cross"}
          detail={`EMA ${fastEma} / EMA ${slowEma}`}
        />
        <OperationalMetric
          label="Candles"
          value={timeframe === "week" ? "Weekly" : "Daily"}
          detail={`${lookback} completed ${barLabel}s`}
        />
        <OperationalMetric
          label="Stored data"
          value={formatSessionDate(dataStatus.data?.latestCompletedSession)}
          detail={
            dataAvailable
              ? "Usable candles available"
              : "Sync required or incomplete"
          }
        />
      </section>

      <Card className="border-primary/40">
        <CardHeader className="border-b border-border/70 pb-4">
          <CardTitle>Scan controls</CardTitle>
          <CardDescription>
            The scan reads stored {timeframe === "week" ? "weekly" : "daily"}{" "}
            candles. Sync first if the data below is stale.
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-6 pt-5 lg:grid-cols-[minmax(0,1fr)_16rem]">
          <div className="space-y-5">
            {watchlists.loading ? (
              <SkeletonBlock lines={3} label="Loading watchlists" />
            ) : watchlists.error ? (
              <ErrorState
                title="Could not load watchlists"
                message={watchlists.error}
                onRetry={() => void watchlists.reload()}
              />
            ) : allWatchlists.length === 0 ? (
              <EmptyState
                title="No watchlists yet"
                description="Create a watchlist and add NSE symbols before scanning for crossovers."
                action={
                  <Button asChild>
                    <Link href="/watchlists">Create a watchlist</Link>
                  </Button>
                }
              />
            ) : (
              <div className="max-w-md space-y-1.5">
                <Label htmlFor="crossover-watchlist">Scan universe</Label>
                <Select
                  id="crossover-watchlist"
                  value={effectiveWatchlistId ?? ""}
                  onChange={(event) =>
                    setWatchlistId(Number(event.target.value))
                  }
                  disabled={busy}
                >
                  {allWatchlists.map((entry) => (
                    <option key={entry.id} value={entry.id}>
                      {entry.name}
                    </option>
                  ))}
                </Select>
              </div>
            )}

            <EmaCrossoverSettings
              idPrefix="crossover"
              fastValue={fastEma}
              slowValue={slowEma}
              direction={direction}
              timeframe={timeframe}
              onFastChange={setFastEma}
              onSlowChange={setSlowEma}
              onDirectionChange={setDirection}
              onTimeframeChange={setTimeframe}
              disabled={busy}
            />

            <div className="max-w-xs space-y-1.5">
              <Label htmlFor="crossover-lookback">
                Completed {barLabel}s to check
              </Label>
              <Input
                id="crossover-lookback"
                type="number"
                min={MIN_LOOKBACK}
                max={MAX_LOOKBACK}
                step={1}
                inputMode="numeric"
                value={lookback}
                onChange={(event) => setLookback(event.target.value)}
                disabled={busy}
                aria-invalid={Boolean(windowError)}
                aria-describedby={
                  windowError ? "crossover-lookback-error" : undefined
                }
              />
              {windowError ? (
                <p
                  id="crossover-lookback-error"
                  className="text-xs text-destructive"
                  role="alert"
                >
                  {windowError}
                </p>
              ) : (
                <p className="text-xs text-muted-foreground">
                  A symbol is reported when the cross happened on any of the
                  last {lookback} completed {barLabel}s.
                </p>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2 border-t border-border pt-4">
              <Button
                variant="outline"
                onClick={() => void handleSyncData()}
                disabled={busy || !effectiveWatchlistId}
              >
                {syncing ? (
                  <Loader2 aria-hidden="true" className="animate-spin" />
                ) : timeframe === "week" ? (
                  <CalendarDays aria-hidden="true" />
                ) : (
                  <Database aria-hidden="true" />
                )}
                Sync {timeframe === "week" ? "weekly" : "daily"}
              </Button>
              <Button
                onClick={() => void handleRunScan()}
                disabled={busy || !effectiveWatchlistId || !inputsValid}
                className="min-w-28"
              >
                {scanRunner.isRunning ? (
                  <Loader2 aria-hidden="true" className="animate-spin" />
                ) : (
                  <Play aria-hidden="true" />
                )}
                {scanRunner.isRunning ? "Scanning…" : "Run scan"}
              </Button>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => void dataStatus.reload()}
                disabled={!effectiveWatchlistId || dataStatus.loading || busy}
              >
                Refresh readiness
              </Button>
            </div>

            {effectiveWatchlistId && !dataAvailable && !dataStatus.loading ? (
              <Alert variant="warning" role="alert">
                <AlertTitle>
                  No usable {timeframe === "week" ? "weekly" : "daily"} candles
                  yet
                </AlertTitle>
                <AlertDescription>
                  Run Sync {timeframe === "week" ? "weekly" : "daily"} data for
                  this universe first — the scan only reads stored candles and
                  would report every symbol as a diagnostic.
                </AlertDescription>
              </Alert>
            ) : null}

            <div aria-live="polite" className="space-y-3">
              {actionNotice ? (
                <Alert variant="success" role="status">
                  <AlertTitle>Done</AlertTitle>
                  <AlertDescription>{actionNotice}</AlertDescription>
                </Alert>
              ) : null}
              {actionError ? (
                <ErrorState title="Action failed" message={actionError} />
              ) : null}
              <ScanProgress
                state={scanRunner.state}
                onCancel={scanRunner.cancel}
              />
            </div>
          </div>

          <aside className="border-t border-border pt-5 lg:border-l lg:border-t-0 lg:pl-6 lg:pt-0">
            <p className="text-xs font-semibold uppercase text-muted-foreground">
              Run profile
            </p>
            <dl className="mt-4 space-y-4 text-sm">
              <div>
                <dt className="text-muted-foreground">Averages</dt>
                <dd className="mt-1 font-mono font-medium">
                  EMA {fastEma} / EMA {slowEma}
                </dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Signal</dt>
                <dd className="mt-1 font-medium">
                  {direction === "above"
                    ? "Fast crosses above slow"
                    : "Fast crosses below slow"}
                </dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Candles</dt>
                <dd className="mt-1 font-medium">
                  Stored {timeframe === "week" ? "weekly" : "daily"}
                </dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Universe</dt>
                <dd className="mt-1 truncate font-medium">
                  {selected?.name ?? "Not selected"}
                </dd>
              </div>
              <div>
                <dt className="text-muted-foreground">
                  Latest completed {barLabel}
                </dt>
                <dd className="mt-1 font-medium">
                  {formatSessionDate(dataStatus.data?.latestCompletedSession)}
                </dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Symbols tracked</dt>
                <dd className="mt-1 font-medium">
                  {dataStatus.data
                    ? pluralize(dataStatus.data.instruments.length, "symbol")
                    : "—"}
                </dd>
              </div>
            </dl>
            <div className="mt-4 space-y-1 border-t border-border pt-3">
              <Button
                asChild
                variant="ghost"
                size="sm"
                className="w-full justify-start"
              >
                <Link href="/watchlists">Manage universe</Link>
              </Button>
              <Button
                asChild
                variant="ghost"
                size="sm"
                className="w-full justify-start"
              >
                <Link href="/diagnostics">Review exclusions</Link>
              </Button>
            </div>
          </aside>
        </CardContent>
      </Card>

      <StrategySummary
        strategyId="ema_crossover"
        fastEma={Number(fastEma) || undefined}
        slowEma={Number(slowEma) || undefined}
        crossDirection={direction}
        timeframe={timeframe}
        lookbackSessions={Number(lookback) || undefined}
      />

      {scan ? <ScanResultView scan={scan} /> : null}
    </div>
  );
}

function OperationalMetric({
  label,
  value,
  detail,
}: {
  label: string;
  value: string;
  detail: string;
}) {
  return (
    <div className="min-w-0 px-4 py-3">
      <p className="text-[0.6875rem] font-semibold uppercase text-muted-foreground">
        {label}
      </p>
      <p className="mt-1 truncate text-sm font-semibold">{value}</p>
      <p className="mt-0.5 truncate text-xs text-muted-foreground">{detail}</p>
    </div>
  );
}
