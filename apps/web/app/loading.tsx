import { Skeleton } from "@/components/ui/skeleton";

export default function Loading() {
  return (
    <div className="workspace" role="status" aria-label="Loading workspace">
      <div className="flex min-h-16 items-center justify-between gap-4 border-b border-border/80 pb-4">
        <div className="space-y-2">
          <Skeleton className="h-7 w-56" />
          <Skeleton className="h-4 w-96 max-w-[70vw]" />
        </div>
        <Skeleton className="h-11 w-32" />
      </div>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {Array.from({ length: 4 }, (_, index) => (
          <Skeleton key={index} className="h-24" />
        ))}
      </div>
      <Skeleton className="h-14" />
      <Skeleton className="h-80" />
      <span className="sr-only">Loading workspace</span>
    </div>
  );
}
