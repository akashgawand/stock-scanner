"use client";

import { useEffect, useRef, useState } from "react";

import Link from "next/link";

import { gsap } from "gsap";
import {
  AlertTriangle,
  CalendarRange,
  Database,
  Loader2,
  Play,
  RefreshCw,
  ScanSearch,
} from "lucide-react";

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
import {
  getAuthStatus,
  getDataStatus,
  listWatchlistSummaries,
} from "@/lib/api/endpoints";
import type { DataStatusResponse, StrategyId } from "@/lib/api/types";
import { formatSessionDate, pluralize } from "@/lib/format";
import { useAsync } from "@/lib/hooks/use-async";
import { useScanRunner } from "@/lib/hooks/use-scan-runner";
import { useSelectedWatchlist } from "@/lib/hooks/use-selected-watchlist";

type PlaybookId = "luk" | "kell" | "minervini" | "law" | "amc";
type Timeframe = "day" | "week";

interface Requirement {
  timeframe: Timeframe;
  bars: number;
}

interface Playbook {
  id: PlaybookId;
  trader: string;
  name: string;
  strategyId: Extract<
    StrategyId,
    | "daily_ema_pullback"
    | "weekly_rally_setup"
    | "minervini_vcp"
    | "j_law_confluence"
    | "alpha_momentum_compounder"
  >;
  thesis: string;
  rules: readonly string[];
  requirements: readonly Requirement[];
  proxyNote: string;
}

export const PLAYBOOKS: readonly Playbook[] = [
  {
    id: "amc",
    trader: "AMC 100 system",
    name: "Alpha Momentum Compounder",
    strategyId: "alpha_momentum_compounder",
    thesis:
      "Rank earnings-supported leaders from the selected watchlist only after price, volume and risk confirm an entry.",
    rules: [
      "Revenue or profit growth supplies the current fundamental catalyst.",
      "Relative strength, trend, volume and industry leadership build the 100-point score.",
      "A confirmed breakout or EMA 10/20 reclaim must leave at least 1.8R with no more than 7% risk.",
    ],
    requirements: [{ timeframe: "day", bars: 253 }],
    proxyNote:
      "Uses the selected watchlist, seeded industry memberships, stored daily candles and current Upstox income history. Scores of 80 or higher are returned.",
  },
  {
    id: "luk",
    trader: "Martin Luk inspired",
    name: "Trend pullback reclaim",
    strategyId: "daily_ema_pullback",
    thesis:
      "Buy a controlled pullback only after price proves it can reclaim trend support.",
    rules: [
      "EMA 50 stays above EMA 200.",
      "Price trades through EMA 50, then closes back above it.",
      "RSI 14 is above 50; risk uses ATR 14.",
    ],
    requirements: [{ timeframe: "day", bars: 201 }],
    proxyNote:
      "Project translation: this uses completed daily EMA 50 reclaims, not Luk's discretionary intraday 9/21 EMA and anchored-VWAP entries.",
  },
  {
    id: "kell",
    trader: "Oliver Kell inspired",
    name: "Price-cycle rally",
    strategyId: "weekly_rally_setup",
    thesis:
      "Find Stage-2 leaders building quieter bases before or as resistance gives way.",
    rules: [
      "Weekly EMA structure and slope support a Stage-2 trend.",
      "Range and volume contract through the base.",
      "Relative strength, turnover and breakout quality are scored.",
    ],
    requirements: [{ timeframe: "week", bars: 60 }],
    proxyNote:
      "Project translation: the scanner models Kell's price cycle with completed weekly bases and objective score thresholds.",
  },
  {
    id: "minervini",
    trader: "Mark Minervini inspired",
    name: "VCP confluence",
    strategyId: "minervini_vcp",
    thesis:
      "Require a rising weekly structure, a fresh daily trigger and contracting supply to agree.",
    rules: [
      "Weekly Stage-2 structure confirms the larger trend.",
      "A daily breakout or EMA 50 pullback supplies the entry.",
      "Volatility contraction, volume flow and at least 1.8R are checked.",
      "Revenue, net profit and institutional ownership must pass the live gate.",
    ],
    requirements: [
      { timeframe: "day", bars: 252 },
      { timeframe: "week", bars: 54 },
    ],
    proxyNote:
      "Stored price structure is combined with current Upstox quarterly income and institutional ownership data.",
  },
  {
    id: "law",
    trader: "J Law inspired",
    name: "Context and confluence",
    strategyId: "j_law_confluence",
    thesis:
      "Trade only when higher-timeframe direction and a precise daily setup support asymmetric risk.",
    rules: [
      "Weekly and daily trend structures must align.",
      "Volume, momentum and accumulation confirm participation.",
      "A structural stop must leave room for at least 1.8R.",
      "Positive growth and sector-level ROE and ROCE comparisons are mandatory.",
    ],
    requirements: [
      { timeframe: "day", bars: 252 },
      { timeframe: "week", bars: 54 },
    ],
    proxyNote:
      "Company fundamentals are applied from Upstox; sector rotation and news catalysts remain outside this playbook.",
  },
] as const;

