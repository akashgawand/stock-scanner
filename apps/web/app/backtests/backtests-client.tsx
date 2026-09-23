"use client";

import { forwardRef, useEffect, useMemo, useRef, useState } from "react";

import { gsap } from "gsap";
import {
  AlertTriangle,
  BarChart3,
  Loader2,
  Play,
  TrendingUp,
} from "lucide-react";

import { EnterpriseDataTable } from "@/components/enterprise-data-table";
import { ErrorState } from "@/components/error-state";
import { PageHeader } from "@/components/page-header";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import {
  createBacktest,
  listStrategies,
  listWatchlistSummaries,
} from "@/lib/api/endpoints";
import type {
  BacktestOut,
  BacktestPoint,
  BacktestTrade,
  StrategyId,
} from "@/lib/api/types";
import { formatNumber, formatSessionDate } from "@/lib/format";
import { useAsync } from "@/lib/hooks/use-async";

const today = new Date();
const yearAgo = new Date(today);
yearAgo.setFullYear(today.getFullYear() - 1);
const iso = (value: Date) => value.toISOString().slice(0, 10);
const pct = (value: number) =>
  `${value >= 0 ? "+" : ""}${formatNumber(value, 2)}%`;
const money = (value: number) => `₹${formatNumber(value, 0)}`;

