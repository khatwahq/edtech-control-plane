import { feedPeriod, resultsOf } from "./feedViews";

describe("The activity's period", () => {
  const of = (period: string, from = "", to = "") => feedPeriod({ period, from, to }, "2027-01-01");

  it("asks for one day as a range of that day, over the end of a year too", () => {
    expect(of("today").asked).toEqual({ period: "custom", from: "2027-01-01", to: "2027-01-01" });
    expect(of("yesterday").asked).toEqual({ period: "custom", from: "2026-12-31", to: "2026-12-31" });
  });

  it("falls back to 7 days for a range that is not whole, and for anything unknown", () => {
    expect(of("custom", "2026-12-01", "2026-12-05")).toEqual({ name: "custom", asked: { period: "custom", from: "2026-12-01", to: "2026-12-05" } });
    for (const bad of [of("custom", "2026-12-05"), of("custom", "2026-12-05", "2026-12-01"), of("lifetime"), of("")]) expect(bad).toEqual({ name: "7d", asked: { period: "7d" } });
  });

  it("offers a kind's own results, every one for all kinds, and none for a note", () => {
    expect(resultsOf("whatsapp")).toContain("replied");
    expect(resultsOf("whatsapp")).not.toContain("busy");
    expect(resultsOf("")).toEqual(expect.arrayContaining(["busy", "replied", "held"]));
    expect(new Set(resultsOf("")).size).toBe(resultsOf("").length);
    expect(resultsOf("note")).toEqual([]);
  });
});
