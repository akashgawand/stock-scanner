"use client";

import { useEffect } from "react";

import { AlertTriangle } from "lucide-react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";

/**
 * Route-level error boundary. The scanner service runs separately and may be
 * unreachable, so this must never show a stack trace.
 */
export default function RouteError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    // Surfaced in the browser console for debugging; never rendered.
    console.error(error);
  }, [error]);

  return (
    <div className="space-y-4">
      <Alert variant="destructive" role="alert">
        <AlertTriangle aria-hidden="true" />
        <AlertTitle>This page could not be displayed</AlertTitle>
        <AlertDescription className="space-y-3">
          <p>
            {error.message ||
              "An unexpected error occurred while rendering this page."}
          </p>
          <p className="text-sm">
            If the scanner service is not running, start it and try again.
          </p>
          <Button variant="outline" size="sm" onClick={reset}>
            Try again
          </Button>
        </AlertDescription>
      </Alert>
    </div>
  );
}
