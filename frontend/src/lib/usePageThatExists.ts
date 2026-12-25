import { useEffect } from "react";

/**
 * A list's page can stop existing: its last row was archived or put away, or the link is old. The server answers 404 for
 * it; the list then goes back to the first page instead of an error that no retry can clear.
 */
export function usePageThatExists(error: unknown, page: number, setPage: (page: number) => void): boolean {
  const gone = page > 1 && (error as { status?: number } | undefined)?.status === 404;
  useEffect(() => {
    if (gone) setPage(1);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- setPage is a new function on every render
  }, [gone]);
  return gone;
}
