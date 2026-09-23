"use client";

import Link from "next/link";
import { Database, Loader2, Play, ShieldCheck } from "lucide-react";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { PageHeader } from "@/components/page-header";
import { ScanProgress } from "@/components/scan-progress";
import { ScanResultView } from "@/components/scan-result-view";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { SkeletonBlock } from "@/components/ui/skeleton";
import { getAuthStatus, listWatchlistSummaries } from "@/lib/api/endpoints";
import { pluralize } from "@/lib/format";
import { useAsync } from "@/lib/hooks/use-async";
import { useScanRunner } from "@/lib/hooks/use-scan-runner";
import { useSelectedWatchlist } from "@/lib/hooks/use-selected-watchlist";

export function FundamentalsClient() {
  const { watchlistId, setWatchlistId, hydrated } = useSelectedWatchlist();
  const auth = useAsync((signal) => getAuthStatus({ signal }), []);
  const watchlists = useAsync(
    (signal) => listWatchlistSummaries({ signal }),
    [],
  );
  const choices = watchlists.data?.watchlists ?? [];
  const selected =
    choices.find((item) => item.id === watchlistId) ?? choices[0] ?? null;
  const scanRunner = useScanRunner();
  const ready = hydrated && selected !== null && auth.data?.connected === true;

  async function runScan() {
    if (!selected) return;
    await scanRunner.start({
      watchlistId: selected.id,
      strategyId: "fundamental_growth",
      sync: false,
    });
  }

  return (
    <div className="workspace">
      <PageHeader
        title="Fundamental Growth Rank"
        description="Find companies with improving revenue, profit and returns on capital—without using chart signals."
        actions={
          <>
            <Button asChild variant="outline" size="sm">
              <Link href="/strategy-library#fundamental_growth">
                Methodology
              </Link>
            </Button>
            <Button asChild variant="outline" size="sm">
              <Link href="/scans">Scan history</Link>
            </Button>
          </>
        }
      />

      <section className="data-surface grid divide-y divide-border md:grid-cols-3 md:divide-x md:divide-y-0">
        <Metric
          label="Growth"
          value="40 points"
          detail="Revenue, profit and acceleration"
        />
        <Metric
          label="Quality"
          value="35 points"
          detail="ROA, ROE and ROCE versus sector"
        />
        <Metric
          label="Valuation"
          value="25 points"
          detail="P/E, P/B and EV/EBITDA versus sector"
        />
      </section>

      <section className="data-surface grid gap-6 p-5 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <div>
          <div className="flex items-center gap-2">
            <Database aria-hidden="true" className="size-4 text-primary" />
            <h2 className="text-sm font-semibold">Run fundamental screen</h2>
          </div>
          <p className="mt-2 text-sm text-muted-foreground">
            Uses current Upstox income statements and sector ratio benchmarks.
            The score contains no price, volume, momentum or chart component.
          </p>

          <div className="mt-5 max-w-lg">
            {watchlists.loading ? (
              <SkeletonBlock lines={2} label="Loading universes" />
            ) : watchlists.error ? (
              <ErrorState
                title="Could not load universes"
                message={watchlists.error}
                onRetry={() => void watchlists.reload()}
              />
            ) : choices.length === 0 ? (
              <EmptyState
                title="No universe available"
                description="Create a watchlist before running the fundamental screen."
                action={
                  <Button asChild>
                    <Link href="/watchlists">Create watchlist</Link>
                  </Button>
                }
              />
            ) : (
              <Label className="space-y-2">
                Company universe
                <Select
                  value={selected?.id ?? ""}
                  onChange={(event) =>
                    setWatchlistId(Number(event.target.value))
                  }
                >
                  {choices.map((choice) => (
                    <option key={choice.id} value={choice.id}>
                      {choice.name} ·{" "}
                      {pluralize(choice.instrumentCount, "symbol")}
                    </option>
                  ))}
                </Select>
              </Label>
            )}
          </div>

          <div className="mt-5 flex flex-wrap items-center gap-3">
            <Button
              onClick={() => void runScan()}
              disabled={!ready || scanRunner.isRunning}
            >
              {scanRunner.isRunning ? (
                <Loader2 aria-hidden="true" className="animate-spin" />
              ) : (
                <Play aria-hidden="true" />
              )}
              {scanRunner.isRunning
                ? "Ranking companies…"
                : "Run fundamental rank"}
            </Button>
            <Badge variant={auth.data?.connected ? "secondary" : "warning"}>
              {auth.data?.connected
                ? "Upstox connected"
                : "Upstox connection required"}
            </Badge>
          </div>
          <ScanProgress
            className="mt-5"
            state={scanRunner.state}
            onCancel={scanRunner.cancel}
          />
        </div>

        <aside className="border-t border-border pt-5 lg:border-l lg:border-t-0 lg:pl-6 lg:pt-0">
          <ShieldCheck aria-hidden="true" className="size-5 text-primary" />
          <h2 className="mt-3 text-sm font-semibold">Screen, not prediction</h2>
          <p className="mt-2 text-xs leading-5 text-muted-foreground">
            Results describe the latest available reports. They do not estimate
            a future share price or guarantee that growth will continue.
          </p>
          <ol className="mt-4 space-y-3 text-xs leading-5">
            <li>1. Both revenue and net profit must be growing.</li>
            <li>2. ROA, ROE and ROCE must be positive.</li>
            <li>3. Companies scoring at least 60/100 are ranked.</li>
          </ol>
        </aside>
      </section>

      {auth.data && !auth.data.connected ? (
        <Alert variant="warning">
          <Database aria-hidden="true" />
          <AlertTitle>Connect Upstox first</AlertTitle>
          <AlertDescription>
            Live fundamental statements and key ratios require an active
            provider connection.
          </AlertDescription>
        </Alert>
      ) : null}

      {scanRunner.state.scan ? (
        <ScanResultView scan={scanRunner.state.scan} />
      ) : null}
    </div>
  );
}

function Metric({
  label,
  value,
  detail,
}: {
  label: string;
  value: string;
  detail: string;
}) {
  return (
    <div className="p-4">
      <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
        {label}
      </p>
      <p className="mt-1 text-xl font-semibold">{value}</p>
      <p className="mt-1 text-xs text-muted-foreground">{detail}</p>
    </div>
  );
}
