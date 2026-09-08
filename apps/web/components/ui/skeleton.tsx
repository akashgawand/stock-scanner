import * as React from "react";

import { cn } from "@/lib/utils";

/**
 * Placeholder block shown while content loads.
 *
 * The wrapper that owns a group of skeletons should carry the accessible
 * status text — see `SkeletonBlock` — so screen-reader users get a spoken
 * "Loading" rather than silence.
 */
function Skeleton({
  className,
  ...props
}: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn("animate-pulse rounded-md bg-muted", className)}
      aria-hidden="true"
      {...props}
    />
  );
}

export interface SkeletonBlockProps {
  /** Number of placeholder lines. */
  lines?: number;
  className?: string;
  /** Announced to assistive technology while loading. */
  label?: string;
}

function SkeletonBlock({
  lines = 3,
  className,
  label = "Loading",
}: SkeletonBlockProps) {
  return (
    <div
      role="status"
      aria-live="polite"
      aria-busy="true"
      className={cn("space-y-2", className)}
    >
      <span className="sr-only">{label}</span>
      {Array.from({ length: lines }, (_, index) => (
        <Skeleton
          key={index}
          className={cn("h-4 w-full", index === lines - 1 && "w-2/3")}
        />
      ))}
    </div>
  );
}

export { Skeleton, SkeletonBlock };
