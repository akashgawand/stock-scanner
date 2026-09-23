"use client";

import { useCallback, useEffect, useState } from "react";
import type { ReactNode } from "react";

import Link from "next/link";

import {
  Activity,
  CalendarDays,
  CheckCircle2,
  Clock3,
  Database,
  Loader2,
  Play,
  RefreshCw,
  ScanSearch,
  ShieldCheck,
  Square,
} from "lucide-react";

import { ConnectionCard } from "@/components/connection-card";
import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import {
  DEFAULT_FAST_EMA,
  DEFAULT_SLOW_EMA,
  GoldenCrossSettings,
  goldenCrossSettingsError,
} from "@/components/golden-cross-settings";
import { PageHeader } from "@/components/page-header";
import { ScanProgress } from "@/components/scan-progress";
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
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { SkeletonBlock } from "@/components/ui/skeleton";
import { errorMessage, isApiError } from "@/lib/api/client";
import {
  getAuthStatus,
  getActiveDataSync,
  getDataStatus,
  getLatestScan,
  listStrategies,
  listWatchlistSummaries,
  refreshInstruments,
  stopDataSync,
  syncData,
} from "@/lib/api/endpoints";
import {
  isTerminalDataSyncStatus,
  type DataSyncRunOut,
  type ScanOut,
  type StrategyId,
} from "@/lib/api/types";
import {
  formatIst,
  formatIstTime,
  formatSessionDate,
  pluralize,
} from "@/lib/format";
import { useAsync } from "@/lib/hooks/use-async";
import { useScanRunner } from "@/lib/hooks/use-scan-runner";
import { useSelectedWatchlist } from "@/lib/hooks/use-selected-watchlist";

type ActionName = "instruments" | "sync" | null;

