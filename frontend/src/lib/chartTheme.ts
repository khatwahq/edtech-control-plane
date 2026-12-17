import { useEffect, useState } from "react";

/**
 * The v2 chart colours for the canvas charts (UI v2, step 4). A canvas cannot use a CSS class, so the values are read
 * from the tokens (styles/tokens.css, the --ui-* variables on :root and .dark) and read again when the shell switches
 * the theme (it toggles `dark` on <html>). Same series order as the platform's ChartsV2.tsx: primary, accent, good,
 * warn, bad, ink-soft. "" where there is no stylesheet (tests).
 */
const VARS = {
  primary: "--ui-brand-primary", accent: "--ui-brand-accent", good: "--ui-good", warn: "--ui-warn", bad: "--ui-bad",
  inkSoft: "--ui-ink-soft", inkMuted: "--ui-ink-muted", ink: "--ui-ink", line: "--ui-line", lineStrong: "--ui-line-strong",
  card: "--ui-surface-card",
} as const;

export type ChartColors = Record<keyof typeof VARS, string>;

/** Categorical series, in order (one colour per series, a provider or a status). */
export const SERIES = ["primary", "accent", "good", "warn", "bad", "inkSoft"] as const;

function read(): ChartColors {
  const css = typeof document === "undefined" ? undefined : getComputedStyle(document.documentElement);
  return Object.fromEntries(
    (Object.keys(VARS) as (keyof typeof VARS)[]).map((key) => [key, css?.getPropertyValue(VARS[key]).trim() ?? ""]),
  ) as ChartColors;
}

function same(a: ChartColors, b: ChartColors): boolean {
  return (Object.keys(a) as (keyof ChartColors)[]).every((key) => a[key] === b[key]);
}

/** The chart colours of the theme in force; the chart re-renders when the light or dark choice changes. */
export function useChartColors(): ChartColors {
  const [colors, setColors] = useState(read);
  useEffect(() => {
    if (typeof MutationObserver === "undefined") return;
    const update = () => setColors((before) => {
      const next = read();
      return same(before, next) ? before : next;
    });
    update();
    const observer = new MutationObserver(update);
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
    return () => observer.disconnect();
  }, []);
  return colors;
}

/** Chart.js options common to every chart: text, grid and tooltip in the theme's inks and surfaces. */
export function chartBase(c: ChartColors) {
  return {
    color: c.inkSoft,
    plugins: {
      tooltip: {
        backgroundColor: c.card, titleColor: c.inkMuted, bodyColor: c.ink, borderColor: c.lineStrong, borderWidth: 1,
        cornerRadius: 10, padding: 10,
      },
    },
  };
}

/** Axis styling for a cartesian chart: muted ticks, hairline grid on the value axis only. */
export function axisStyle(c: ChartColors, grid: boolean) {
  return { ticks: { color: c.inkMuted }, grid: { color: c.line, display: grid }, border: { display: false } };
}