const DEFAULT_PLAYBOOK = PLAYBOOKS[0]!;

export function ChampionLabClient() {
  const rootRef = useRef<HTMLDivElement>(null);
  const { watchlistId, setWatchlistId, hydrated } = useSelectedWatchlist();
  const [playbookId, setPlaybookId] = useState<PlaybookId>("luk");

  const auth = useAsync((signal) => getAuthStatus({ signal }), []);
  const watchlists = useAsync(
    (signal) => listWatchlistSummaries({ signal }),
    [],
  );
  const allWatchlists = watchlists.data?.watchlists ?? [];
  const selectedWatchlist =
    allWatchlists.find((item) => item.id === watchlistId) ??
    allWatchlists[0] ??
    null;
  const effectiveWatchlistId = selectedWatchlist?.id ?? null;

  const dailyStatus = useAsync(
    (signal) => getDataStatus(effectiveWatchlistId, "day", { signal }),
    [effectiveWatchlistId, hydrated],
    hydrated && effectiveWatchlistId !== null,
  );
  const weeklyStatus = useAsync(
    (signal) => getDataStatus(effectiveWatchlistId, "week", { signal }),
    [effectiveWatchlistId, hydrated],
    hydrated && effectiveWatchlistId !== null,
  );
  const scanRunner = useScanRunner({
    onComplete: () => {
      void dailyStatus.reload();
      void weeklyStatus.reload();
    },
  });

  const playbook =
    PLAYBOOKS.find((item) => item.id === playbookId) ?? DEFAULT_PLAYBOOK;
  const requiresFundamentals =
    playbook.strategyId === "minervini_vcp" ||
    playbook.strategyId === "j_law_confluence" ||
    playbook.strategyId === "alpha_momentum_compounder";
  const providerReady = !requiresFundamentals || auth.data?.connected === true;
  const refreshing =
    dailyStatus.loading || weeklyStatus.loading || auth.loading;

  useEffect(() => {
    if (!rootRef.current) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

    const context = gsap.context(() => {
      gsap.from("[data-champion-enter]", {
        autoAlpha: 0,
        y: 16,
        duration: 0.42,
        stagger: 0.07,
        ease: "power2.out",
      });
      gsap.fromTo(
        "[data-cycle-path]",
        { strokeDasharray: 720, strokeDashoffset: 720 },
        { strokeDashoffset: 0, duration: 1.15, ease: "power2.inOut" },
      );
      gsap.from("[data-cycle-point]", {
        autoAlpha: 0,
        scale: 0.75,
        transformOrigin: "center",
        duration: 0.3,
        stagger: 0.09,
        delay: 0.35,
        ease: "back.out(1.4)",
      });
    }, rootRef);

    return () => context.revert();
  }, []);

  async function refreshStatus() {
    await Promise.all([
      dailyStatus.reload(),
      weeklyStatus.reload(),
      auth.reload(),
    ]);
  }

  async function runScan() {
    if (!effectiveWatchlistId || !providerReady) return;
    await scanRunner.start({
      watchlistId: effectiveWatchlistId,
      strategyId: playbook.strategyId,
      sync: false,
    });
  }

  const scan = scanRunner.state.scan;

  return (
    <div ref={rootRef} className="workspace">
      <div data-champion-enter>
        <PageHeader
          title="Champion Lab"
          description="Test trader-inspired technical and fundamental playbooks against a selected watchlist."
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
      </div>

      <section
        data-champion-enter
        className="data-surface grid divide-y divide-border sm:grid-cols-2 sm:divide-x sm:divide-y-0 xl:grid-cols-4"
        aria-label="Champion Lab status"
      >
        <LabMetric
          label="Selected playbook"
          value={playbook.name}
          detail={playbook.trader}
        />
        <LabMetric
          label="Universe"
          value={selectedWatchlist?.name ?? "Not selected"}
          detail={
            selectedWatchlist
              ? pluralize(selectedWatchlist.instrumentCount, "symbol")
              : "Select a universe"
          }
        />
        <LabMetric
          label="Required history"
          value={playbook.requirements.map(requirementLabel).join(" + ")}
          detail={`${playbook.requirements.length} timeframe${playbook.requirements.length === 1 ? "" : "s"}`}
        />
        <LabMetric
          label="Execution"
          value={requiresFundamentals ? "Stored + live" : "Stored candles"}
          detail={
            requiresFundamentals
              ? "Upstox fundamentals, no order"
              : "No provider fetch or order"
          }
        />
      </section>

      <section data-champion-enter aria-labelledby="playbook-heading">
        <div className="mb-3 flex flex-wrap items-end justify-between gap-3">
          <div>
            <h2 id="playbook-heading" className="text-base font-semibold">
              Choose a playbook
            </h2>
            <p className="mt-1 text-sm text-muted-foreground">
              The trader name explains the inspiration; the subtitle names the
              exact rules available to the scan engine.
            </p>
          </div>
          <Badge variant="outline">5 registered playbooks</Badge>
        </div>

        <div
          className="grid grid-cols-1 overflow-hidden rounded-lg border border-border bg-card sm:grid-cols-2 xl:grid-cols-5"
          role="radiogroup"
          aria-label="Trader-inspired playbook"
        >
          {PLAYBOOKS.map((item, index) => {
            const active = item.id === playbook.id;
            return (
              <button
                key={item.id}
                type="button"
                role="radio"
                aria-checked={active}
                onClick={() => setPlaybookId(item.id)}
                disabled={scanRunner.isRunning}
                className={`min-h-20 border-border px-4 py-3 text-left transition-colors hover:bg-accent focus-visible:relative focus-visible:z-10 disabled:cursor-not-allowed disabled:opacity-60 ${
                  index > 0 ? "border-t sm:border-l sm:border-t-0" : ""
                } ${index === 2 ? "sm:border-l-0 sm:border-t xl:border-l xl:border-t-0" : ""} ${
                  index === 3 ? "xl:border-l" : ""
                } ${active ? "bg-secondary text-secondary-foreground" : "bg-card"}`}
              >
                <span className="block text-xs font-medium text-muted-foreground">
                  {item.trader}
                </span>
                <span className="mt-1 block text-sm font-semibold">
                  {item.name}
                </span>
                <span className="mt-1 block text-xs leading-5 text-muted-foreground">
                  {item.requirements.map(requirementLabel).join(" + ")}
                </span>
              </button>
            );
          })}
        </div>
      </section>

      <section
        data-champion-enter
        className="grid grid-cols-[minmax(0,1fr)] overflow-hidden rounded-md border border-border bg-card lg:grid-cols-[minmax(0,1fr)_19rem]"
        aria-labelledby="tester-heading"
      >
        <div className="min-w-0 p-4 sm:p-5">
          <div className="flex items-start gap-3">
            <span className="flex size-9 shrink-0 items-center justify-center rounded-md bg-secondary text-secondary-foreground">
              <ScanSearch aria-hidden="true" className="size-5" />
            </span>
            <div>
              <p className="text-xs font-medium text-primary">
                {playbook.trader}
              </p>
              <h2 id="tester-heading" className="mt-0.5 text-lg font-semibold">
                {playbook.name}
              </h2>
              <p className="mt-1 max-w-2xl text-sm leading-5 text-muted-foreground">
                {playbook.thesis}
              </p>
            </div>
          </div>

          <ol className="mt-4 grid gap-3 sm:grid-cols-3">
            {playbook.rules.map((rule, index) => (
              <li key={rule} className="border-t border-border pt-2.5 text-sm">
                <span className="font-mono text-xs text-primary">
                  0{index + 1}
                </span>
                <p className="mt-1.5 leading-5">{rule}</p>
              </li>
            ))}
          </ol>

          <Alert variant="info" className="mt-4">
            <Database aria-hidden="true" />
            <AlertTitle>What this scanner actually tests</AlertTitle>
            <AlertDescription>{playbook.proxyNote}</AlertDescription>
          </Alert>

          {requiresFundamentals && !auth.loading && !providerReady ? (
            <Alert variant="warning" className="mt-4">
              <AlertTriangle aria-hidden="true" />
              <AlertTitle>Upstox connection required</AlertTitle>
              <AlertDescription className="flex flex-wrap items-center justify-between gap-3">
                <span>
                  This playbook verifies company fundamentals at scan time.
                </span>
                <Button asChild variant="outline" size="sm">
                  <Link href="/">Connect Upstox</Link>
                </Button>
              </AlertDescription>
            </Alert>
          ) : null}

          <div className="mt-4 grid gap-4 border-t border-border pt-4 md:grid-cols-[minmax(0,24rem)_1fr] md:items-end">
            <div className="space-y-1.5">
              <Label htmlFor="champion-watchlist">Scan universe</Label>
              {watchlists.loading ? (
                <SkeletonBlock lines={2} label="Loading watchlists" />
              ) : watchlists.error ? (
                <ErrorState
                  title="Could not load watchlists"
                  message={watchlists.error}
                  onRetry={() => void watchlists.reload()}
                />
              ) : allWatchlists.length === 0 ? (
                <EmptyState
                  title="No watchlists yet"
                  description="Create a watchlist and sync its candles before using Champion Lab."
                  action={
                    <Button asChild>
                      <Link href="/watchlists">Create a watchlist</Link>
                    </Button>
                  }
                />
              ) : (
                <Select
                  id="champion-watchlist"
                  value={effectiveWatchlistId ?? ""}
                  onChange={(event) =>
                    setWatchlistId(Number(event.target.value))
                  }
                  disabled={scanRunner.isRunning}
                >
                  {allWatchlists.map((watchlist) => (
                    <option key={watchlist.id} value={watchlist.id}>
                      {watchlist.name} ({watchlist.instrumentCount})
                    </option>
                  ))}
                </Select>
              )}
            </div>

            <div className="flex flex-wrap gap-2 md:justify-end">
              <Button
                variant="outline"
                onClick={() => void refreshStatus()}
                disabled={
                  !effectiveWatchlistId || refreshing || scanRunner.isRunning
                }
              >
                <RefreshCw
                  aria-hidden="true"
                  className={refreshing ? "animate-spin" : undefined}
                />
                Refresh status
              </Button>
              <Button
                onClick={() => void runScan()}
                disabled={
                  !effectiveWatchlistId ||
                  !providerReady ||
                  auth.loading ||
                  scanRunner.isRunning
                }
                className="min-w-32"
              >
                {scanRunner.isRunning ? (
                  <Loader2 aria-hidden="true" className="animate-spin" />
                ) : (
                  <Play aria-hidden="true" />
                )}
                {scanRunner.isRunning ? "Scanning…" : "Run playbook"}
              </Button>
            </div>
          </div>

          <div aria-live="polite" className="mt-5">
            <ScanProgress
              state={scanRunner.state}
              onCancel={scanRunner.cancel}
            />
          </div>
        </div>

        <aside className="border-t border-border bg-muted/35 p-4 lg:border-l lg:border-t-0">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-sm font-semibold">Data readiness</h3>
            <Badge variant="outline">sync: false</Badge>
          </div>
          <p className="mt-2 text-xs leading-5 text-muted-foreground">
            Only the selected playbook&apos;s required timeframe is used by the
            scan.
          </p>

          <MarketCycleIllustration />

          <div className="mt-5 space-y-5">
            {requiresFundamentals ? (
              <div className="border-t border-border pt-4 first:border-t-0 first:pt-0">
                <div className="flex items-center justify-between gap-3">
                  <span className="flex items-center gap-2 text-sm font-medium">
                    <Database
                      aria-hidden="true"
                      className="size-4 text-primary"
                    />
                    Upstox fundamentals
                  </span>
                  {auth.loading ? (
                    <Badge variant="outline">Checking</Badge>
                  ) : providerReady ? (
                    <Badge variant="success">Connected</Badge>
                  ) : (
                    <Badge variant="warning">Reconnect</Badge>
                  )}
                </div>
                <p className="mt-2 text-xs leading-5 text-muted-foreground">
                  Only technical candidates trigger live fundamental requests.
                </p>
              </div>
            ) : null}
            <StatusBlock
              timeframe="day"
              status={dailyStatus.data}
              loading={dailyStatus.loading}
              error={dailyStatus.error}
              requirement={playbook.requirements.find(
                (item) => item.timeframe === "day",
              )}
            />
            <StatusBlock
              timeframe="week"
              status={weeklyStatus.data}
              loading={weeklyStatus.loading}
              error={weeklyStatus.error}
              requirement={playbook.requirements.find(
                (item) => item.timeframe === "week",
              )}
            />
          </div>

          <div className="mt-4 space-y-2 border-t border-border pt-4">
            <p className="text-xs leading-5 text-muted-foreground">
              Short, stale or incomplete data produces a symbol-level
              diagnostic. Candle sync remains off for every playbook run.
            </p>
            <Button
              asChild
              variant="outline"
              size="sm"
              className="w-full justify-start"
            >
              <Link href="/">Open sync controls</Link>
            </Button>
            <Button
              asChild
              variant="ghost"
              size="sm"
              className="w-full justify-start"
            >
              <Link href="/watchlists">Manage universe</Link>
            </Button>
          </div>
        </aside>
      </section>

      {scan ? (
        <section data-champion-enter aria-label="Champion Lab scan results">
          <ScanResultView scan={scan} />
        </section>
      ) : null}
    </div>
  );
}

