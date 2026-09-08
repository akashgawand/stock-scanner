"use client";
import { EnterpriseDataTable } from "@/components/enterprise-data-table";
import { RelativeStrengthRules } from "@/components/relative-strength-rules";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type {
  RelativeStrengthBreakoutSetupOut,
  ScanOut,
} from "@/lib/api/types";
import { formatNumber, formatSessionDate } from "@/lib/format";
import {
  quantityEvents,
  sizeRelativeStrengthTrade,
} from "@/lib/relative-strength-plan";
import { useState } from "react";
const statuses = {
  PENDING_OPEN: "Pending at scan date",
  SKIPPED_OPEN: "Skipped opening opportunity",
  OPEN: "Paper trade open",
  CLOSED: "Paper trade closed",
  TIME_EXIT_PENDING: "Time exit at next open",
};
const money = (value: number) => `₹${formatNumber(value, 2)}`;
const numeric = (value: string) =>
  value.trim() === "" ? Number.NaN : Number(value);

export function RelativeStrengthBreakoutTable({ scan }: { scan: ScanOut }) {
  const [capital, setCapital] = useState("100000");
  const [openRisk, setOpenRisk] = useState("0");
  const [cost, setCost] = useState("0");

  const rows = scan.matches
    .flatMap((match) =>
      match.setups
        .filter(
          (s): s is RelativeStrengthBreakoutSetupOut =>
            "relativeStrengthPct" in s && "replay" in s,
        )
        .map((setup) => ({
          ...setup,
          symbol: match.symbol,
          instrumentKey: match.instrumentKey,
        })),
    )
    .sort((a, b) => b.date.localeCompare(a.date) || a.rank - b.rank);

  return (
    <section
      className="space-y-4"
      aria-label="Relative-strength breakout plans"
    >
      <RelativeStrengthRules />
      <p className="text-sm font-medium">
        Snapshot as of {formatSessionDate(scan.asOfSession)}. Pending means the
        next open was unavailable in this snapshot; it is not a current buy
        instruction. Rerun with a longer signal lookback to replay completed
        sessions.
      </p>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <NumberField
          label="Account capital (₹)"
          value={capital}
          onChange={setCapital}
        />
        <NumberField
          label="Existing open risk (₹)"
          value={openRisk}
          onChange={setOpenRisk}
        />
        <NumberField
          label="Round-trip costs per share (₹)"
          value={cost}
          onChange={setCost}
        />
      </div>
      <p className="text-xs text-muted-foreground">
        Sizing is independent for each row; the app does not reserve capital or
        track your portfolio. Zero cost means fees and slippage are excluded.
        Paper opening prices are candle observations, not broker fills. Daily
        bars resolve stop/target ambiguity stop-first, with gap-through stops at
        the open.
      </p>
      <EnterpriseDataTable
        rows={rows}
        columns={[
          {
            id: "symbol",
            header: "Symbol",
            sortValue: (row) => row.symbol,
            hideable: false,
            searchValue: (row) => row.symbol + " " + row.instrumentKey,
            cell: (row) => row.symbol,
          },
          {
            id: "date",
            header: "Signal date",
            sortValue: (row) => row.date,
            cell: (row) => formatSessionDate(row.date),
          },
          {
            id: "rank",
            header: "Rank",
            sortValue: (row) => row.rank,
            cell: (row) => row.rank,
          },
          {
            id: "eligibleCount",
            header: "Eligible universe",
            sortValue: (row) => row.eligibleCount,
            cell: (row) => row.eligibleCount,
          },
          {
            id: "relativeStrengthPct",
            header: "Relative strength (pp)",
            sortValue: (row) => row.relativeStrengthPct,
            cell: (row) => formatNumber(row.relativeStrengthPct),
          },
          {
            id: "volumeRatio",
            header: "Volume ratio",
            sortValue: (row) => row.volumeRatio,
            cell: (row) => formatNumber(row.volumeRatio),
          },
          {
            id: "averageDailyTurnover",
            header: "Average daily turnover",
            sortValue: (row) => row.averageDailyTurnover,
            cell: (row) => money(row.averageDailyTurnover),
          },
          {
            id: "breakoutLevel",
            header: "Breakout level",
            sortValue: (row) => row.breakoutLevel,
            cell: (row) => money(row.breakoutLevel),
          },
          {
            id: "maximumEntry",
            header: "Maximum entry",
            sortValue: (row) => row.maximumEntry,
            cell: (row) => money(row.maximumEntry),
          },
          {
            id: "initialStop",
            header: "Initial stop",
            sortValue: (row) => row.initialStop,
            cell: (row) => money(row.initialStop),
          },
          {
            id: "entry",
            header: "Paper entry",
            sortValue: (row) => row.replay.entry,
            cell: (row) =>
              row.replay.entry == null ? "Pending" : money(row.replay.entry),
          },
          {
            id: "target",
            header: "2R target",
            sortValue: (row) => row.replay.target,
            cell: (row) =>
              row.replay.target == null ? "Pending" : money(row.replay.target),
          },
          {
            id: "activeStop",
            header: "Next-session stop",
            sortValue: (row) => row.replay.activeStop,
            cell: (row) =>
              row.replay.activeStop == null
                ? "Pending"
                : money(row.replay.activeStop),
          },
          {
            id: "status",
            header: "Paper status",
            sortValue: (row) => statuses[row.replay.status],
            cell: (row) => statuses[row.replay.status],
          },
          {
            id: "plan",
            header: "Entry, exits and sizing",
            hideable: false,
            cellClassName: "min-w-80",
            cell: (row) => (
              <TradePlan
                setup={row}
                capital={numeric(capital)}
                openRisk={numeric(openRisk)}
                cost={numeric(cost)}
              />
            ),
          },
        ]}
        getRowId={(row) => row.instrumentKey + "-" + row.date}
        label="Ranked relative-strength candidates"
        searchPlaceholder="Find symbol"
        emptyTitle="No qualifying signals in this scan"
      />
    </section>
  );
}

