import type { ReactNode } from "react";

import { Download, Search } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

export function TableToolbar({
  search,
  onSearchChange,
  searchPlaceholder = "Search",
  filters,
  actions,
  selectedCount = 0,
  bulkActions,
  onExport,
  exportDisabled = false,
  className,
}: {
  search?: string;
  onSearchChange?: (value: string) => void;
  searchPlaceholder?: string;
  filters?: ReactNode;
  actions?: ReactNode;
  selectedCount?: number;
  bulkActions?: ReactNode;
  onExport?: () => void;
  exportDisabled?: boolean;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "sticky top-16 z-20 flex min-h-14 flex-wrap items-center gap-2 border border-border/90 bg-elevated/95 p-2 backdrop-blur lg:top-0",
        className,
      )}
    >
      {selectedCount > 0 ? (
        <>
          <span className="px-2 text-sm font-semibold">
            {selectedCount} selected
          </span>
          {bulkActions}
        </>
      ) : (
        <>
          {onSearchChange ? (
            <label className="relative min-w-48 flex-1 sm:max-w-xs">
              <span className="sr-only">{searchPlaceholder}</span>
              <Search
                aria-hidden="true"
                className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground"
              />
              <Input
                value={search ?? ""}
                onChange={(event) => onSearchChange(event.target.value)}
                placeholder={searchPlaceholder}
                className="pl-9"
              />
            </label>
          ) : null}
          {filters}
        </>
      )}
      <div className="ml-auto flex flex-wrap items-center gap-2">
        {actions}
        {onExport ? (
          <Button
            variant="outline"
            onClick={onExport}
            disabled={exportDisabled}
          >
            <Download aria-hidden="true" />
            Export CSV
          </Button>
        ) : null}
      </div>
    </div>
  );
}