function LabMetric({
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

function StatusBlock({
  timeframe,
  status,
  loading,
  error,
  requirement,
}: {
  timeframe: Timeframe;
  status: DataStatusResponse | null;
  loading: boolean;
  error: string | null;
  requirement?: Requirement;
}) {
  const label = timeframe === "day" ? "Daily" : "Weekly";
  const ready = requirement
    ? (status?.instruments.filter(
        (item) => !item.stale && item.candleCount >= requirement.bars,
      ).length ?? 0)
    : 0;
  const total = status?.instruments.length ?? 0;
  const complete = Boolean(requirement && total > 0 && ready === total);

  return (
    <div className="border-t border-border pt-4 first:border-t-0 first:pt-0">
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2 text-sm font-medium">
          {timeframe === "day" ? (
            <Database aria-hidden="true" className="size-4 text-primary" />
          ) : (
            <CalendarRange aria-hidden="true" className="size-4 text-primary" />
          )}
          {label}
        </div>
        {!requirement ? (
          <Badge variant="outline">Observed</Badge>
        ) : complete ? (
          <Badge variant="success">Ready</Badge>
        ) : (
          <Badge variant="warning">Check data</Badge>
        )}
      </div>

      {loading ? (
        <p className="mt-2 flex items-center gap-2 text-xs text-muted-foreground">
          <Loader2 aria-hidden="true" className="size-3.5 animate-spin" />
          Checking stored candles…
        </p>
      ) : error ? (
        <p className="mt-2 flex gap-2 text-xs leading-5 text-destructive">
          <AlertTriangle
            aria-hidden="true"
            className="mt-0.5 size-3.5 shrink-0"
          />
          Status unavailable
        </p>
      ) : (
        <dl className="mt-2 space-y-1.5 text-xs">
          <div className="flex justify-between gap-3">
            <dt className="text-muted-foreground">Latest complete</dt>
            <dd className="font-medium">
              {formatSessionDate(status?.latestCompletedSession)}
            </dd>
          </div>
          <div className="flex justify-between gap-3">
            <dt className="text-muted-foreground">Requirement</dt>
            <dd className="font-medium">
              {requirement ? `${requirement.bars} bars` : "Not required"}
            </dd>
          </div>
          <div className="flex justify-between gap-3">
            <dt className="text-muted-foreground">Ready symbols</dt>
            <dd className="font-medium">
              {requirement ? `${ready} / ${total}` : pluralize(total, "symbol")}
            </dd>
          </div>
        </dl>
      )}
    </div>
  );
}

function MarketCycleIllustration() {
  return (
    <div className="mt-4 flex min-h-32 min-w-0 items-center overflow-hidden rounded-md border border-border bg-background/60 p-2">
      <svg
        viewBox="0 0 560 300"
        className="h-auto w-full min-w-0 max-w-full"
        role="img"
        aria-labelledby="market-cycle-title market-cycle-description"
      >
        <title id="market-cycle-title">Swing-trade market cycle</title>
        <desc id="market-cycle-description">
          An illustrated price path moves through trend, pullback, contraction
          and breakout phases.
        </desc>
        <g fill="none" stroke="hsl(var(--border))" strokeWidth="1">
          <path d="M34 246H526" />
          <path d="M34 188H526" strokeDasharray="4 8" />
          <path d="M34 130H526" strokeDasharray="4 8" />
          <path d="M34 72H526" strokeDasharray="4 8" />
        </g>
        <path
          d="M38 230 C72 220 86 194 112 176 C138 157 147 190 171 184 C202 176 218 126 251 118 C281 111 291 147 316 140 C344 132 350 108 376 105 C401 102 406 121 429 113 C458 103 472 66 522 48"
          fill="none"
          stroke="hsl(var(--primary))"
          strokeLinecap="round"
          strokeLinejoin="round"
          strokeWidth="5"
          data-cycle-path
        />
        <path
          d="M38 230 C72 220 86 194 112 176 C138 157 147 190 171 184 C202 176 218 126 251 118 C281 111 291 147 316 140 C344 132 350 108 376 105 C401 102 406 121 429 113 C458 103 472 66 522 48 L522 246 L38 246 Z"
          fill="hsl(var(--primary) / 0.08)"
        />
        {[
          { x: 111, y: 176, label: "TREND" },
          { x: 170, y: 184, label: "PULLBACK" },
          { x: 316, y: 140, label: "CONTRACT" },
          { x: 522, y: 48, label: "BREAKOUT" },
        ].map((point) => (
          <g key={point.label} data-cycle-point>
            <circle
              cx={point.x}
              cy={point.y}
              r="7"
              fill="hsl(var(--card))"
              stroke="hsl(var(--primary))"
              strokeWidth="4"
            />
            <text
              x={point.x}
              y={point.y + (point.y < 70 ? 28 : -18)}
              textAnchor="middle"
              fill="hsl(var(--muted-foreground))"
              fontSize="11"
              fontWeight="600"
              letterSpacing="0"
            >
              {point.label}
            </text>
          </g>
        ))}
        <g fill="hsl(var(--foreground))">
          <text x="36" y="28" fontSize="15" fontWeight="600">
            Structure before signal
          </text>
          <text x="36" y="47" fill="hsl(var(--muted-foreground))" fontSize="11">
            Direction · control · confirmation · risk
          </text>
        </g>
      </svg>
    </div>
  );
}

function requirementLabel(requirement: Requirement): string {
  return `${requirement.bars} ${requirement.timeframe === "day" ? "daily" : "weekly"} bars`;
}
