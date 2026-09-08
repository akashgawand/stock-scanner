"use client";

import { useState, type ChangeEvent, type FormEvent } from "react";

import { FileCheck2, FileUp, Loader2, Upload } from "lucide-react";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import {
  DEFAULT_FAST_EMA,
  DEFAULT_SLOW_EMA,
  GoldenCrossSettings,
  goldenCrossSettingsError,
} from "@/components/golden-cross-settings";
import { PageHeader } from "@/components/page-header";
import { ScanResultView } from "@/components/scan-result-view";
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
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { SkeletonBlock } from "@/components/ui/skeleton";
import { errorMessage, isApiError, type ApiError } from "@/lib/api/client";
import { createCsvScan, listStrategies } from "@/lib/api/endpoints";
import type { ScanOut, StrategyId } from "@/lib/api/types";
import { useAsync } from "@/lib/hooks/use-async";

const DEFAULT_BENCHMARK = "NIFTY 50";
const REQUIRED_HEADER = "date,symbol,open,high,low,close,volume";

export function CsvClient() {
  const strategies = useAsync((signal) => listStrategies({ signal }), []);
  const [file, setFile] = useState<File | null>(null);
  const [strategyId, setStrategyId] = useState<StrategyId>("purple_setup");
  const [fastEma, setFastEma] = useState(DEFAULT_FAST_EMA);
  const [slowEma, setSlowEma] = useState(DEFAULT_SLOW_EMA);
  const [benchmark, setBenchmark] = useState(DEFAULT_BENCHMARK);
  const [scan, setScan] = useState<ScanOut | null>(null);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<ApiError | Error | null>(null);
  const emaError = goldenCrossSettingsError(fastEma, slowEma);
  const scanSettingsValid =
    strategyId !== "ema_golden_cross" || emaError === null;
  const csvStrategies = (strategies.data?.strategies ?? []).filter(
    (strategy) => strategy.supportsCsv !== false,
  );
  const selectedStrategy = csvStrategies.find(
    (strategy) => strategy.id === strategyId,
  );
  const minimumHistory =
    strategyId === "ema_golden_cross"
      ? String(Number(slowEma) + 1)
      : strategyId === "daily_ema_pullback" ||
          strategyId === "about_to_breakout" ||
          strategyId === "breakout_confirmed"
        ? "201"
        : strategyId === "weekly_trendline_breakout"
          ? "30 weekly"
          : "800";

  function handleFileChange(event: ChangeEvent<HTMLInputElement>) {
    setFile(event.target.files?.[0] ?? null);
    setError(null);
  }

  function chooseFile() {
    document.getElementById("csv-file")?.click();
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file || benchmark.trim() === "" || !scanSettingsValid) return;

    setUploading(true);
    setError(null);
    setScan(null);
    try {
      setScan(
        await createCsvScan(file, {
          benchmarkSymbol: benchmark.trim(),
          strategyId,
          fastEma:
            strategyId === "ema_golden_cross" ? Number(fastEma) : undefined,
          slowEma:
            strategyId === "ema_golden_cross" ? Number(slowEma) : undefined,
        }),
      );
    } catch (caught) {
      setError(
        caught instanceof Error ? caught : new Error(errorMessage(caught)),
      );
    } finally {
      setUploading(false);
    }
  }

  return (
    <div className="workspace">
      <PageHeader
        title="Data import"
        description="Evaluate a combined candle file and inspect the result without leaving this workspace."
      />

      <Card>
        <CardHeader className="border-b border-border/70 p-4 sm:px-5">
          <CardTitle>Import controls</CardTitle>
          <CardDescription>
            Select the file, strategy, and benchmark, then run one stored-file
            scan.
          </CardDescription>
        </CardHeader>
        <CardContent className="p-4 sm:p-5">
          <form onSubmit={handleSubmit} className="space-y-4">
            <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-[minmax(20rem,1.35fr)_minmax(14rem,0.8fr)_minmax(14rem,0.8fr)]">
              <div className="space-y-1.5 md:col-span-2 xl:col-span-1">
                <Label htmlFor="csv-file">CSV file</Label>
                <Input
                  id="csv-file"
                  type="file"
                  accept=".csv,text/csv"
                  onChange={handleFileChange}
                  required
                  aria-describedby="csv-file-hint"
                  className="file:mr-3 file:cursor-pointer file:rounded file:px-2 file:py-1"
                />
                <p id="csv-file-hint" className="text-xs text-muted-foreground">
                  Required columns:{" "}
                  <code className="font-mono">{REQUIRED_HEADER}</code>
                </p>
                {file ? (
                  <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                    <Badge variant="secondary">
                      <FileCheck2 aria-hidden="true" className="size-3" />
                      Ready
                    </Badge>
                    <span className="max-w-full truncate font-medium text-foreground">
                      {file.name}
                    </span>
                    <span className="tabular">
                      {(file.size / 1024 / 1024).toFixed(2)} MB
                    </span>
                  </div>
                ) : null}
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="csv-strategy">Scan strategy</Label>
                <Select
                  id="csv-strategy"
                  value={strategyId}
                  onChange={(event) =>
                    setStrategyId(event.target.value as StrategyId)
                  }
                  disabled={uploading || strategies.loading}
                >
                  {csvStrategies.map((strategy) => (
                    <option key={strategy.id} value={strategy.id}>
                      {strategy.name}
                    </option>
                  ))}
                </Select>
                <p className="text-xs text-muted-foreground">
                  {selectedStrategy?.description ??
                    "Choose the rules applied to the imported candles."}
                </p>
                {strategies.error ? (
                  <p className="text-xs text-destructive" role="alert">
                    Strategies could not be loaded: {strategies.error}
                  </p>
                ) : null}
              </div>

              <div className="space-y-1.5">
                <Label htmlFor="csv-benchmark">Benchmark symbol</Label>
                <Input
                  id="csv-benchmark"
                  value={benchmark}
                  onChange={(event) => setBenchmark(event.target.value)}
                  required
                  aria-describedby="csv-benchmark-hint"
                  autoComplete="off"
                />
                <p
                  id="csv-benchmark-hint"
                  className="text-xs text-muted-foreground"
                >
                  Must exactly match a symbol present in the file.
                </p>
              </div>
            </div>

            {strategyId === "ema_golden_cross" ? (
              <div className="border-t border-border/70 pt-4">
                <GoldenCrossSettings
                  idPrefix="csv"
                  fastValue={fastEma}
                  slowValue={slowEma}
                  onFastChange={setFastEma}
                  onSlowChange={setSlowEma}
                  disabled={uploading}
                />
              </div>
            ) : null}

            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border/70 pt-4">
              <p className="max-w-2xl text-xs leading-5 text-muted-foreground">
                Use NSE session dates in IST and include at least{" "}
                {minimumHistory} sessions per symbol, plus the benchmark rows.
              </p>
              <Button
                type="submit"
                className="min-w-48"
                disabled={
                  uploading ||
                  !file ||
                  benchmark.trim() === "" ||
                  !scanSettingsValid
                }
              >
                {uploading ? (
                  <Loader2 aria-hidden="true" className="animate-spin" />
                ) : (
                  <Upload aria-hidden="true" />
                )}
                {uploading ? "Scanning the file..." : "Run CSV scan"}
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>

      <div aria-live="polite" className="min-w-0 space-y-4">
        {uploading ? (
          <Card>
            <CardContent className="p-5">
              <SkeletonBlock
                lines={5}
                label="Uploading and scanning the CSV file"
              />
              <p className="mt-3 text-sm text-muted-foreground">
                Parsing the file and evaluating every symbol. Results will
                replace this status when the scan finishes.
              </p>
            </CardContent>
          </Card>
        ) : null}

        {error ? (
          <CsvErrorDetails error={error} onChooseFile={chooseFile} />
        ) : null}

        {scan ? (
          <ScanResultView scan={scan} showDiagnosticsLink={false} />
        ) : !uploading && !error ? (
          <EmptyState
            className="min-h-48"
            icon={<FileUp className="size-8" />}
            title="No CSV scanned yet"
            description="Choose a combined candle file above. Results and export controls will remain on this page."
            action={
              <Button variant="outline" onClick={chooseFile}>
                <FileUp aria-hidden="true" />
                Choose CSV file
              </Button>
            }
          />
        ) : null}
      </div>
    </div>
  );
}

