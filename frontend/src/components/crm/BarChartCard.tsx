import { BarElement, CategoryScale, Chart as ChartJS, Legend, LinearScale, Title, Tooltip } from "chart.js";
import { Bar } from "react-chartjs-2";

import { themeColor, withOpacity } from "@/lib/themeColor";

ChartJS.register(CategoryScale, LinearScale, BarElement, Title, Tooltip, Legend);

/** The CRM's chartOptions (components/reports/ChartRenderer.tsx). */
const chartOptions = {
  responsive: true,
  maintainAspectRatio: false,
  plugins: { legend: { position: "right" as const } },
  scales: { x: { stacked: true }, y: { stacked: true } },
};

/**
 * The CRM's bar chart card (components/reports/charts/BarChartV1.tsx), for a count per category. The canvas is
 * hidden from screen readers and described by a visually hidden list of the same numbers.
 */
export default function BarChartCard({ title, series }: { title: string; series: [string, number | undefined][] }) {
  const hasCanvas = typeof CanvasRenderingContext2D !== "undefined";
  const chartData = {
    labels: series.map(([label]) => label),
    datasets: [{
      label: title,
      data: series.map(([, value]) => value ?? 0),
      // The CRM's fill and edge (0.8 and full opacity of one colour), in the theme's first chart colour.
      backgroundColor: withOpacity(themeColor("chart-1"), 0.8),
      borderColor: themeColor("chart-1"),
      borderWidth: 1,
    }],
  };
  return (
    <div className="bg-white p-6 rounded-xl shadow-md">
      <h3 className="text-xl font-semibold mb-4 text-gray-800">{title}</h3>
      {series.some(([, value]) => value === undefined) ? (
        <div role="status" className="flex items-center justify-center h-64">Loading chart data...</div>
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
