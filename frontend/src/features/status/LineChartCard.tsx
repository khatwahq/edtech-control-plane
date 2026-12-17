import {
  CategoryScale, Chart as ChartJS, Filler, Legend, LinearScale, LineElement, PointElement, Tooltip,
} from "chart.js";
import type { LucideIcon } from "lucide-react";
import { Line } from "react-chartjs-2";

import { formatClock, formatExact, formatInstantDayShort } from "@/lib/datetime";
import { themeColor, withOpacity } from "@/lib/themeColor";

import type { ChartRange } from "./statusApi";

ChartJS.register(CategoryScale, LinearScale, PointElement, LineElement, Filler, Tooltip, Legend);

export interface Series {
  label: string;
  values: (number | null)[];
  /** A theme token (chart-1 … chart-5): the canvas cannot use a class. */
  colour: string;
}

/** The axis label, on Cairo's clock: "14:55" over 24 hours, "7 Dec" over 7 or 30 days. */
function tick(at: string, range: ChartRange): string {
  return range === "24h" ? formatClock(at) : formatInstantDayShort(at);
}

/**
 * One history chart of the status page: lines on a shared time axis, a legend of coloured squares as in the reference
 * layout, and a visually hidden summary (the last value of each line) for screen readers and tests.
 */
export default function LineChartCard({ title, icon: Icon, at, series, range, format }: {
  title: string;
  icon: LucideIcon;
  at: string[];
  series: Series[];
  range: ChartRange;
  format: (value: number) => string;
}) {
  const hasCanvas = typeof CanvasRenderingContext2D !== "undefined";
  const labels = at.map((value) => tick(value, range));
  const data = {
    labels,
    datasets: series.map((line) => ({
      label: line.label,
      data: line.values,
      borderColor: themeColor(line.colour),
      backgroundColor: withOpacity(themeColor(line.colour), 0.08),
      borderWidth: 1.6,
      pointRadius: 0,
      pointHoverRadius: 3,
      tension: 0.3,
      fill: series.length === 1,
      spanGaps: false,
    })),
  };
  const options = {
    responsive: true,
    maintainAspectRatio: false,
    animation: false as const,
    interaction: { mode: "index" as const, intersect: false },
    plugins: {
      legend: { display: false },
      tooltip: { callbacks: {
        // the hovered point's exact time ("7 Dec 2026, 14:55 Cairo time"), not the shortened axis label
        title: (items: { dataIndex: number }[]) => (items[0] ? `${formatExact(at[items[0].dataIndex])} Cairo time` : ""),
        label: (item: { dataset: { label?: string }; parsed: { y: number | null } }) =>
        `${item.dataset.label ?? ""}: ${item.parsed.y === null ? "—" : format(item.parsed.y)}` } },
    },
    scales: {
      x: { grid: { display: false }, ticks: { maxTicksLimit: 7, maxRotation: 0, autoSkip: true } },
      y: { beginAtZero: true, ticks: { maxTicksLimit: 5, callback: (value: number | string) => format(Number(value)) } },
    },
  };
  const last = (values: (number | null)[]) => [...values].reverse().find((value) => value !== null) ?? null;
  return (
    <figure aria-label={title} className="rounded-2xl border border-ui-line bg-ui-card p-5 shadow-sm">
      <figcaption className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <span className="flex items-center gap-2 text-base font-semibold text-ui-ink">
          <span className="rounded-lg bg-brand-soft p-1.5 text-primary"><Icon aria-hidden="true" className="h-4 w-4" /></span>
          {title}
        </span>
        <span className="flex flex-wrap items-center gap-3 text-xs text-ui-ink-soft" aria-hidden="true">
          {series.map((line) => (
            <span key={line.label} className="flex items-center gap-1.5">
              <ChartSwatch colour={line.colour} />
              {line.label}
            </span>
          ))}
        </span>
      </figcaption>
      {at.length === 0 ? (
        <p className="flex h-56 items-center justify-center text-sm text-ui-ink-muted">No data in this period.</p>
      ) : (
        <>
          {hasCanvas && <div className="h-56"><Line data={data} options={options} aria-hidden="true" /></div>}
          <p className="sr-only">From {formatExact(at[0])} to {formatExact(at[at.length - 1])}, Cairo time.</p>
          <ul className={hasCanvas ? "sr-only" : "text-sm text-ui-ink-soft"}>
            {series.map((line) => {
              const value = last(line.values);
              return <li key={line.label}>{line.label}: {value === null ? "—" : format(value)} (latest of {at.length} points)</li>;
            })}
          </ul>
        </>
      )}
    </figure>
  );
}

/** The legend's square in a chart colour token (a class per token: Tailwind needs to see each class whole). */
const SWATCH: Record<string, string> = {
  "chart-1": "bg-chart-1",
  "chart-2": "bg-chart-2",
  "chart-3": "bg-chart-3",
  "chart-4": "bg-chart-4",
  "chart-5": "bg-chart-5",
};

function ChartSwatch({ colour }: { colour: string }) {
  return <span className={`h-2.5 w-2.5 rounded-sm ${SWATCH[colour] ?? "bg-gray-400"}`} />;
}
