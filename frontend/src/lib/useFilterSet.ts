import { useQueryWriter } from "./useUrlFilters";

/**
 * A page's list filters, kept in the URL (so a filtered view can be reloaded or shared) and applied together: the
 * form edits a draft and `apply` writes the names it is given (the others stay as the URL has them), going back to the
 * first page. `page` is the server's page number.
 * Only list filters go here, never personal data (a contact's name, email or phone): the URL is in the browser's
 * history and in server logs.
 */
export function useFilterSet<N extends string>(names: readonly N[]) {
  const { params, write } = useQueryWriter();
  const values = Object.fromEntries(names.map((name) => [name, params.get(name) ?? ""])) as Record<N, string>;
  const page = Math.max(1, Number.parseInt(params.get("page") ?? "1", 10) || 1);

  function apply(next: Partial<Record<N, string>>) {
    write((current) => {
      for (const name of names) {
        if (!(name in next)) continue; // only what changed: a render's other values may already be out of date
        const value = (next[name] ?? "").trim();
        if (value) current.set(name, value);
        else current.delete(name);
      }
      current.delete("page");
    });
  }

  function setPage(next: number) {
    write((current) => {
      if (next > 1) current.set("page", String(next));
      else current.delete("page");
    });
  }

  return { values, page, apply, setPage };
}
