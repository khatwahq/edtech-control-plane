import {
  CategoryScale, Chart as ChartJS, Filler, Legend, LinearScale, LineElement, PointElement, Tooltip,
} from "chart.js";
import { Line } from "react-chartjs-2";

import { useT } from "@/i18n";
import { formatClock, formatExactIn, formatInstantDayShortIn } from "@/lib/datetime";
import { themeColor, withOpacity } from "@/lib/themeColor";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import type { ChartRange } from "./statusApi";

ChartJS.register(CategoryScale, LinearScale, PointElement, LineElement, Filler, Tooltip, Legend);

export interface Series {
  label: string;
  values: (number | null)[];
  /** A theme token (chart-1, chart-5, neutral-dot): the canvas cannot use a class. */
  colour: string;
}

/** The axis label, on Cairo's clock: "14:55" over 24 hours, "7 Dec" over 7 or 30 days. */
function tick(at: string, range: ChartRange, language: "en" | "ar"): string {
  return range === "24h" ? formatClock(at) : formatInstantDayShortIn(at, language);
}

/**
 * One history chart of the status page: lines on a shared time axis, a legend of coloured squares, and a visually
 * hidden summary (the last value of each line) for screen readers and tests. In Arabic time runs right to left, as on the
 * reports: the newest point is on the left and the values are on the right.
 */
export default function LineChartCard({ title, at, series, range, format }: {
  title: string;
  at: string[];
  series: Series[];
  range: ChartRange;
  format: (value: number) => string;
}) {
  const { language } = useT();
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const hasCanvas = typeof CanvasRenderingContext2D !== "undefined";
  const labels = at.map((value) => tick(value, range, language));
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
  const text = { color: themeColor("t3"), font: { family: getComputedStyle(document.body).fontFamily, size: 11 } };
  const options = {
    responsive: true,
    maintainAspectRatio: false,
    animation: false as const,
    interaction: { mode: "index" as const, intersect: false },
    plugins: {
      legend: { display: false },
      tooltip: { rtl: language === "ar", titleFont: text.font, bodyFont: text.font, callbacks: {
        // the hovered point's exact time ("7 Dec 2026, 14:55 Cairo time"), not the shortened axis label
        title: (items: { dataIndex: number }[]) => (items[0] ? fill("{time} Cairo time", { time: formatExactIn(at[items[0].dataIndex], language) }) : ""),
        label: (item: { dataset: { label?: string }; parsed: { y: number | null } }) =>
        `${item.dataset.label ?? ""}: ${item.parsed.y === null ? "—" : format(item.parsed.y)}` } },
    },
    scales: {
      x: { reverse: language === "ar", grid: { display: false }, border: { color: themeColor("line") }, ticks: { ...text, maxTicksLimit: 7, maxRotation: 0, autoSkip: true } },
      y: { position: language === "ar" ? "right" as const : "left" as const, beginAtZero: true, grid: { color: themeColor("line") }, border: { display: false }, ticks: { ...text, maxTicksLimit: 5, callback: (value: number | string) => format(Number(value)) } },
    },
  };
  const last = (values: (number | null)[]) => [...values].reverse().find((value) => value !== null) ?? null;
  return (
    <figure aria-label={title} className="m-0 min-w-0 rounded-xl border border-line p-5">
      <figcaption className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <span className="text-[14px] font-semibold text-t1">{title}</span>
        <span className="flex flex-wrap items-center gap-3 text-[12px] text-t2" aria-hidden="true">
          {series.map((line) => (
            <span key={line.label} className="flex items-center gap-1.5">
              <ChartSwatch colour={line.colour} />
              {line.label}
            </span>
          ))}
        </span>
      </figcaption>
      {at.length === 0 ? (
        <p className="flex h-56 items-center justify-center text-[13px] text-t3">{tx("No data in this period.")}</p>
      ) : (
        <>
          {hasCanvas && <div dir="ltr" className="h-56"><Line data={data} options={options} aria-hidden="true" /></div>}
          <p className="sr-only">{fill("From {from} to {to}, Cairo time.", { from: formatExactIn(at[0], language), to: formatExactIn(at[at.length - 1], language) })}</p>
          <ul className={hasCanvas ? "sr-only" : "text-[13px] text-t2"}>
            {series.map((line) => {
              const value = last(line.values);
              return <li key={line.label}>{line.label}: <span dir="ltr">{value === null ? "—" : format(value)}</span> {fill("(latest of {count} points)", { count: at.length })}</li>;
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
  "chart-5": "bg-chart-5",
  "neutral-dot": "bg-neutral-dot",
};

function ChartSwatch({ colour }: { colour: string }) {
  return <span className={`h-2.5 w-2.5 rounded-sm ${SWATCH[colour] ?? "bg-neutral-dot"}`} />;
}