function NumberField({
  label,
  value,
  onChange,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <Label className="space-y-2">
      {label}
      <Input
        type="number"
        min="0"
        step="any"
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
    </Label>
  );
}

function TradePlan({
  setup,
  capital,
  openRisk,
  cost,
}: {
  setup: RelativeStrengthBreakoutSetupOut;
  capital: number;
  openRisk: number;
  cost: number;
}) {
  const [estimate, setEstimate] = useState("");
  const replay = setup.replay;
  const entry = replay.entry ?? numeric(estimate);
  const plan = sizeRelativeStrengthTrade(setup, entry, capital, openRisk, cost);
  const events = plan ? quantityEvents(replay.events, plan.shares) : [];
  const remaining = events.at(-1)?.remaining ?? plan?.shares ?? 0;
  if (replay.status === "SKIPPED_OPEN")
    return <p>{statuses[replay.status]}. Do not chase this signal.</p>;
  return (
    <div className="space-y-2">
      <p className="font-medium">
        {events.length > 0 && remaining === 0
          ? "Paper trade closed"
          : statuses[replay.status]}
      </p>
      {replay.entry === null ? (
        <NumberField
          label="Hypothetical next-open price (₹)"
          value={estimate}
          onChange={setEstimate}
        />
      ) : (
        <p>
          Paper entry {money(entry)} on {formatSessionDate(replay.entryDate)}
        </p>
      )}
      {!plan ? (
        <p className="text-xs">
          Enter valid capital, risk, costs and an opening price inside the
          allowed window.
        </p>
      ) : plan.shares === 0 ? (
        <p>No shares fit the available risk or capital budget.</p>
      ) : (
        <>
          <p>
            {plan.shares} shares · Planned risk including costs{" "}
            {money(plan.plannedRisk)}
          </p>
          <p>
            2R target {money(plan.target)}: sell {plan.partialShares}, then
            trail {plan.remainingShares} shares.
          </p>
          {replay.entry !== null && remaining > 0 && (
            <p>
              Stop for next session: {money(replay.activeStop)}. Completed
              holding sessions: {replay.holdingSessions}.
              {replay.status === "TIME_EXIT_PENDING"
                ? " Exit at the next open."
                : ""}
            </p>
          )}
          {events.map((event, i) => (
            <p className="text-xs" key={i}>
              {formatSessionDate(event.date)} ·{" "}
              {event.action.replaceAll("_", " ")} · Sell {event.shares} at{" "}
              {money(event.price)} · {event.remaining} left
            </p>
          ))}
        </>
      )}
    </div>
  );
}
