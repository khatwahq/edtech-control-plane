import { BarElement, CategoryScale, Chart as ChartJS, Legend, LinearScale, Title, Tooltip } from "chart.js";
import { Bar } from "react-chartjs-2";

import { axisStyle, chartBase, useChartColors } from "@/lib/chartTheme";
import { withOpacity } from "@/lib/themeColor";

ChartJS.register(CategoryScale, LinearScale, BarElement, Title, Tooltip, Legend);

/**
 * The CRM's bar chart card (components/reports/charts/BarChartV1.tsx), for a count per category. The canvas is
 * hidden from screen readers and described by a visually hidden list of the same numbers.
 */
export default function BarChartCard({ title, series }: { title: string; series: [string, number | undefined][] }) {
  const hasCanvas = typeof CanvasRenderingContext2D !== "undefined";
  const colors = useChartColors();
  const base = chartBase(colors);
  // The CRM's chartOptions (components/reports/ChartRenderer.tsx), in the v2 chart colours.
  const chartOptions = {
    responsive: true,
    maintainAspectRatio: false,
    color: base.color,
    plugins: { legend: { position: "right" as const }, tooltip: base.plugins.tooltip },
    scales: { x: { stacked: true, ...axisStyle(colors, false) }, y: { stacked: true, ...axisStyle(colors, true) } },
  };
  const chartData = {
    labels: series.map(([label]) => label),
    datasets: [{
      label: title,
      data: series.map(([, value]) => value ?? 0),
      // The CRM's fill and edge (0.8 and full opacity of one colour), in the v2 primary.
      backgroundColor: withOpacity(colors.primary, 0.8),
      borderColor: colors.primary,
      borderWidth: 1,
    }],
  };
  return (
    <div className="rounded-2xl border border-ui-line bg-ui-card p-5">
      <h3 className="text-[15px] font-semibold mb-4 text-ui-ink">{title}</h3>
      {series.some(([, value]) => value === undefined) ? (
        <div role="status" className="flex items-center justify-center h-64 text-sm text-ui-ink-muted">Loading chart data...</div>
      ) : (
        <figure aria-label={title}>
          {hasCanvas && <div className="h-64"><Bar data={chartData} options={chartOptions} aria-hidden="true" /></div>}
          <ul className={hasCanvas ? "sr-only" : undefined}>
            {series.map(([label, value]) => <li key={label}><span>{label}</span>{" "}<span>{value}</span></li>)}
          </ul>
        </figure>
      )}
    </div>
  );
}
