import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import type { CrossDirection } from "@/lib/api/types";

/**
 * The two EMA lengths default to the classic pair, but nothing here assumes
 * them — any whole number the backend accepts is allowed, which is the point
 * of this strategy.
 */
export const DEFAULT_CROSSOVER_FAST = "20";
export const DEFAULT_CROSSOVER_SLOW = "50";

/** Mirrors the backend bounds in `ScanCreateRequest`. */
export function emaCrossoverSettingsError(
  fastValue: string,
  slowValue: string,
): string | null {
  const fast = Number(fastValue);
  const slow = Number(slowValue);
  if (!Number.isInteger(fast) || fast < 2 || fast > 999) {
    return "The smaller EMA must be a whole number from 2 to 999.";
  }
  if (!Number.isInteger(slow) || slow < 3 || slow > 1000) {
    return "The bigger EMA must be a whole number from 3 to 1000.";
  }
  return fast < slow
    ? null
    : "The smaller EMA must be lower than the bigger EMA.";
}

export interface EmaCrossoverSettingsProps {
  fastValue: string;
  slowValue: string;
  direction: CrossDirection;
  timeframe: "day" | "week";
  onFastChange: (value: string) => void;
  onSlowChange: (value: string) => void;
  onDirectionChange: (value: CrossDirection) => void;
  onTimeframeChange: (value: "day" | "week") => void;
  disabled?: boolean;
  idPrefix: string;
}

export function EmaCrossoverSettings({
  fastValue,
  slowValue,
  direction,
  timeframe,
  onFastChange,
  onSlowChange,
  onDirectionChange,
  onTimeframeChange,
  disabled = false,
  idPrefix,
}: EmaCrossoverSettingsProps) {
  const error = emaCrossoverSettingsError(fastValue, slowValue);
  const errorId = `${idPrefix}-crossover-error`;
  const barLabel = timeframe === "week" ? "weekly" : "daily";

  return (
    <fieldset className="space-y-4" disabled={disabled}>
      <legend className="text-sm font-medium">Crossover settings</legend>

      <div className="grid gap-3 sm:grid-cols-2">
        <div className="space-y-1.5">
          <Label htmlFor={`${idPrefix}-fast-ema`}>Smaller EMA (fast)</Label>
          <Input
            id={`${idPrefix}-fast-ema`}
            type="number"
            min={2}
            max={999}
            step={1}
            inputMode="numeric"
            value={fastValue}
            onChange={(event) => onFastChange(event.target.value)}
            aria-invalid={Boolean(error)}
            aria-describedby={error ? errorId : undefined}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor={`${idPrefix}-slow-ema`}>Bigger EMA (slow)</Label>
          <Input
            id={`${idPrefix}-slow-ema`}
            type="number"
            min={3}
            max={1000}
            step={1}
            inputMode="numeric"
            value={slowValue}
            onChange={(event) => onSlowChange(event.target.value)}
            aria-invalid={Boolean(error)}
            aria-describedby={error ? errorId : undefined}
          />
        </div>
      </div>

      {error ? (
        <p id={errorId} className="text-xs text-destructive" role="alert">
          {error}
        </p>
      ) : null}

      <div className="grid gap-3 sm:grid-cols-2">
        <div className="space-y-1.5">
          <Label htmlFor={`${idPrefix}-direction`}>Cross direction</Label>
          <Select
            id={`${idPrefix}-direction`}
            value={direction}
            onChange={(event) =>
              onDirectionChange(event.target.value as CrossDirection)
            }
          >
            <option value="above">
              Smaller crosses above bigger (bullish)
            </option>
            <option value="below">
              Smaller crosses below bigger (bearish)
            </option>
          </Select>
        </div>
        <div className="space-y-1.5">
          <Label htmlFor={`${idPrefix}-timeframe`}>Candles</Label>
          <Select
            id={`${idPrefix}-timeframe`}
            value={timeframe}
            onChange={(event) =>
              onTimeframeChange(event.target.value as "day" | "week")
            }
          >
            <option value="day">Daily</option>
            <option value="week">Weekly</option>
          </Select>
        </div>
      </div>

      <p className="text-xs text-muted-foreground">
        Matches the completed {barLabel} candle on which EMA {fastValue || "?"}{" "}
        crossed {direction} EMA {slowValue || "?"} — the crossing itself, not
        every candle that stayed on that side afterwards.
      </p>
    </fieldset>
  );
}
