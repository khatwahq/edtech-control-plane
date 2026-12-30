import { useCallback } from "react";

import { useT } from "@/i18n";
import { BOARD_AR } from "@/i18n/designBoards";

/**
 * The text of a design board: the board's own English is the key, and Arabic comes from the approved export (BOARD_AR).
 * Product words and numbers have no entry and stay as written.
 */
export function useBoardText() {
  const { language } = useT();
  return useCallback((en: string) => (language === "ar" ? BOARD_AR[en] ?? en : en.replace(/ · (control|state|rule|section|report)$/, "")), [language]);
}

/** Board text with its {values} filled in. */
export type FilledText = (en: string, values?: Record<string, string | number>) => string;

/** As `useBoardText`, for a sentence that names something. In Arabic each value keeps its own direction (a name, a time). */
export function useFilledBoardText(): FilledText {
  const { language } = useT();
  const tx = useBoardText();
  return (en, values) => tx(en).replace(/\{(\w+)\}/g, (whole, key: string) =>
    values && key in values ? (language === "ar" ? `\u2068${values[key]}\u2069` : String(values[key])) : whole);
}
