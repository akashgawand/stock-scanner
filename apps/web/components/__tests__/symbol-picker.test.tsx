import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { SymbolPicker } from "@/components/symbol-picker";
import type { InstrumentSearchResponse } from "@/lib/api/types";
import { makeInstrument, makeResolution } from "@/test/fixtures";

const searchInstruments =
  vi.fn<(...args: unknown[]) => Promise<InstrumentSearchResponse>>();

vi.mock("@/lib/api/endpoints", () => ({
  searchInstruments: (...args: unknown[]) => searchInstruments(...args),
}));

beforeEach(() => {
  searchInstruments.mockReset();
  searchInstruments.mockResolvedValue({ query: "", results: [] });
});

function renderPicker(
  overrides: Partial<Parameters<typeof SymbolPicker>[0]> = {},
) {
  const props = {
    selected: [],
    unresolved: [],
    onAddInstruments: vi.fn(),
    onSubmitSymbols: vi.fn(),
    onDismissUnresolved: vi.fn(),
    ...overrides,
  };
  render(<SymbolPicker {...props} />);
  return props;
}

describe("pasted symbol blob", () => {
  it("parses a comma and newline separated blob into unique symbols", async () => {
    const user = userEvent.setup();
    const props = renderPicker();

    await user.type(
      screen.getByLabelText(/paste symbols/i),
      "RELIANCE, tcs{Enter}INFY,RELIANCE",
    );

    expect(screen.getByText("3 unique symbols")).toBeInTheDocument();
    expect(screen.getByText(/1 repeated entry ignored/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /add 3 pasted/i }));
    expect(props.onSubmitSymbols).toHaveBeenCalledWith([
      "RELIANCE",
      "TCS",
      "INFY",
    ]);
  });

  it("does not resubmit symbols already in the watchlist", async () => {
    const user = userEvent.setup();
    const props = renderPicker({
      selected: [makeInstrument({ symbol: "RELIANCE" })],
    });

    await user.type(screen.getByLabelText(/paste symbols/i), "RELIANCE, TCS");
    expect(
      screen.getByText(/already in this watchlist and skipped: RELIANCE/i),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /add 1 pasted/i }));
    expect(props.onSubmitSymbols).toHaveBeenCalledWith(["TCS"]);
  });

  it("keeps the submit button disabled when nothing new was pasted", () => {
    renderPicker();
    expect(
      screen.getByRole("button", { name: /pasted symbols/i }),
    ).toBeDisabled();
  });
});

describe("unresolved entries", () => {
  it("surfaces NOT_FOUND for explicit confirmation and never auto-resolves it", () => {
    renderPicker({
      unresolved: [
        makeResolution({ input: "NOTAREALSYMBOL", status: "NOT_FOUND" }),
      ],
    });

    expect(
      screen.getByText(/1 symbol needs your confirmation/i),
    ).toBeInTheDocument();
    expect(screen.getByText("NOTAREALSYMBOL")).toBeInTheDocument();
    expect(screen.getByText("Not found")).toBeInTheDocument();
    expect(
      screen.getByText(/no active nse instrument matches this symbol/i),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/never pick a security on your behalf/i),
    ).toBeInTheDocument();
    // Nothing was chosen for the user.
    expect(screen.queryByRole("button", { name: /use this one/i })).toBeNull();
  });

  it("lists every AMBIGUOUS candidate instead of picking one", () => {
    renderPicker({
      unresolved: [
        makeResolution({
          input: "SHARED",
          status: "AMBIGUOUS",
          candidates: [
            makeInstrument({
              instrumentKey: "NSE_EQ|AAA",
              symbol: "SHARED",
              name: "Shared Industries Ltd",
            }),
            makeInstrument({
              instrumentKey: "NSE_EQ|BBB",
              symbol: "SHARED",
              name: "Shared Holdings Ltd",
            }),
          ],
        }),
      ],
    });

    expect(screen.getByText("Ambiguous")).toBeInTheDocument();
    expect(
      screen.getByText(/2 instruments match this symbol/i),
    ).toBeInTheDocument();
    expect(screen.getByText("Shared Industries Ltd")).toBeInTheDocument();
    expect(screen.getByText("Shared Holdings Ltd")).toBeInTheDocument();
    expect(screen.getByText("NSE_EQ|AAA · NSE · EQ")).toBeInTheDocument();
    expect(
      screen.getAllByRole("button", { name: /use this one/i }),
    ).toHaveLength(2);
  });

  it("adds only the candidate the user explicitly chose", async () => {
    const user = userEvent.setup();
    const chosen = makeInstrument({
      instrumentKey: "NSE_EQ|BBB",
      symbol: "SHARED",
      name: "Shared Holdings Ltd",
    });
    const props = renderPicker({
      unresolved: [
        makeResolution({
          input: "SHARED",
          status: "AMBIGUOUS",
          candidates: [
            makeInstrument({ instrumentKey: "NSE_EQ|AAA", symbol: "SHARED" }),
            chosen,
          ],
        }),
      ],
    });

    await user.click(
      screen.getAllByRole("button", { name: /use this one/i })[1]!,
    );

    expect(props.onAddInstruments).toHaveBeenCalledWith([chosen]);
  });

  it("lets the user skip an entry", async () => {
    const user = userEvent.setup();
    const props = renderPicker({
      unresolved: [makeResolution({ input: "BADSYM", status: "NOT_FOUND" })],
    });

    await user.click(screen.getByRole("button", { name: /skip/i }));
    expect(props.onDismissUnresolved).toHaveBeenCalledWith("BADSYM");
  });

  it("shows nothing when everything resolved", () => {
    renderPicker();
    expect(screen.queryByText(/needs your confirmation/i)).toBeNull();
  });
});

