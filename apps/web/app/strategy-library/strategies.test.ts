import { describe, expect, it } from "vitest";

import { STRATEGY_GUIDES } from "./strategies";

describe("strategy library definitions", () => {
  it("documents every scanner strategy with operator guidance", () => {
    expect(STRATEGY_GUIDES.map((strategy) => strategy.id)).toEqual([
      "purple_setup",
      "ema_golden_cross",
      "daily_ema_pullback",
      "about_to_breakout",
      "breakout_confirmed",
      "weekly_trendline_breakout",
      "swing_confluence",
      "minervini_vcp",
      "j_law_confluence",
      "ema_crossover",
      "ema_cluster_cross",
      "weekly_rally_setup",
      "relative_strength_breakout",
      "momentum_leaders",
      "alpha_momentum_compounder",
      "fundamental_growth",
      "gap_up_momentum",
    ]);

    for (const strategy of STRATEGY_GUIDES) {
      expect(strategy.data).toBeTruthy();
      expect(strategy.trigger).toBeTruthy();
      expect(strategy.risk).toBeTruthy();
      expect(strategy.limitation).toBeTruthy();
    }
  });
});
