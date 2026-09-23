import { describe, expect, it } from "vitest";

import { PLAYBOOKS } from "./champion-lab-client";

describe("Champion Lab playbooks", () => {
  it("maps each trader translation to an existing scan engine", () => {
    expect(PLAYBOOKS.map(({ id, strategyId }) => [id, strategyId])).toEqual([
      ["amc", "alpha_momentum_compounder"],
      ["luk", "daily_ema_pullback"],
      ["kell", "weekly_rally_setup"],
      ["minervini", "minervini_vcp"],
      ["law", "j_law_confluence"],
    ]);
  });

  it("keeps the combined confluence playbooks dependent on both stores", () => {
    for (const id of ["minervini", "law"]) {
      expect(
        PLAYBOOKS.find((playbook) => playbook.id === id)?.requirements,
      ).toEqual([
        { timeframe: "day", bars: 252 },
        { timeframe: "week", bars: 54 },
      ]);
    }
  });
});
