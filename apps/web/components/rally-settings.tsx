import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import type { RallyStage } from "@/lib/api/types";

/** The engine's own floor: below this, a candidate is not reported at all. */
export const DEFAULT_MINIMUM_SCORE = "65";

export function rallySettingsError(minimumScore: string): string | null {
  const parsed = Number(minimumScore);
  if (!Number.isInteger(parsed) || parsed < 0 || parsed > 100) {
    return "The minimum score must be a whole number from 0 to 100.";
  }
  return null;
}

export interface RallySettingsProps {
  minimumScore: string;
  stage: RallyStage;
  onMinimumScoreChange: (value: string) => void;
  onStageChange: (value: RallyStage) => void;
  disabled?: boolean;
  idPrefix: string;
}

export function RallySettings({
  minimumScore,
  stage,
  onMinimumScoreChange,
  onStageChange,
  disabled = false,
  idPrefix,
}: RallySettingsProps) {
  const error = rallySettingsError(minimumScore);
  const errorId = `${idPrefix}-score-error`;

  return (
    <fieldset className="space-y-4" disabled={disabled}>
      <legend className="text-sm font-medium">Rally filters</legend>

      <div className="grid gap-3 sm:grid-cols-2">
        <div className="space-y-1.5">
          <Label htmlFor={`${idPrefix}-minimum-score`}>
            Minimum rally score
          </Label>
          <Input
            id={`${idPrefix}-minimum-score`}
            type="number"
            min={0}
            max={100}
            step={1}
            inputMode="numeric"
            value={minimumScore}
            onChange={(event) => onMinimumScoreChange(event.target.value)}
            aria-invalid={Boolean(error)}
            aria-describedby={error ? errorId : undefined}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor={`${idPrefix}-stage`}>Stage</Label>
          <Select
            id={`${idPrefix}-stage`}
            value={stage}
            onChange={(event) =>
              onStageChange(event.target.value as RallyStage)
            }
          >
            <option value="any">Both — early and confirmed</option>
            <option value="early">Early only — still under resistance</option>
            <option value="confirmed">Confirmed only — broken out</option>
          </Select>
        </div>
      </div>

      {error ? (
        <p id={errorId} className="text-xs text-destructive" role="alert">
          {error}
        </p>
      ) : null}

      <div className="rounded-md border border-border/70 bg-muted/40 p-3">
        <p className="text-xs font-medium">How the score is banded</p>
        <ul className="mt-2 space-y-1 text-xs text-muted-foreground">
          <li>
            <span className="font-medium text-foreground">85–100</span>{" "}
            explosive rally candidate — only ever awarded after the breakout
            confirms.
          </li>
          <li>
            <span className="font-medium text-foreground">75–84</span> strong
            rally candidate.
          </li>
          <li>
            <span className="font-medium text-foreground">65–74</span> watch
            before breakout.
          </li>
          <li>
            Anything under the minimum is not listed, so an empty table means
            nothing qualified.
          </li>
        </ul>
      </div>
    </fieldset>
  );
}
