import { useBoardText } from "@/pages/designV2/useBoardText";

import { Button } from "../ui/button";
import { Skeleton } from "../ui/skeleton";

interface PaginationProps {
  page: number;
  totalPages: number;
  setPage: (page: number) => void;
  hasPrevious: boolean;
  hasNext: boolean;
  busy: boolean;
}

function getPaginationItems(
  current: number,
  total: number,
): (number | "...")[] {
  const delta = 2;
  const range: (number | "...")[] = [];
  const rangeWithDots: (number | "...")[] = [];

  for (let i = 1; i <= total; i++) {
    if (
      i === 1 ||
      i === total ||
      (i >= current - delta && i <= current + delta)
    ) {
      range.push(i);
    }
  }

  let last: number | undefined;
  range.forEach((page) => {
    if (last && page !== last + 1) {
      rangeWithDots.push("...");
    }
    rangeWithDots.push(page);
    last = page as number;
  });

  return rangeWithDots;
}

export function NumberedPagination({ page, totalPages, setPage, hasPrevious, hasNext, busy }: PaginationProps) {
  const tx = useBoardText();
  return (
    <nav aria-label={tx("Pages")} className="flex items-center space-x-2">
      <Button
        variant="outline"
        size="sm"
        onClick={() => setPage(page - 1)}
        disabled={!hasPrevious || busy}
        className="h-8 w-8 p-0"
      >
        <span className="sr-only">{tx("Previous page")}</span>
        <svg
          className="h-4 w-4 rtl:rotate-180"
          fill="none"
          stroke="currentColor"
          viewBox="0 0 24 24"
        >
          <path
            strokeLinecap="round"
            strokeLinejoin="round"
            strokeWidth={2}
            d="M15 19l-7-7 7-7"
          />
        </svg>
      </Button>

      <div className="flex items-center gap-1">
        {busy ? (
          <div className="flex items-center space-x-2">
            <Skeleton className="h-8 w-8" />
            <Skeleton className="h-8 w-8" />
          </div>
        ) : (
          getPaginationItems(page, totalPages).map((item, index) =>
            item === "..." ? (
              <span key={index} className="px-2 text-gray-400">
                ...
              </span>
            ) : (
              <Button
                key={index}
                aria-current={page === item ? "page" : undefined}
                variant={page === item ? "default" : "outline"}
                size="sm"
                onClick={() => setPage(item)}
                className="h-8 w-8 p-0"
              >
                {item}
              </Button>
            ),
          )
        )}
      </div>

      <Button
        variant="outline"
        size="sm"
        onClick={() =>
          setPage(page + 1)
        }
        disabled={!hasNext || busy}
        className="h-8 w-8 p-0"
      >
        <span className="sr-only">{tx("Next page")}</span>
        <svg
          className="h-4 w-4 rtl:rotate-180"
          fill="none"
          stroke="currentColor"
          viewBox="0 0 24 24"
        >
          <path
            strokeLinecap="round"
            strokeLinejoin="round"
            strokeWidth={2}
            d="M9 5l7 7-7 7"
          />
        </svg>
      </Button>
    </nav>
  );
}
