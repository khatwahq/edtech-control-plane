import { Button } from "./button";

/** Previous / next for a page-numbered list; the server says whether there is one (`previous`, `next`). */
export function Pager({ page, count, hasPrevious, hasNext, onPage, label }: {
  page: number;
  count: number;
  hasPrevious: boolean;
  hasNext: boolean;
  onPage: (page: number) => void;
  label: string;
}) {
  if (!hasPrevious && !hasNext) return <p className="text-caption text-ink-muted">{count} {count === 1 ? "result" : "results"}</p>;
  return (
    <nav aria-label={label} className="flex items-center justify-between gap-3">
      <p className="text-caption text-ink-muted">Page {page} · {count} {count === 1 ? "result" : "results"}</p>
      <div className="flex gap-2">
        <Button variant="secondary" size="sm" disabled={!hasPrevious} onClick={() => onPage(page - 1)}>Previous page</Button>
        <Button variant="secondary" size="sm" disabled={!hasNext} onClick={() => onPage(page + 1)}>Next page</Button>
      </div>
    </nav>
  );
}
