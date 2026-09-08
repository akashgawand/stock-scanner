"use client";

import { useCallback, useEffect, useState } from "react";

import Link from "next/link";

import { ArrowLeft, ClipboardList, Database, ListChecks } from "lucide-react";

import { DiagnosticsTable } from "@/components/diagnostics-table";
import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { PageHeader } from "@/components/page-header";
import { ScanStatusBanner } from "@/components/scan-result-view";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { SkeletonBlock } from "@/components/ui/skeleton";
import { errorMessage, isApiError } from "@/lib/api/client";
import { getLatestScan, getScan, listScans } from "@/lib/api/endpoints";
import type { ScanOut } from "@/lib/api/types";
import { formatIst, formatSessionDate } from "@/lib/format";
import { useAsync } from "@/lib/hooks/use-async";

function scanIdFromLocation(): string {
  if (typeof window === "undefined") return "";
  return new URLSearchParams(window.location.search).get("scanId") ?? "";
}

function replaceScanInUrl(scanId: string) {
  const url = new URL(window.location.href);
  url.searchParams.set("scanId", scanId);
  window.history.replaceState(null, "", url);
}

export function DiagnosticsClient() {
  const history = useAsync((signal) => listScans({ signal }), []);

  const [selectedId, setSelectedId] = useState<string>("");
  const [scan, setScan] = useState<ScanOut | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async (scanId: string) => {
    setLoading(true);
    setError(null);
    try {
      const result = scanId ? await getScan(scanId) : await getLatestScan();
      setScan(result);
      setSelectedId(result.id);
      replaceScanInUrl(result.id);
    } catch (caught) {
      if (!scanId && isApiError(caught) && caught.status === 404) {
        setScan(null);
      } else {
        setError(errorMessage(caught));
        setScan(null);
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load(scanIdFromLocation());
  }, [load]);

  const scans = history.data?.scans ?? [];
  const normalExclusions =
    scan?.diagnostics.filter((entry) => entry.code === "NO_MATCH").length ?? 0;
  const needsAttention = (scan?.diagnostics.length ?? 0) - normalExclusions;

  return (
    <div className="workspace">
      <PageHeader
        title="Exclusion audit"
        description="Trace symbols that could not be evaluated, separate valid non-matches from data failures, and identify the required fix."
        actions={
          <Button asChild variant="outline">
            <Link href={scan ? `/scans?scanId=${scan.id}` : "/scans"}>
              <ArrowLeft aria-hidden="true" />
              Back to results
            </Link>
          </Button>
        }
      />

      <section
        className="data-surface flex flex-col gap-4 p-4 lg:flex-row lg:items-end lg:justify-between"
        aria-label="Audit controls"
      >
        <div className="w-full space-y-1.5 lg:max-w-xl">
          <Label htmlFor="diagnostics-scan">Scan</Label>
          <Select
            id="diagnostics-scan"
            value={selectedId}
            onChange={(event) => void load(event.target.value)}
            disabled={loading || scans.length === 0}
          >
            {scans.length === 0 ? (
              <option value="">No scans stored</option>
            ) : (
              scans.map((item) => (
                <option key={item.id} value={item.id}>
                  {formatSessionDate(item.asOfSession)} · {item.status} ·{" "}
                  {formatIst(item.completedAt ?? item.startedAt)}
                </option>
              ))
            )}
          </Select>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button asChild variant="outline" size="sm">
            <Link href="/">
              <Database aria-hidden="true" />
              Data and provider
            </Link>
          </Button>
          <Button asChild variant="outline" size="sm">
            <Link href="/watchlists">
              <ListChecks aria-hidden="true" />
              Manage universe
            </Link>
          </Button>
        </div>
      </section>

      {loading ? (
        <SkeletonBlock lines={8} label="Loading diagnostics" />
      ) : error ? (
        <ErrorState
          title="Could not load diagnostics"
          message={error}
          onRetry={() => void load(selectedId)}
        />
      ) : !scan ? (
        <EmptyState
          icon={<ClipboardList className="size-8" />}
          title="No scan has run yet"
          description="Diagnostics are produced by a scan. Run one from the dashboard, then come back."
          action={
            <Button asChild>
              <Link href="/">Go to the dashboard</Link>
            </Button>
          }
        />
      ) : (
        <div className="space-y-4">
          <ScanStatusBanner scan={scan} showDiagnosticsLink={false} />

          <section className="data-surface" aria-label="Audit summary">
            <div className="grid divide-y divide-border sm:grid-cols-3 sm:divide-x sm:divide-y-0">
              <AuditMetric
                label="Needs attention"
                value={String(needsAttention)}
                detail="Data, symbol or provider issue"
                tone={needsAttention > 0 ? "warning" : "success"}
              />
              <AuditMetric
                label="Valid non-matches"
                value={String(normalExclusions)}
                detail="Evaluated correctly; no action"
              />
              <AuditMetric
                label="Run coverage"
                value={`${scan.summary.scanned}/${scan.summary.requested}`}
                detail={formatSessionDate(scan.asOfSession)}
              />
            </div>
          </section>

          <DiagnosticsTable diagnostics={scan.diagnostics} />
        </div>
      )}
    </div>
  );
}

function AuditMetric({
  label,
  value,
  detail,
  tone = "neutral",
}: {
  label: string;
  value: string;
  detail: string;
  tone?: "neutral" | "warning" | "success";
}) {
  const valueClass =
    tone === "warning"
      ? "text-warning"
      : tone === "success"
        ? "text-success"
        : "text-foreground";

  return (
    <div className="px-4 py-3">
      <p className="text-xs font-medium uppercase text-muted-foreground">
        {label}
      </p>
      <p className={`tabular mt-1 text-xl font-semibold ${valueClass}`}>
        {value}
      </p>
      <p className="mt-0.5 text-xs text-muted-foreground">{detail}</p>
    </div>
  );
}
