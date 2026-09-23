import { describe, expect, it } from "vitest";

import { chartGeometry } from "./backtests-client";

describe("backtest chart geometry", () => {
  it("plots a flat one-point result without invalid coordinates", () => {
    const geometry = chartGeometry([{ date: "2026-09-01", value: 100000 }]);

    expect(geometry?.path).toBe("M44.00 225.00");
    expect(geometry?.points[0]).toMatchObject({ x: 44, y: 225 });
  });

  it("places rising values from the lower-left to upper-right", () => {
    const geometry = chartGeometry([
      { date: "2026-09-01", value: 100 },
      { date: "2026-09-02", value: 110 },
    ]);

    expect(geometry?.points[0]?.y).toBeGreaterThan(geometry?.points[1]?.y ?? 0);
  });
});
