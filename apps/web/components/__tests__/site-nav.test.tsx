import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { usePathname } from "next/navigation";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { SiteNav } from "@/components/site-nav";

vi.mock("next/navigation", () => ({
  usePathname: vi.fn(),
}));

vi.mock("@/components/theme-toggle", () => ({
  ThemeToggle: () => <button type="button">Theme</button>,
}));

const mockUsePathname = vi.mocked(usePathname);

describe("SiteNav", () => {
  beforeEach(() => {
    localStorage.clear();
    mockUsePathname.mockReturnValue("/champion-lab");
  });

  it("shows every destination and marks the current desktop route", () => {
    render(<SiteNav />);

    const desktop = screen.getByRole("navigation", { name: "Primary" });
    expect(within(desktop).getAllByRole("link")).toHaveLength(13);
    expect(
      within(desktop).getByRole("link", { name: "Fundamental rank" }),
    ).toHaveAttribute("href", "/fundamentals");
    expect(
      within(desktop).getByRole("link", { name: "Backtests" }),
    ).toHaveAttribute("href", "/backtests");
    expect(
      within(desktop).getByRole("link", { name: "Champion Lab" }),
    ).toHaveAttribute("aria-current", "page");
  });

  it("collapses, expands, and persists the desktop sidebar", async () => {
    const user = userEvent.setup();
    render(<SiteNav />);

    const collapse = screen.getByRole("button", { name: "Collapse sidebar" });
    expect(collapse).toHaveAttribute("aria-expanded", "true");

    await user.click(collapse);

    const expand = screen.getByRole("button", { name: "Expand sidebar" });
    expect(expand).toHaveAttribute("aria-expanded", "false");
    expect(localStorage.getItem("purple-scanner-sidebar-collapsed")).toBe(
      "true",
    );

    await user.click(expand);
    expect(
      screen.getByRole("button", { name: "Collapse sidebar" }),
    ).toHaveAttribute("aria-expanded", "true");
  });

  it("opens every mobile destination and closes with Escape", async () => {
    const user = userEvent.setup();
    render(<SiteNav />);

    const trigger = screen.getByRole("button", { name: "Open navigation" });
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    await user.click(trigger);

    const dialog = screen.getByRole("dialog", { name: "Navigation" });
    const mobile = within(dialog).getByRole("navigation", {
      name: "Primary mobile",
    });
    expect(within(mobile).getAllByRole("link")).toHaveLength(13);
    expect(
      within(mobile).getByRole("link", { name: "Champion Lab" }),
    ).toHaveAttribute("aria-current", "page");

    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();

    await user.click(trigger);
    await user.click(
      within(screen.getByRole("dialog", { name: "Navigation" })).getByRole(
        "button",
        { name: "Close" },
      ),
    );
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});
