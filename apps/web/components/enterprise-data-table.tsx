"use client";

import { useEffect, useMemo, useState, type ReactNode } from "react";

import { ArrowDown, ArrowUp, Columns3, Rows3 } from "lucide-react";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { TablePagination } from "@/components/table-pagination";
import { TableToolbar } from "@/components/table-toolbar";
import { SkeletonBlock } from "@/components/ui/skeleton";
import { Input } from "@/components/ui/input";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  TableScrollArea,
} from "@/components/ui/table";
import { buildObjectCsv, downloadCsv, tableCsvFilename } from "@/lib/csv";
import { cn } from "@/lib/utils";

type SortValue = string | number | boolean | null | undefined;
type TableSort = { columnId: string; direction: "asc" | "desc" };
const missing = (value: SortValue) =>
  value == null || (typeof value === "number" && !Number.isFinite(value));
const columnLabel = <T,>(column: EnterpriseColumn<T>) =>
  column.label ??
  (typeof column.header === "string" ? column.header : column.id);
type Density = "compact" | "comfortable";

export interface EnterpriseColumn<T> {
  id: string;
  header: ReactNode;
  label?: string;
  cell: (row: T) => ReactNode;
  sortValue?: (row: T) => SortValue;
  searchValue?: (row: T) => string;
  hideable?: boolean;
  defaultVisible?: boolean;
  headerClassName?: string;
  cellClassName?: string | ((row: T) => string);
}

export interface EnterpriseDataTableProps<T> {
  rows: readonly T[];
  columns: readonly EnterpriseColumn<T>[];
  getRowId: (row: T) => string;
  label: string;
  searchPlaceholder?: string;
  filterRow?: (row: T) => boolean;
  filters?: ReactNode;
  actions?: ReactNode;
  onExport?: (rows: readonly T[]) => void;
  selectable?: boolean;
  bulkActions?: (rows: readonly T[], clear: () => void) => ReactNode;
  onRowClick?: (row: T) => void;
  pageSize?: number;
  initialSort?: TableSort;
  itemLabel?: string;
  initialDensity?: Density;
  loading?: boolean;
  error?: string | null;
  onRetry?: () => void;
  emptyTitle?: string;
  emptyDescription?: string;
  className?: string;
}

