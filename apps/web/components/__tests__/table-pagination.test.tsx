import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { TablePagination } from "@/components/table-pagination";

describe("TablePagination", () => {
  it("stays hidden for one page and navigates larger result sets", async () => {
    const onPageChange = vi.fn();
    const { rerender } = render(
      <TablePagination page={1} totalItems={50} onPageChange={onPageChange} />,
    );

    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();

    rerender(
      <TablePagination page={1} totalItems={51} onPageChange={onPageChange} />,
    );
    await userEvent.click(screen.getByRole("button", { name: "Next" }));

    expect(onPageChange).toHaveBeenCalledWith(2);
    expect(screen.getByText("1-50 of 51 rows")).toBeInTheDocument();
  });
});
