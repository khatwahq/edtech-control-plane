import { createContext, useContext } from "react";

import {
  translate, translateCount, type Language, type MessageKey, type Params, type PluralBase, type Theme,
} from "./core";

/** What the user chose; null = follow the browser (language) or the system (theme). Stored on the server, never in the browser. */
export interface Preferences {
  language: Language | null;
  theme: Theme | null;
}

export interface Context {
  /** The language in use: the user's choice, else the browser's. */
  language: Language;
  dir: "ltr" | "rtl";
  /** The theme in use: the user's choice, else the system's. */
  theme: Theme;
  preferences: Preferences;
  t: (key: MessageKey, params?: Params) => string;
  tc: (base: PluralBase, count: number, params?: Params) => string;
  /** Switch at once, then save for the user (null: follow the browser). */
  setLanguage: (language: Language | null) => void;
  setTheme: (theme: Theme | null) => void;
  /** The shell hands over what /api/me/ says; on sign-out it hands over nothing. */
  adopt: (preferences: Preferences) => void;
}

export const NONE: Preferences = { language: null, theme: null };

const fallback: Context = {
  language: "en",
  dir: "ltr",
  theme: "light",
  preferences: NONE,
  t: (key, params) => translate("en", key, params),
  tc: (base, count, params) => translateCount("en", base, count, params),
  setLanguage: () => undefined,
  setTheme: () => undefined,
  adopt: () => undefined,
};

export const PreferencesContext = createContext<Context>(fallback);

/** The language, the theme and their setters. Without a provider (a bare component test) it is English and light. */
export function usePreferences(): Context {
  return useContext(PreferencesContext);
}

/** `t("nav.clients")` in the language in use. */
export function useT() {
  const { t, tc, language, dir } = useContext(PreferencesContext);
  return { t, tc, language, dir };
}
