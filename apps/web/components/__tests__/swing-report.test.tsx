import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";

import { SwingReportView } from "@/components/swing-report";
import { positionSize } from "@/components/swing-trade-plan";
import {
  makeSwingKeyStats,
  makeSwingPillar,
  makeSwingReport,
  makeSwingTradePlan,
} from "@/test/fixtures";

describe("SwingReportView", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it("leads with the score, the verdict and what it was measured out of", () => {
    render(<SwingReportView report={makeSwingReport()} />);

    expect(
      screen.getByRole("img", { name: "Swing score 79 out of 100" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { level: 2, name: "ACME" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Constructive")).toBeInTheDocument();
    expect(
      screen.getByText("Measured on all 100 available points."),
    ).toBeInTheDocument();
  });

  it("says loudly when the score was measured on a partial denominator", () => {
    render(
      <SwingReportView
        report={makeSwingReport({ score: 74, availablePoints: 67 })}
      />,
    );

    expect(
      screen.getByText(/Measured out of 67 of the 100 available points/),
    ).toBeInTheDocument();
  });

  it("renders one meter per pillar, including the unmeasured ones", () => {
    render(<SwingReportView report={makeSwingReport()} />);

    const meters = screen.getAllByRole("meter");
    expect(meters).toHaveLength(3);
    expect(
      screen.getByRole("meter", { name: "Trend pillar score" }),
    ).toHaveAttribute("aria-valuenow", "91");
    expect(
      screen.getByRole("meter", { name: "Fundamentals pillar score" }),
    ).toHaveAttribute("aria-valuenow", "0");
    expect(screen.getAllByText("not measured")).toHaveLength(1);
  });

  it("shows unavailable factors rather than hiding them", () => {
    render(<SwingReportView report={makeSwingReport()} />);

    const table = screen.getByRole("region", { name: "Factor evidence" });
    const row = within(table).getByText("Revenue growth").closest("tr");
    expect(row).not.toBeNull();
    expect(within(row!).getByText("No data")).toBeInTheDocument();
    expect(within(row!).getByText("— / 4")).toBeInTheDocument();
  });

  it("sorts risk flags by severity and keeps them visible on a good score", () => {
    render(<SwingReportView report={makeSwingReport()} />);

    const flags = screen.getByText("Thin liquidity").closest("ul");
    expect(flags).not.toBeNull();
    const labels = within(flags!)
      .getAllByRole("listitem")
      .map((item) => item.textContent);
    expect(labels[0]).toContain("Thin liquidity");
    expect(labels[1]).toContain("Fundamentals unavailable");
  });

  it("explains itself instead of showing levels when no stop can be placed", () => {
    render(
      <SwingReportView
        report={makeSwingReport({
          tradePlan: makeSwingTradePlan({
            viable: false,
            stopLoss: null,
            risk: null,
            riskPct: null,
            target1: null,
            target2: null,
            riskReward: null,
            note: "The last 10 sessions made no low below the close.",
          }),
        })}
      />,
    );

    expect(screen.getByText("No workable plan")).toBeInTheDocument();
    expect(
      screen.queryByRole("heading", { name: "Position size" }),
    ).not.toBeInTheDocument();
  });

  it("sizes a position from the capital and risk the user enters", async () => {
    const user = userEvent.setup();
    render(<SwingReportView report={makeSwingReport()} />);

    const capital = screen.getByLabelText("Trading capital (₹)");
    await user.clear(capital);
    await user.type(capital, "500000");

    // 1% of 500,000 is a 5,000 budget; risk per share is 5.49, so 910 shares.
    expect(await screen.findByText("910")).toBeInTheDocument();
    expect(localStorage.getItem("purple-scanner-sizing-capital")).toBe(
      "500000",
    );
  });

  it("renders the key statistics that were not part of the scoring", () => {
    render(
      <SwingReportView
        report={makeSwingReport({
          keyStats: makeSwingKeyStats({ alpha248Pct: -4.5 }),
        })}
      />,
    );

    expect(screen.getByText("Alpha (248 sessions)")).toBeInTheDocument();
    expect(screen.getByText("-4.50%")).toBeInTheDocument();
    expect(screen.getByText("₹24.10 Cr")).toBeInTheDocument();
  });

  it("keeps rendering when every pillar is unmeasured", () => {
    render(
      <SwingReportView
        report={makeSwingReport({
          score: 0,
          availablePoints: 0,
          verdict: "AVOID",
          verdictLabel: "Poor",
          pillars: [
            makeSwingPillar({
              points: 0,
              availablePoints: 0,
              score: 0,
              available: false,
            }),
          ],
          flags: [],
          strengths: [],
          weaknesses: [],
        })}
      />,
    );

    expect(
      screen.getByRole("img", { name: "Swing score 0 out of 100" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Nothing flagged")).toBeInTheDocument();
    expect(
      screen.getByText("No factor scored in the top quarter of its range."),
    ).toBeInTheDocument();
  });
});

describe("positionSize", () => {
  const plan = makeSwingTradePlan();

  it("buys as many shares as the risk budget covers", () => {
    const sizing = positionSize(plan, 500_000, 1);

    expect(sizing).not.toBeNull();
    expect(sizing!.quantity).toBe(910);
    expect(sizing!.risked).toBeCloseTo(910 * 5.49, 2);
    expect(sizing!.reward).toBeCloseTo(910 * (236.16 - 225.18), 2);
    expect(sizing!.capitalCapped).toBe(false);
  });

  it("caps the quantity at what the capital can actually buy", () => {
    const sizing = positionSize(plan, 50_000, 5);

    // The 2,500 risk budget wants 455 shares; 50,000 only buys 222.
    expect(sizing!.quantity).toBe(222);
    expect(sizing!.capitalCapped).toBe(true);
    expect(sizing!.deployed).toBeCloseTo(222 * 225.18, 2);
  });

  it("returns zero rather than a fraction when one share is already too much", () => {
    // A 5 budget against a 5.49 risk per share does not buy a whole share.
    const sizing = positionSize(plan, 1_000, 0.5);

    expect(sizing!.quantity).toBe(0);
    expect(sizing!.risked).toBe(0);
    expect(sizing!.deployed).toBe(0);
  });

  it("refuses to size an unviable plan or nonsense inputs", () => {
    expect(
      positionSize(makeSwingTradePlan({ viable: false }), 100_000, 1),
    ).toBeNull();
    expect(positionSize(plan, 0, 1)).toBeNull();
    expect(positionSize(plan, 100_000, 0)).toBeNull();
    expect(positionSize(plan, Number.NaN, 1)).toBeNull();
    expect(positionSize({ ...plan, stopLoss: -1 }, 100_000, 1)).toBeNull();
    expect(positionSize({ ...plan, entry: 0 }, 100_000, 1)).toBeNull();
    expect(positionSize({ ...plan, risk: Number.NaN }, 100_000, 1)).toBeNull();
  });
});
