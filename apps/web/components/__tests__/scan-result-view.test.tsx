import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { DiagnosticsTable } from "@/components/diagnostics-table";
import { ScanResultView } from "@/components/scan-result-view";
import { SessionWarning } from "@/components/session-warning";
import {
  makeAmcSetup,
  makeDataStatus,
  makeBreakoutSetup,
  makeDiagnostic,
  makeEmaPullbackSetup,
  makeEmaClusterCrossSetup,
  makeFundamentalGrowthSetup,
  makeGoldenCrossSetup,
  makeGapUpMomentumSetup,
  makeMatch,
  makeScan,
  makeSwingConfluenceSetup,
  makeWeeklyTrendlineSetup,
} from "@/test/fixtures";

vi.mock("next/link", () => ({
  default: ({
    href,
    children,
    ...rest
  }: {
    href: string;
    children: React.ReactNode;
  }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));

describe("ScanResultView — partial scans", () => {
  it("renders gap-up opens in descending gap order", () => {
    render(
      <ScanResultView
        scan={makeScan({
          strategyId: "gap_up_momentum",
          strategyName: "Gap-up momentum (3–5 days)",
          matches: [
            makeMatch({
              symbol: "SECOND",
              instrumentKey: "NSE_EQ|SECOND",
              setups: [makeGapUpMomentumSetup({ rank: 2, openingGapPct: 2 })],
            }),
            makeMatch({
              symbol: "FIRST",
              instrumentKey: "NSE_EQ|FIRST",
              setups: [makeGapUpMomentumSetup({ rank: 1 })],
            }),
          ],
        })}
      />,
    );

    expect(
      screen.getByText(/opened above the previous close/),
    ).toBeInTheDocument();
    expect(screen.getByText("4.08%")).toBeInTheDocument();
    const symbols = screen.getAllByText(/^(FIRST|SECOND)$/);
    expect(symbols.map((node) => node.textContent)).toEqual([
      "FIRST",
      "SECOND",
    ]);
  });

  it("renders AMC ranking, evidence and risk-sized quantity", () => {
    render(
      <ScanResultView
        scan={makeScan({
          strategyId: "alpha_momentum_compounder",
          strategyName: "Alpha Momentum Compounder — AMC 100",
          matches: [makeMatch({ symbol: "APOLLO", setups: [makeAmcSetup()] })],
        })}
      />,
    );

    expect(screen.getByText("92/100 · A+")).toBeInTheDocument();
    expect(screen.getByText("Shortlist #1")).toBeInTheDocument();
    expect(screen.getByText(/Revenue 24.00%/)).toBeInTheDocument();
    expect(
      screen.getByText(/200 shares · .* planned risk/),
    ).toBeInTheDocument();
    expect(screen.getByText(/GREEN market/)).toBeInTheDocument();
  });

  it("renders and filters the separate fundamentals-only ranking", () => {
    render(
      <ScanResultView
        scan={makeScan({
          strategyId: "fundamental_growth",
          strategyName: "Fundamental Growth Rank",
          matches: [
            makeMatch({
              symbol: "ACME",
              setups: [makeFundamentalGrowthSetup()],
            }),
          ],
        })}
      />,
    );

    expect(screen.getByText("100/100 · A+")).toBeInTheDocument();
    expect(screen.getByText(/P\/E 22.00 \/ 28.00/)).toBeInTheDocument();
    expect(screen.getByText(/ROCE 24.00 \/ 18.00/)).toBeInTheDocument();
    expect(screen.getByText(/Price, momentum, volume/)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Max P/E"), {
      target: { value: "20" },
    });
    expect(
      screen.getByText("No company meets these fundamental filters"),
    ).toBeInTheDocument();
  });

  it("renders the relative-strength plan and recalculates sizing without assuming a fill", () => {
    render(
      <ScanResultView
        scan={makeScan({
          strategyId: "relative_strength_breakout",
          strategyName: "Relative-strength breakout",
          matches: [
            makeMatch({
              setups: [
                {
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
                  averageDailyTurnover: 200000000,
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
                },
              ],
            }),
          ],
        })}
      />,
    );
    expect(screen.getByText("Pending at scan date")).toBeInTheDocument();
    expect(screen.queryByText(/Paper entry/)).not.toBeInTheDocument();
    fireEvent.change(
      screen.getByLabelText("Hypothetical next-open price (₹)"),
      { target: { value: "500" } },
    );
    expect(
      screen.getByText(/25 shares · Planned risk including costs ₹500.00/),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/sell 12, then trail 13 shares/),
    ).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Existing open risk (₹)"), {
      target: { value: "2000" },
    });
    expect(screen.getByText(/No shares fit/)).toBeInTheDocument();
  });
  it("shows an explicit partial banner and never claims success", () => {
    render(
      <ScanResultView
        scan={makeScan({
          status: "PARTIAL",
          summary: { requested: 50, scanned: 31, matched: 2, invalid: 19 },
          errorSummary: "Upstox rate-limited 19 symbols.",
        })}
      />,
    );

    expect(
      screen.getByText(/partial scan — these results are incomplete/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/31 of 50 requested symbols/)).toBeInTheDocument();
    expect(
      screen.getByText(/treat the matches below as a subset/i),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Upstox rate-limited 19 symbols."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: /open diagnostics/i }),
    ).toBeInTheDocument();

    // The success wording must be absent.
    expect(screen.queryByText(/^scan complete$/i)).toBeNull();
    expect(screen.getByText("PARTIAL")).toBeInTheDocument();
  });

  it("marks a failed scan as failed", () => {
    render(
      <ScanResultView
        scan={makeScan({
          status: "FAILED",
          matches: [],
          errorSummary: "The Upstox token expired mid-scan.",
        })}
      />,
    );

    expect(screen.getByText(/this scan failed/i)).toBeInTheDocument();
    expect(
      screen.getByText("The Upstox token expired mid-scan."),
    ).toBeInTheDocument();
  });

  it("renders a completed scan without a warning banner", () => {
    render(<ScanResultView scan={makeScan()} />);

    expect(screen.queryByText(/partial scan/i)).toBeNull();
    expect(screen.queryByText(/this scan failed/i)).toBeNull();
    expect(screen.getByText("COMPLETED")).toBeInTheDocument();
  });

  it("names skipped symbols even on a completed scan", () => {
    render(
      <ScanResultView
        scan={makeScan({
          summary: { requested: 5, scanned: 5, matched: 1, invalid: 2 },
        })}
      />,
    );

    expect(screen.getByText(/2 symbols skipped/i)).toBeInTheDocument();
  });

  it("shows the scan metadata strip with the settings actually used", () => {
    render(<ScanResultView scan={makeScan()} />);

    expect(screen.getByText("As-of session")).toBeInTheDocument();
    expect(screen.getAllByText("13 Aug 2026").length).toBeGreaterThan(0);
    expect(screen.getByText("Sessions checked (3)")).toBeInTheDocument();
    expect(
      screen.getByText("13 Aug 2026, 12 Aug 2026, 11 Aug 2026"),
    ).toBeInTheDocument();
    expect(screen.getByText("248")).toBeInTheDocument();
    expect(screen.getByText("20 / 2")).toBeInTheDocument();
    expect(screen.getByText("2 of 3")).toBeInTheDocument();
    expect(screen.getByText("10, 20, 50, 200, 800")).toBeInTheDocument();
  });

  it("states the above-zero slow EMA rule in the metadata strip", () => {
    render(<ScanResultView scan={makeScan()} />);
    expect(
      screen.getByText(/both required to be above zero/i),
    ).toBeInTheDocument();
  });

  it("always carries the decision-support disclaimer", () => {
    render(<ScanResultView scan={makeScan()} />);
    expect(screen.getByText(/decision-support only/i)).toBeInTheDocument();
    expect(
      screen.getByText(/never places, modifies or cancels orders/i),
    ).toBeInTheDocument();
  });

  it("renders golden-cross evidence instead of purple setup columns", () => {
    render(
      <ScanResultView
        scan={makeScan({
          strategyId: "ema_golden_cross",
          strategyName: "SMA golden cross",
          matches: [makeMatch({ setups: [makeGoldenCrossSetup()] })],
        })}
      />,
    );

    expect(
      screen.getByRole("region", {
        name: "Golden cross matches, scrollable horizontally",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("columnheader", { name: "SMA 50" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/previous completed stock session/i),
    ).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: /alpha/i })).toBeNull();
  });

  it("renders daily EMA pullback entry and risk evidence", () => {
    render(
      <ScanResultView
        scan={makeScan({
          strategyId: "daily_ema_pullback",
          strategyName: "Daily EMA pullback",
          matches: [makeMatch({ setups: [makeEmaPullbackSetup()] })],
        })}
      />,
    );

    expect(
      screen.getByRole("region", {
        name: "Daily EMA pullback matches, scrollable horizontally",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("columnheader", { name: "RSI 14" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("columnheader", { name: "Stop loss" }),
    ).toBeInTheDocument();
    expect(screen.getByText("223.00")).toBeInTheDocument();
    expect(screen.getByText(/daily close below EMA 50/i)).toBeInTheDocument();
  });

  it("renders paired EMA cross resistance and volume evidence", () => {
    render(
      <ScanResultView
        scan={makeScan({
          strategyId: "ema_cluster_cross",
          strategyName: "EMA 20/50 cluster cross",
          matches: [
            makeMatch({
              symbol: "PAIR",
              instrumentKey: "NSE_EQ|PAIR",
              setups: [makeEmaClusterCrossSetup()],
            }),
          ],
        })}
      />,
    );

    expect(
      screen.getByRole("region", {
        name: "EMA 20/50 cluster cross matches, scrollable horizontally",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("columnheader", { name: "Next resistance" }),
    ).toBeInTheDocument();
    expect(screen.getByText("+42.50%")).toBeInTheDocument();
    expect(screen.getByText("-8.25%")).toBeInTheDocument();
    expect(
      screen.getByText(/Increased vs prior 20-session average/),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Not increased vs prior 20-session average/),
    ).toBeInTheDocument();
  });

  it("shows that a newest pullback signal is waiting for the next open", () => {
    render(
      <ScanResultView
        scan={makeScan({
          strategyId: "daily_ema_pullback",
          strategyName: "Daily EMA pullback",
          matches: [
            makeMatch({
              setups: [
                makeEmaPullbackSetup({
                  entryDate: null,
                  entry: null,
                  stopLoss: null,
                  takeProfit: null,
                }),
              ],
            }),
          ],
        })}
      />,
    );

    expect(screen.getByText("Awaiting next open")).toBeInTheDocument();
  });

  it("renders confirmed breakout evidence and next-open risk levels", () => {
    render(
      <ScanResultView
        scan={makeScan({
          strategyId: "breakout_confirmed",
          strategyName: "Breakout Confirmed",
          matches: [makeMatch({ setups: [makeBreakoutSetup()] })],
        })}
      />,
    );

    expect(
      screen.getByRole("region", {
        name: "Breakout Confirmed matches, scrollable horizontally",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("columnheader", { name: "Resistance 20" }),
    ).toBeInTheDocument();
    expect(screen.getByText("1.80x")).toBeInTheDocument();
    expect(screen.getByText("537.00")).toBeInTheDocument();
    expect(
      screen.getByText(/fundamental filters are not applied/i),
    ).toBeInTheDocument();
  });

  it("renders weekly trendline evidence and breakout-week stop", () => {
    render(
      <ScanResultView
        scan={makeScan({
          strategyId: "weekly_trendline_breakout",
          strategyName: "Weekly Trendline Breakout",
          timeframe: "week",
          asOfSession: "2026-08-17",
          sessionsChecked: ["2026-08-17"],
          matches: [
            makeMatch({
              latestDataDate: "2026-08-24",
              setups: [makeWeeklyTrendlineSetup()],
            }),
            makeMatch({
              instrumentKey: "NSE_EQ|OLD",
              symbol: "OLD",
              latestDataDate: "2026-08-24",
              setups: [makeWeeklyTrendlineSetup({ date: "2026-08-03" })],
            }),
          ],
        })}
      />,
    );

    expect(
      screen.getByRole("region", {
        name: "Weekly trendline breakout matches, scrollable horizontally",
      }),
    ).toBeInTheDocument();
    expect(screen.getByText("3 touches")).toBeInTheDocument();
    expect(screen.getByText("Awaiting next open")).toBeInTheDocument();
    expect(screen.queryByText("OLD")).not.toBeInTheDocument();

    fireEvent.keyDown(screen.getByLabelText("Breakout recency"), {
      key: "ArrowDown",
    });
    fireEvent.keyDown(
      screen.getByRole("option", { name: "2 candles before latest" }),
      { key: "Enter" },
    );

    expect(screen.getByText("OLD")).toBeInTheDocument();
    expect(screen.queryByText("RELIANCE")).not.toBeInTheDocument();
    expect(
      screen.getByText(/no take-profit rule is assumed/i),
    ).toBeInTheDocument();
  });

  it("renders ranked swing confluence trade levels and evidence", () => {
    render(
      <ScanResultView
        scan={makeScan({
          strategyId: "swing_confluence",
          strategyName: "Swing Confluence",
          matches: [makeMatch({ setups: [makeSwingConfluenceSetup()] })],
        })}
      />,
    );

    expect(
      screen.getByRole("region", {
        name: "Swing confluence matches, scrollable horizontally",
      }),
    ).toBeInTheDocument();
    expect(screen.getByText("STRONG SWING CANDIDATE")).toBeInTheDocument();
    expect(
      screen.getByRole("columnheader", { name: "R:R" }),
    ).toBeInTheDocument();
    expect(screen.getByText("1:2.00")).toBeInTheDocument();
    expect(
      screen.getByText(/fresh breakout trigger occurred within two sessions/i),
    ).toBeInTheDocument();
  });

  it("renders persisted Upstox evidence for a fundamental Champion match", () => {
    render(
      <ScanResultView
        scan={makeScan({
          strategyId: "minervini_vcp",
          strategyName: "Minervini VCP confluence",
          matches: [
            makeMatch({
              setups: [makeSwingConfluenceSetup()],
              fundamentals: {
                provider: "UPSTOX",
                playbookId: "minervini",
                isin: "INE002A01018",
                fetchedAt: "2026-09-02T10:00:00Z",
                passed: true,
                checks: [
                  {
                    key: "revenue_growth",
                    label: "Revenue growth",
                    actual: 12.5,
                    benchmark: 0,
                    comparison: "gt",
                    period: "Jun 2026",
                    unit: "%",
                    passed: true,
                  },
                ],
              },
            }),
          ],
        })}
      />,
    );

    expect(
      screen.getByRole("columnheader", { name: "Fundamentals" }),
    ).toBeInTheDocument();
    expect(screen.getByText("INE002A01018")).toBeInTheDocument();
    expect(
      screen.getByText("Revenue growth: 12.50% > 0.00%"),
    ).toBeInTheDocument();
  });

  it("states no trade when no stock passes confluence checks", () => {
    render(
      <ScanResultView
        scan={makeScan({
          strategyId: "swing_confluence",
          strategyName: "Swing Confluence",
          summary: { requested: 2000, scanned: 2000, matched: 0, invalid: 0 },
          matches: [],
        })}
      />,
    );

    expect(
      screen.getByText("No qualified swing trades today"),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/all 2000 scanned symbols were rejected/i),
    ).toBeInTheDocument();
  });
});

describe("SessionWarning", () => {
  it("warns prominently when the current session is incomplete", () => {
    render(
      <SessionWarning
        status={makeDataStatus({
          currentSessionIncomplete: true,
          latestCompletedSession: "2026-08-12",
        })}
      />,
    );

    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent(
      /today’s candle is incomplete and excluded/i,
    );
    expect(alert).toHaveTextContent("16:00 IST (Asia/Kolkata)");
    expect(alert).toHaveTextContent("12 Aug 2026");
  });

  it("renders nothing once the session is complete", () => {
    const { container } = render(<SessionWarning status={makeDataStatus()} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("renders nothing while the status is unknown", () => {
    const { container } = render(<SessionWarning status={null} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("DiagnosticsTable", () => {
  it("groups skipped symbols by reason with human-readable guidance", () => {
    render(
      <DiagnosticsTable
        diagnostics={[
          makeDiagnostic({ symbol: "NEWCO" }),
          makeDiagnostic({ symbol: "YOUNGCO" }),
          makeDiagnostic({
            symbol: "GONECO",
            code: "INSTRUMENT_NOT_FOUND",
            message: "No active NSE instrument matches this symbol.",
          }),
          makeDiagnostic({
            symbol: "STALECO",
            code: "UPSTOX_AUTH_EXPIRED",
            message: "Reconnect Upstox to fetch current data.",
          }),
        ]}
      />,
    );

    expect(
      screen.getByRole("heading", { name: /insufficient ema 800 history/i }),
    ).toBeInTheDocument();
    expect(screen.getByText("2 symbols")).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: /invalid instrument/i }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: /authentication expired/i }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/reconnect upstox from the dashboard and re-run/i),
    ).toBeInTheDocument();
  });

  it("keeps each group's table inside its own scroll container", () => {
    render(<DiagnosticsTable diagnostics={[makeDiagnostic()]} />);
    const container = screen.getByTestId("table-scroll-area");
    expect(container.className).toContain("overflow-x-auto");
  });

  it("shows an empty state when nothing was skipped", () => {
    render(<DiagnosticsTable diagnostics={[]} />);
    expect(screen.getByText(/no symbols were skipped/i)).toBeInTheDocument();
  });

  it("labels an unknown code rather than hiding the row", () => {
    render(
      <DiagnosticsTable
        diagnostics={[
          makeDiagnostic({ code: "SOMETHING_NEW", message: "Novel failure." }),
        ]}
      />,
    );

    expect(
      screen.getByRole("heading", { name: "SOMETHING_NEW" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Novel failure.")).toBeInTheDocument();
  });
});
