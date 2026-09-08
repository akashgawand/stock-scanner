import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

export interface MetricStripItem {
  label: string;
  value: ReactNode;
  detail?: ReactNode;
  icon?: ReactNode;
  tone?: "neutral" | "info" | "success" | "warning" | "danger";
}

export function MetricStrip({
  items,
  className,
}: {
  items: readonly MetricStripItem[];
  className?: string;
}) {
  return (
    <section
      aria-label="Operational summary"
      className={cn("data-surface", className)}
    >
      <dl className="grid gap-px bg-border/80 sm:grid-cols-2 xl:grid-cols-4">
        {items.map((item) => (
          <div key={item.label} className="min-w-0 bg-card px-4 py-3">
            <dt className="flex items-center gap-2 text-[0.6875rem] font-semibold uppercase text-muted-foreground">
              {item.icon ? (
                <span
                  className={cn(
                    "flex size-7 items-center justify-center rounded-md bg-muted text-muted-foreground [&>svg]:size-4",
                    item.tone === "info" && "bg-info/12 text-info",
                    item.tone === "success" && "bg-success/12 text-success",
                    item.tone === "warning" && "bg-warning/12 text-warning",
                    item.tone === "danger" &&
                      "bg-destructive/12 text-destructive",
                  )}
                >
                  {item.icon}
                </span>
              ) : null}
              <span className="truncate">{item.label}</span>
            </dt>
            <dd className="tabular mt-2 truncate text-xl font-semibold">
              {item.value}
            </dd>
            {item.detail ? (
              <dd className="mt-0.5 truncate text-xs text-muted-foreground">
                {item.detail}
              </dd>
            ) : null}
          </div>
        ))}
      </dl>
    </section>
  );
}
