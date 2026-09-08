"use client";

import { useEffect, useMemo, useState } from "react";

import { Calculator, TriangleAlert } from "lucide-react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { SwingTradePlan as Plan } from "@/lib/api/types";
import {
  formatInrCompact,
  formatNumber,
  formatSignedPercent,
} from "@/lib/format";
import { cn } from "@/lib/utils";

const CAPITAL_KEY = "purple-scanner-sizing-capital";
const RISK_KEY = "purple-scanner-sizing-risk-pct";

const DEFAULT_CAPITAL = 500_000;
const DEFAULT_RISK_PCT = 1;

/**
 * The arithmetic that turns a score into a position.
 *
 * The levels come from the backend (entry at the latest completed close, stop
 * a tenth of an ATR under the ten-session low, a 2R first target capped at
 * prior resistance). The sizing is done here rather than server-side because
 * the two numbers it depends on — how much capital, how much of it to risk —
 * are the user's, change constantly, and should not cost a round trip.
 */
export function SwingTradePlan({ plan }: { plan: Plan }) {
  const [capital, setCapital] = useState(String(DEFAULT_CAPITAL));
  const [riskPct, setRiskPct] = useState(String(DEFAULT_RISK_PCT));

  useEffect(() => {
    setCapital(localStorage.getItem(CAPITAL_KEY) ?? String(DEFAULT_CAPITAL));
    setRiskPct(localStorage.getItem(RISK_KEY) ?? String(DEFAULT_RISK_PCT));
  }, []);

  const sizing = useMemo(
    () => positionSize(plan, Number(capital), Number(riskPct)),
    [plan, capital, riskPct],
  );

  return (
    <Card>
      <CardHeader className="border-b border-border/70 pb-4">
        <CardTitle>Trade plan</CardTitle>
        <CardDescription>
          Arithmetic on the latest completed close and the recent structural
          low. It describes what the levels would be — it is not a
          recommendation to take the trade.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-5 pt-5">
        {plan.viable ? (
          <>
            <dl className="grid gap-px overflow-hidden rounded-lg border border-border bg-border sm:grid-cols-2 xl:grid-cols-4">
              <Level
                label="Entry"
                value={formatNumber(plan.entry)}
                detail="Latest completed close"
              />
              <Level
                label="Stop loss"
                value={formatNumber(plan.stopLoss)}
                detail={`${formatSignedPercent(negate(plan.riskPct))} risk`}
                tone="danger"
              />
              <Level
                label="Target 1"
                value={formatNumber(plan.target1)}
                detail={`${formatSignedPercent(plan.target1Pct)}${
                  plan.resistanceCapApplied
                    ? " · capped at resistance"
                    : " · 2R"
                }`}
                tone="success"
              />
              <Level
                label="Target 2"
                value={formatNumber(plan.target2)}
                detail={`${formatSignedPercent(plan.target2Pct)} · 3R`}
                tone="success"
              />
            </dl>

            <div className="grid gap-3 text-sm sm:grid-cols-3">
              <Metric
                label="Risk / reward to target 1"
                value={
                  plan.riskReward === null
                    ? "—"
                    : `1 : ${plan.riskReward.toFixed(2)}`
                }
                weak={plan.riskReward !== null && plan.riskReward < 1.5}
              />
              <Metric
                label="Risk per share"
                value={formatNumber(plan.risk)}
                weak={plan.riskPct !== null && plan.riskPct > 8}
              />
              <Metric
                label="ATR 14"
                value={`${formatNumber(plan.atr14)} (${formatNumber(plan.atrPct)}%)`}
                weak={plan.atrPct !== null && plan.atrPct > 5}
              />
            </div>

            <p className="text-xs text-muted-foreground">{plan.note}</p>

            <div className="rounded-lg border border-border bg-muted/25 p-4">
              <h3 className="flex items-center gap-2 text-sm font-semibold">
                <Calculator aria-hidden="true" className="size-4" />
                Position size
              </h3>
              <div className="mt-3 grid gap-3 sm:grid-cols-2">
                <div className="space-y-1.5">
                  <Label htmlFor="sizing-capital">Trading capital (₹)</Label>
                  <Input
                    id="sizing-capital"
                    type="number"
                    inputMode="numeric"
                    min={0}
                    step={10000}
                    value={capital}
                    onChange={(event) => {
                      setCapital(event.target.value);
                      localStorage.setItem(CAPITAL_KEY, event.target.value);
                    }}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="sizing-risk">Risk per trade (%)</Label>
                  <Input
                    id="sizing-risk"
                    type="number"
                    inputMode="decimal"
                    min={0.1}
                    max={10}
                    step={0.25}
                    value={riskPct}
                    onChange={(event) => {
                      setRiskPct(event.target.value);
                      localStorage.setItem(RISK_KEY, event.target.value);
                    }}
                  />
                </div>
              </div>

              {sizing ? (
                <dl
                  className="mt-4 grid gap-3 text-sm sm:grid-cols-4"
                  aria-live="polite"
                >
                  <Metric label="Quantity" value={String(sizing.quantity)} />
                  <Metric
                    label="Capital deployed"
                    value={formatInrCompact(sizing.deployed)}
                  />
                  <Metric
                    label="Risked if stopped"
                    value={formatInrCompact(sizing.risked)}
                  />
                  <Metric
                    label="Gain at target 1"
                    value={formatInrCompact(sizing.reward)}
                  />
                </dl>
              ) : (
                <p className="mt-3 text-sm text-muted-foreground">
                  Enter a positive capital and risk percentage to size this.
                </p>
              )}

              {sizing?.capitalCapped ? (
                <p className="mt-3 text-xs text-warning">
                  The risk budget alone would buy more than the capital covers,
                  so the quantity is capped by the capital instead.
                </p>
              ) : null}
              {sizing?.quantity === 0 ? (
                <p className="mt-3 text-xs text-warning">
                  One share already risks more than the budget allows. Either
                  the stop is too wide for this capital, or the share is too
                  expensive for it.
                </p>
              ) : null}
            </div>
          </>
        ) : (
          <Alert variant="warning" role="alert">
            <TriangleAlert aria-hidden="true" />
            <AlertTitle>No workable plan</AlertTitle>
            <AlertDescription>{plan.note}</AlertDescription>
          </Alert>
        )}
      </CardContent>
    </Card>
  );
}