export function BacktestsClient() {
  const strategies = useAsync((signal) => listStrategies({ signal }), []);
  const watchlists = useAsync(
    (signal) => listWatchlistSummaries({ signal }),
    [],
  );
  const [strategyId, setStrategyId] = useState<StrategyId>("purple_setup");
  const [watchlistId, setWatchlistId] = useState<number | null>(null);
  const [startDate, setStartDate] = useState(iso(yearAgo));
  const [endDate, setEndDate] = useState(iso(today));
  const [holdingBars, setHoldingBars] = useState("20");
  const [initialCapital, setInitialCapital] = useState("100000");
  const [result, setResult] = useState<BacktestOut | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const resultRef = useRef<HTMLDivElement>(null);

  const allWatchlists = watchlists.data?.watchlists ?? [];
  const effectiveWatchlistId = watchlistId ?? allWatchlists[0]?.id ?? null;
  const selectedStrategy = strategies.data?.strategies.find(
    (strategy) => strategy.id === strategyId,
  );

  useEffect(() => {
    if (!result || !resultRef.current) return;
    const context = gsap.context(() => {
      gsap.from("[data-backtest-enter]", {
        opacity: 0,
        y: 12,
        duration: 0.45,
        stagger: 0.06,
        ease: "power2.out",
      });
      gsap.fromTo(
        "[data-chart-line]",
        { strokeDasharray: 1200, strokeDashoffset: 1200 },
        { strokeDashoffset: 0, duration: 1, ease: "power2.out" },
      );
    }, resultRef);
    return () => context.revert();
  }, [result]);

  async function run() {
    if (!effectiveWatchlistId) return;
    setRunning(true);
    setError(null);
    try {
      setResult(
        await createBacktest({
          watchlistId: effectiveWatchlistId,
          strategyId,
          startDate,
          endDate,
          holdingBars: Number(holdingBars),
          initialCapital: Number(initialCapital),
        }),
      );
    } catch (reason) {
      setError(
        reason instanceof Error ? reason.message : "The backtest failed.",
      );
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="workspace">
      <PageHeader
        eyebrow="Research"
        title="Strategy backtests"
        description="Replay any registered strategy over stored candles, inspect its signal outcomes, and compare them with Nifty 50 over the same period."
      />

      <section className="grid gap-4 border-b border-border pb-5 lg:grid-cols-[minmax(0,1fr)_minmax(18rem,0.72fr)]">
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          <Label className="space-y-2">
            Strategy
            <Select
              value={strategyId}
              onValueChange={(value) => setStrategyId(value as StrategyId)}
            >
              {(strategies.data?.strategies ?? []).map((strategy) => (
                <option key={strategy.id} value={strategy.id}>
                  {strategy.name}
                </option>
              ))}
            </Select>
          </Label>
          <Label className="space-y-2">
            Universe
            <Select
              value={effectiveWatchlistId ?? ""}
              onValueChange={(value) => setWatchlistId(Number(value))}
            >
              {allWatchlists.map((watchlist) => (
                <option key={watchlist.id} value={watchlist.id}>
                  {watchlist.name} ({watchlist.instrumentCount})
                </option>
              ))}
            </Select>
          </Label>
          <Label className="space-y-2">
            Holding bars
            <Input
              type="number"
              min="1"
              max="60"
              value={holdingBars}
              onChange={(event) => setHoldingBars(event.target.value)}
            />
          </Label>
          <Label className="space-y-2">
            Start date
            <Input
              type="date"
              value={startDate}
              onChange={(event) => setStartDate(event.target.value)}
            />
          </Label>
          <Label className="space-y-2">
            End date
            <Input
              type="date"
              value={endDate}
              onChange={(event) => setEndDate(event.target.value)}
            />
          </Label>
          <Label className="space-y-2">
            Reference capital (₹)
            <Input
              type="number"
              min="1"
              step="1000"
              value={initialCapital}
              onChange={(event) => setInitialCapital(event.target.value)}
            />
          </Label>
        </div>

        <div className="flex flex-col justify-between border-l-0 border-border lg:border-l lg:pl-5">
          <div>
            <p className="section-label text-primary">Current test</p>
            <h2 className="mt-2 text-lg font-semibold">
              {selectedStrategy?.name ?? "Loading strategies…"}
            </h2>
            <p className="mt-2 text-sm leading-6 text-muted-foreground">
              {selectedStrategy?.description ??
                "The strategy catalog supplies every available scanner automatically."}
            </p>
            {selectedStrategy?.requiresFundamentals ? (
              <Badge variant="warning" className="mt-3">
                Technical proxy
              </Badge>
            ) : null}
          </div>
          <Button
            className="mt-5 w-full"
            onClick={() => void run()}
            disabled={
              !effectiveWatchlistId ||
              running ||
              strategies.loading ||
              watchlists.loading
            }
          >
            {running ? (
              <Loader2 className="animate-spin" aria-hidden="true" />
            ) : (
              <Play aria-hidden="true" />
            )}
            {running ? "Replaying history…" : "Run backtest"}
          </Button>
        </div>
      </section>

      {strategies.error || watchlists.error ? (
        <ErrorState
          message={
            strategies.error ??
            watchlists.error ??
            "Could not load backtest controls."
          }
        />
      ) : null}
      {error ? <ErrorState message={error} /> : null}
      {result ? (
        <BacktestResults ref={resultRef} result={result} />
      ) : (
        <BacktestEmpty />
      )}
    </div>
  );
}

function BacktestEmpty() {
  return (
    <section className="grid min-h-72 place-items-center border-b border-border text-center">
      <div className="max-w-md">
        <BarChart3
          className="mx-auto size-10 text-primary"
          aria-hidden="true"
        />
        <h2 className="mt-4 text-lg font-semibold">
          Choose a strategy and replay it
        </h2>
        <p className="mt-2 text-sm leading-6 text-muted-foreground">
          Results use only candles already stored on this machine. Run a full
          data sync first when the selected period is not covered.
        </p>
      </div>
    </section>
  );
}

const BacktestResults = forwardRef<HTMLDivElement, { result: BacktestOut }>(
  function BacktestResults({ result }, ref) {
    const summary = result.summary;
    const metrics = [
      [
        "Total return",
        pct(summary.totalReturnPct),
        `Nifty ${pct(summary.benchmarkReturnPct)}`,
      ],
      [
        "Win rate",
        pct(summary.winRatePct),
        `${summary.wins} wins / ${summary.losses} losses`,
      ],
      [
        "Average signal",
        pct(summary.averageReturnPct),
        `Median ${pct(summary.medianReturnPct)}`,
      ],
      [
        "Profit factor",
        summary.profitFactor == null
          ? "—"
          : formatNumber(summary.profitFactor, 2),
        `${summary.signals} closed signals`,
      ],
      [
        "Max drawdown",
        pct(summary.maxDrawdownPct),
        `Worst signal ${pct(summary.worstReturnPct)}`,
      ],
      [
        "Ending value",
        money(summary.endingCapital),
        `Started at ${money(summary.initialCapital)}`,
      ],
    ];

    return (
      <div ref={ref} className="space-y-5">
        <section
          data-backtest-enter
          className="flex flex-wrap items-center justify-between gap-3 border-b border-border pb-3"
        >
          <div>
            <p className="section-label text-primary">Completed replay</p>
            <h2 className="mt-1 text-xl font-semibold">
              {result.strategyName}
            </h2>
          </div>
          <div className="flex flex-wrap gap-2">
            <Badge variant="outline">{result.timeframe} bars</Badge>
            <Badge variant="outline">{result.evaluatedSessions} sessions</Badge>
            <Badge variant="outline">{result.evaluatedSymbols} symbols</Badge>
            {result.technicalProxy ? (
              <Badge variant="warning">Technical proxy</Badge>
            ) : null}
          </div>
        </section>

        <section
          data-backtest-enter
          aria-label="Backtest key metrics"
          className="grid divide-y divide-border border-y border-border sm:grid-cols-2 sm:divide-x sm:divide-y-0 xl:grid-cols-6"
        >
          {metrics.map(([label, value, detail]) => (
            <div key={label} className="px-4 py-4 first:pl-0 xl:first:pl-0">
              <p className="text-[0.6875rem] font-semibold uppercase text-muted-foreground">
                {label}
              </p>
              <p className="mt-1 font-mono text-xl font-semibold tabular-nums">
                {value}
              </p>
              <p className="mt-1 text-xs text-muted-foreground">{detail}</p>
            </div>
          ))}
        </section>

        <section
          data-backtest-enter
          className="grid gap-5 xl:grid-cols-[minmax(0,1.65fr)_minmax(20rem,0.75fr)]"
        >
          <ChartPanel
            title="Realized equity"
            description="Fixed equal allocation per signal, added when each position exits."
          >
            <LineChart points={result.equityCurve} formatValue={money} />
          </ChartPanel>
          <ChartPanel
            title="Drawdown"
            description="Decline from the highest realized equity value."
          >
            <LineChart
              points={result.drawdownCurve}
              formatValue={pct}
              negative
            />
          </ChartPanel>
        </section>

        <section data-backtest-enter>
          <ChartPanel
            title="Monthly realized return"
            description="Contribution to initial capital from signals closing in each month."
          >
            <MonthlyBars values={result.monthlyReturns} />
          </ChartPanel>
        </section>

        <section data-backtest-enter>
          <h2 className="mb-3 text-base font-semibold">Signal ledger</h2>
          <EnterpriseDataTable
            rows={result.trades}
            columns={tradeColumns}
            getRowId={(trade) => `${trade.instrumentKey}-${trade.signalDate}`}
            label="Backtest signals"
            searchPlaceholder="Find symbol"
            initialSort={{ columnId: "signalDate", direction: "desc" }}
            emptyTitle="No closed signals in this period"
            emptyDescription="Try a longer period, a shorter holding window, or another universe."
          />
        </section>

        <Alert variant="warning" data-backtest-enter>
          <AlertTriangle aria-hidden="true" />
          <AlertTitle>Read before comparing returns</AlertTitle>
          <AlertDescription>
            <ul className="list-disc space-y-1 pl-4">
              {result.limitations.map((limitation) => (
                <li key={limitation}>{limitation}</li>
              ))}
            </ul>
          </AlertDescription>
        </Alert>
      </div>
    );
  },
);

function ChartPanel({
  title,
  description,
  children,
}: {
  title: string;
  description: string;
  children: React.ReactNode;
}) {
  return (
    <div className="min-w-0 border-b border-border pb-4">
      <div className="mb-3 flex items-start gap-3">
        <TrendingUp className="mt-0.5 size-4 text-primary" aria-hidden="true" />
        <div>
          <h3 className="text-sm font-semibold">{title}</h3>
          <p className="text-xs text-muted-foreground">{description}</p>
        </div>
      </div>
      {children}
    </div>
  );
}

function LineChart({
  points,
  formatValue,
  negative = false,
}: {
  points: BacktestPoint[];
  formatValue: (value: number) => string;
  negative?: boolean;
}) {
  const geometry = useMemo(() => chartGeometry(points), [points]);
  if (!geometry)
    return (
      <p className="grid h-56 place-items-center text-sm text-muted-foreground">
        No closed signals to chart.
      </p>
    );
  return (
    <svg
      viewBox="0 0 760 260"
      className="h-64 w-full"
      role="img"
      aria-label={`${negative ? "Drawdown" : "Equity"} chart`}
    >
      {[30, 95, 160, 225].map((y) => (
        <line
          key={y}
          x1="44"
          x2="744"
          y1={y}
          y2={y}
          stroke="hsl(var(--border))"
          strokeDasharray="3 7"
        />
      ))}
      <path
        d={`${geometry.path} L744 225 L44 225 Z`}
        fill={
          negative
            ? "hsl(var(--destructive) / 0.08)"
            : "hsl(var(--primary) / 0.1)"
        }
      />
      <path
        data-chart-line
        d={geometry.path}
        fill="none"
        stroke={negative ? "hsl(var(--destructive))" : "hsl(var(--primary))"}
        strokeWidth="3"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      {geometry.points.map((point, index) => (
        <circle
          key={`${point.date}-${index}`}
          cx={point.x}
          cy={point.y}
          r="3"
          fill="hsl(var(--background))"
          stroke={negative ? "hsl(var(--destructive))" : "hsl(var(--primary))"}
          className="origin-center transition-transform hover:scale-150"
        >
          <title>
            {formatSessionDate(point.date)} · {formatValue(point.value)}
          </title>
        </circle>
      ))}
      <text x="44" y="250" fill="hsl(var(--muted-foreground))" fontSize="11">
        {formatSessionDate(points[0]?.date)}
      </text>
      <text
        x="744"
        y="250"
        textAnchor="end"
        fill="hsl(var(--muted-foreground))"
        fontSize="11"
      >
        {formatSessionDate(points.at(-1)?.date)}
      </text>
      <text x="44" y="20" fill="hsl(var(--muted-foreground))" fontSize="11">
        {formatValue(geometry.max)}
      </text>
      <text x="44" y="221" fill="hsl(var(--muted-foreground))" fontSize="11">
        {formatValue(geometry.min)}
      </text>
    </svg>
  );
}

export function chartGeometry(points: BacktestPoint[]) {
  if (points.length === 0) return null;
  const values = points.map((point) => point.value);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const spread = max - min || Math.abs(max) || 1;
  const plotted = points.map((point, index) => ({
    ...point,
    x: 44 + (index / Math.max(1, points.length - 1)) * 700,
    y: 225 - ((point.value - min) / spread) * 195,
  }));
  return {
    min,
    max,
    points: plotted,
    path: plotted
      .map(
        (point, index) =>
          `${index ? "L" : "M"}${point.x.toFixed(2)} ${point.y.toFixed(2)}`,
      )
      .join(" "),
  };
}

function MonthlyBars({ values }: { values: BacktestOut["monthlyReturns"] }) {
  if (!values.length)
    return (
      <p className="grid h-36 place-items-center text-sm text-muted-foreground">
        No monthly returns yet.
      </p>
    );
  const extent = Math.max(
    ...values.map((value) => Math.abs(value.returnPct)),
    1,
  );
  return (
    <div className="flex h-44 items-center gap-2 overflow-x-auto border-y border-border px-2 py-3">
      {values.map((value) => (
        <div
          key={value.month}
          className="flex h-full min-w-14 flex-1 flex-col items-center justify-center gap-1"
        >
          <span className="text-[10px] font-medium tabular-nums">
            {pct(value.returnPct)}
          </span>
          <div className="flex h-24 w-full items-center justify-center border-y border-border/60">
            <span
              title={`${value.month}: ${pct(value.returnPct)}`}
              className={`w-3 rounded-sm transition-[height,width] duration-300 hover:w-5 ${value.returnPct >= 0 ? "bg-primary" : "bg-destructive"}`}
              style={{
                height: `${Math.max(3, (Math.abs(value.returnPct) / extent) * 88)}px`,
              }}
            />
          </div>
          <span className="text-[10px] text-muted-foreground">
            {value.month}
          </span>
        </div>
      ))}
    </div>
  );
}

const tradeColumns = [
  {
    id: "symbol",
    header: "Symbol",
    hideable: false,
    sortValue: (row: BacktestTrade) => row.symbol,
    searchValue: (row: BacktestTrade) => `${row.symbol} ${row.instrumentKey}`,
    cell: (row: BacktestTrade) => <strong>{row.symbol}</strong>,
  },
  {
    id: "signalDate",
    header: "Signal",
    sortValue: (row: BacktestTrade) => row.signalDate,
    cell: (row: BacktestTrade) => formatSessionDate(row.signalDate),
  },
  {
    id: "entryDate",
    header: "Entry",
    sortValue: (row: BacktestTrade) => row.entryDate,
    cell: (row: BacktestTrade) =>
      `${formatSessionDate(row.entryDate)} · ₹${formatNumber(row.entryPrice, 2)}`,
  },
  {
    id: "exitDate",
    header: "Exit",
    sortValue: (row: BacktestTrade) => row.exitDate,
    cell: (row: BacktestTrade) =>
      `${formatSessionDate(row.exitDate)} · ₹${formatNumber(row.exitPrice, 2)}`,
  },
  {
    id: "returnPct",
    header: "Return",
    sortValue: (row: BacktestTrade) => row.returnPct,
    cellClassName: (row: BacktestTrade) =>
      row.won ? "text-success font-semibold" : "text-destructive font-semibold",
    cell: (row: BacktestTrade) => pct(row.returnPct),
  },
] as const;
