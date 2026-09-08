import { describe, expect, it } from "vitest";
import {
  quantityEvents,
  sizeRelativeStrengthTrade,
} from "./relative-strength-plan";
import type { RelativeStrengthBreakoutSetupOut } from "./api/types";

const relativeStrengthFixture: RelativeStrengthBreakoutSetupOut = {
  date: "2026-09-04",
  close: 500,
  breakoutLevel: 499,
  maximumEntry: 510,
  initialStop: 480,
  atr14: 20,
  sma50: 470,
  sma200: 450,
  relativeStrengthPct: 12,
  rank: 1,
  eligibleCount: 5,
  averageDailyTurnover: 200_000_000,
  volumeRatio: 1.5,
  replay: {
    status: "PENDING_OPEN",
    entry: null,
    entryDate: null,
    target: null,
    activeStop: 480,
    holdingSessions: 0,
    events: [],
  },
};

describe("relative-strength position risk and quantities", () => {
  it("sizes the 100k / 500 entry / 480 stop example and odd-lot partial exit", () => {
    const plan = sizeRelativeStrengthTrade(
      relativeStrengthFixture,
      500,
      100000,
      0,
      0,
    )!;
    expect(plan).toMatchObject({
      shares: 25,
      partialShares: 12,
      remainingShares: 13,
      plannedRisk: 500,
      target: 540,
    });
    const events = [
      { date: "2026-09-07", action: "PARTIAL_2R" as const, price: 540 },
      { date: "2026-09-08", action: "STOP_EXIT" as const, price: 530 },
    ];
    expect(
      quantityEvents(events, 25).map((e) => [e.shares, e.remaining]),
    ).toEqual([
      [12, 13],
      [13, 0],
    ]);
    expect(
      quantityEvents(events, 1).map((e) => [e.shares, e.remaining]),
    ).toEqual([[1, 0]]);
  });
  it("enforces combined risk, costs and the capital cap", () => {
    expect(
      sizeRelativeStrengthTrade(relativeStrengthFixture, 500, 100000, 1900, 0)
        ?.shares,
    ).toBe(5);
    expect(
      sizeRelativeStrengthTrade(relativeStrengthFixture, 500, 100000, 2000, 0)
        ?.shares,
    ).toBe(0);
    expect(
      sizeRelativeStrengthTrade(relativeStrengthFixture, 500, 100000, 0, 1)
        ?.shares,
    ).toBe(23);
    expect(
      sizeRelativeStrengthTrade(
        { ...relativeStrengthFixture, initialStop: 499 },
        500,
        100000,
        0,
        0,
      )?.shares,
    ).toBe(40);
  });
  it("rejects bad input, chase prices and stops wider than six percent", () => {
    for (const price of [499, 511, 0, Infinity, NaN]) {
      expect(
        sizeRelativeStrengthTrade(relativeStrengthFixture, price, 100000, 0, 0),
      ).toBeNull();
    }
    expect(
      sizeRelativeStrengthTrade(relativeStrengthFixture, 500, 100000, -1, 0),
    ).toBeNull();
    expect(
      sizeRelativeStrengthTrade(relativeStrengthFixture, 500, 100000, 0, -1),
    ).toBeNull();
    expect(
      sizeRelativeStrengthTrade(
        { ...relativeStrengthFixture, initialStop: 450 },
        500,
        100000,
        0,
        0,
      ),
    ).toBeNull();
  });
});
