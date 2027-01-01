import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

/** The server's sentences that carry a value (backend brand_form.py): the pattern, and the same sentence with the value named. */
const WITH_VALUES: [RegExp, string][] = [
  [/^Too long: at most (?<n>\d+) characters\.$/, "Too long: at most {n} characters."],
  [/^Use a colour like (?<colour>#\w+) \(a # and 3 or 6 letters or digits\)\.$/, "Use a colour like {colour} (a # and 3 or 6 letters or digits)."],
  [/^This file cannot be used \(.*\)\. Upload another\.$/, "This file cannot be used. Upload another."],
  [/^(?<what>.+) is too faint to read: (?<ratio>[\d.]+) to 1, it needs (?<need>[\d.]+) to 1\. Pick a different colour\.$/, "{what} is too faint to read: {ratio} to 1, it needs {need} to 1. Pick a different colour."],
  [/^The platform's folder for this client has no file (?<file>\S+)\. Ask the owner\.$/, "The platform's folder for this client has no file {file}. Ask the owner."],
];

/** What the server found wrong with a field, in the panel's language. A sentence it does not know stays as the server wrote it. */
export function useBrandProblem(): (sentence: string) => string {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  return (sentence) => {
    for (const [pattern, words] of WITH_VALUES) {
      const found = pattern.exec(sentence);
      if (!found) continue;
      const { what = "", ...values } = found.groups ?? {};
      return fill(words, { ...values, what: tx(what) });
    }
    return tx(sentence);
  };
}

const REFUSED: Record<string, string> = {
  stale_version: "Someone else changed this meanwhile. Their changes are on the page now, and what you typed is still here. Check it and try again.",
  brand_has_problems: "Some fields need a look before this step can be finished. They are marked below.",
  asset_type: "Use a PNG, JPG, WebP, ICO or SVG file.", asset_empty: "This file is empty.", asset_too_big: "This file is too big. Logos and icons must be small.",
};

/** Why a save, a finish or an upload was refused, as one sentence of the panel's language. */
export function brandRefusal(error: unknown, tx: (en: string) => string, language: string): string {
  const { code = "" } = error as Partial<ApiError>;
  const known = Object.hasOwn(REFUSED, code) ? REFUSED[code] : undefined;
  if (known) return tx(known);
  const said = describeApiError(error);
  return language === "ar" && tx(said) === said ? tx("That did not work. Try again.") : tx(said);
}
