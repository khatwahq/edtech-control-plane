import { Chart as ChartJS, DoughnutController, ArcElement, Tooltip, Legend, type TooltipItem } from "chart.js";
import { Doughnut } from "react-chartjs-2";
import { SERIES, useChartColors } from "@/lib/chartTheme";

import CustomLegend from "./CustomLegend";

ChartJS.register(DoughnutController, ArcElement, Tooltip, Legend);

interface DoughnutChartProps {
  title: string;
  legendTitle: string;
  noun: string;
  datasetLabel: string;
  values: [string, number | undefined][];
}

export default function DoughnutChartCard({ title, legendTitle, noun, datasetLabel, values }: DoughnutChartProps) {
  const theme = useChartColors();
  // The v2 chart palette (the platform's ChartsV2.tsx series order).
  const colors = values.map((_, index) => theme[SERIES[index % SERIES.length] ?? SERIES[0]]);
  const stagesData = values.filter((entry): entry is [string, number] => entry[1] !== undefined);

  // The CRM's StagesReport: one ring, one dataset.
  const chartData = {
    labels: values.map(([label]) => label),
    datasets: [
      {
        label: datasetLabel,
        data: values.map(([, value]) => value),
        backgroundColor: colors,
        borderColor: Array(values.length).fill(theme.card) as string[],
        borderWidth: 2,
      },
    ],
  };

  const options = {
    responsive: true,
    maintainAspectRatio: false,
    plugins: {
      legend: { display: false },
      tooltip: {
        enabled: true,
        backgroundColor: theme.card, titleColor: theme.inkMuted, bodyColor: theme.ink, borderColor: theme.lineStrong,
        borderWidth: 1, cornerRadius: 10, padding: 10,
        callbacks: {
          label: (context: TooltipItem<"doughnut">) => `${context.label || ""}: ${context.parsed || 0} ${noun}`,
        },
      },
    },
    layout: { padding: { top: 10, bottom: 10, left: 10, right: 10 } },
  };
  return (
    <div className="w-full rounded-2xl border border-ui-line bg-ui-card p-5">
      <h2 className="mb-3 text-[15px] font-semibold capitalize text-ui-ink">{title}</h2>
      {stagesData.length !== values.length ? (
        <div role="status" className="flex items-center justify-center h-[300px] text-sm text-ui-ink-muted"><p>Loading chart data...</p></div>
      ) : stagesData.length ? (
        <figure aria-label={title} className="flex flex-col xl:flex-row gap-4">
          {typeof CanvasRenderingContext2D !== "undefined" && (
            <div className="w-full lg:w-2/3">
              <div className="relative h-[300px] w-full">
                <Doughnut data={chartData} options={options} aria-hidden="true" />
              </div>
            </div>
          )}
          <CustomLegend stagesData={stagesData} colors={colors} title={legendTitle} noun={noun} />
        </figure>
      ) : (
        <div className="flex items-center justify-center h-[300px] text-sm text-ui-ink-muted"><p>No data available</p></div>
      )}
    </div>
  );
}
