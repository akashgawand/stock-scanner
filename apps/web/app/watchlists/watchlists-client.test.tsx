import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { WatchlistsClient } from "@/app/watchlists/watchlists-client";
import type {
  WatchlistOut,
  WatchlistPresetListResponse,
  WatchlistSummaryListResponse,
} from "@/lib/api/types";
import { makeInstrument } from "@/test/fixtures";

const listWatchlistSummaries =
  vi.fn<(...args: unknown[]) => Promise<WatchlistSummaryListResponse>>();
const listWatchlistPresets =
  vi.fn<(...args: unknown[]) => Promise<WatchlistPresetListResponse>>();
const getWatchlist = vi.fn<(...args: unknown[]) => Promise<WatchlistOut>>();
const createPresetWatchlist =
  vi.fn<(...args: unknown[]) => Promise<WatchlistOut>>();

vi.mock("@/lib/api/endpoints", () => ({
  createPresetWatchlist: (...args: unknown[]) => createPresetWatchlist(...args),
  createWatchlist: vi.fn(),
  deleteWatchlist: vi.fn(),
  getWatchlist: (...args: unknown[]) => getWatchlist(...args),
  listWatchlistPresets: (...args: unknown[]) => listWatchlistPresets(...args),
  listWatchlistSummaries: (...args: unknown[]) =>
    listWatchlistSummaries(...args),
  searchInstruments: vi.fn().mockResolvedValue({ query: "", results: [] }),
  updateWatchlistSymbols: vi.fn(),
}));

const summaries: WatchlistSummaryListResponse = {
  watchlists: [
    {
      id: 1,
      name: "Nifty 500",
      presetSlug: "nifty500",
      createdAt: "2026-09-10T09:00:00+05:30",
      updatedAt: "2026-09-10T09:00:00+05:30",
      instrumentCount: 500,
    },
    {
      id: 2,
      name: "Textile shares",
      presetSlug: "industry-textiles",
      createdAt: "2026-09-10T09:00:00+05:30",
      updatedAt: "2026-09-10T09:00:00+05:30",
      instrumentCount: 42,
    },
  ],
};

const presets: WatchlistPresetListResponse = {
  presets: [
    {
      slug: "nifty-smallcap-250",
      name: "Nifty Smallcap 250",
      group: "broad",
      provenance: "official",
      description: "Official small-cap index constituents.",
      priceFiltered: false,
    },
    {
      slug: "nifty-metal",
      name: "Nifty Metal",
      group: "sectoral",
      provenance: "official",
      description: "Official metals index constituents.",
      priceFiltered: false,
    },
    {
      slug: "industry-textiles",
      name: "Textile shares",
      group: "industry",
      provenance: "derived",
      description: "Listed textile companies.",
      priceFiltered: true,
    },
  ],
};

function watchlist(id: number): WatchlistOut {
  const summary = summaries.watchlists.find((item) => item.id === id)!;
  return {
    ...summary,
    instruments: [
      makeInstrument({ symbol: id === 1 ? "RELIANCE" : "TRIDENT" }),
    ],
    unresolved: [],
  };
}

beforeEach(() => {
  window.localStorage.clear();
  listWatchlistSummaries.mockReset();
  listWatchlistPresets.mockReset();
  getWatchlist.mockReset();
  createPresetWatchlist.mockReset();
  listWatchlistSummaries.mockResolvedValue(summaries);
  listWatchlistPresets.mockResolvedValue(presets);
  getWatchlist.mockImplementation((id) =>
    Promise.resolve(watchlist(Number(id))),
  );
  createPresetWatchlist.mockResolvedValue(watchlist(2));
});

describe("watchlist loading", () => {
  it("loads lightweight navigation first and fetches only the selected detail", async () => {
    const user = userEvent.setup();
    render(<WatchlistsClient />);

    expect(await screen.findByText("RELIANCE")).toBeInTheDocument();
    expect(listWatchlistSummaries).toHaveBeenCalledTimes(1);
    expect(getWatchlist).toHaveBeenCalledWith(1, expect.anything());

    await user.click(screen.getByText("Textile shares").closest("button")!);
    expect(await screen.findByText("TRIDENT")).toBeInTheDocument();
    expect(getWatchlist).toHaveBeenLastCalledWith(2, expect.anything());
  });
});

describe("preset catalog", () => {
  it("groups presets, filters them by search, and creates by catalog slug", async () => {
    const user = userEvent.setup();
    render(<WatchlistsClient />);

    await user.click(
      await screen.findByRole("button", { name: /browse presets/i }),
    );
    const dialog = screen.getByRole("dialog");
    expect(
      await screen.findByRole("heading", { name: "Broad market" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Sectoral indices" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Industries" }),
    ).toBeInTheDocument();

    await user.type(within(dialog).getByLabelText(/search presets/i), "metal");
    expect(within(dialog).getByText("Nifty Metal")).toBeInTheDocument();
    expect(within(dialog).queryByText("Nifty Smallcap 250")).toBeNull();
    expect(within(dialog).queryByText("Textile shares")).toBeNull();

    await user.click(
      within(dialog).getByRole("button", { name: /Nifty Metal/i }),
    );
    await waitFor(() =>
      expect(createPresetWatchlist).toHaveBeenCalledWith("nifty-metal"),
    );
  });
});
