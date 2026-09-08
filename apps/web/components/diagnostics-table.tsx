"use client";
import { EnterpriseDataTable } from "@/components/enterprise-data-table";
import { useMemo, useState } from "react";

import { ClipboardCheck } from "lucide-react";

import { EmptyState } from "@/components/empty-state";
import { Badge } from "@/components/ui/badge";
import { Select } from "@/components/ui/select";
import type { DiagnosticOut } from "@/lib/api/types";
import { formatSessionDate, pluralize } from "@/lib/format";

/**
 * Human-readable label and explanation for every diagnostic code the backend
 * can emit, mirroring `DIAGNOSTIC_MESSAGES` in
 * `services/scanner/app/core/errors.py`. The backend's own `message` is always
 * shown as well; this adds the "what do I do about it" half.
 */
export const DIAGNOSTIC_INFO: Record<
  string,
  { label: string; guidance: string; severity: "warning" | "info" | "error" }
> = {
  UPSTOX_NOT_CONNECTED: {
    label: "Upstox not connected",
    guidance:
      "Connect Upstox from the dashboard, then sync data and run the scan again.",
    severity: "error",
  },
  UPSTOX_AUTH_EXPIRED: {
    label: "Authentication expired",
    guidance:
      "The Upstox access token expired mid-scan. Reconnect Upstox from the dashboard and re-run the scan.",
    severity: "error",
  },
  UPSTOX_NOT_CONFIGURED: {
    label: "Upstox not configured",
    guidance:
      "The scanner service has no Upstox client credentials. Configure them server-side and restart it.",
    severity: "error",
  },
  UPSTOX_OAUTH_FAILED: {
    label: "Upstox authorization failed",
    guidance:
      "Upstox rejected the authorization attempt. Try connecting again.",
    severity: "error",
  },
  UPSTOX_OAUTH_STATE_INVALID: {
    label: "Login attempt expired",
    guidance: "The sign-in attempt timed out or did not match. Start it again.",
    severity: "error",
  },
  PROVIDER_RATE_LIMITED: {
    label: "Provider rate-limited",
    guidance:
      "Upstox throttled the request. Wait a minute and re-run the scan; nothing is wrong with the symbol.",
    severity: "warning",
  },
  PROVIDER_UNAVAILABLE: {
    label: "Provider temporarily unavailable",
    guidance:
      "Upstox could not be reached. This is transient — re-run the scan shortly.",
    severity: "warning",
  },
  PROVIDER_BAD_RESPONSE: {
    label: "Unreadable provider response",
    guidance:
      "Upstox returned data the scanner could not parse. Re-run the scan; report it if it persists.",
    severity: "warning",
  },
  INSTRUMENT_NOT_FOUND: {
    label: "Invalid instrument",
    guidance:
      "No active NSE instrument matches this symbol. Refresh the instrument master, then correct the symbol in the watchlist.",
    severity: "error",
  },
  INSTRUMENT_AMBIGUOUS: {
    label: "Ambiguous instrument",
    guidance:
      "Several instruments match this symbol. Pick the intended one explicitly on the Watchlists page.",
    severity: "error",
  },
  INSTRUMENTS_STALE: {
    label: "Instrument master is stale",
    guidance: "Run 'Refresh instruments' from the dashboard, then scan again.",
    severity: "warning",
  },
  BENCHMARK_NOT_RESOLVED: {
    label: "Benchmark not resolved",
    guidance:
      "Nifty 50 could not be resolved from the instrument master. Refresh instruments and re-run the scan.",
    severity: "error",
  },
  NO_DATA: {
    label: "No data",
    guidance:
      "No daily candles are stored for this instrument. Run 'Sync data' from the dashboard.",
    severity: "warning",
  },
  INSUFFICIENT_HISTORY_SLOW_EMA: {
    label: "Insufficient slow-EMA history",
    guidance:
      "Not enough completed daily sessions are stored to calculate the selected slow SMA.",
    severity: "info",
  },
  INSUFFICIENT_HISTORY_PULLBACK: {
    label: "Insufficient pullback history",
    guidance:
      "At least 201 completed daily sessions are required to calculate EMA 200, RSI 14 and ATR 14.",
    severity: "info",
  },
  INSUFFICIENT_HISTORY_BREAKOUT: {
    label: "Insufficient breakout history",
    guidance:
      "At least 201 completed daily sessions are required for EMA 200 and the breakout evidence windows.",
    severity: "info",
  },
  INSUFFICIENT_HISTORY_EMA800: {
    label: "Insufficient EMA 800 history",
    guidance:
      "Fewer than 800 completed daily sessions are stored, so EMA 800 cannot be computed. Recently listed symbols may never qualify.",
    severity: "info",
  },
  INSUFFICIENT_HISTORY_BANDS: {
    label: "Insufficient band history",
    guidance:
      "Not enough history to form the Bollinger Bands over the configured period. Sync more history.",
    severity: "info",
  },
  INSUFFICIENT_HISTORY_COMPARISON: {
    label: "Insufficient comparison history",
    guidance:
      "Not enough history for the relative-return comparison against Nifty 50.",
    severity: "info",
  },
  MISSING_BENCHMARK_ALIGNMENT: {
    label: "Missing benchmark alignment",
    guidance:
      "Nifty 50 has no usable close on the anchor date this symbol needs, so alpha cannot be computed. Sync data to fill the benchmark history.",
    severity: "warning",
  },
  STALE_LATEST_CANDLE: {
    label: "Stale latest candle",
    guidance:
      "The newest stored candle predates the scan window. Run 'Sync data' to bring this symbol up to date.",
    severity: "warning",
  },
  NO_SESSION_IN_WINDOW: {
    label: "No session in window",
    guidance:
      "This symbol has no candle inside the evaluated sessions — it may have been suspended or not traded.",
    severity: "info",
  },
  NO_MATCH: {
    label: "No qualifying setup",
    guidance:
      "The symbol was evaluated correctly and simply did not meet the rules. Nothing to fix.",
    severity: "info",
  },
  DUPLICATE_CANDLES: {
    label: "Duplicate candles",
    guidance:
      "More than one candle was stored for the same session date, so the series is untrustworthy. Re-sync this symbol.",
    severity: "error",
  },
  INVALID_CANDLE_DATA: {
    label: "Invalid candle data",
    guidance:
      "Candle data contained non-finite or non-positive prices and was rejected.",
    severity: "error",
  },
  CSV_INVALID: {
    label: "Invalid CSV",
    guidance: "The uploaded CSV could not be parsed for this symbol.",
    severity: "error",
  },
};

