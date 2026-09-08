import { Info } from "lucide-react";

import { cn } from "@/lib/utils";

export interface DisclaimerProps {
  className?: string;
  /** `inline` is the compact footer form; `block` is the boxed page form. */
  variant?: "block" | "inline";
}

export const DISCLAIMER_TEXT =
  "This is decision-support only. Every row is rule-based scanner output over historical daily candles — not a guaranteed trade recommendation, not advice, and not a prediction. The scanner never places, modifies or cancels orders. Verify independently before acting.";

/**
 * Persistent, non-dismissible disclaimer. Rendered on every page.
 */
export function Disclaimer({ className, variant = "block" }: DisclaimerProps) {
  if (variant === "inline") {
    return (
      <p
        className={cn(
          "text-xs leading-relaxed text-muted-foreground",
          className,
        )}
      >
        <span className="font-semibold text-foreground">
          Decision-support only.
        </span>{" "}
        {DISCLAIMER_TEXT.replace("This is decision-support only. ", "")}
      </p>
    );
  }

  return (
    <aside
      aria-label="Scanner disclaimer"
      className={cn(
        "flex items-start gap-3 border-l-2 border-border bg-muted/35 px-4 py-3",
        className,
      )}
    >
      <Info
        aria-hidden="true"
        className="mt-0.5 size-5 shrink-0 text-muted-foreground"
      />
      <p className="text-sm leading-relaxed text-muted-foreground">
        <span className="font-semibold text-foreground">
          Decision-support only.
        </span>{" "}
        {DISCLAIMER_TEXT.replace("This is decision-support only. ", "")}
      </p>
    </aside>
  );
}
