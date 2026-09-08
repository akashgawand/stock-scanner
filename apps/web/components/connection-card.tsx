"use client";

import { useState } from "react";

import {
  AlertTriangle,
  CheckCircle2,
  LinkIcon,
  Loader2,
  PlugZap,
  Unplug,
} from "lucide-react";

import { ErrorState } from "@/components/error-state";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { SkeletonBlock } from "@/components/ui/skeleton";
import { errorMessage } from "@/lib/api/client";
import { disconnectUpstox, upstoxStartUrl } from "@/lib/api/endpoints";
import type { AuthStatusResponse } from "@/lib/api/types";
import { formatDuration, formatIst } from "@/lib/format";

export type ConnectionState =
  "not-configured" | "not-connected" | "needs-reconnect" | "connected";

/** Derive the single presented state from the auth payload. */
export function connectionState(
  status: AuthStatusResponse | null,
): ConnectionState {
  if (!status) return "not-connected";
  if (!status.configured) return "not-configured";
  if (status.connected && status.needsReconnect) return "needs-reconnect";
  if (status.connected) return "connected";
  return status.needsReconnect ? "needs-reconnect" : "not-connected";
}

export interface ConnectionCardProps {
  status: AuthStatusResponse | null;
  loading?: boolean;
  error?: string | null;
  /** Re-read `/auth/upstox/status`. */
  onRefresh: () => void;
}

/**
 * Upstox connection status, with the one action that state calls for.
 *
 * `GET /api/v1/auth/upstox/start` answers with a 302 to Upstox's consent page,
 * so the browser is navigated to it via a real link rather than fetched.
 */
export function ConnectionCard({
  status,
  loading = false,
  error = null,
  onRefresh,
}: ConnectionCardProps) {
  const [disconnecting, setDisconnecting] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  async function handleDisconnect() {
    setDisconnecting(true);
    setActionError(null);
    try {
      await disconnectUpstox();
      onRefresh();
    } catch (caught) {
      setActionError(errorMessage(caught));
    } finally {
      setDisconnecting(false);
    }
  }

  if (loading) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>Upstox connection</CardTitle>
          <CardDescription>Checking the connection status…</CardDescription>
        </CardHeader>
        <CardContent>
          <SkeletonBlock lines={3} label="Loading Upstox connection status" />
        </CardContent>
      </Card>
    );
  }

  if (error) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>Upstox connection</CardTitle>
        </CardHeader>
        <CardContent>
          <ErrorState
            title="Could not read the Upstox connection status"
            message={error}
            onRetry={onRefresh}
          />
        </CardContent>
      </Card>
    );
  }

  const state = connectionState(status);

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle>Upstox connection</CardTitle>
          <ConnectionBadge state={state} />
        </div>
        <CardDescription>{DESCRIPTIONS[state]}</CardDescription>
      </CardHeader>

      <CardContent className="space-y-3 text-sm">
        <dl className="space-y-3">
          {status?.upstoxUserId ? (
            <DetailRow label="Upstox user" value={status.upstoxUserId} />
          ) : null}
          {status?.connectedAt ? (
            <DetailRow
              label="Connected at"
              value={formatIst(status.connectedAt)}
            />
          ) : null}
          {status?.expiresAt ? (
            <DetailRow
              label="Access expires"
              value={formatIst(status.expiresAt)}
            />
          ) : null}
          {typeof status?.expiresInSeconds === "number" &&
          status.expiresInSeconds > 0 ? (
            <DetailRow
              label="Time remaining"
              value={formatDuration(status.expiresInSeconds)}
            />
          ) : null}
        </dl>

        {actionError ? (
          <ErrorState
            title="Disconnect failed"
            message={actionError}
            className="mt-2"
          />
        ) : null}
      </CardContent>

      <CardFooter>
        {state === "not-configured" ? (
          <p className="text-sm text-muted-foreground">
            Set <code className="font-mono">UPSTOX_CLIENT_ID</code> and{" "}
            <code className="font-mono">UPSTOX_CLIENT_SECRET</code> on the
            scanner service, then restart it and refresh this page.
          </p>
        ) : state !== "connected" ? (
          <Button asChild>
            <a href={upstoxStartUrl()}>
              {state === "needs-reconnect" ? (
                <>
                  <PlugZap aria-hidden="true" />
                  Reconnect Upstox
                </>
              ) : (
                <>
                  <LinkIcon aria-hidden="true" />
                  Connect Upstox
                </>
              )}
            </a>
          </Button>
        ) : null}

        {status?.connected ? (
          <Button
            variant="outline"
            onClick={handleDisconnect}
            disabled={disconnecting}
          >
            {disconnecting ? (
              <Loader2 aria-hidden="true" className="animate-spin" />
            ) : (
              <Unplug aria-hidden="true" />
            )}
            {disconnecting ? "Disconnecting…" : "Disconnect"}
          </Button>
        ) : null}

        <Button variant="ghost" onClick={onRefresh}>
          Refresh status
        </Button>
      </CardFooter>
    </Card>
  );
}

const DESCRIPTIONS: Record<ConnectionState, string> = {
  "not-configured":
    "Upstox client credentials are not configured on the scanner service, so no connection can be started.",
  "not-connected":
    "The scanner has no Upstox session. Connect to fetch daily candles.",
  "needs-reconnect":
    "The Upstox access token has expired or is about to. Reconnect before syncing data or running a scan.",
  connected: "The scanner can fetch daily candles from Upstox.",
};

function ConnectionBadge({ state }: { state: ConnectionState }) {
  if (state === "connected") {
    return (
      <Badge variant="success">
        <CheckCircle2 aria-hidden="true" className="size-3" />
        Connected
      </Badge>
    );
  }
  if (state === "needs-reconnect") {
    return (
      <Badge variant="warning">
        <AlertTriangle aria-hidden="true" className="size-3" />
        Expired — reconnect needed
      </Badge>
    );
  }
  if (state === "not-configured") {
    return (
      <Badge variant="destructive">
        <AlertTriangle aria-hidden="true" className="size-3" />
        Not configured
      </Badge>
    );
  }
  return (
    <Badge variant="outline">
      <Unplug aria-hidden="true" className="size-3" />
      Not connected
    </Badge>
  );
}

function DetailRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 border-b border-border/60 pb-2 last:border-b-0 last:pb-0">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="tabular font-medium">{value}</dd>
    </div>
  );
}
