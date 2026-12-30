import { useCallback, useEffect, useLayoutEffect, useMemo, useState, type ReactNode } from "react";

import { useUpdatePreferencesMutation } from "@/features/account/preferencesApi";

import { NONE, PreferencesContext, type Context, type Preferences } from "./context";
import { browserLanguage, directionOf, translate, translateCount, type Language, type Theme } from "./core";

function systemTheme(): Theme {
  return typeof window !== "undefined" && window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

/**
 * The language and the theme of the screen. Both are the user's own setting on the server (`/api/me/`), and nothing is
 * kept in the browser: until a user is signed in (the sign-in pages) the browser's language and the system's theme apply.
 * Sets `lang`, `dir` and the `dark` class on <html>, so the whole page mirrors and re-colours at once.
 */
export function PreferencesProvider({ children }: { children: ReactNode }) {
  const [preferences, setPreferences] = useState<Preferences>(NONE);
  const [systemIsDark, setSystemIsDark] = useState(() => systemTheme() === "dark");
  const [save] = useUpdatePreferencesMutation();

  useEffect(() => {
    const query = window.matchMedia?.("(prefers-color-scheme: dark)");
    if (!query) return;
    const onChange = (event: MediaQueryListEvent) => setSystemIsDark(event.matches);
    query.addEventListener("change", onChange);
    return () => query.removeEventListener("change", onChange);
  }, []);

  const language = preferences.language ?? browserLanguage();
  const theme: Theme = preferences.theme ?? (systemIsDark ? "dark" : "light");

  // before the pages' own effects, so one that measures or scrolls finds the page in its final direction
  useLayoutEffect(() => {
    const root = document.documentElement;
    root.lang = language;
    root.dir = directionOf(language);
    root.classList.toggle("dark", theme === "dark");
  }, [language, theme]);

  const setLanguage = useCallback((next: Language | null) => {
    setPreferences((current) => ({ ...current, language: next }));
    void save({ language: next });
  }, [save]);
  const setTheme = useCallback((next: Theme | null) => {
    setPreferences((current) => ({ ...current, theme: next }));
    void save({ theme: next });
  }, [save]);

  const value = useMemo<Context>(() => ({
    language,
    dir: directionOf(language),
    theme,
    preferences,
    t: (key, params) => translate(language, key, params),
    tc: (base, count, params) => translateCount(language, base, count, params),
    setLanguage,
    setTheme,
    adopt: setPreferences,
  }), [language, theme, preferences, setLanguage, setTheme]);

  return <PreferencesContext.Provider value={value}>{children}</PreferencesContext.Provider>;
}
