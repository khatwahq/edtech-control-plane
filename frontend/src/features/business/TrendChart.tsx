import { BarElement, CategoryScale, Chart as ChartJS, LinearScale, Tooltip } from "chart.js";
import { Bar } from "react-chartjs-2";

import { themeColor, withOpacity } from "@/lib/themeColor";

ChartJS.register(CategoryScale, LinearScale, BarElement, Tooltip);

const options = {
  responsive: true,
  maintainAspectRatio: false,
  plugins: { legend: { display: false } },
  scales: { y: { beginAtZero: true } },
};

/**
 * One business number over time, in the CRM's chart card (components/crm/BarChartCard.tsx): a bar per day or month,
 * no bar where there is no number. The canvas is hidden from screen readers and described by a visually hidden list
 * of the same numbers ("no data" where there is none).
 */
export default function TrendChart({ title, points }: { title: string; points: [string, number | null][] }) {
  const hasCanvas = typeof CanvasRenderingContext2D !== "undefined";
  const data = {
    labels: points.map(([label]) => label),
    datasets: [{
      label: title,
      data: points.map(([, value]) => value),
      backgroundColor: withOpacity(themeColor("chart-1"), 0.8),
      borderColor: themeColor("chart-1"),
      borderWidth: 1,
    }],
  };
  const empty = points.every(([, value]) => value === null);
  return (
    <div className="bg-white p-6 rounded-xl shadow-md">
      <h3 className="text-xl font-semibold mb-4 text-gray-800">{title}</h3>
      {empty ? (
        <p className="flex items-center justify-center h-64 text-sm text-muted-foreground">No numbers in this period.</p>
      ) : (
        <figure aria-label={title}>
          {hasCanvas && <div className="h-64"><Bar data={data} options={options} aria-hidden="true" /></div>}
          <ul className={hasCanvas ? "sr-only" : undefined}>
            {points.map(([label, value]) => (
              <li key={label}><span>{label}</span>{" "}<span>{value === null ? "no data" : value.toLocaleString()}</span></li>
            ))}
          </ul>
        </figure>
      )}
    </div>
  );
}