function CsvErrorDetails({
  error,
  onChooseFile,
}: {
  error: Error;
  onChooseFile: () => void;
}) {
  if (!isApiError(error)) {
    return (
      <div className="space-y-3">
        <ErrorState title="Upload failed" message={error.message} />
        <Button variant="outline" onClick={onChooseFile}>
          <FileUp aria-hidden="true" />
          Choose another file
        </Button>
      </div>
    );
  }

  const detailEntries = Object.entries(error.details);

  return (
    <Alert variant="destructive" role="alert">
      <AlertTitle>{titleForCode(error.code)}</AlertTitle>
      <AlertDescription className="space-y-3">
        <p>{error.message}</p>
        {detailEntries.length > 0 ? (
          <div>
            <p className="mb-1 text-sm font-semibold">Details reported:</p>
            <dl className="space-y-1 text-sm">
              {detailEntries.map(([key, value]) => (
                <div key={key} className="flex flex-wrap gap-x-2">
                  <dt className="font-mono text-muted-foreground">{key}</dt>
                  <dd className="font-mono">
                    {typeof value === "object"
                      ? JSON.stringify(value)
                      : String(value)}
                  </dd>
                </div>
              ))}
            </dl>
          </div>
        ) : null}
        <p className="text-xs">
          Error code: <code className="font-mono">{error.code}</code>
        </p>
        <Button variant="outline" size="sm" onClick={onChooseFile}>
          <FileUp aria-hidden="true" />
          Choose another file
        </Button>
      </AlertDescription>
    </Alert>
  );
}

function titleForCode(code: string): string {
  switch (code) {
    case "CSV_INVALID":
      return "The CSV could not be read";
    case "CSV_TOO_LARGE":
      return "The CSV is too large";
    case "VALIDATION_ERROR":
      return "The upload was rejected";
    case "BENCHMARK_NOT_RESOLVED":
      return "The benchmark symbol was not found in the file";
    case "INSUFFICIENT_HISTORY_EMA800":
      return "The file does not contain enough history";
    default:
      return "The CSV scan failed";
  }
}
