import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { StrategySummary } from "@/components/strategy-summary";

describe("StrategySummary", () => {
  it("changes its definition with the selected strategy", () => {
    const { rerender } = render(
      <StrategySummary strategyId="daily_ema_pullback" />,
    );

    expect(screen.getByText("Daily EMA pullback")).toBeInTheDocument();

    rerender(<StrategySummary strategyId="weekly_trendline_breakout" />);

    expect(screen.getByText("Weekly Trendline Breakout")).toBeInTheDocument();
    expect(screen.queryByText("Daily EMA pullback")).not.toBeInTheDocument();
  });

  it("explains that swing confluence can return no trade", () => {
    render(<StrategySummary strategyId="swing_confluence" />);

    expect(screen.getByText("Swing Confluence")).toBeInTheDocument();
    expect(screen.getByText(/at least 1.8 reward/i)).toBeInTheDocument();
    expect(
      screen.getByText(/may correctly return no trades/i),
    ).toBeInTheDocument();
  });
});
