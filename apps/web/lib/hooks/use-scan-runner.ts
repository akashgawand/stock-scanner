"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { errorMessage } from "@/lib/api/client";
import { createScan, getScan } from "@/lib/api/endpoints";
import type { ScanCreateRequest, ScanOut } from "@/lib/api/types";
import { isTerminalScanStatus } from "@/lib/api/types";

export const DEFAULT_POLL_INTERVAL_MS = 2_000;
/** Zero means keep polling until the job finishes or the user stops waiting. */
export const DEFAULT_MAX_POLL_ATTEMPTS = 0;

export type ScanPhase = "idle" | "starting" | "polling" | "done" | "error";

export interface ScanRunnerState {
  phase: ScanPhase;
  /** The most recent scan payload seen, including intermediate poll results. */
  scan: ScanOut | null;
  /** Id returned by a 202 response while the scan is still running. */
  pendingScanId: string | null;
  attempts: number;
  maxAttempts: number;
  error: string | null;
}

const INITIAL_STATE: ScanRunnerState = {
  phase: "idle",
  scan: null,
  pendingScanId: null,
  attempts: 0,
  maxAttempts: DEFAULT_MAX_POLL_ATTEMPTS,
  error: null,
};

export interface ScanRunnerOptions {
  /** False leaves an accepted background scan for the user to refresh manually. */
  autoPoll?: boolean;
  pollIntervalMs?: number;
  maxAttempts?: number;
  onComplete?: (scan: ScanOut) => void;
}

function delay(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) {
      reject(new DOMException("Aborted", "AbortError"));
      return;
    }
    const timer = setTimeout(() => {
      signal.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    function onAbort() {
      clearTimeout(timer);
      reject(new DOMException("Aborted", "AbortError"));
    }
    signal.addEventListener("abort", onAbort, { once: true });
  });
}

/**
 * Start a scan and follow it to a terminal status.
 *
 * `POST /api/v1/scans` answers either 200 with a finished scan, or 202 with
 * `{id, status, pollUrl}`. With `autoPoll` enabled, the 202 case polls
 * `GET /api/v1/scans/{id}` every `pollIntervalMs` until it is terminal.
 */
export function useScanRunner(options: ScanRunnerOptions = {}) {
  const {
    autoPoll = true,
    pollIntervalMs = DEFAULT_POLL_INTERVAL_MS,
    maxAttempts = DEFAULT_MAX_POLL_ATTEMPTS,
    onComplete,
  } = options;

  const [state, setState] = useState<ScanRunnerState>({
    ...INITIAL_STATE,
    maxAttempts,
  });

  const abortRef = useRef<AbortController | null>(null);
  const onCompleteRef = useRef(onComplete);
  onCompleteRef.current = onComplete;

  useEffect(() => {
    return () => abortRef.current?.abort();
  }, []);

  const cancel = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    setState((previous) =>
      previous.phase === "starting" || previous.phase === "polling"
        ? { ...previous, phase: "idle" }
        : previous,
    );
  }, []);

  const reset = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    setState({ ...INITIAL_STATE, maxAttempts });
  }, [maxAttempts]);

  /** Adopt an already-finished scan (e.g. the CSV flow's synchronous result). */
  const adopt = useCallback(
    (scan: ScanOut) => {
      setState({
        phase: "done",
        scan,
        pendingScanId: null,
        attempts: 0,
        maxAttempts,
        error: null,
      });
    },
    [maxAttempts],
  );

  const start = useCallback(
    async (payload: ScanCreateRequest): Promise<ScanOut | null> => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      setState({
        ...INITIAL_STATE,
        maxAttempts,
        phase: "starting",
      });

      try {
        const result = await createScan(payload, { signal: controller.signal });

        if (!result.accepted) {
          if (controller.signal.aborted) return null;
          setState({
            phase: "done",
            scan: result.scan,
            pendingScanId: null,
            attempts: 0,
            maxAttempts,
            error: null,
          });
          onCompleteRef.current?.(result.scan);
          return result.scan;
        }

        const scanId = result.pending.id;
        setState((previous) => ({
          ...previous,
          phase: "polling",
          pendingScanId: scanId,
        }));

        if (!autoPoll) {
          setState((previous) => ({
            ...previous,
            phase: "idle",
          }));
          return null;
        }

        for (
          let attempt = 1;
          maxAttempts === 0 || attempt <= maxAttempts;
          attempt += 1
        ) {
          await delay(pollIntervalMs, controller.signal);
          const scan = await getScan(scanId, { signal: controller.signal });
          if (controller.signal.aborted) return null;

          const terminal = isTerminalScanStatus(scan.status);
          setState((previous) => ({
            ...previous,
            phase: terminal ? "done" : "polling",
            scan,
            attempts: attempt,
            pendingScanId: terminal ? null : scanId,
          }));

          if (terminal) {
            onCompleteRef.current?.(scan);
            return scan;
          }
        }

        setState((previous) => ({
          ...previous,
          phase: "error",
          error: `The scan did not finish after ${maxAttempts} checks. It may still be running — open the scan history to check its final status.`,
        }));
        return null;
      } catch (error) {
        if (controller.signal.aborted) return null;
        setState((previous) => ({
          ...previous,
          phase: "error",
          error: errorMessage(error),
        }));
        return null;
      } finally {
        if (abortRef.current === controller) abortRef.current = null;
      }
    },
    [autoPoll, maxAttempts, pollIntervalMs],
  );

  const isRunning = state.phase === "starting" || state.phase === "polling";

  return { state, start, cancel, reset, adopt, isRunning };
}
