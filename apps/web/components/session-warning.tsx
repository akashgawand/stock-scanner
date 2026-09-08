import { CalendarClock } from "lucide-react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import type { DataStatusResponse } from "@/lib/api/types";
import { formatSessionDate } from "@/lib/format";

export interface SessionWarningProps {
  status: DataStatusResponse | null;
  className?: string;
}

/**
 * Prominent notice that today's daily candle is still forming and is therefore
 * excluded from the scan window.
 *
 * The scanner only evaluates completed sessions. A session is treated as
 * complete after `marketCloseFinalization` in `timezone` (IST), which the
 * backend reports on `/api/v1/data/status`.
 */
export function SessionWarning({ status, className }: SessionWarningProps) {
  if (!status?.currentSessionIncomplete) return null;

  const finalisation = status.marketCloseFinalization || "16:00";
  const zoneLabel =
    status.timezone === "Asia/Kolkata"
      ? "IST (Asia/Kolkata)"
      : `${status.timezone}`;

  return (
    <Alert variant="warning" role="alert" className={className}>
      <CalendarClock aria-hidden="true" />
      <AlertTitle>Today&rsquo;s candle is incomplete and excluded</AlertTitle>
      <AlertDescription className="space-y-2">
        <p>
          The current trading day has not finished, so its daily candle is still
          forming. It is <strong>not</strong> part of this scan. A session is
          only treated as complete after{" "}
          <strong>
            {finalisation} {zoneLabel}
          </strong>
          .
        </p>
        <p>
          The newest completed NSE session available to the scanner is{" "}
          <strong>{formatSessionDate(status.latestCompletedSession)}</strong>.
          Results reflect that session and the two before it.
        </p>
      </AlertDescription>
    </Alert>
  );
}
