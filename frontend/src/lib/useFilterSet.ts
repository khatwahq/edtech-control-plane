import { useSearchParams } from "react-router";

/**
 * A page's list filters, kept in the URL (so a filtered view can be reloaded or shared) and applied together: the
 * form edits a draft and `apply` writes it, going back to the first page. `page` is the server's page number.
 * Only list filters go here, never personal data (a contact's name, email or phone): the URL is in the browser's
 * history and in server logs.
 */
export function useFilterSet<N extends string>(names: readonly N[]) {
  const [params, setParams] = useSearchParams();
  const values = Object.fromEntries(names.map((name) => [name, params.get(name) ?? ""])) as Record<N, string>;
  const page = Math.max(1, Number.parseInt(params.get("page") ?? "1", 10) || 1);

  function apply(next: Partial<Record<N, string>>) {
    setParams((current) => {
      for (const name of names) {
        const value = (next[name] ?? "").trim();
        if (value) current.set(name, value);
        else current.delete(name);
      }
      current.delete("page");
      return current;
    }, { replace: true });
  }

  function setPage(next: number) {
    setParams((current) => {
      if (next > 1) current.set("page", String(next));
      else current.delete("page");
      return current;
    }, { replace: true });
  }

  return { values, page, apply, setPage };
}
