import { useLayoutEffect } from "react";
import { useLocation, useSearchParams, type Location } from "react-router";

/**
 * The query the router holds now, which a render snapshot can lag behind. React Router renders a navigation in a
 * transition, so the next filter change can run in a handler from an older render, or from a render between two
 * writes; building on that render's query would undo the writes it has not seen yet (choose a role, clear the search,
 * then pick a status: the search came back). Every write therefore starts from the last rendered query plus the writes
 * sent since, which no render has shown yet. A navigation from elsewhere (a link, Back) drops those writes. Every hook
 * that writes list filters to the URL goes through `useQueryWriter`, so each one sees the others' writes.
 */
let rendered: Location | null = null;
let renderedQuery = "";
let unrendered: string[] = [];

/**
 * Forget every rendered and unrendered query. For tests only (src/test/setup.ts runs it after each test): the state above
 * belongs to the module, so without it a test could start with writes an earlier test sent and never rendered. Nothing
 * in the app calls it; there is one router per page load.
 */
export function resetQueryWriter() {
  rendered = null;
  renderedQuery = "";
  unrendered = [];
}

function noteRender(location: Location) {
  if (location === rendered) return; // every filter hook on the page reports the same location
  rendered = location;
  renderedQuery = new URLSearchParams(location.search).toString();
  const shown = unrendered.indexOf(renderedQuery);
  unrendered = shown === -1 ? [] : unrendered.slice(shown + 1);
}

/** Change the current query in place (replacing the history entry), on top of every write sent before it. */
export function useQueryWriter() {
  const location = useLocation();
  const [params, setParams] = useSearchParams();
  useLayoutEffect(() => noteRender(location), [location]);

  function write(change: (query: URLSearchParams) => void) {
    const current = new URLSearchParams(unrendered.at(-1) ?? (rendered ? renderedQuery : params.toString()));
    change(current);
    unrendered.push(current.toString());
    setParams(current, { replace: true });
  }

  return { location, params, write };
}

// Collect the writes one event makes on this location, then navigate once.
const pending = new WeakMap<Location, Map<string, string | null>>();

export function useUrlFilter(name: string, defaultValue: string): [string, (value: string) => void] {
  const { location, params, write } = useQueryWriter();

  function setValue(value: string) {
    let changes = pending.get(location);
    if (!changes) {
      changes = new Map();
      pending.set(location, changes);
      const batch = changes;
      queueMicrotask(() => {
        pending.delete(location);
        write((query) => {
          for (const [key, next] of batch) {
            if (next === null) query.delete(key);
            else query.set(key, next);
          }
        });
      });
    }
    changes.set(name, value === defaultValue ? null : value);
  }

  return [params.get(name) ?? defaultValue, setValue];
}
