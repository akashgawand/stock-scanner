import type { AmcSetupOut } from "./api/types";

export function sizeAmcTrade(
  setup: AmcSetupOut,
  capital: number,
  riskPercent: number,
  existingOpenRisk: number,
  deployedCapital: number,
) {
  const values = [capital, riskPercent, existingOpenRisk, deployedCapital];
  if (
    values.some((value) => !Number.isFinite(value)) ||
    capital <= 0 ||
    riskPercent < 0.5 ||
    riskPercent > 0.75 ||
    existingOpenRisk < 0 ||
    deployedCapital < 0 ||
    setup.entry <= setup.stopLoss
  ) {
    return null;
  }
  const riskPerShare = setup.entry - setup.stopLoss;
  const riskBudget = Math.max(
    0,
    Math.min((capital * riskPercent) / 100, capital * 0.02 - existingOpenRisk),
  );
  const exposureRoom = Math.max(
    0,
    (capital * setup.exposureMaxPct) / 100 - deployedCapital,
  );
  const shares = Math.floor(
    Math.min(
      riskBudget / riskPerShare,
      (capital * 0.2) / setup.entry,
      exposureRoom / setup.entry,
    ),
  );
  if (!Number.isSafeInteger(shares)) return null;
  return {
    shares,
    riskBudget,
    plannedRisk: shares * riskPerShare,
    positionValue: shares * setup.entry,
  };
}
