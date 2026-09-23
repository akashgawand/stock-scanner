"use client";

import { useState } from "react";

import { EnterpriseDataTable } from "@/components/enterprise-data-table";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { sizeAmcTrade } from "@/lib/amc-plan";
import type { AmcSetupOut, ScanOut } from "@/lib/api/types";
import { formatNumber, formatSessionDate } from "@/lib/format";

const money = (value: number) => `₹${formatNumber(value, 2)}`;
const percent = (value: number) => `${formatNumber(value, 2)}%`;
const numeric = (value: string) =>
  value.trim() === "" ? Number.NaN : Number(value);

export function AmcTable({ scan }: { scan: ScanOut }) {
  const [capital, setCapital] = useState("1000000");
  const [riskPercent, setRiskPercent] = useState("0.5");
  const [openRisk, setOpenRisk] = useState("0");
  const [deployedCapital, setDeployedCapital] = useState("0");
  const rows = scan.matches
    .flatMap((match) =>
      match.setups
        .filter(
          (setup): setup is AmcSetupOut =>
            "scoreBreakdown" in setup && "industry" in setup,
        )
        .map((setup) => ({
          ...setup,
          symbol: match.symbol,
          instrumentKey: match.instrumentKey,
        })),
    )
    .sort(
      (a, b) =>
        b.score - a.score ||
        b.riskReward - a.riskReward ||
        b.relativeStrengthPercentile - a.relativeStrengthPercentile,
    );

  return (
    <section className="space-y-4" aria-label="AMC 100 candidates">
      <div className="data-surface p-4">
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant="outline">AMC 100</Badge>
          {rows[0] ? (
            <Badge
              variant={rows[0].marketRegime === "RED" ? "warning" : "secondary"}
            >
              {rows[0].marketRegime} market · {rows[0].exposureMinPct}–
              {rows[0].exposureMaxPct}% exposure
            </Badge>
          ) : null}
        </div>
        <p className="mt-2 text-sm text-muted-foreground">
          Earnings-supported setups from the selected universe scoring at least
          80. The first three rows form the capital shortlist; every level uses
          the latest completed daily candle.
        </p>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <NumberField
          label="Account capital (₹)"
          value={capital}
          onChange={setCapital}
        />
        <NumberField
          label="Risk per trade (%)"
          value={riskPercent}
          onChange={setRiskPercent}
          min="0.5"
          max="0.75"
        />
        <NumberField
          label="Existing open risk (₹)"
          value={openRisk}
          onChange={setOpenRisk}
        />
        <NumberField
          label="Currently deployed capital (₹)"
          value={deployedCapital}
          onChange={setDeployedCapital}
        />
      </div>

      <EnterpriseDataTable
        rows={rows}
        columns={[
          {
            id: "symbol",
            header: "Candidate",
            hideable: false,
            sortValue: (row) => row.symbol,
            searchValue: (row) => `${row.symbol} ${row.industry}`,
            cell: (row) => (
              <div>
                <p className="font-semibold">{row.symbol}</p>
                <p className="text-xs text-muted-foreground">
                  {rows.indexOf(row) < 3
                    ? `Shortlist #${rows.indexOf(row) + 1}`
                    : row.industry}
                </p>
              </div>
            ),
          },
          {
            id: "score",
            header: "AMC score",
            sortValue: (row) => row.score,
            cell: (row) => (
              <Badge>
                {row.score}/100 · {row.grade}
              </Badge>
            ),
          },
          {
            id: "setup",
            header: "Setup",
            sortValue: (row) => row.setupType,
            cell: (row) =>
              row.setupType === "EARNINGS_BREAKOUT"
                ? "Earnings breakout"
                : "Momentum pullback",
          },
          {
            id: "earnings",
            header: "Earnings catalyst",
            sortValue: (row) => row.scoreBreakdown.earnings ?? 0,
            cell: (row) => (
              <div className="text-xs leading-5">
                <p>
                  Revenue{" "}
                  {row.revenueGrowthPct == null
                    ? "—"
                    : percent(row.revenueGrowthPct)}
                </p>
                <p>
                  Profit{" "}
                  {row.profitGrowthPct == null
                    ? "—"
                    : percent(row.profitGrowthPct)}
                </p>
                <p>{row.earningsPeriod ?? "Latest available period"}</p>
              </div>
            ),
          },
          {
            id: "scoreBreakdown",
            header: "Score breakdown",
            cellClassName: "min-w-56",
            cell: (row) => (
              <p className="text-xs leading-5">
                RS {row.scoreBreakdown.relativeStrength}/20 · Earnings{" "}
                {row.scoreBreakdown.earnings}/20 · Trend{" "}
                {row.scoreBreakdown.trend}/15 · Volume{" "}
                {row.scoreBreakdown.volume}/15 · Sector{" "}
                {row.scoreBreakdown.sector}/10 · Contraction{" "}
                {row.scoreBreakdown.contraction}/10 · Entry{" "}
                {row.scoreBreakdown.entryRiskReward}/10
              </p>
            ),
          },
          {
            id: "strength",
            header: "Relative strength",
            sortValue: (row) => row.relativeStrengthPercentile,
            cell: (row) => (
              <div className="text-xs leading-5">
                <p>
                  {formatNumber(row.relativeStrengthPercentile, 1)} percentile
                </p>
                <p>3M vs Nifty {percent(row.excess3mPct)}</p>
                <p>6M vs industry {percent(row.stockVsIndustry6mPct)}</p>
              </div>
            ),
          },
          {
            id: "volume",
            header: "Participation",
            sortValue: (row) => row.volumeRatio,
            cell: (row) =>
              `${formatNumber(row.volumeRatio, 2)}× / ${formatNumber(row.upDownVolumeRatio, 2)}×`,
          },
          {
            id: "plan",
            header: "Entry and risk",
            hideable: false,
            cellClassName: "min-w-72",
            cell: (row) => (
              <TradePlan
                setup={row}
                capital={numeric(capital)}
                riskPercent={numeric(riskPercent)}
                openRisk={numeric(openRisk)}
                deployedCapital={numeric(deployedCapital)}
              />
            ),
          },
          {
            id: "date",
            header: "Signal date",
            sortValue: (row) => row.date,
            cell: (row) => formatSessionDate(row.date),
          },
        ]}
        getRowId={(row) => `${row.instrumentKey}-${row.date}`}
        label="Ranked AMC 100 candidates"
        searchPlaceholder="Find symbol or industry"
        emptyTitle="No stock reached AMC 80"
      />
      <p className="text-xs leading-5 text-muted-foreground">
        Review after 10 sessions if price has not reached +0.5R. At 2R, protect
        half and trail the remainder with EMA 20. Add only after +1R and a fresh
        qualifying contraction; keep total open risk within 2% and never add
        below the earlier entry. Expected holding window: 5–25 sessions.
      </p>
    </section>
  );
}

