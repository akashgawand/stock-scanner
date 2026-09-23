"use client";

import { useState } from "react";

import Link from "next/link";

import { CalendarDays, Loader2, Play } from "lucide-react";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { PageHeader } from "@/components/page-header";
import {
  DEFAULT_MINIMUM_SCORE,
  RallySettings,
  rallySettingsError,
} from "@/components/rally-settings";
import { ScanProgress } from "@/components/scan-progress";
import { ScanResultView } from "@/components/scan-result-view";
import { SessionWarning } from "@/components/session-warning";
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
import { errorMessage } from "@/lib/api/client";
import {
  getDataStatus,
  listWatchlistSummaries,
  syncData,
} from "@/lib/api/endpoints";
import type { RallyStage } from "@/lib/api/types";
import { formatSessionDate, pluralize } from "@/lib/format";
import { useAsync } from "@/lib/hooks/use-async";
import { useScanRunner } from "@/lib/hooks/use-scan-runner";
import { useSelectedWatchlist } from "@/lib/hooks/use-selected-watchlist";

const STAGE_LABELS: Record<RallyStage, string> = {
  any: "Early and confirmed",
  early: "Early only",
  confirmed: "Confirmed only",
};

/**
 * The rally scanner runs on stored **weekly** candles only, so unlike the
 * crossover page there is no timeframe control to get wrong — every mention of
 * a bar on this page means a completed NSE week.
 */
export function RallyClient() {
  const { watchlistId, setWatchlistId, hydrated } = useSelectedWatchlist();
  const [minimumScore, setMinimumScore] = useState(DEFAULT_MINIMUM_SCORE);
  const [stage, setStage] = useState<RallyStage>("any");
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
    (signal) => getDataStatus(effectiveWatchlistId, "week", { signal }),
    [effectiveWatchlistId, hydrated],
    hydrated && effectiveWatchlistId !== null,
  );

  const scanRunner = useScanRunner({
    onComplete: () => void dataStatus.reload(),
  });

  const scoreError = rallySettingsError(minimumScore);
  const inputsValid = scoreError === null;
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
        timeframe: "week",
      });
      await dataStatus.reload();
      setActionNotice(
        result.accepted
          ? "The weekly sync is running in the background. Watch its progress on the command centre."
          : `Synced ${result.sync.synced} of ${result.sync.requested} symbols and upserted ${result.sync.candlesUpserted} weekly candles.`,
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
      strategyId: "weekly_rally_setup",
      sync: false,
      rallyMinimumScore: Number(minimumScore),
      rallyStage: stage,
    });
  }

  const scan = scanRunner.state.scan;

  return (
    <div className="workspace">
      <PageHeader
        title="Rally scanner"
        description="Configure, validate and run the weekly Stage-2 rally workflow from one compact surface."
        actions={
          <>
            <Button asChild variant="outline" size="sm">
              <Link href="/strategy-library#weekly_rally_setup">
                Strategy guide
              </Link>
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
        aria-label="Rally scan run summary"
      >
        <RallyMetric
          label="Universe"
          value={selected?.name ?? "Not selected"}
          detail={
            selected
              ? pluralize(selected.instrumentCount, "symbol")
              : "Choose a universe"
          }
        />
        <RallyMetric
          label="Stage filter"
          value={STAGE_LABELS[stage]}
          detail="Weekly Stage-2 structure"
        />
        <RallyMetric
          label="Minimum score"
          value={String(minimumScore)}
          detail="Contraction and participation"
        />
        <RallyMetric
          label="Stored week"
          value={formatSessionDate(dataStatus.data?.latestCompletedSession)}
          detail={
            dataAvailable
              ? "Usable weekly candles"
              : "Sync required or incomplete"
          }
        />
      </section>

      <Card className="border-primary/40">
        <CardHeader className="border-b border-border/70 pb-4">
          <CardTitle>Scan controls</CardTitle>
          <CardDescription>
            The scan reads stored weekly candles and needs 60 completed weeks
            per symbol. Sync first if the data below is stale.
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
                description="Create a watchlist and add NSE symbols before scanning for rally setups."
                action={
                  <Button asChild>
                    <Link href="/watchlists">Create a watchlist</Link>
                  </Button>
                }
              />
            ) : (
              <div className="max-w-md space-y-1.5">
                <Label htmlFor="rally-watchlist">Scan universe</Label>
                <Select
                  id="rally-watchlist"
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

            <RallySettings
              idPrefix="rally"
              minimumScore={minimumScore}
              stage={stage}
              onMinimumScoreChange={setMinimumScore}
              onStageChange={setStage}
              disabled={busy}
            />

            <div className="flex flex-wrap items-center gap-2 border-t border-border pt-4">
              <Button
                variant="outline"
                onClick={() => void handleSyncData()}
                disabled={busy || !effectiveWatchlistId}
              >
                {syncing ? (
                  <Loader2 aria-hidden="true" className="animate-spin" />
                ) : (
                  <CalendarDays aria-hidden="true" />
                )}
                Sync weekly data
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
                <AlertTitle>No usable weekly candles yet</AlertTitle>
                <AlertDescription>
                  Run Sync weekly data for this universe first. Weekly candles
                  are stored separately from daily ones, and this scan reads
                  only what a weekly sync has stored.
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
                <dt className="text-muted-foreground">Minimum score</dt>
                <dd className="mt-1 font-mono font-medium">{minimumScore}</dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Stage</dt>
                <dd className="mt-1 font-medium">{STAGE_LABELS[stage]}</dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Candles</dt>
                <dd className="mt-1 font-medium">Stored weekly</dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Universe</dt>
                <dd className="mt-1 truncate font-medium">
                  {selected?.name ?? "Not selected"}
                </dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Latest completed week</dt>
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

      {scan ? <ScanResultView scan={scan} /> : null}
    </div>
  );
}

function RallyMetric({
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
