import { describe, expect, it } from "vitest";

import { sizeAmcTrade } from "./amc-plan";
import type { AmcSetupOut } from "./api/types";

const setup = {
  entry: 500,
  stopLoss: 475,
  exposureMaxPct: 100,
} as AmcSetupOut;

describe("sizeAmcTrade", () => {
  it("sizes against 0.5% account risk", () => {
    expect(sizeAmcTrade(setup, 1_000_000, 0.5, 0, 0)?.shares).toBe(200);
  });

  it("honours the regime exposure ceiling and risk bounds", () => {
    expect(
      sizeAmcTrade(
        { ...setup, exposureMaxPct: 25 },
        1_000_000,
        0.75,
        0,
        249_000,
      )?.shares,
    ).toBe(2);
    expect(sizeAmcTrade(setup, 1_000_000, 0.8, 0, 0)).toBeNull();
  });
});
