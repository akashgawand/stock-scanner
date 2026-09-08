import { Minus, TrendingDown, TrendingUp } from "lucide-react";

import { formatSignedPercent } from "@/lib/format";
import { cn } from "@/lib/utils";

export interface AlphaValueProps {
  /**
   * `stockReturn - niftyReturn`, in percentage points as the engine emits it —
   * `7.20` means 7.20%. It is not a fraction and must not be rescaled here.
   */
  value: number;
  digits?: number;
  className?: string;
}

/**
 * Alpha, always sign-prefixed with a `%` suffix and paired with an icon and a
 * spoken label, so the reading never depends on colour.
 */
export function AlphaValue({ value, digits = 2, className }: AlphaValueProps) {
  const positive = value > 0;
  const negative = value < 0;
  const Icon = positive ? TrendingUp : negative ? TrendingDown : Minus;
  const word = positive
    ? "outperforming Nifty 50"
    : negative
      ? "underperforming Nifty 50"
      : "matching Nifty 50";

  return (
    <span
      className={cn(
        "tabular inline-flex items-center gap-1.5 font-medium",
        positive && "text-success",
        negative && "text-destructive",
        className,
      )}
    >
      <Icon aria-hidden="true" className="size-3.5 shrink-0" />
      <span>{formatSignedPercent(value, digits)}</span>
      <span className="sr-only"> — {word}</span>
    </span>
  );
}
