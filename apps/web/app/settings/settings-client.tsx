"use client";

import { useEffect, useState, type FormEvent } from "react";

import Link from "next/link";

import { AlertTriangle, Loader2, Save } from "lucide-react";

import { ErrorState } from "@/components/error-state";
import { PageHeader } from "@/components/page-header";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { SkeletonBlock } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { errorMessage } from "@/lib/api/client";
import {
  getSchedule,
  listStrategies,
  listWatchlistSummaries,
  updateSchedule,
} from "@/lib/api/endpoints";
import type { ScheduleSettings, StrategyId } from "@/lib/api/types";
import { formatIst, formatSessionDate } from "@/lib/format";
import { useAsync } from "@/lib/hooks/use-async";

const DEFAULT_TIME = "16:30";

export function SettingsClient() {
  const schedule = useAsync((signal) => getSchedule({ signal }), []);
  const watchlists = useAsync(
    (signal) => listWatchlistSummaries({ signal }),
    [],
  );
  const strategies = useAsync((signal) => listStrategies({ signal }), []);

  const [enabled, setEnabled] = useState(false);
  const [timeOfDay, setTimeOfDay] = useState(DEFAULT_TIME);
  const [watchlistId, setWatchlistId] = useState<string>("");
  const [strategyId, setStrategyId] = useState<StrategyId>("purple_setup");
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    const data = schedule.data;
    if (!data) return;
    setEnabled(data.enabled);
    setTimeOfDay(data.timeOfDay || DEFAULT_TIME);
    setWatchlistId(data.watchlistId === null ? "" : String(data.watchlistId));
    setStrategyId(data.strategyId);
  }, [schedule.data]);

  const all = watchlists.data?.watchlists ?? [];
  const blocked = schedule.data?.lastRunErrorCode === "UPSTOX_AUTH_EXPIRED";
  const selectedStrategy = strategies.data?.strategies.find(
    (strategy) => strategy.id === strategyId,
  );
  const selectedUniverse = all.find(
    (entry) => String(entry.id) === watchlistId,
  );

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setSaveError(null);
    setSaved(false);
    try {
      const updated = await updateSchedule({
        enabled,
        timeOfDay,
        watchlistId: watchlistId === "" ? null : Number(watchlistId),
        strategyId,
      });
      schedule.setData(updated);
      setSaved(true);
    } catch (error) {
      setSaveError(errorMessage(error));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="workspace">
      <PageHeader
        title="Automation"
        description="Configure the optional daily scan, execution time, and universe from one control panel."
        actions={
          <Button
            type="submit"
            form="schedule-form"
            disabled={
              saving ||
              schedule.loading ||
              Boolean(schedule.error) ||
              !schedule.data
            }
          >
            {saving ? (
              <Loader2 aria-hidden="true" className="animate-spin" />
            ) : (
              <Save aria-hidden="true" />
            )}
            {saving ? "Saving..." : "Save schedule"}
          </Button>
        }
      />

      {blocked ? (
        <Alert variant="destructive" role="alert">
          <AlertTriangle aria-hidden="true" />
          <AlertTitle>The scheduled scan is blocked</AlertTitle>
          <AlertDescription className="flex flex-wrap items-center justify-between gap-3">
            <p>
              The Upstox token expired. Scheduled runs will keep failing until
              the connection is restored.
            </p>
            <Button asChild variant="outline" size="sm">
              <Link href="/">Reconnect Upstox</Link>
            </Button>
          </AlertDescription>
        </Alert>
      ) : null}

      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <Card>
          <CardHeader className="border-b border-border/70 p-4 sm:px-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <CardTitle>Daily scan</CardTitle>
                <CardDescription className="mt-1">
                  Runs in Asia/Kolkata after the completed NSE session.
                </CardDescription>
              </div>
              <Badge variant={enabled ? "success" : "outline"}>
                {enabled ? "Enabled" : "Disabled"}
              </Badge>
            </div>
          </CardHeader>
          <CardContent className="p-4 sm:p-5">
            {schedule.loading ? (
              <SkeletonBlock lines={5} label="Loading schedule settings" />
            ) : schedule.error ? (
              <ErrorState
                title="Could not load the schedule"
                message={schedule.error}
                onRetry={() => void schedule.reload()}
              />
            ) : (
              <form
                id="schedule-form"
                onSubmit={handleSubmit}
                className="space-y-4"
              >
                <div className="flex items-center justify-between gap-4 rounded-md border border-border/70 bg-muted/35 px-4 py-3">
                  <div className="space-y-0.5">
                    <Label htmlFor="schedule-enabled">Enable daily scan</Label>
                    <p className="text-xs text-muted-foreground">
                      Disabling automation does not change any strategy rules.
                    </p>
                  </div>
                  <Switch
                    id="schedule-enabled"
                    checked={enabled}
                    onCheckedChange={setEnabled}
                    disabled={saving}
                  />
                </div>

                <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_11rem]">
                  <div className="space-y-1.5">
                    <Label htmlFor="schedule-strategy">Strategy</Label>
                    <Select
                      id="schedule-strategy"
                      value={strategyId}
                      onChange={(event) =>
                        setStrategyId(event.target.value as StrategyId)
                      }
                      disabled={saving || strategies.loading}
                    >
                      {(strategies.data?.strategies ?? []).map((strategy) => (
                        <option key={strategy.id} value={strategy.id}>
                          {strategy.name}
                        </option>
                      ))}
                    </Select>
                    <p className="text-xs text-muted-foreground">
                      {selectedStrategy?.description ??
                        "Rules applied to every scheduled run."}
                    </p>
                    {strategies.error ? (
                      <p className="text-xs text-destructive" role="alert">
                        Strategies could not be loaded: {strategies.error}
                      </p>
                    ) : null}
                  </div>

                  <div className="space-y-1.5">
                    <Label htmlFor="schedule-watchlist">Universe</Label>
                    <Select
                      id="schedule-watchlist"
                      value={watchlistId}
                      onChange={(event) => setWatchlistId(event.target.value)}
                      disabled={saving || watchlists.loading}
                    >
                      <option value="">No universe selected</option>
                      {all.map((entry) => (
                        <option key={entry.id} value={entry.id}>
                          {entry.name}
                        </option>
                      ))}
                    </Select>
                    <p className="text-xs text-muted-foreground">
                      {selectedUniverse
                        ? `${selectedUniverse.instrumentCount} instruments will be evaluated.`
                        : "Select the exact instrument set for this run."}
                    </p>
                    {watchlists.error ? (
                      <p className="text-xs text-destructive" role="alert">
                        Universes could not be loaded: {watchlists.error}
                      </p>
                    ) : all.length === 0 ? (
                      <Button
                        asChild
                        variant="link"
                        size="sm"
                        className="h-auto p-0"
                      >
                        <Link href="/watchlists">Create a universe</Link>
                      </Button>
                    ) : null}
                  </div>

                  <div className="space-y-1.5 md:max-w-44">
                    <Label htmlFor="schedule-time">Time</Label>
                    <Input
                      id="schedule-time"
                      type="time"
                      value={timeOfDay}
                      onChange={(event) => setTimeOfDay(event.target.value)}
                      required
                      disabled={saving}
                      aria-describedby="schedule-time-hint"
                    />
                    <p
                      id="schedule-time-hint"
                      className="text-xs text-muted-foreground"
                    >
                      {schedule.data?.timezone ?? "Asia/Kolkata"} (IST)
                    </p>
                  </div>
                </div>

                <div aria-live="polite">
                  {saved ? (
                    <Alert variant="success" role="status">
                      <AlertTitle>Schedule saved</AlertTitle>
                      <AlertDescription>
                        The scanner service now uses these settings.
                      </AlertDescription>
                    </Alert>
                  ) : null}
                  {saveError ? (
                    <ErrorState title="Save failed" message={saveError} />
                  ) : null}
                </div>
              </form>
            )}
          </CardContent>
        </Card>

        <Card className="lg:sticky lg:top-20">
          <CardHeader className="border-b border-border/70 p-4">
            <div className="flex items-center justify-between gap-3">
              <CardTitle className="text-base">Last scheduled run</CardTitle>
              <Badge variant="outline">
                {schedule.data?.lastRunStatus ?? "No run"}
              </Badge>
            </div>
            <CardDescription>
              Latest scheduler outcome and next run.
            </CardDescription>
          </CardHeader>
          <CardContent className="p-4">
            {schedule.loading ? (
              <SkeletonBlock lines={4} label="Loading last run details" />
            ) : schedule.data ? (
              <LastRunDetails settings={schedule.data} />
            ) : null}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}

function LastRunDetails({ settings }: { settings: ScheduleSettings }) {
  if (!settings.lastRunAt) {
    return (
      <div className="space-y-2 text-sm text-muted-foreground">
        <p>No scheduled scan has run yet.</p>
        <p>
          Enable automation, choose a universe, and save to schedule the first
          run.
        </p>
      </div>
    );
  }

  return (
    <dl className="space-y-2.5 text-sm">
      <Row label="Last run" value={formatIst(settings.lastRunAt)} />
      <Row label="Session" value={formatSessionDate(settings.lastRunSession)} />
      <Row label="Status" value={settings.lastRunStatus ?? "-"} />
      <Row label="Error code" value={settings.lastRunErrorCode ?? "None"} />
      <Row label="Next run" value={formatIst(settings.nextRunAt)} />
    </dl>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex flex-wrap items-baseline justify-between gap-x-4 border-b border-border/60 pb-2 last:border-b-0 last:pb-0">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="tabular text-right font-medium">{value}</dd>
    </div>
  );
}
