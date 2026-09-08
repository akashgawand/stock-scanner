"use client";

import { AlertTriangle, CheckCircle2, Loader2 } from "lucide-react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import type { ScanRunnerState } from "@/lib/hooks/use-scan-runner";
import { pluralize } from "@/lib/format";

export interface ScanProgressProps {
  state: ScanRunnerState;
  onCancel?: () => void;
  className?: string;
}

/**
 * Visible progress for a scan that the backend accepted with 202 and is still
 * running. Shows the poll count against the bound so the wait is never silent.
 */
export function ScanProgress({
  state,
  onCancel,
  className,
}: ScanProgressProps) {
  if (state.phase === "idle") return null;

  if (state.phase === "error") {
    return (
      <Alert variant="destructive" role="alert" className={className}>
        <AlertTriangle aria-hidden="true" />
        <AlertTitle>Scan did not complete</AlertTitle>
        <AlertDescription>
          {state.error ?? "The scan stopped before it produced a result."}
        </AlertDescription>
      </Alert>
    );
  }

  if (state.phase === "done") {
    const scan = state.scan;
    if (!scan) return null;

    if (scan.status === "FAILED") {
      return (
        <Alert variant="destructive" role="alert" className={className}>
          <AlertTriangle aria-hidden="true" />
          <AlertTitle>Scan failed</AlertTitle>
          <AlertDescription>
            {scan.errorSummary ??
              "The scan failed. Open Diagnostics for the per-symbol reasons."}
          </AlertDescription>
        </Alert>
      );
    }

    if (scan.status === "PARTIAL") {
      return (
        <Alert variant="warning" role="status" className={className}>
          <AlertTriangle aria-hidden="true" />
          <AlertTitle>Scan finished with gaps</AlertTitle>
          <AlertDescription>
            {scan.summary.scanned} of {scan.summary.requested} symbols were
            evaluated and {pluralize(scan.summary.invalid, "symbol")} could not
            be. These results are incomplete — see Diagnostics.
          </AlertDescription>
        </Alert>
      );
    }

    return (
      <Alert variant="success" role="status" className={className}>
        <CheckCircle2 aria-hidden="true" />
        <AlertTitle>Scan complete</AlertTitle>
        <AlertDescription>
          {pluralize(scan.summary.scanned, "symbol")} evaluated,{" "}
          {pluralize(scan.summary.matched, "match", "matches")} found.
        </AlertDescription>
      </Alert>
    );
  }

  return (
    <Alert
      variant="info"
      role="status"
      aria-live="polite"
      className={className}
    >
      <Loader2 aria-hidden="true" className="animate-spin" />
      <AlertTitle>
        {state.phase === "starting"
          ? "Starting the scan…"
          : "Scan in progress…"}
      </AlertTitle>
      <AlertDescription className="space-y-3">
        <p>
          {state.phase === "starting"
            ? "Submitting the request to the scanner service."
            : state.maxAttempts > 0
              ? `The scanner accepted the job and is working through the watchlist. Checked ${state.attempts} of ${state.maxAttempts} times.`
              : `The scanner accepted the job and is working through the watchlist. Checked ${state.attempts} times so far.`}
        </p>

        {state.maxAttempts > 0 ? (
          <div
            role="progressbar"
            aria-label="Scan progress"
            aria-valuemin={0}
            aria-valuemax={state.maxAttempts}
            aria-valuenow={state.attempts}
            aria-valuetext={`Check ${state.attempts} of ${state.maxAttempts}`}
            className="h-2 w-full overflow-hidden rounded-full bg-muted"
          >
            <div
              className="h-full rounded-full bg-primary transition-[width] duration-500"
              style={{
                width: `${Math.max(4, Math.round((state.attempts / state.maxAttempts) * 100))}%`,
              }}
            />
          </div>
        ) : null}

        {state.scan ? (
          <p className="text-xs text-muted-foreground">
            Current status:{" "}
            <span className="font-mono font-semibold">{state.scan.status}</span>
          </p>
        ) : null}

        {onCancel ? (
          <Button variant="outline" size="sm" onClick={onCancel}>
            Stop waiting
          </Button>
        ) : null}
      </AlertDescription>
    </Alert>
  );
}
