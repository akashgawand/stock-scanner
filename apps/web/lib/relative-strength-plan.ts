import type { RelativeStrengthBreakoutSetupOut } from "@/lib/api/types";

/** Independent sizing scenario. Open risk must be supplied by the user. */
export function sizeRelativeStrengthTrade(
  setup: RelativeStrengthBreakoutSetupOut,
  entry: number,
  capital: number,
  existingOpenRisk: number,
  roundTripCostPerShare: number,
) {
  const stop = setup.initialStop;
  const invalid = [
    entry,
    capital,
    stop,
    setup.maximumEntry,
    setup.breakoutLevel,
    existingOpenRisk,
    roundTripCostPerShare,
  ].some((value) => !Number.isFinite(value));
  if (
    invalid ||
    capital <= 0 ||
    entry <= stop ||
    stop <= 0 ||
    entry <= setup.breakoutLevel ||
    entry > setup.maximumEntry ||
    (entry - stop) / entry > 0.06 + 1e-12 ||
    existingOpenRisk < 0 ||
    roundTripCostPerShare < 0
  ) {
    return null;
  }
  const riskPerShare = entry - stop;
  const riskBudget = Math.max(
    0,
    Math.min(capital * 0.005, capital * 0.02 - existingOpenRisk),
  );
  const shares = Math.floor(
    Math.min(
      riskBudget / (riskPerShare + roundTripCostPerShare),
      (capital * 0.2) / (entry + roundTripCostPerShare),
    ),
  );
  const partialShares = shares === 1 ? 1 : Math.floor(shares / 2);
  if (!Number.isSafeInteger(shares)) return null;
  return {
    shares,
    partialShares,
    remainingShares: shares - partialShares,
    riskPerShare,
    riskBudget,
    plannedRisk: shares * (riskPerShare + roundTripCostPerShare),
    target: entry + 2 * riskPerShare,
  };
}

export function quantityEvents(
  events: RelativeStrengthBreakoutSetupOut["replay"]["events"],
  initialShares: number,
) {
  let remaining = initialShares;
  return events.flatMap((event) => {
    if (remaining <= 0) return [];
    const shares =
      event.action === "PARTIAL_2R"
        ? remaining === 1
          ? 1
          : Math.floor(initialShares / 2)
        : remaining;
    remaining -= shares;
    return [{ ...event, shares, remaining }];
  });
}