export interface PositionSizing {
  quantity: number;
  deployed: number;
  risked: number;
  reward: number;
  capitalCapped: boolean;
}

/**
 * Shares whose total stop-loss risk fits the budget, then capped by capital.
 *
 * Exported because it is the one piece of arithmetic on this page that can be
 * wrong in a way money notices, so it is unit-tested directly.
 */
export function positionSize(
  plan: Plan,
  capital: number,
  riskPct: number,
): PositionSizing | null {
  const { entry, risk, target1 } = plan;
  if (
    !plan.viable ||
    entry === null ||
    !Number.isFinite(entry) ||
    entry <= 0 ||
    plan.stopLoss === null ||
    !Number.isFinite(plan.stopLoss) ||
    plan.stopLoss <= 0 ||
    plan.stopLoss >= entry ||
    risk === null ||
    !Number.isFinite(risk) ||
    risk <= 0 ||
    !Number.isFinite(capital) ||
    !Number.isFinite(riskPct) ||
    capital <= 0 ||
    riskPct <= 0
  ) {
    return null;
  }

  const budget = capital * (riskPct / 100);
  const byRisk = Math.floor(budget / risk);
  const byCapital = Math.floor(capital / entry);
  const quantity = Math.max(0, Math.min(byRisk, byCapital));

  return {
    quantity,
    deployed: quantity * entry,
    risked: quantity * risk,
    reward: target1 === null ? 0 : quantity * (target1 - entry),
    capitalCapped: byCapital < byRisk,
  };
}

function negate(value: number | null): number | null {
  return value === null ? null : -value;
}

function Level({
  label,
  value,
  detail,
  tone = "neutral",
}: {
  label: string;
  value: string;
  detail: string;
  tone?: "neutral" | "success" | "danger";
}) {
  return (
    <div className="bg-card px-4 py-3">
      <dt className="section-label">{label}</dt>
      <dd
        className={cn(
          "tabular mt-1 text-lg font-semibold",
          tone === "success" && "text-success",
          tone === "danger" && "text-destructive",
        )}
      >
        {value}
      </dd>
      <dd className="mt-0.5 text-xs text-muted-foreground">{detail}</dd>
    </div>
  );
}

function Metric({
  label,
  value,
  weak = false,
}: {
  label: string;
  value: string;
  weak?: boolean;
}) {
  return (
    <div className="min-w-0">
      <dt className="truncate text-xs text-muted-foreground">{label}</dt>
      <dd
        className={cn("tabular mt-0.5 font-semibold", weak && "text-warning")}
      >
        {value}
      </dd>
    </div>
  );
}
