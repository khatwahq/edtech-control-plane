import { Chart as ChartJS, DoughnutController, ArcElement, Tooltip, Legend, type TooltipItem } from "chart.js";
import { Doughnut } from "react-chartjs-2";
import { themeColor } from "@/lib/themeColor";

import CustomLegend from "./CustomLegend";

ChartJS.register(DoughnutController, ArcElement, Tooltip, Legend);

/** Series colours from the theme: the Khatwa primary first, its light accent second, then the theme's other chart colours. */
const palette = ["chart-1", "chart-2", "chart-3", "chart-4", "chart-5"] as const;

interface DoughnutChartProps {
  title: string;
  legendTitle: string;
  noun: string;
  datasetLabel: string;
  values: [string, number | undefined][];
}

export default function DoughnutChartCard({ title, legendTitle, noun, datasetLabel, values }: DoughnutChartProps) {
  const colors = values.map((_, index) => themeColor(palette[index % palette.length] ?? palette[0]));
  const stagesData = values.filter((entry): entry is [string, number] => entry[1] !== undefined);

  // The CRM's StagesReport: one ring, one dataset.
  const chartData = {
    labels: values.map(([label]) => label),
    datasets: [
      {
        label: datasetLabel,
        data: values.map(([, value]) => value),
        backgroundColor: colors,
        borderColor: Array(values.length).fill(themeColor("white")) as string[],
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
        callbacks: {
          label: (context: TooltipItem<"doughnut">) => `${context.label || ""}: ${context.parsed || 0} ${noun}`,
        },
      },
    },
    layout: { padding: { top: 10, bottom: 10, left: 10, right: 10 } },
  };
  return (
    <div className="border border-border p-5 rounded-lg w-full shadow-md">
      <h2 className="text-2xl mb-3 font-medium capitalize">{title}</h2>
      {stagesData.length !== values.length ? (
        <div role="status" className="flex items-center justify-center h-[300px]"><p>Loading chart data...</p></div>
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
        <div className="flex items-center justify-center h-[300px]"><p>No data available</p></div>
      )}
    </div>
  );
}
