/** The fills of a report's chart, in the boards' order: blue, two lighter blues and grey. The last ones are for what the boards do not draw. */
export const FILL = {
  blue: "bg-primary",
  blue2: "bg-[color-mix(in_srgb,var(--color-primary)_60%,var(--color-surface))]",
  blue3: "bg-[color-mix(in_srgb,var(--color-primary)_30%,var(--color-surface))]",
  grey: "bg-[color-mix(in_srgb,var(--color-t3)_45%,var(--color-surface))]",
  ink: "bg-t1",
  pale: "bg-[color-mix(in_srgb,var(--color-t3)_22%,var(--color-surface))]",
  bad: "bg-bad-fill",
  ok: "bg-success",
  warn: "bg-warning",
} as const;
export type Fill = keyof typeof FILL;

/** The colours a line or a ring may have: the state colours stay for areas. */
export type LineFill = Exclude<Fill, "bad" | "ok" | "warn">;
export const INK: Record<LineFill, string> = {
  blue: "stroke-primary",
  blue2: "stroke-[color-mix(in_srgb,var(--color-primary)_60%,var(--color-surface))]",
  blue3: "stroke-[color-mix(in_srgb,var(--color-primary)_30%,var(--color-surface))]",
  grey: "stroke-[color-mix(in_srgb,var(--color-t3)_45%,var(--color-surface))]",
  ink: "stroke-t1",
  pale: "stroke-[color-mix(in_srgb,var(--color-t3)_22%,var(--color-surface))]",
};
