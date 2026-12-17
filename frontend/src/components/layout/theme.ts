import { createContext, useContext } from "react";

/** The panel's light or dark choice for this visit (AppShell holds it; the header's switch changes it). */
export interface Theme {
  dark: boolean;
  toggle: () => void;
}

export const ThemeContext = createContext<Theme>({ dark: false, toggle: () => {} });

export function useTheme(): Theme {
  return useContext(ThemeContext);
}

/** What the browser or the system asks for; the starting point of every visit (browser storage is not used). */
export function systemPrefersDark(): boolean {
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ?? false;
}
