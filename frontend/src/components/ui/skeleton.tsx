/** The one loading placeholder for lists and tables: grey bars in the page's shape, announced once to screen readers. */
export function TableSkeleton({ label, rows = 5 }: { label: string; rows?: number }) {
  return (
    <div role="status" aria-label={label} className="space-y-px overflow-hidden rounded-card border border-border bg-surface">
      {Array.from({ length: rows }, (_, row) => (
        <div key={row} className="flex gap-4 px-4 py-4">
          <div className="h-3 w-1/4 animate-pulse rounded-control bg-surface-soft" />
          <div className="h-3 w-1/3 animate-pulse rounded-control bg-surface-soft" />
          <div className="h-3 flex-1 animate-pulse rounded-control bg-surface-soft" />
        </div>
      ))}
    </div>
  );
}
