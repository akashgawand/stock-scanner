import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { MatchesTable } from "@/components/matches-table";
import { makeMultiMatchScan, makeScan } from "@/test/fixtures";

/** Symbol cell text of every body row, in display order. */
function renderedSymbols(): string[] {
  const rows = screen.getAllByRole("row").slice(1);
  return rows
    .map((row) => within(row).queryAllByRole("cell")[1]?.textContent ?? "")
    .filter((text) => text !== "")
    .map((text) => text.replace(/setup \d+ of \d+/, "").trim());
}

describe("MatchesTable", () => {
  it("renders one row per setup candle with the expected columns", () => {
    render(<MatchesTable scan={makeMultiMatchScan()} />);

    expect(screen.getAllByRole("row")).toHaveLength(4); // header + 3 matches
    expect(
      screen.getByRole("columnheader", { name: /symbol/i }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("columnheader", { name: /bearish confirmation/i }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("columnheader", { name: /stock 248-bar return \(%\)/i }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("columnheader", { name: /latest data date/i }),
    ).toBeInTheDocument();
  });

  it("defaults to alpha descending", () => {
    render(<MatchesTable scan={makeMultiMatchScan()} />);
    expect(renderedSymbols()).toEqual(["INFY", "RELIANCE", "TCS"]);
  });

  it("reverses the sort when a column header is activated", async () => {
    const user = userEvent.setup();
    render(<MatchesTable scan={makeMultiMatchScan()} />);

    await user.click(screen.getByRole("button", { name: /^alpha/i }));
    expect(renderedSymbols()).toEqual(["TCS", "RELIANCE", "INFY"]);

    expect(
      screen.getByRole("columnheader", { name: /alpha/i }),
    ).toHaveAttribute("aria-sort", "ascending");
  });

  it("sorts by symbol", async () => {
    const user = userEvent.setup();
    render(<MatchesTable scan={makeMultiMatchScan()} />);

    await user.click(screen.getByRole("button", { name: /^symbol/i }));
    expect(renderedSymbols()).toEqual(["INFY", "RELIANCE", "TCS"]);
  });

  it("filters by fast count", () => {
    render(<MatchesTable scan={makeMultiMatchScan()} />);

    fireEvent.keyDown(screen.getByLabelText(/fast lanes outside/i), {
      key: "ArrowDown",
    });
    fireEvent.keyDown(screen.getByRole("option", { name: /2\/3 only/i }), {
      key: "Enter",
    });
    expect(renderedSymbols()).toEqual(["RELIANCE"]);
  });

  it("filters by band direction, MIXED included", () => {
    render(<MatchesTable scan={makeMultiMatchScan()} />);

    fireEvent.keyDown(screen.getByLabelText(/band direction/i), {
      key: "ArrowDown",
    });
    fireEvent.keyDown(screen.getByRole("option", { name: /^mixed/i }), {
      key: "Enter",
    });
    expect(renderedSymbols()).toEqual(["TCS"]);
  });

  it("filters by minimum alpha", async () => {
    const user = userEvent.setup();
    render(<MatchesTable scan={makeMultiMatchScan()} />);

    // Percentage points: 5 means 5%, so TCS (2.12%) drops out.
    await user.type(screen.getByLabelText(/minimum alpha/i), "5");
    expect(renderedSymbols()).toEqual(["INFY", "RELIANCE"]);
  });

  it("filters by symbol search", async () => {
    const user = userEvent.setup();
    render(<MatchesTable scan={makeMultiMatchScan()} />);

    await user.type(screen.getByLabelText(/^symbol$/i), "tcs");
    expect(renderedSymbols()).toEqual(["TCS"]);
  });

  it("filters by setup date", () => {
    render(<MatchesTable scan={makeMultiMatchScan()} />);

    fireEvent.keyDown(screen.getByLabelText(/setup date/i), {
      key: "ArrowDown",
    });
    fireEvent.keyDown(screen.getByRole("option", { name: /11 Aug 2026/i }), {
      key: "Enter",
    });
    expect(renderedSymbols()).toEqual(["INFY"]);
  });

  it("offers a way back when every row is filtered out", async () => {
    const user = userEvent.setup();
    render(<MatchesTable scan={makeMultiMatchScan()} />);

    await user.type(screen.getByLabelText(/^symbol$/i), "ZZZZZ");
    expect(
      screen.getByText(/no matches fit these filters/i),
    ).toBeInTheDocument();

    await user.click(
      screen.getAllByRole("button", { name: /clear filters/i })[0]!,
    );
    expect(renderedSymbols()).toHaveLength(3);
  });

  it("opens a drawer with the raw EMA, band and OHLC values", async () => {
    const user = userEvent.setup();
    render(<MatchesTable scan={makeScan()} />);

    const inspect = screen.getByRole("button", {
      name: /inspect raw ema and band values for reliance/i,
    });
    await user.click(inspect);

    expect(
      screen.getByRole("dialog", { name: /reliance setup evidence/i }),
    ).toBeInTheDocument();

    expect(
      screen.getByRole("columnheader", { name: /upper band/i }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("columnheader", { name: /lower band/i }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("rowheader", { name: "EMA 10" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("rowheader", { name: "EMA 20" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("rowheader", { name: "EMA 50" }),
    ).toBeInTheDocument();

    expect(screen.getByText("EMA 200 distance")).toBeInTheDocument();
    expect(screen.getByText("EMA 800 distance")).toBeInTheDocument();
    expect(screen.getByText("+4.62%")).toBeInTheDocument();
    expect(screen.getByText("+11.38%")).toBeInTheDocument();

    expect(screen.getByText("Open")).toBeInTheDocument();
    expect(screen.getByText("1438.75")).toBeInTheDocument();
  });

  it("states the above-zero slow-EMA rule in the evidence drawer", async () => {
    const user = userEvent.setup();
    render(<MatchesTable scan={makeScan()} />);

    await user.click(
      screen.getByRole("button", { name: /inspect raw ema and band values/i }),
    );

    // Stated for the slow-EMA trend filter and again for alpha.
    expect(screen.getAllByText(/above zero/i).length).toBeGreaterThan(0);
    expect(
      screen.getByText(/close has to sit above the 200-period/i),
    ).toBeInTheDocument();
    expect(screen.queryByText(/non-zero/i)).toBeNull();
  });

  it("closes the evidence drawer without moving the result table", async () => {
    const user = userEvent.setup();
    render(<MatchesTable scan={makeScan()} />);

    await user.click(
      screen.getByRole("button", { name: /inspect raw ema and band values/i }),
    );
    await user.click(screen.getByRole("button", { name: /^close$/i }));

    expect(screen.queryByText("EMA 200 distance")).toBeNull();
  });

  it("labels band direction with text and an arrow, never colour alone", () => {
    render(<MatchesTable scan={makeMultiMatchScan()} />);

    expect(screen.getAllByText(/EMA 10 UPPER ↑/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/LOWER ↓/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/MIXED ↕/).length).toBeGreaterThan(0);
  });

  it("sign-prefixes every alpha and return value", () => {
    render(<MatchesTable scan={makeMultiMatchScan()} />);
    expect(screen.getAllByText("+18.40%").length).toBeGreaterThan(0);
    expect(screen.getAllByText("+11.20%").length).toBeGreaterThan(0);
    expect(screen.getAllByText("+7.20%").length).toBeGreaterThan(0);
  });

  it("renders returns as percentage points, never multiplied by 100 again", () => {
    render(<MatchesTable scan={makeMultiMatchScan()} />);

    // 18.40 from the engine means 18.40%, not 1840%.
    expect(screen.queryByText("+1840.00%")).toBeNull();
    expect(screen.queryByText("+1120.00%")).toBeNull();
    expect(screen.queryByText("+720.00%")).toBeNull();
  });

  it("keeps wide content inside its own horizontal scroll container", () => {
    render(<MatchesTable scan={makeMultiMatchScan()} />);

    const container = screen.getByTestId("table-scroll-area");
    expect(container.className).toContain("overflow-x-auto");
    expect(container.className).toContain("max-w-full");
    // Reachable by keyboard so the scroll region is not a mouse-only affordance.
    expect(container).toHaveAttribute("tabindex", "0");
    expect(container).toHaveAttribute("role", "region");
    expect(container.contains(screen.getByRole("table"))).toBe(true);
  });

  it("shows a genuine empty state when the scan matched nothing", () => {
    render(
      <MatchesTable
        scan={makeScan({
          matches: [],
          summary: { requested: 42, scanned: 42, matched: 0, invalid: 0 },
        })}
      />,
    );

    expect(screen.getByText(/no matches in this scan/i)).toBeInTheDocument();
    expect(screen.getByText(/42 symbols/)).toBeInTheDocument();
    expect(screen.getByText(/the setup is rare/i)).toBeInTheDocument();
    expect(screen.queryByRole("table")).toBeNull();
  });
});

/**
 * jsdom's `Blob` implements neither `.text()` nor undici's structural checks,
 * so `FileReader` is the reliable way to read an exported file back.
 */
function readBlob(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.readAsText(blob);
  });
}

describe("MatchesTable CSV export", () => {
  const createObjectURL = vi.fn((blob: Blob) => {
    captured = blob;
    return "blob:mock";
  });
  const revokeObjectURL = vi.fn();
  let captured: Blob | null = null;

  beforeEach(() => {
    captured = null;
    vi.stubGlobal("URL", {
      ...URL,
      createObjectURL,
      revokeObjectURL,
    });
    // jsdom does not implement navigation triggered by an anchor click.
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("exports only the rows currently displayed", async () => {
    const user = userEvent.setup();
    render(<MatchesTable scan={makeMultiMatchScan()} />);

    fireEvent.keyDown(screen.getByLabelText(/band direction/i), {
      key: "ArrowDown",
    });
    fireEvent.keyDown(screen.getByRole("option", { name: /^lower/i }), {
      key: "Enter",
    });
    await user.click(screen.getByRole("button", { name: /export csv/i }));

    expect(captured).not.toBeNull();
    const text = await readBlob(captured!);
    expect(text).toContain("INFY");
    expect(text).not.toContain("RELIANCE");
    expect(text).not.toContain("TCS");
  });

  it("neutralises a formula-shaped symbol in the exported file", async () => {
    const user = userEvent.setup();
    const scan = makeMultiMatchScan();
    scan.matches[0]!.symbol = "=CMD()";

    render(<MatchesTable scan={scan} />);
    await user.click(screen.getByRole("button", { name: /export csv/i }));

    const text = await readBlob(captured!);
    expect(text).toContain('"\'=CMD()"');
    expect(text).not.toMatch(/(^|,)"=/);
  });
});
