/**
 * A colour token's value at runtime, for the charts: they draw on a canvas, which cannot use a CSS class. The value
 * comes from the theme in index.css (the only place a colour is written); "" where there is no stylesheet (tests).
 */
export function themeColor(name: string): string {
  if (typeof document === "undefined") return "";
  return getComputedStyle(document.documentElement).getPropertyValue(`--color-${name}`).trim();
}

/** The colour at an opacity, for chart fills (#rrggbb in, #rrggbbaa out; anything else is returned as it is). */
export function withOpacity(colour: string, opacity: number): string {
  return /^#[\da-f]{6}$/i.test(colour) ? colour + Math.round(opacity * 255).toString(16).padStart(2, "0") : colour;
}
