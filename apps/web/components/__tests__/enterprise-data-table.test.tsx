import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import {
  EnterpriseDataTable,
  type EnterpriseColumn,
} from "@/components/enterprise-data-table";
import { Button } from "@/components/ui/button";

interface Row {
  id: string;
  symbol: string;
  score: number;
}

const rows: Row[] = [
  { id: "a", symbol: "ALPHA", score: 82 },
  { id: "b", symbol: "BETA", score: 61 },
];

const columns: EnterpriseColumn<Row>[] = [
  {
    id: "symbol",
    header: "Symbol",
    cell: (row) => row.symbol,
    searchValue: (row) => row.symbol,
    sortValue: (row) => row.symbol,
    hideable: false,
  },
  {
    id: "score",
    header: "Score",
    cell: (row) => row.score,
    sortValue: (row) => row.score,
  },
];

describe("EnterpriseDataTable", () => {
  it("searches, sorts, selects, controls columns and exports prepared rows", async () => {
    const user = userEvent.setup();
    const onExport = vi.fn();

    render(
      <EnterpriseDataTable
        rows={rows}
        columns={columns}
        getRowId={(row) => row.id}
        label="Candidates"
        searchPlaceholder="Search candidates"
        selectable
        onExport={onExport}
        bulkActions={(selected) => <Button>Review {selected.length}</Button>}
      />,
    );

    const search = screen.getByPlaceholderText("Search candidates");
    await user.type(search, "beta");
    expect(screen.getByText("BETA")).toBeVisible();
    expect(screen.queryByText("ALPHA")).not.toBeInTheDocument();

    await user.clear(search);
    await user.click(screen.getByRole("button", { name: "Score" }));
    expect(screen.getByRole("columnheader", { name: "Score" })).toHaveAttribute(
      "aria-sort",
      "ascending",
    );
    const bodyRows = screen.getAllByRole("row").slice(1);
    expect(within(bodyRows[0]!).getByText("BETA")).toBeVisible();

    await user.click(screen.getByRole("checkbox", { name: "Select row a" }));
    expect(screen.getByRole("button", { name: "Review 1" })).toBeVisible();

    await user.click(screen.getByText("Columns"));
    await user.click(screen.getByRole("checkbox", { name: "Score" }));
    expect(
      screen.queryByRole("columnheader", { name: "Score" }),
    ).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Export CSV" }));
    expect(onExport).toHaveBeenCalledWith([rows[1], rows[0]]);
  });

  it("keeps row inspection separate from interactive cell actions", async () => {
    const user = userEvent.setup();
    const onRowClick = vi.fn();
    const onAction = vi.fn();
    const actionColumns: EnterpriseColumn<Row>[] = [
      ...columns,
      {
        id: "action",
        header: "Action",
        cell: () => <Button onClick={onAction}>Open action</Button>,
      },
    ];

    render(
      <EnterpriseDataTable
        rows={rows}
        columns={actionColumns}
        getRowId={(row) => row.id}
        label="Interactive candidates"
        onRowClick={onRowClick}
      />,
    );

    expect(screen.getByRole("button", { name: "Export CSV" })).toBeVisible();

    await user.click(
      screen.getAllByRole("button", { name: "Open action" })[0]!,
    );
    expect(onAction).toHaveBeenCalledOnce();
    expect(onRowClick).not.toHaveBeenCalled();

    await user.click(screen.getByText("ALPHA"));
    expect(onRowClick).toHaveBeenCalledWith(rows[0]);
  });
});
