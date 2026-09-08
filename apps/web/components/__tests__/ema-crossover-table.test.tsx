import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { EmaCrossoverTable } from "@/components/ema-crossover-table";
import type { ScanOut } from "@/lib/api/types";
import {
  makeEmaCrossoverSetup,
  makeGoldenCrossSetup,
  makeMatch,
  makeScan,
  scanSettings,
} from "@/test/fixtures";

/** A crossover scan whose matches carry `EmaCrossoverSetupOut` setups. */
function makeCrossoverScan(overrides: Partial<ScanOut> = {}): ScanOut {
  return makeScan({
    strategyId: "ema_crossover",
    strategyName: "EMA Crossover",
    matches: [
      makeMatch({
        instrumentKey: "NSE_EQ|INE002A01018",
        symbol: "RELIANCE",
        setups: [makeEmaCrossoverSetup()],
      }),
      makeMatch({
        instrumentKey: "NSE_EQ|INE467B01029",
        symbol: "TCS",
        setups: [
          makeEmaCrossoverSetup({
            date: "2026-08-13",
            close: 3120.4,
            fastValue: 3080.2,
            slowValue: 3060.8,
            previousDate: "2026-08-12",
            previousFastValue: 3040.5,
            previousSlowValue: 3055.9,
            separationPct: 0.6339,
          }),
        ],
      }),
    ],
    summary: { requested: 5, scanned: 5, matched: 2, invalid: 0 },
    ...overrides,
  });
}

describe("EmaCrossoverTable", () => {
  it("renders one row per crossover setup with symbol, key and separation", () => {
    render(<EmaCrossoverTable scan={makeCrossoverScan()} />);

    expect(screen.getAllByRole("row")).toHaveLength(3); // header + 2 crosses

    expect(screen.getByText("RELIANCE")).toBeInTheDocument();
    expect(screen.getByText("NSE_EQ|INE002A01018")).toBeInTheDocument();
    expect(screen.getByText("TCS")).toBeInTheDocument();
    expect(screen.getByText("NSE_EQ|INE467B01029")).toBeInTheDocument();

    // Separation always carries its unit, never a bare number.
    expect(screen.getByText("0.73%")).toBeInTheDocument();
    expect(screen.getByText("0.63%")).toBeInTheDocument();
  });

  it("names the EMA columns after the lengths the setup actually used", () => {
    // The run settings say 50/200; the setups say 20/50 and must win.
    render(<EmaCrossoverTable scan={makeCrossoverScan()} />);

    expect(scanSettings.fastEma).toBe(50);
    expect(scanSettings.slowEma).toBe(200);

    expect(
      screen.getByRole("columnheader", { name: "EMA 20" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("columnheader", { name: "EMA 50" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("columnheader", { name: "Previous EMA 20" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("columnheader", { name: "Previous EMA 50" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "EMA 200" })).toBeNull();
  });

  it("says 'Previous week' on a weekly scan", () => {
    render(
      <EmaCrossoverTable scan={makeCrossoverScan({ timeframe: "week" })} />,
    );

    expect(
      screen.getByRole("columnheader", { name: "Previous week" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("columnheader", { name: "Previous session" }),
    ).toBeNull();
  });

  it("says 'Previous session' on a daily scan", () => {
    render(
      <EmaCrossoverTable scan={makeCrossoverScan({ timeframe: "day" })} />,
    );

    expect(
      screen.getByRole("columnheader", { name: "Previous session" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("columnheader", { name: "Previous week" }),
    ).toBeNull();
  });

  it("names the direction and both lengths when nothing matched", () => {
    render(
      <EmaCrossoverTable
        scan={makeCrossoverScan({
          matches: [],
          settings: {
            ...scanSettings,
            crossDirection: "below",
            fastEma: 9,
            slowEma: 21,
          },
          summary: { requested: 42, scanned: 42, matched: 0, invalid: 0 },
        })}
      />,
    );

    expect(screen.getByText(/no crossovers found/i)).toBeInTheDocument();
    expect(screen.getByText(/crossed below/i)).toBeInTheDocument();
    expect(screen.getByText(/EMA 9 crossed below EMA 21/)).toBeInTheDocument();
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("filters rows by symbol search", async () => {
    const user = userEvent.setup();
    render(<EmaCrossoverTable scan={makeCrossoverScan()} />);

    await user.type(screen.getByLabelText(/find symbol/i), "tcs");

    expect(await screen.findByText("TCS")).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.queryByText("RELIANCE")).toBeNull();
    });
    expect(screen.getAllByRole("row")).toHaveLength(2); // header + TCS
  });

  it("ignores a golden-cross setup sharing the same match", () => {
    render(
      <EmaCrossoverTable
        scan={makeCrossoverScan({
          matches: [
            makeMatch({
              instrumentKey: "NSE_EQ|INE002A01018",
              symbol: "RELIANCE",
              setups: [makeEmaCrossoverSetup(), makeGoldenCrossSetup()],
            }),
          ],
        })}
      />,
    );

    // `fastEmaValue` is the golden-cross shape and never becomes a row here.
    expect(screen.getAllByRole("row")).toHaveLength(2); // header + 1 cross
    expect(screen.getByText("1420.50")).toBeInTheDocument();
    expect(screen.queryByText("201.25")).toBeNull();
    expect(screen.queryByText("312.50")).toBeNull();
  });
});