export function diagnosticInfo(code: string) {
  return (
    DIAGNOSTIC_INFO[code] ?? {
      label: code,
      guidance:
        "The scanner reported this code without extra guidance. The message column carries the backend's explanation.",
      severity: "info" as const,
    }
  );
}

const SEVERITY_VARIANT = {
  error: "destructive",
  warning: "warning",
  info: "outline",
} as const;

export interface DiagnosticsTableProps {
  diagnostics: readonly DiagnosticOut[];
}

/**
 * Skipped and invalid symbols, grouped by diagnostic code so a single root
 * cause reads as one problem rather than fifty rows.
 */
export function DiagnosticsTable({ diagnostics }: DiagnosticsTableProps) {
  const [codeFilter, setCodeFilter] = useState("ALL");
  const groups = useMemo(() => {
    const byCode = new Map<string, DiagnosticOut[]>();
    for (const entry of diagnostics) {
      const bucket = byCode.get(entry.code);
      if (bucket) bucket.push(entry);
      else byCode.set(entry.code, [entry]);
    }
    return [...byCode.entries()]
      .map(([code, entries]) => ({ code, entries }))
      .sort((a, b) => b.entries.length - a.entries.length);
  }, [diagnostics]);
  if (diagnostics.length === 0) {
    return (
      <EmptyState
        icon={<ClipboardCheck className="size-8" />}
        title="No symbols were skipped"
        description="Every requested symbol was evaluated without a data or authentication problem."
      />
    );
  }
  const rows = diagnostics.map((entry, index) => ({
    ...entry,
    id: String(index),
  }));
  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2">
        {groups
          .filter((g) => codeFilter === "ALL" || g.code === codeFilter)
          .map((group) => {
            const info = diagnosticInfo(group.code);
            return (
              <section key={group.code}>
                <h3 className="font-semibold">{info.label}</h3>
                <Badge variant={SEVERITY_VARIANT[info.severity]}>
                  {pluralize(group.entries.length, "symbol")}
                </Badge>
                <p className="text-sm text-muted-foreground">{info.guidance}</p>
              </section>
            );
          })}
      </div>
      <EnterpriseDataTable
        rows={rows}
        getRowId={(row) => row.id}
        label="Skipped symbols"
        searchPlaceholder="Search diagnostic columns"
        itemLabel="diagnostics"
        filterRow={(row) => codeFilter === "ALL" || row.code === codeFilter}
        filters={
          <label>
            Reason
            <Select
              aria-label="Reason"
              value={codeFilter}
              onChange={(e) => setCodeFilter(e.target.value)}
            >
              <option value="ALL">All reasons ({diagnostics.length})</option>
              {groups.map((g) => (
                <option key={g.code} value={g.code}>
                  {diagnosticInfo(g.code).label} ({g.entries.length})
                </option>
              ))}
            </Select>
          </label>
        }
        columns={[
          {
            id: "symbol",
            header: "Symbol",
            hideable: false,
            sortValue: (row) => row.symbol,
            cell: (row) => <strong>{row.symbol}</strong>,
          },
          {
            id: "instrumentKey",
            header: "Instrument key",
            sortValue: (row) => row.instrumentKey,
            cell: (row) => row.instrumentKey ?? "—",
          },
          {
            id: "code",
            header: "Reason",
            sortValue: (row) => row.code,
            searchValue: (row) =>
              row.code + " " + diagnosticInfo(row.code).label,
            cell: (row) => row.code,
          },
          {
            id: "message",
            header: "Reported reason",
            sortValue: (row) => row.message,
            cell: (row) => row.message,
          },
          {
            id: "latestDataDate",
            header: "Latest data date",
            sortValue: (row) => row.latestDataDate,
            cell: (row) => formatSessionDate(row.latestDataDate),
          },
        ]}
        emptyTitle="Nothing matches these filters"
        emptyDescription="Clear the filters to restore skipped symbols."
      />
    </div>
  );
}