export function EnterpriseDataTable<T>({
  rows,
  columns,
  getRowId,
  label,
  searchPlaceholder = "Search rows",
  filterRow,
  filters,
  actions,
  onExport,
  selectable = false,
  bulkActions,
  onRowClick,
  pageSize = 25,
  initialSort,
  itemLabel = "rows",
  initialDensity = "compact",
  loading = false,
  error,
  onRetry,
  emptyTitle = "No rows available",
  emptyDescription = "There is no data to show for the current view.",
  className,
}: EnterpriseDataTableProps<T>) {
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [sort, setSort] = useState<{
    columnId: string;
    direction: "asc" | "desc";
  } | null>(initialSort ?? null);
  const [columnFilter, setColumnFilter] = useState({
    columnId: "",
    operator: "contains",
    value: "",
  });
  const [density, setDensity] = useState<Density>(initialDensity);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [columnVisibility, setColumnVisibility] = useState<
    Record<string, boolean>
  >({});
  const isVisible = (column: EnterpriseColumn<T>) =>
    column.hideable === false ||
    (columnVisibility[column.id] ?? column.defaultVisible !== false);

  const preparedRows = useMemo(() => {
    const query = search.trim().toLowerCase();
    const filtered = rows.filter((row) => {
      if (filterRow && !filterRow(row)) return false;
      const filterColumn = columns.find(
        (column) => column.id === columnFilter.columnId,
      );
      if (filterColumn?.sortValue && columnFilter.value.trim()) {
        const value = filterColumn.sortValue(row);
        if (missing(value)) return false;
        const wanted = columnFilter.value.trim().toLowerCase();
        const text = String(value).toLowerCase();
        if (columnFilter.operator === "contains" && !text.includes(wanted))
          return false;
        if (
          columnFilter.operator === "equals" &&
          (typeof value === "number"
            ? value !== Number(wanted)
            : text !== wanted)
        )
          return false;
        if (
          columnFilter.operator === "gte" ||
          columnFilter.operator === "lte"
        ) {
          if (typeof value === "number" && !Number.isFinite(Number(wanted)))
            return false;
          const comparison =
            typeof value === "number"
              ? value - Number(wanted)
              : text.localeCompare(wanted, undefined, { numeric: true });
          if (columnFilter.operator === "gte" ? comparison < 0 : comparison > 0)
            return false;
        }
      }
      if (!query) return true;
      return columns.some((column) =>
        (column.searchValue?.(row) ?? String(column.sortValue?.(row) ?? ""))
          .toLowerCase()
          .includes(query),
      );
    });

    if (!sort) return filtered;
    const column = columns.find((item) => item.id === sort.columnId);
    if (!column?.sortValue) return filtered;

    return [...filtered].sort((left, right) => {
      const leftValue = column.sortValue?.(left);
      const rightValue = column.sortValue?.(right);
      if (missing(leftValue) && missing(rightValue)) return 0;
      if (missing(leftValue)) return 1;
      if (missing(rightValue)) return -1;
      const comparison =
        typeof leftValue === "number" && typeof rightValue === "number"
          ? leftValue - rightValue
          : String(leftValue).localeCompare(String(rightValue), undefined, {
              numeric: true,
              sensitivity: "base",
            });
      return sort.direction === "asc" ? comparison : -comparison;
    });
  }, [columns, filterRow, rows, search, sort, columnFilter]);

  const currentPage = Math.min(
    page,
    Math.max(1, Math.ceil(preparedRows.length / pageSize)),
  );
  const pageRows = preparedRows.slice(
    (currentPage - 1) * pageSize,
    currentPage * pageSize,
  );
  const shownColumns = columns.filter(isVisible);
  const selectedRows = rows.filter((row) => selected.has(getRowId(row)));
  const pageIds = pageRows.map(getRowId);
  const allPageSelected =
    pageIds.length > 0 && pageIds.every((id) => selected.has(id));
  const somePageSelected =
    !allPageSelected && pageIds.some((id) => selected.has(id));

  useEffect(() => {
    const currentIds = new Set(rows.map(getRowId));
    setSelected((current) => {
      const next = new Set([...current].filter((id) => currentIds.has(id)));
      return next.size === current.size ? current : next;
    });
  }, [getRowId, rows]);

  function toggleSort(column: EnterpriseColumn<T>) {
    if (!column.sortValue) return;
    setPage(1);
    setSort((current) =>
      current?.columnId === column.id
        ? {
            columnId: column.id,
            direction: current.direction === "asc" ? "desc" : "asc",
          }
        : { columnId: column.id, direction: "asc" },
    );
  }

  function clearSelection() {
    setSelected(new Set());
  }

  function exportRows(exportedRows: readonly T[]) {
    if (onExport) onExport(exportedRows);
    else downloadCsv(tableCsvFilename(label), buildObjectCsv(exportedRows));
  }

  return (
    <section className={cn("space-y-3", className)} aria-label={label}>
      <TableToolbar
        search={search}
        onSearchChange={(value) => {
          setSearch(value);
          setPage(1);
        }}
        searchPlaceholder={searchPlaceholder}
        filters={
          <>
            {filters}
            <label className="space-y-1 text-xs">
              Sort column
              <select
                aria-label="Sort column"
                className="block h-10 max-w-52 rounded-md border bg-background px-2 text-sm"
                value={sort?.columnId ?? ""}
                onChange={(e) => {
                  setSort(
                    e.target.value
                      ? {
                          columnId: e.target.value,
                          direction: sort?.direction ?? "asc",
                        }
                      : null,
                  );
                  setPage(1);
                }}
              >
                <option value="">Original order</option>
                {columns
                  .filter((c) => c.sortValue)
                  .map((c) => (
                    <option key={c.id} value={c.id}>
                      {columnLabel(c)}
                    </option>
                  ))}
              </select>
            </label>
            <label className="space-y-1 text-xs">
              Sort direction
              <select
                aria-label="Sort direction"
                className="block h-10 rounded-md border bg-background px-2 text-sm"
                disabled={!sort}
                value={sort?.direction ?? "asc"}
                onChange={(e) => {
                  if (sort)
                    setSort({
                      ...sort,
                      direction: e.target.value as "asc" | "desc",
                    });
                  setPage(1);
                }}
              >
                <option value="asc">Ascending</option>
                <option value="desc">Descending</option>
              </select>
            </label>
            <label className="space-y-1 text-xs">
              Filter column
              <select
                aria-label="Filter column"
                className="block h-10 max-w-52 rounded-md border bg-background px-2 text-sm"
                value={columnFilter.columnId}
                onChange={(e) => {
                  setColumnFilter({
                    ...columnFilter,
                    columnId: e.target.value,
                  });
                  setPage(1);
                }}
              >
                <option value="">All columns (search)</option>
                {columns
                  .filter((c) => c.sortValue)
                  .map((c) => (
                    <option key={c.id} value={c.id}>
                      {columnLabel(c)}
                    </option>
                  ))}
              </select>
            </label>
            {columnFilter.columnId && (
              <>
                <label className="space-y-1 text-xs">
                  Condition
                  <select
                    aria-label="Filter condition"
                    className="block h-10 rounded-md border bg-background px-2 text-sm"
                    value={columnFilter.operator}
                    onChange={(e) => {
                      setColumnFilter({
                        ...columnFilter,
                        operator: e.target.value,
                      });
                      setPage(1);
                    }}
                  >
                    <option value="contains">Contains</option>
                    <option value="equals">Equals</option>
                    <option value="gte">At least / on or after</option>
                    <option value="lte">At most / on or before</option>
                  </select>
                </label>
                <label className="space-y-1 text-xs">
                  Filter value
                  <Input
                    aria-label="Filter value"
                    className="w-40"
                    value={columnFilter.value}
                    onChange={(e) => {
                      setColumnFilter({
                        ...columnFilter,
                        value: e.target.value,
                      });
                      setPage(1);
                    }}
                  />
                </label>
              </>
            )}
            {(search || columnFilter.columnId) && (
              <button
                type="button"
                className="min-h-10 px-2 text-sm underline"
                onClick={() => {
                  setSearch("");
                  setColumnFilter({
                    columnId: "",
                    operator: "contains",
                    value: "",
                  });
                  setPage(1);
                }}
              >
                Clear table filters
              </button>
            )}
          </>
        }
        selectedCount={selected.size}
        bulkActions={bulkActions?.(selectedRows, clearSelection)}
        onExport={() => exportRows(preparedRows)}
        exportDisabled={preparedRows.length === 0}
        actions={
          <>
            {actions}
            <div
              className="flex rounded-md border border-border bg-background p-0.5"
              aria-label="Table density"
            >
              {(["compact", "comfortable"] as const).map((option) => (
                <button
                  key={option}
                  type="button"
                  aria-pressed={density === option}
                  onClick={() => setDensity(option)}
                  className={cn(
                    "min-h-9 rounded-sm px-2 text-xs font-medium text-muted-foreground transition-colors",
                    density === option &&
                      "bg-secondary text-secondary-foreground",
                  )}
                >
                  {option === "compact" ? "Compact" : "Comfortable"}
                </button>
              ))}
            </div>
            <details className="relative">
              <summary className="flex min-h-10 cursor-pointer list-none items-center gap-2 rounded-md border border-border bg-background px-3 text-sm font-medium hover:bg-accent">
                <Columns3 aria-hidden="true" className="size-4" />
                Columns
              </summary>
              <div className="absolute right-0 z-30 mt-2 w-56 rounded-lg border border-border bg-popover p-2 text-popover-foreground shadow-xl">
                <p className="section-label px-2 py-1">Visible columns</p>
                {columns
                  .filter((column) => column.hideable !== false)
                  .map((column) => (
                    <label
                      key={column.id}
                      className="flex min-h-10 items-center gap-2 rounded-md px-2 text-sm hover:bg-accent"
                    >
                      <input
                        type="checkbox"
                        checked={isVisible(column)}
                        disabled={
                          isVisible(column) && shownColumns.length === 1
                        }
                        onChange={() =>
                          setColumnVisibility((current) => ({
                            ...current,
                            [column.id]: !isVisible(column),
                          }))
                        }
                        className="size-4 accent-primary"
                      />
                      {column.header}
                    </label>
                  ))}
              </div>
            </details>
          </>
        }
      />

      {loading ? (
        <div className="data-surface p-4">
          <SkeletonBlock lines={6} label={`Loading ${label}`} />
        </div>
      ) : error ? (
        <ErrorState message={error} onRetry={onRetry} />
      ) : preparedRows.length === 0 ? (
        <EmptyState
          title={emptyTitle}
          description={emptyDescription}
          icon={<Rows3 />}
        />
      ) : (
        <>
          <TableScrollArea
            label={`${label}, scrollable horizontally`}
            className="max-h-[calc(100dvh-16rem)]"
          >
            <Table>
              <TableHeader>
                <TableRow>
                  {selectable ? (
                    <TableHead className="w-11">
                      <input
                        type="checkbox"
                        aria-label="Select visible rows"
                        checked={allPageSelected}
                        ref={(node) => {
                          if (node) node.indeterminate = somePageSelected;
                        }}
                        onChange={() =>
                          setSelected((current) => {
                            const next = new Set(current);
                            pageIds.forEach((id) =>
                              allPageSelected ? next.delete(id) : next.add(id),
                            );
                            return next;
                          })
                        }
                        className="size-4 accent-primary"
                      />
                    </TableHead>
                  ) : null}
                  {shownColumns.map((column) => (
                    <TableHead
                      key={column.id}
                      aria-sort={
                        column.sortValue
                          ? sort?.columnId === column.id
                            ? sort.direction === "asc"
                              ? "ascending"
                              : "descending"
                            : "none"
                          : undefined
                      }
                      className={column.headerClassName}
                    >
                      {column.sortValue ? (
                        <button
                          type="button"
                          onClick={() => toggleSort(column)}
                          className="flex min-h-10 items-center gap-1 text-left hover:text-foreground"
                        >
                          {column.header}
                          {sort?.columnId === column.id ? (
                            sort.direction === "asc" ? (
                              <ArrowUp aria-hidden="true" className="size-3" />
                            ) : (
                              <ArrowDown
                                aria-hidden="true"
                                className="size-3"
                              />
                            )
                          ) : null}
                        </button>
                      ) : (
                        column.header
                      )}
                    </TableHead>
                  ))}
                </TableRow>
              </TableHeader>
              <TableBody>
                {pageRows.map((row) => {
                  const rowId = getRowId(row);
                  return (
                    <TableRow
                      key={rowId}
                      aria-selected={selected.has(rowId)}
                      tabIndex={onRowClick ? 0 : undefined}
                      onClick={(event) => {
                        const target = event.target as HTMLElement;
                        if (
                          target.closest(
                            "a,button,input,select,textarea,summary,[role='menuitem']",
                          )
                        ) {
                          return;
                        }
                        onRowClick?.(row);
                      }}
                      onKeyDown={(event) => {
                        if (
                          onRowClick &&
                          event.target === event.currentTarget &&
                          (event.key === "Enter" || event.key === " ")
                        ) {
                          event.preventDefault();
                          onRowClick(row);
                        }
                      }}
                      className={cn(
                        selected.has(rowId) && "bg-accent/40",
                        onRowClick && "cursor-pointer",
                      )}
                    >
                      {selectable ? (
                        <TableCell
                          onClick={(event) => event.stopPropagation()}
                          className="w-11"
                        >
                          <input
                            type="checkbox"
                            aria-label={`Select row ${rowId}`}
                            checked={selected.has(rowId)}
                            onChange={() =>
                              setSelected((current) => {
                                const next = new Set(current);
                                if (next.has(rowId)) next.delete(rowId);
                                else next.add(rowId);
                                return next;
                              })
                            }
                            className="size-4 accent-primary"
                          />
                        </TableCell>
                      ) : null}
                      {shownColumns.map((column) => (
                        <TableCell
                          key={column.id}
                          className={cn(
                            density === "comfortable" && "py-3.5",
                            typeof column.sortValue?.(row) === "number" &&
                              "text-right tabular-nums",
                            typeof column.cellClassName === "function"
                              ? column.cellClassName(row)
                              : column.cellClassName,
                          )}
                        >
                          {column.cell(row)}
                        </TableCell>
                      ))}
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </TableScrollArea>
          <TablePagination
            page={currentPage}
            totalItems={preparedRows.length}
            pageSize={pageSize}
            onPageChange={setPage}
            itemLabel={itemLabel}
          />
        </>
      )}
    </section>
  );
}
