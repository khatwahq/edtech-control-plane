import { describe, expect, it } from "vitest";

import { axisTop, countText, digitsOf, leftOut, percentOf, periodSentence, againstText, tickText, wholeTop } from "./words";
import type { Span } from "./reportsApi";

const fill = (en: string, values?: Record<string, string | number>) => en.replace(/\{(\w+)\}/g, (_, key: string) => String(values?.[key]));
const span = (name: Span["name"], from: string, to: string): Span => ({ name, from, to });

describe("the words of a report", () => {
  it("names what a period is compared with", () => {
    const month = [span("this_month", "2026-12-01", "2026-12-27"), span("this_month", "2026-11-01", "2026-11-27")] as const;
    expect(periodSentence(month[0], month[1], "en", fill)).toBe("1 to 27 Dec 2026, compared with the same days of November.");
    expect(againstText(month[1], "en", fill)).toBe("vs November");
    expect(periodSentence(span("last_month", "2026-11-01", "2026-11-30"), span("last_month", "2026-10-01", "2026-10-31"), "en", fill)).toContain("compared with October.");
    expect(periodSentence(span("7d", "2026-12-21", "2026-12-27"), span("7d", "2026-12-14", "2026-12-20"), "en", fill)).toContain("compared with the 7 days before.");
    expect(againstText(span("custom", "2026-12-26", "2026-12-26"), "en", fill)).toBe("vs the day before");
    expect(againstText(span("this_year", "2025-01-01", "2025-12-27"), "en", fill)).toBe("vs 2025");
    expect(periodSentence(month[0], null, "en", fill)).toBe("1 to 27 Dec 2026.");
  });

  it("writes numbers with a real minus and no empty fraction", () => {
    expect([digitsOf(3850000), digitsOf(485), digitsOf(-285000), countText(7940), countText(-0.2)]).toEqual(["38,500", "4.85", "−2,850", "7,940", "0"]);
    expect([percentOf(2400), percentOf(45), percentOf(-30), percentOf(0), percentOf(-3400)]).toEqual(["24%", "0.5%", "−0.3%", "0%", "−34%"]);
  });

  it("puts a round number at the top of an axis, never under the highest value", () => {
    expect([42650, 38500, 11050, 0, 7].map(axisTop)).toEqual([45000, 40000, 12000, 1, 8]);
    for (const value of [1, 99, 101, 4501, 9999, 123456, 0.4]) expect(axisTop(value)).toBeGreaterThanOrEqual(value * 0.9999);
    expect([tickText(22500, 45000), tickText(0, 45000), tickText(1_500_000, 2_000_000), tickText(4, 8)]).toEqual(["22.5k", "0k", "1.5m", "4"]);
  });

  it("adds what has no rate per currency, never two currencies together", () => {
    const usd = { currency: "USD", amount_minor: 4000, exponent: 2 };
    expect(leftOut([[usd], [usd, { currency: "EUR", amount_minor: 100, exponent: 2 }]])).toEqual([{ ...usd, amount_minor: 8000 }, { currency: "EUR", amount_minor: 100, exponent: 2 }]);
  });

  it("ends an axis of counts at a round even number", () => {
    expect([0, 1, 3, 5, 9, 11, 16, 45, 99, 130, 5200].map(wholeTop)).toEqual([2, 2, 4, 6, 10, 12, 20, 50, 100, 150, 6000]);
  });
});
