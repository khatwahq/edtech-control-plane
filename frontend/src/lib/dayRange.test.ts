import { formatDayRange } from "./datetime";

describe("formatDayRange", () => {
  it.each([
    ["2026-12-01", "2026-12-24", "1 to 24 Dec 2026", "من 1 لـ 24 ديسمبر 2026"],
    ["2026-07-03", "2026-12-24", "3 Jul to 24 Dec 2026", "من 3 يوليو لـ 24 ديسمبر 2026"],
    ["2025-09-30", "2026-01-02", "30 Sep 2025 to 2 Jan 2026", "من 30 سبتمبر 2025 لـ 2 يناير 2026"],
    ["2026-12-24", "2026-12-24", "24 Dec 2026", "24 ديسمبر 2026"],
  ])("%s to %s", (from, to, en, ar) => {
    expect(formatDayRange(from, to, "en")).toBe(en);
    expect(formatDayRange(from, to, "ar")).toBe(ar);
  });
});