describe("debounced instrument search", () => {
  it("issues one request per pause in typing, not one per keystroke", async () => {
    const user = userEvent.setup();
    searchInstruments.mockResolvedValue({
      query: "reli",
      results: [makeInstrument()],
    });

    renderPicker();
    await user.type(screen.getByLabelText(/search nse instruments/i), "reli");

    await waitFor(() => expect(searchInstruments).toHaveBeenCalled());
    expect(searchInstruments).toHaveBeenCalledTimes(1);
    expect(searchInstruments).toHaveBeenCalledWith(
      "reli",
      20,
      expect.anything(),
    );

    expect(
      await screen.findByText("Reliance Industries Limited"),
    ).toBeInTheDocument();
  });

  it("does not search for fewer than two characters", async () => {
    const user = userEvent.setup();
    renderPicker();

    await user.type(screen.getByLabelText(/search nse instruments/i), "r");
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 400));
    });

    expect(searchInstruments).not.toHaveBeenCalled();
  });

  it("adds a searched instrument by instrument key", async () => {
    const user = userEvent.setup();
    const instrument = makeInstrument();
    searchInstruments.mockResolvedValue({
      query: "reli",
      results: [instrument],
    });

    const props = renderPicker();
    await user.type(screen.getByLabelText(/search nse instruments/i), "reli");

    const addButton = await screen.findByRole("option", {
      name: /add reliance/i,
    });
    await user.click(addButton);

    expect(props.onAddInstruments).toHaveBeenCalledWith([instrument]);
  });

  it("supports keyboard selection from the instrument dropdown", async () => {
    const user = userEvent.setup();
    const instrument = makeInstrument();
    searchInstruments.mockResolvedValue({
      query: "reli",
      results: [instrument],
    });

    const props = renderPicker();
    const input = screen.getByRole("combobox", {
      name: /search nse instruments/i,
    });
    await user.type(input, "reli");
    await screen.findByRole("option", { name: /add reliance/i });
    await user.keyboard("{Enter}");

    expect(props.onAddInstruments).toHaveBeenCalledWith([instrument]);
    expect(input).toHaveValue("");
  });

  it("prevents adding a duplicate", async () => {
    const user = userEvent.setup();
    const instrument = makeInstrument();
    searchInstruments.mockResolvedValue({
      query: "reli",
      results: [instrument],
    });

    renderPicker({ selected: [instrument] });
    await user.type(screen.getByLabelText(/search nse instruments/i), "reli");

    const button = await screen.findByRole("option", {
      name: /already added/i,
    });
    expect(button).toBeDisabled();
  });

  it("shows an empty state rather than silence when nothing matches", async () => {
    const user = userEvent.setup();
    searchInstruments.mockResolvedValue({ query: "zzzz", results: [] });

    renderPicker();
    await user.type(screen.getByLabelText(/search nse instruments/i), "zzzz");

    expect(
      await screen.findByText(/no active nse instrument matches/i),
    ).toBeInTheDocument();
  });

  it("surfaces a search failure as a readable message", async () => {
    const user = userEvent.setup();
    searchInstruments.mockRejectedValue(
      new Error("Could not reach the scanner service."),
    );

    renderPicker();
    await user.type(screen.getByLabelText(/search nse instruments/i), "reli");

    expect(
      await screen.findByText("Could not reach the scanner service."),
    ).toBeInTheDocument();
  });
});
