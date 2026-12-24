import { useCallback } from "react";

import { useT } from "@/i18n";
import { BOARD_AR } from "@/i18n/designBoards";

/**
 * The text of a design board: the board's own English is the key, and Arabic comes from the approved export (BOARD_AR).
 * Product words and numbers have no entry and stay as written.
 */
export function useBoardText() {
  const { language } = useT();
  return useCallback((en: string) => (language === "ar" ? BOARD_AR[en] ?? en : en.replace(/ · (control|state|rule|section)$/, "")), [language]);
}
