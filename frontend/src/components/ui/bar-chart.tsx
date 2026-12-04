/**
 * A horizontal bar chart in plain SVG: bar lengths are SVG geometry attributes (`width`), never a style attribute, so it
 * needs nothing from the CSP. Each bar carries its label and number as text, so colour is never the only carrier.
 */
export interface Bar {
  label: string;
  value: number;
  tone?: "primary" | "success" | "warning" | "error" | "info" | "muted";
}

const FILL = {
  primary: "fill-primary",
  success: "fill-success",
  warning: "fill-warning",
  error: "fill-error",
  info: "fill-info",
  muted: "fill-ink-muted",
};

export function BarChart({ bars, label }: { bars: Bar[]; label: string }) {
  const max = Math.max(1, ...bars.map((bar) => bar.value));
  return (
    <figure aria-label={label} className="space-y-2">
      {bars.map((bar) => (
        <div key={bar.label} className="grid grid-cols-[8.5rem_1fr_3rem] items-center gap-3 text-label">
          <span className="truncate text-ink-muted">{bar.label}</span>
          <svg aria-hidden="true" viewBox="0 0 100 8" preserveAspectRatio="none" className="h-2.5 w-full overflow-visible">
            <rect x="0" y="0" width="100" height="8" rx="4" className="fill-surface-soft" />
            {bar.value > 0 && <rect x="0" y="0" width={Math.max(2, (bar.value / max) * 100)} height="8" rx="4" className={FILL[bar.tone ?? "primary"]} />}
          </svg>
          <span className="text-end font-medium tabular-nums text-ink">{bar.value}</span>
        </div>
      ))}
    </figure>
  );
}
