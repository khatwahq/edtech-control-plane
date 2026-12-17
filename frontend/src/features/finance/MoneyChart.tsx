import { BarElement, CategoryScale, Chart as ChartJS, Legend, LinearScale, Tooltip, type TooltipItem } from "chart.js";
import { Bar } from "react-chartjs-2";

import { axisStyle, chartBase, SERIES, useChartColors } from "@/lib/chartTheme";
import { withOpacity } from "@/lib/themeColor";

import { formatAxis, formatMinor } from "./format";

ChartJS.register(CategoryScale, LinearScale, BarElement, Tooltip, Legend);

export interface MoneySeries {
  label: string;
  /** Whole minor units of the chart's one currency per label; null: nothing that month. */
  values: (number | null)[];
}

/**
 * Money over the months, in ONE currency, drawn in the page (design/finance.md §6.4: nothing leaves it), in the CRM's
 * chart card (components/crm/BarChartCard.tsx): a bar per month, stacked by series (a provider). The values stay whole
 * minor units; the tooltip prints them through format.ts, the axis without an all-zero fraction (`formatAxis`), and
 * the axis ticks are whole numbers. The canvas is hidden from screen readers and described by a visually hidden list
 * of the same amounts.
 */
export default function MoneyChart({ title, currency, labels, series }: {
  title: string; currency: string; labels: string[]; series: MoneySeries[];
}) {
  const hasCanvas = typeof CanvasRenderingContext2D !== "undefined";
  const stacked = series.length > 1;
  const colors = useChartColors();
  const base = chartBase(colors);
  const data = {
    labels,
    datasets: series.map((one, index) => {
      const colour = colors[SERIES[index % SERIES.length]!];
      return { label: one.label, data: one.values, backgroundColor: withOpacity(colour, 0.8), borderColor: colour, borderWidth: 1 };
    }),
  };
  const options = {
    responsive: true,
    maintainAspectRatio: false,
    color: base.color,
    plugins: {
      legend: { display: stacked, position: "bottom" as const },
      tooltip: { ...base.plugins.tooltip, callbacks: { label: (item: TooltipItem<"bar">) => `${item.dataset.label}: ${formatMinor(item.raw as number, currency)}` } },
    },
    scales: {
      x: { stacked, ...axisStyle(colors, false) },
      y: { stacked, beginAtZero: true, ...axisStyle(colors, true), ticks: { color: colors.inkMuted, precision: 0, callback: (value: string | number) => formatAxis(Number(value), currency) } },
    },
  };
  return (
    <div className="min-w-0 rounded-2xl border border-ui-line bg-ui-card p-5">
      <h3 className="text-[15px] font-semibold mb-4 text-ui-ink">{title}</h3>
      <figure aria-label={title}>
        {hasCanvas && <div className="h-64"><Bar data={data} options={options} aria-hidden="true" /></div>}
        <ul className={hasCanvas ? "sr-only" : undefined}>
          {labels.map((label, index) => (
            <li key={label}>
              <span>{label}</span>{" "}
              <span>{series.map((one) => `${stacked ? `${one.label} ` : ""}${one.values[index] === null ? "nothing" : formatMinor(one.values[index], currency)}`).join("; ")}</span>
            </li>
          ))}
        </ul>
      </figure>
    </div>
  );
}
