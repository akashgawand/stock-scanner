import { ArrowDown, ArrowUp, ArrowUpDown, Minus } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import type { BandDirection, LaneMix } from "@/lib/api/types";
import { cn } from "@/lib/utils";

export type LaneDirectionValue = BandDirection | LaneMix | null;

interface DirectionPresentation {
  label: string;
  arrow: string;
  Icon: typeof ArrowUp;
  variant: "warning" | "secondary" | "outline";
  description: string;
}

const PRESENTATION: Record<"UPPER" | "LOWER" | "MIXED", DirectionPresentation> =
  {
    UPPER: {
      label: "UPPER",
      arrow: "↑",
      Icon: ArrowUp,
      variant: "warning",
      description: "outside the upper Bollinger Band",
    },
    LOWER: {
      label: "LOWER",
      arrow: "↓",
      Icon: ArrowDown,
      variant: "secondary",
      description: "outside the lower Bollinger Band",
    },
    MIXED: {
      label: "MIXED",
      arrow: "↕",
      Icon: ArrowUpDown,
      variant: "outline",
      description:
        "lanes outside on both sides — direction agreement is not required",
    },
  };

export interface LaneBadgeProps {
  direction: LaneDirectionValue;
  /** Prefix the badge with the EMA length, e.g. `EMA 20 UPPER ↑`. */
  ema?: number;
  className?: string;
}

/**
 * Band direction, communicated by text label AND icon AND arrow glyph — never
 * by colour alone.
 */
export function LaneBadge({ direction, ema, className }: LaneBadgeProps) {
  if (direction === null || direction === undefined) {
    return (
      <Badge variant="outline" className={cn("font-mono", className)}>
        <Minus aria-hidden="true" className="size-3" />
        <span>{ema ? `EMA ${ema} INSIDE` : "INSIDE"}</span>
      </Badge>
    );
  }

  const presentation = PRESENTATION[direction];
  const { Icon, label, arrow, variant, description } = presentation;
  const text = ema ? `EMA ${ema} ${label}` : label;

  return (
    <Badge variant={variant} className={cn("font-mono", className)}>
      <Icon aria-hidden="true" className="size-3" />
      <span>
        {text} {arrow}
      </span>
      <span className="sr-only">
        {" "}
        — {ema ? `EMA ${ema} lane is ` : ""}
        {description}
      </span>
    </Badge>
  );
}
