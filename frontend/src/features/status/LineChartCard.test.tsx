import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { PreferencesContext } from "@/i18n/context";

import LineChartCard from "./LineChartCard";

interface Options {
  plugins: { tooltip: { rtl: boolean; callbacks: { title: (items: { dataIndex: number }[]) => string } } };
  scales: { x: { reverse: boolean }; y: { position: string } };
}
const drawn = vi.hoisted(() => ({ props: null as unknown }));
vi.mock("react-chartjs-2", () => ({ Line: (props: unknown) => { drawn.props = props; return null; } }));

const AT = ["2026-12-07T09:00:00Z", "2026-12-07T10:00:00Z", "2026-12-07T11:00:00Z"];

function draw(language: "en" | "ar") {
  render(
    <PreferencesContext.Consumer>
      {(context) => (
        <PreferencesContext.Provider value={{ ...context, language, dir: language === "ar" ? "rtl" : "ltr" }}>
          <LineChartCard title="CPU" at={AT} series={[{ label: "CPU", values: [10, 20, 30], colour: "chart-1" }]} range="24h" format={(value) => `${value}%`} />
        </PreferencesContext.Provider>
      )}
    </PreferencesContext.Consumer>,
  );
  expect(screen.getByRole("figure", { name: "CPU" })).toBeInTheDocument();
  return drawn.props as { data: { labels: string[]; datasets: { data: number[] }[] }; options: Options };
}

describe("LineChartCard", () => {
  // the test browser has no canvas; the chart itself is replaced above, only its options matter here
  beforeEach(() => vi.stubGlobal("CanvasRenderingContext2D", class {}));
  afterEach(() => vi.unstubAllGlobals());

  it.each([["en", false, "left"], ["ar", true, "right"]] as const)("time and values follow the reading direction (%s)", (language, reverse, position) => {
    const { data, options } = draw(language);
    expect(options.scales.x.reverse).toBe(reverse);
    expect(options.scales.y.position).toBe(position);
    // only the axis turns: the points stay oldest first, so the tooltip still names the point under the pointer
    expect(data.datasets[0]!.data).toEqual([10, 20, 30]);
    expect(options.plugins.tooltip.callbacks.title([{ dataIndex: 2 }])).toMatch(/13:00/);
    expect(options.plugins.tooltip.callbacks.title([{ dataIndex: 0 }])).toMatch(/11:00/);
  });
});