export function DashboardClient() {
  const { watchlistId, setWatchlistId, hydrated } = useSelectedWatchlist();
  const [strategyId, setStrategyId] = useState<StrategyId>("purple_setup");
  const [relativeStrengthLookback, setRelativeStrengthLookback] = useState("1");
  const [chosenTimeframe, setChosenTimeframe] = useState<"day" | "week">("day");
  const isSwingConfluence = (
    ["swing_confluence", "minervini_vcp", "j_law_confluence"] as StrategyId[]
  ).includes(strategyId);

  const auth = useAsync((signal) => getAuthStatus({ signal }), []);
  const watchlists = useAsync(
    (signal) => listWatchlistSummaries({ signal }),
    [],
  );
  const strategies = useAsync((signal) => listStrategies({ signal }), []);

  // The catalog is the authority on which candles a strategy reads. Hard-coding
  // that here means every new weekly strategy silently reports itself as daily.
  const selectedStrategy = strategies.data?.strategies.find(
    (strategy) => strategy.id === strategyId,
  );
  const timeframeSelectable = selectedStrategy?.timeframeSelectable ?? false;
  const timeframe: "day" | "week" = timeframeSelectable
    ? chosenTimeframe
    : (selectedStrategy?.timeframe ?? "day");
  const allWatchlists = watchlists.data?.watchlists ?? [];
  const selected =
    allWatchlists.find((entry) => entry.id === watchlistId) ??
    allWatchlists[0] ??
    null;
  const effectiveWatchlistId = selected?.id ?? null;
  const universeResolved = hydrated && !watchlists.loading;
  const dataStatus = useAsync(
    (signal) => getDataStatus(effectiveWatchlistId, timeframe, { signal }),
    [effectiveWatchlistId, timeframe],
    universeResolved,
  );
  const weeklyConfluenceStatus = useAsync(
    (signal) => getDataStatus(effectiveWatchlistId, "week", { signal }),
    [effectiveWatchlistId, isSwingConfluence],
    universeResolved && isSwingConfluence,
  );
  const activeSync = useAsync<DataSyncRunOut | null>(
    async (signal) => {
      try {
        return await getActiveDataSync(effectiveWatchlistId, { signal });
      } catch (error) {
        if (isApiError(error) && error.status === 404) return null;
        throw error;
      }
    },
    [effectiveWatchlistId],
    universeResolved,
  );
  const latestScan = useAsync<ScanOut | null>(async (signal) => {
    try {
      return await getLatestScan({ signal });
    } catch (error) {
      // No scan has ever run — an empty state, not a failure.
      if (isApiError(error) && error.status === 404) return null;
      throw error;
    }
  }, []);

  const [runningAction, setRunningAction] = useState<ActionName>(null);
  const [syncingTimeframe, setSyncingTimeframe] = useState<
    "day" | "week" | null
  >(null);
  const [fastEma, setFastEma] = useState(DEFAULT_FAST_EMA);
  const [slowEma, setSlowEma] = useState(DEFAULT_SLOW_EMA);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionNotice, setActionNotice] = useState<string | null>(null);
  const [activityRefreshing, setActivityRefreshing] = useState(false);
  const [activityCheckedAt, setActivityCheckedAt] = useState<Date | null>(null);

  const scanRunner = useScanRunner({
    autoPoll: false,
    onComplete: () => {
      void latestScan.reload();
      void dataStatus.reload();
      if (isSwingConfluence) void weeklyConfluenceStatus.reload();
    },
  });

  const reloadActiveSync = activeSync.reload;
  const reloadDataStatus = dataStatus.reload;
  const reloadWeeklyConfluenceStatus = weeklyConfluenceStatus.reload;
  const reloadLatestScan = latestScan.reload;
  const syncRunning = Boolean(
    activeSync.data && !isTerminalDataSyncStatus(activeSync.data.status),
  );
  const remoteScanRunning = Boolean(
    latestScan.data && ["PENDING", "RUNNING"].includes(latestScan.data.status),
  );
  const busy = runningAction !== null || scanRunner.isRunning || syncRunning;
  const emaError = goldenCrossSettingsError(fastEma, slowEma);
  const scanSettingsValid =
    strategyId !== "ema_golden_cross" || emaError === null;
  const primaryDataReady = Boolean(
    effectiveWatchlistId &&
    dataStatus.data?.latestCompletedSession &&
    dataStatus.data.instruments.length &&
    dataStatus.data.instruments.every((instrument) => !instrument.stale),
  );
  const primaryDataAvailable = Boolean(
    effectiveWatchlistId &&
    dataStatus.data?.latestCompletedSession &&
    dataStatus.data.instruments.some((instrument) => !instrument.stale),
  );
  const confluenceWeeklyReady = Boolean(
    effectiveWatchlistId &&
    weeklyConfluenceStatus.data?.latestCompletedSession &&
    weeklyConfluenceStatus.data.instruments.length &&
    weeklyConfluenceStatus.data.instruments.every(
      (instrument) => !instrument.stale,
    ),
  );
  const confluenceWeeklyAvailable = Boolean(
    effectiveWatchlistId &&
    weeklyConfluenceStatus.data?.latestCompletedSession &&
    weeklyConfluenceStatus.data.instruments.some(
      (instrument) => !instrument.stale,
    ),
  );
  const dataReady =
    primaryDataReady && (!isSwingConfluence || confluenceWeeklyReady);
  const requiredDataMissing =
    timeframe === "week"
      ? !primaryDataAvailable
      : isSwingConfluence
        ? !primaryDataAvailable || !confluenceWeeklyAvailable
        : false;
  const scanDataLabel = isSwingConfluence
    ? "daily + weekly"
    : timeframe === "week"
      ? "weekly"
      : "daily";

  const runAction = useCallback(
    async (name: Exclude<ActionName, null>, action: () => Promise<string>) => {
      setRunningAction(name);
      setActionError(null);
      setActionNotice(null);
      try {
        setActionNotice(await action());
      } catch (error) {
        setActionError(errorMessage(error));
      } finally {
        setRunningAction(null);
      }
    },
    [],
  );

  const refreshActivity = useCallback(async () => {
    setActivityRefreshing(true);
    await Promise.all([
      reloadActiveSync(),
      reloadLatestScan(),
      reloadDataStatus(),
      ...(isSwingConfluence ? [reloadWeeklyConfluenceStatus()] : []),
    ]);
    setActivityCheckedAt(new Date());
    setActivityRefreshing(false);
  }, [
    isSwingConfluence,
    reloadActiveSync,
    reloadDataStatus,
    reloadLatestScan,
    reloadWeeklyConfluenceStatus,
  ]);

  async function handleRefreshInstruments() {
    await runAction("instruments", async () => {
      const response = await refreshInstruments();
      await dataStatus.reload();
      if (isSwingConfluence) await weeklyConfluenceStatus.reload();
      return `Instrument master refreshed from ${response.provider}: ${response.stored} of ${response.total} instruments stored at ${formatIst(response.refreshedAt)}.`;
    });
  }

  async function handleSyncData(syncTimeframe: "day" | "week") {
    setSyncingTimeframe(syncTimeframe);
    await runAction("sync", async () => {
      const result = await syncData({
        watchlistId: effectiveWatchlistId,
        timeframe: syncTimeframe,
      });
      if (result.accepted) {
        await activeSync.reload();
        return `${syncTimeframe === "week" ? "Weekly" : "Daily"} data sync is running in the background. Progress is available in Operations activity.`;
      }
      const response: {
        requested: number;
        synced: number;
        failed: number;
        candlesUpserted: number;
      } | null = result.sync;
      if (!response) throw new Error("The data sync did not return a result.");
      const refreshedStatus = await getDataStatus(
        effectiveWatchlistId,
        syncTimeframe,
      );
      if (syncTimeframe === "week" && isSwingConfluence) {
        await weeklyConfluenceStatus.reload();
      } else {
        await dataStatus.reload();
      }
      const failureNote =
        response.failed > 0
          ? ` ${pluralize(response.failed, "symbol")} failed — open Diagnostics after the next scan for the reasons.`
          : "";
      return `Synced ${response.synced} of ${response.requested} symbols and upserted ${response.candlesUpserted} ${syncTimeframe === "week" ? "weekly" : "daily"} candles. Latest completed ${syncTimeframe}: ${formatSessionDate(refreshedStatus.latestCompletedSession)}.${failureNote}`;
    });
    setSyncingTimeframe(null);
  }

  async function handleStopSync() {
    const sync = activeSync.data;
    if (!sync) return;
    await runAction("sync", async () => {
      const result = await stopDataSync(sync.id);
      await activeSync.reload();
      return `Sync stopped at ${result.synced} of ${result.requested} symbols. Stored candles remain available.`;
    });
  }

  async function handleRunScan() {
    if (!scanSettingsValid) return;
    setActionError(null);
    setActionNotice(null);
    const result = await scanRunner.start({
      watchlistId: effectiveWatchlistId,
      sync: false,
      strategyId,
      lookbackSessions:
        strategyId === "relative_strength_breakout"
          ? Number(relativeStrengthLookback)
          : undefined,
      fastEma: strategyId === "ema_golden_cross" ? Number(fastEma) : undefined,
      slowEma: strategyId === "ema_golden_cross" ? Number(slowEma) : undefined,
      timeframe: timeframeSelectable ? timeframe : undefined,
    });
    if (result === null) void reloadLatestScan();
  }

  return (
    <div className="workspace">
      <PageHeader
        title="Command center"
        description="Monitor market-data readiness and run the selected strategy across completed NSE sessions."
        actions={
          <Button
            onClick={() => void handleRunScan()}
            disabled={
              busy ||
              !effectiveWatchlistId ||
              !scanSettingsValid ||
              requiredDataMissing
            }
            className="min-w-32"
          >
            {scanRunner.isRunning ? (
              <Loader2 aria-hidden="true" className="animate-spin" />
            ) : (
              <Play aria-hidden="true" />
            )}
            {scanRunner.isRunning
              ? `Scanning ${scanDataLabel} data…`
              : `Run ${scanDataLabel} scan`}
          </Button>
        }
      />

      <SessionWarning status={dataStatus.data} />

      <section className="data-surface" aria-label="Operations overview">
        <div className="grid divide-y divide-border sm:grid-cols-2 sm:divide-x sm:divide-y-0 xl:grid-cols-4">
          <OverviewMetric
            icon={<Database aria-hidden="true" />}
            label="Scan universe"
            value={
              selected
                ? pluralize(selected.instrumentCount, "symbol")
                : "No universe"
            }
            detail={selected?.name ?? "Choose a universe to begin"}
          />
          <OverviewMetric
            icon={<ShieldCheck aria-hidden="true" />}
            label="Data health"
            value={dataReady ? "Current" : "Needs review"}
            detail={
              dataReady
                ? "Stored candles are ready to scan"
                : "Scan remains stored-data only"
            }
            tone={dataReady ? "success" : "warning"}
          />
          <OverviewMetric
            icon={<Activity aria-hidden="true" />}
            label="Background work"
            value={syncRunning || remoteScanRunning ? "Running" : "Idle"}
            detail={
              syncRunning
                ? "Candle sync in progress"
                : remoteScanRunning
                  ? "Scan in progress"
                  : "No active jobs"
            }
            tone={syncRunning || remoteScanRunning ? "primary" : "neutral"}
          />
          <OverviewMetric
            icon={<ScanSearch aria-hidden="true" />}
            label="Last result"
            value={
              latestScan.data
                ? pluralize(latestScan.data.summary.matched, "match")
                : "No scans"
            }
            detail={
              latestScan.data
                ? `${latestScan.data.summary.scanned} symbols evaluated`
                : "Run your first stored-data scan"
            }
          />
        </div>
      </section>

      {watchlists.error ? (
        <ErrorState
          title="Could not load universes"
          message={watchlists.error}
          onRetry={() => void watchlists.reload()}
        />
      ) : null}

      <section
        className="data-surface flex flex-col gap-4 p-4 2xl:flex-row 2xl:items-end"
        aria-label="Scan workspace controls"
      >
        <div className="grid min-w-0 flex-1 gap-3 sm:grid-cols-2 lg:grid-cols-[minmax(12rem,1fr)_minmax(14rem,1.35fr)_minmax(8rem,0.65fr)]">
          <div className="space-y-1.5">
            <Label htmlFor="dashboard-watchlist">Universe</Label>
            <Select
              id="dashboard-watchlist"
              value={effectiveWatchlistId ?? ""}
              onChange={(event) => setWatchlistId(Number(event.target.value))}
              disabled={
                busy || watchlists.loading || allWatchlists.length === 0
              }
            >
              {allWatchlists.length === 0 ? (
                <option value="">No universes</option>
              ) : null}
              {allWatchlists.map((entry) => (
                <option key={entry.id} value={entry.id}>
                  {entry.name} ({entry.instrumentCount})
                </option>
              ))}
            </Select>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="dashboard-strategy">Strategy</Label>
            <Select
              id="dashboard-strategy"
              value={strategyId}
              onChange={(event) =>
                setStrategyId(event.target.value as StrategyId)
              }
              disabled={busy || strategies.loading}
            >
              {(strategies.data?.strategies ?? []).map((strategy) => (
                <option key={strategy.id} value={strategy.id}>
                  {strategy.name}
                </option>
              ))}
            </Select>
          </div>

          {timeframeSelectable ? (
            <div className="space-y-1.5">
              <Label htmlFor="dashboard-timeframe">Candles</Label>
              <Select
                id="dashboard-timeframe"
                value={chosenTimeframe}
                onChange={(event) =>
                  setChosenTimeframe(event.target.value as "day" | "week")
                }
                disabled={busy}
              >
                <option value="day">Daily</option>
                <option value="week">Weekly</option>
              </Select>
            </div>
          ) : (
            <div className="space-y-1.5">
              <span className="block text-sm font-medium">Candles</span>
              <div className="flex h-11 items-center rounded-md border border-border bg-muted/45 px-3 text-sm font-medium capitalize">
                {timeframe === "week" ? "Weekly" : "Daily"}
              </div>
            </div>
          )}
        </div>

        <div className="flex flex-wrap gap-2 2xl:justify-end">
          {allWatchlists.length === 0 ? (
            <Button asChild variant="outline">
              <Link href="/watchlists">Create universe</Link>
            </Button>
          ) : (
            <Button asChild variant="ghost">
              <Link href="/watchlists">Manage</Link>
            </Button>
          )}
          <Button
            variant="outline"
            onClick={() => void handleRefreshInstruments()}
            disabled={busy}
          >
            {runningAction === "instruments" ? (
              <Loader2 aria-hidden="true" className="animate-spin" />
            ) : (
              <RefreshCw aria-hidden="true" />
            )}
            Refresh instruments
          </Button>
          <Button
            variant="outline"
            onClick={() => void handleSyncData("day")}
            disabled={busy || !effectiveWatchlistId}
          >
            {runningAction === "sync" && syncingTimeframe === "day" ? (
              <Loader2 aria-hidden="true" className="animate-spin" />
            ) : (
              <Database aria-hidden="true" />
            )}
            Sync daily
          </Button>
          <Button
            variant="outline"
            onClick={() => void handleSyncData("week")}
            disabled={busy || !effectiveWatchlistId}
          >
            {runningAction === "sync" && syncingTimeframe === "week" ? (
              <Loader2 aria-hidden="true" className="animate-spin" />
            ) : (
              <CalendarDays aria-hidden="true" />
            )}
            Sync weekly
          </Button>
        </div>
      </section>

      <BackgroundActivity
        sync={activeSync.data}
        scan={latestScan.data}
        selectedWatchlist={selected?.name ?? null}
        checkedAt={activityCheckedAt}
        refreshing={activityRefreshing}
        onRefresh={() => void refreshActivity()}
        onStop={() => void handleStopSync()}
        stopping={runningAction === "sync"}
      />

      <div className="grid items-stretch gap-4 lg:grid-cols-2">
        <ConnectionCard
          status={auth.data}
          loading={auth.loading}
          error={auth.error}
          onRefresh={() => void auth.reload()}
        />

        <Card>
          <CardHeader>
            <CardTitle>Market data</CardTitle>
            <CardDescription>
              What the scanner currently holds, and how fresh it is.
            </CardDescription>
          </CardHeader>
          <CardContent>
            {dataStatus.loading ? (
              <SkeletonBlock lines={4} label="Loading data status" />
            ) : dataStatus.error ? (
              <ErrorState
                title="Could not load data status"
                message={dataStatus.error}
                onRetry={() => void dataStatus.reload()}
              />
            ) : dataStatus.data ? (
              <dl className="grid gap-x-8 gap-y-3 sm:grid-cols-2 xl:grid-cols-1">
                <DetailRow
                  label="Latest completed NSE session"
                  value={formatSessionDate(
                    dataStatus.data.latestCompletedSession,
                  )}
                />
                <DetailRow
                  label={`Latest stored ${isSwingConfluence ? "daily " : ""}candle (Nifty 50)`}
                  value={formatSessionDate(
                    dataStatus.data.benchmarkLatestSession,
                  )}
                />
                {isSwingConfluence ? (
                  <DetailRow
                    label="Latest stored weekly candle (Nifty 50)"
                    value={formatSessionDate(
                      weeklyConfluenceStatus.data?.benchmarkLatestSession,
                    )}
                  />
                ) : null}
                <DetailRow
                  label="Instrument master refreshed"
                  value={formatIst(dataStatus.data.instrumentsRefreshedAt)}
                />
                <DetailRow
                  label="Session finalisation"
                  value={`${dataStatus.data.marketCloseFinalization} IST (${dataStatus.data.timezone})`}
                />
                <DetailRow label="Provider" value={dataStatus.data.provider} />
                <DetailRow
                  label="Instruments tracked"
                  value={pluralize(
                    dataStatus.data.instruments.length,
                    "symbol",
                  )}
                />
              </dl>
            ) : null}

            {dataStatus.data?.instrumentsStale ? (
              <Alert variant="warning" role="alert" className="mt-4">
                <RefreshCw aria-hidden="true" />
                <AlertTitle>The instrument master is stale</AlertTitle>
                <AlertDescription>
                  Refresh instruments before scanning, otherwise recently listed
                  or renamed symbols will not resolve.
                </AlertDescription>
              </Alert>
            ) : null}
          </CardContent>
        </Card>
      </div>

      <Card className="border-primary/40 shadow-[0_12px_32px_hsl(var(--primary)/0.08)]">
        <CardHeader className="border-b border-border/70 pb-4">
          <CardTitle>Strategy parameters</CardTitle>
          <CardDescription>
            Adjust the selected strategy, confirm readiness, then run it from
            the page header.
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-6 pt-5 lg:grid-cols-[minmax(0,1fr)_15rem]">
          <div className="space-y-5">
            <p className="text-sm leading-6 text-muted-foreground">
              {strategies.error
                ? `Strategies could not be loaded: ${strategies.error}`
                : (selectedStrategy?.description ??
                  "Choose the rule set to evaluate after candle sync completes.")}
            </p>
            {strategyId === "relative_strength_breakout" ? (
              <label className="block space-y-2 text-sm">
                <span>Signal lookback</span>
                <select
                  className="h-10 rounded-md border bg-background px-3"
                  value={relativeStrengthLookback}
                  onChange={(e) => setRelativeStrengthLookback(e.target.value)}
                  disabled={busy}
                >
                  <option value="1">Latest completed session</option>
                  <option value="30">
                    Last 30 sessions with paper trade replay
                  </option>
                </select>
              </label>
            ) : null}
            {strategyId === "ema_golden_cross" ? (
              <GoldenCrossSettings
                idPrefix="dashboard"
                fastValue={fastEma}
                slowValue={slowEma}
                onFastChange={setFastEma}
                onSlowChange={setSlowEma}
                disabled={busy}
              />
            ) : null}
            {strategyId === "ema_crossover" ? (
              <Alert variant="info">
                <AlertTitle>More control on its own page</AlertTitle>
                <AlertDescription>
                  Here it uses the default EMA lengths and direction. The{" "}
                  <Link href="/ema-crossover" className="underline">
                    EMA crossover page
                  </Link>{" "}
                  lets you set both lengths, the cross direction and the
                  lookback window.
                </AlertDescription>
              </Alert>
            ) : null}
            {strategyId === "weekly_rally_setup" ? (
              <Alert variant="info">
                <AlertTitle>Reads weekly candles</AlertTitle>
                <AlertDescription>
                  Sync weekly data before running it, and note it needs 60
                  completed weeks per symbol. The{" "}
                  <Link href="/rally" className="underline">
                    rally scanner page
                  </Link>{" "}
                  adds the minimum-score and stage filters.
                </AlertDescription>
              </Alert>
            ) : null}
            {effectiveWatchlistId ? (
              <div
                className={
                  dataReady
                    ? "flex items-center gap-2 rounded-md border border-success/30 bg-success/10 px-3 py-2 text-sm text-success"
                    : "rounded-md border border-warning/30 bg-warning/10 px-3 py-2 text-sm text-warning"
                }
              >
                {dataReady ? (
                  <CheckCircle2 aria-hidden="true" className="size-4" />
                ) : null}
                {dataReady
                  ? "Data is current. Run Scan uses stored candles and will not call Upstox."
                  : isSwingConfluence
                    ? "Some daily or weekly symbols are stale or missing. The scan can still run and will report those symbols as diagnostics."
                    : timeframe === "week"
                      ? "Weekly data is incomplete. Sync weekly data before running this strategy."
                      : "Data may be stale. Run Scan still uses stored candles; Sync Data is manual."}
              </div>
            ) : null}

            {!effectiveWatchlistId ? (
              <p className="text-sm text-muted-foreground">
                Select or create a universe to enable syncing and scanning.
              </p>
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

            {scanRunner.state.phase === "done" && scanRunner.state.scan ? (
              <Button asChild variant="outline">
                <Link href={`/scans?scanId=${scanRunner.state.scan.id}`}>
                  View the full results
                </Link>
              </Button>
            ) : null}
          </div>

          <aside className="border-t border-border pt-5 lg:border-l lg:border-t-0 lg:pl-6 lg:pt-0">
            <p className="text-xs font-semibold uppercase text-muted-foreground">
              Run profile
            </p>
            <dl className="mt-4 space-y-4 text-sm">
              <div>
                <dt className="text-muted-foreground">Strategy</dt>
                <dd className="mt-1 font-medium">
                  {selectedStrategy?.name ?? "Purple Setup"}
                </dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Source</dt>
                <dd className="mt-1 font-medium">
                  Stored {scanDataLabel} candles
                </dd>
              </div>
              {strategyId === "ema_golden_cross" ? (
                <div>
                  <dt className="text-muted-foreground">SMA periods</dt>
                  <dd className="mt-1 font-mono font-medium">
                    {fastEma} / {slowEma}
                  </dd>
                </div>
              ) : null}
              <div>
                <dt className="text-muted-foreground">Universe</dt>
                <dd className="mt-1 truncate font-medium">
                  {selected?.name ?? "Not selected"}
                </dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Coverage</dt>
                <dd className="mt-1 font-medium">
                  {isSwingConfluence
                    ? "Latest completed daily sessions + NSE week"
                    : timeframe === "week"
                      ? "Latest completed NSE week"
                      : "Latest 3 completed NSE sessions"}
                </dd>
              </div>
              <div className="border-t border-border pt-4 text-xs leading-5 text-muted-foreground">
                Data sync is the only action that calls Upstox. Run Scan uses
                stored {scanDataLabel} candles.
              </div>
            </dl>
          </aside>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Last scan</CardTitle>
          <CardDescription>
            The most recent stored scan, whether it was run here or on a
            schedule.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {latestScan.loading ? (
            <SkeletonBlock lines={3} label="Loading the last scan" />
          ) : latestScan.error ? (
            <ErrorState
              title="Could not load the last scan"
              message={latestScan.error}
              onRetry={() => void latestScan.reload()}
            />
          ) : latestScan.data ? (
            <div className="space-y-4">
              <dl className="grid gap-x-8 gap-y-3 sm:grid-cols-2">
                <DetailRow
                  label="Last successful scan"
                  value={formatIst(
                    latestScan.data.completedAt ?? latestScan.data.startedAt,
                  )}
                />
                <DetailRow label="Status" value={latestScan.data.status} />
                <DetailRow
                  label="As-of session"
                  value={formatSessionDate(latestScan.data.asOfSession)}
                />
                <DetailRow
                  label="Matches"
                  value={`${latestScan.data.summary.matched} of ${latestScan.data.summary.scanned} scanned`}
                />
              </dl>
              <Button asChild variant="outline" size="sm">
                <Link href={`/scans?scanId=${latestScan.data.id}`}>
                  Open results
                </Link>
              </Button>
            </div>
          ) : (
            <EmptyState
              title="No scan has run yet"
              description="Once you run a scan its results, metadata and diagnostics appear here and on the Results page."
            />
          )}
        </CardContent>
      </Card>

      <StrategySummary
        key={strategyId}
        strategyId={strategyId}
        fastEma={Number(fastEma) || 50}
        slowEma={Number(slowEma) || 200}
      />
    </div>
  );
}

function OverviewMetric({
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
  tone?: "neutral" | "primary" | "success" | "warning";
}) {
  const toneClass =
    tone === "success"
      ? "text-success"
      : tone === "warning"
        ? "text-warning"
        : tone === "primary"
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

function BackgroundActivity({
  sync,
  scan,
  selectedWatchlist,
  checkedAt,
  refreshing,
  onRefresh,
  onStop,
  stopping,
}: {
  sync: DataSyncRunOut | null;
  scan: ScanOut | null;
  selectedWatchlist: string | null;
  checkedAt: Date | null;
  refreshing: boolean;
  onRefresh: () => void;
  onStop: () => void;
  stopping: boolean;
}) {
  const syncActive = Boolean(sync && !isTerminalDataSyncStatus(sync.status));
  const scanActive = Boolean(
    scan && ["PENDING", "RUNNING"].includes(scan.status),
  );
  const percent =
    sync && sync.requested > 0
      ? Math.min(100, Math.round((sync.synced / sync.requested) * 100))
      : 0;

  if (!syncActive && !scanActive) {
    return (
      <section
        className="data-surface flex flex-wrap items-center justify-between gap-3 px-4 py-3"
        aria-label="Operations activity"
      >
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <Clock3 aria-hidden="true" className="size-4" />
          No background work is running.
        </div>
        <Link
          href={scan ? `/scans?scanId=${scan.id}` : "/scans"}
          className="text-sm font-medium text-primary underline-offset-4 hover:underline"
        >
          Open scan history
        </Link>
      </section>
    );
  }

  return (
    <section
      className="data-surface grid lg:grid-cols-[13rem_1fr]"
      aria-label="Operations activity"
    >
      <div className="border-b border-border bg-secondary/45 px-5 py-5 lg:border-b-0 lg:border-r">
        <div className="flex items-center gap-2 text-sm font-semibold">
          <Activity aria-hidden="true" className="size-4 text-primary" />
          Operations activity
        </div>
        <p className="mt-2 text-xs leading-5 text-muted-foreground">
          Background jobs continue after you leave this page.
        </p>
      </div>
      <div className="divide-y divide-border">
        {syncActive ? (
          <div className="px-5 py-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-sm font-medium">
                <Loader2
                  aria-hidden="true"
                  className="size-4 animate-spin text-primary"
                />
                Syncing {selectedWatchlist ?? "watchlist"}
              </div>
              <div className="flex items-center gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={onRefresh}
                  disabled={refreshing}
                >
                  <RefreshCw
                    aria-hidden="true"
                    className={refreshing ? "animate-spin" : undefined}
                  />
                  Refresh status
                </Button>
                <Button
                  variant="destructive"
                  size="sm"
                  onClick={onStop}
                  disabled={stopping}
                >
                  {stopping ? (
                    <Loader2 aria-hidden="true" className="animate-spin" />
                  ) : (
                    <Square aria-hidden="true" />
                  )}
                  Stop sync
                </Button>
                <span className="tabular text-xs font-medium text-primary">
                  {sync?.synced} / {sync?.requested} symbols
                </span>
              </div>
            </div>
            <div
              className="mt-3 h-1.5 overflow-hidden rounded-full bg-muted"
              role="progressbar"
              aria-label="Data sync progress"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={percent}
            >
              <div
                className="h-full rounded-full bg-primary transition-[width] duration-300"
                style={{ width: `${percent}%` }}
              />
            </div>
            <p className="mt-2 text-xs text-muted-foreground">
              {sync?.candlesUpserted.toLocaleString()} candles stored so far.
              This uses Upstox only while the sync is running.
            </p>
            {sync?.rateLimitedUntil ? (
              <QuotaCountdown until={sync.rateLimitedUntil} />
            ) : null}
            {checkedAt ? (
              <p className="mt-1 text-xs text-muted-foreground">
                Status checked {formatIstTime(checkedAt)}.
              </p>
            ) : null}
          </div>
        ) : null}
        {scanActive ? (
          <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-4">
            <div className="flex items-center gap-2 text-sm font-medium">
              <Loader2
                aria-hidden="true"
                className="size-4 animate-spin text-primary"
              />
              Scan running on {scan?.watchlistName ?? "selected watchlist"}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Button
                variant="outline"
                size="sm"
                onClick={onRefresh}
                disabled={refreshing}
              >
                <RefreshCw
                  aria-hidden="true"
                  className={refreshing ? "animate-spin" : undefined}
                />
                Refresh status
              </Button>
              <Link
                href={scan ? `/scans?scanId=${scan.id}` : "/scans"}
                className="text-sm font-medium text-primary underline-offset-4 hover:underline"
              >
                View scan history
              </Link>
            </div>
          </div>
        ) : null}
      </div>
    </section>
  );
}

function QuotaCountdown({ until }: { until: string }) {
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1_000);
    return () => window.clearInterval(timer);
  }, []);

  const seconds = Math.max(
    0,
    Math.ceil((new Date(until).getTime() - now) / 1_000),
  );
  const minutes = Math.floor(seconds / 60);
  const remainder = seconds % 60;

  return (
    <p
      className="mt-2 flex items-center gap-2 text-xs font-medium text-warning"
      role="status"
    >
      <Clock3 aria-hidden="true" className="size-3.5" />
      Upstox quota protection is active. Resumes in {minutes}:
      {String(remainder).padStart(2, "0")}.
    </p>
  );
}

function DetailRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="tabular font-medium">{value}</dd>
    </div>
  );
}