function NumberField({
  label,
  value,
  onChange,
  min = "0",
  max,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  min?: string;
  max?: string;
}) {
  return (
    <Label className="space-y-2">
      {label}
      <Input
        type="number"
        min={min}
        max={max}
        step="any"
        value={value}
        onChange={(event) => onChange(event.target.value)}
      />
    </Label>
  );
}

function TradePlan({
  setup,
  capital,
  riskPercent,
  openRisk,
  deployedCapital,
}: {
  setup: AmcSetupOut;
  capital: number;
  riskPercent: number;
  openRisk: number;
  deployedCapital: number;
}) {
  const plan = sizeAmcTrade(
    setup,
    capital,
    riskPercent,
    openRisk,
    deployedCapital,
  );
  return (
    <div className="text-xs leading-5">
      <p>
        Entry {money(setup.entry)} · Stop {money(setup.stopLoss)} (
        {percent(setup.riskPct)})
      </p>
      <p>
        Expected {money(setup.expectedTarget)} · 1:
        {formatNumber(setup.riskReward, 2)}
      </p>
      <p>
        2R {money(setup.target2R)} · 3R {money(setup.target3R)}
      </p>
      <p className="font-medium">
        {plan == null
          ? "Enter valid sizing values"
          : plan.shares === 0
            ? "No shares fit the available risk or exposure"
            : `${plan.shares} shares · ${money(plan.plannedRisk)} planned risk`}
      </p>
    </div>
  );
}
