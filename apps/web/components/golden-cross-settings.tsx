import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

export const DEFAULT_FAST_EMA = "50";
export const DEFAULT_SLOW_EMA = "200";

export function goldenCrossSettingsError(
  fastValue: string,
  slowValue: string,
): string | null {
  const fast = Number(fastValue);
  const slow = Number(slowValue);
  if (!Number.isInteger(fast) || fast < 2 || fast > 999) {
    return "Fast SMA must be a whole number from 2 to 999.";
  }
  if (!Number.isInteger(slow) || slow < 3 || slow > 1000) {
    return "Slow SMA must be a whole number from 3 to 1000.";
  }
  return fast < slow ? null : "Fast SMA must be lower than slow SMA.";
}

export function GoldenCrossSettings({
  fastValue,
  slowValue,
  onFastChange,
  onSlowChange,
  disabled = false,
  idPrefix,
}: {
  fastValue: string;
  slowValue: string;
  onFastChange: (value: string) => void;
  onSlowChange: (value: string) => void;
  disabled?: boolean;
  idPrefix: string;
}) {
  const error = goldenCrossSettingsError(fastValue, slowValue);
  const errorId = `${idPrefix}-ema-error`;

  return (
    <fieldset className="max-w-md space-y-2" disabled={disabled}>
      <legend className="text-sm font-medium">SMA periods</legend>
      <div className="grid grid-cols-2 gap-3">
        <div className="space-y-1.5">
          <Label htmlFor={`${idPrefix}-fast-ema`}>Fast SMA</Label>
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
          <Label htmlFor={`${idPrefix}-slow-ema`}>Slow SMA</Label>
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
    </fieldset>
  );
}
