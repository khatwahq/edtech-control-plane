import { describe, expect, it } from "vitest";

import { comparisonSpan } from "./expenseMath";

describe("the period a shown one is compared with", () => {
  it.each([
    ["this_month", "2026-12-01", "2026-12-25", "2026-11-01", "2026-11-25"],
    ["this_month", "2026-03-01", "2026-03-31", "2026-02-01", "2026-02-28"],
    ["this_month", "2026-01-01", "2026-01-10", "2025-12-01", "2025-12-10"],
    ["last_month", "2026-11-01", "2026-11-30", "2026-10-01", "2026-10-31"],
    ["last_month", "2026-02-01", "2026-02-28", "2026-01-01", "2026-01-31"],
    ["custom", "2026-10-01", "2026-12-31", "2026-07-01", "2026-09-30"],
    ["custom", "2025-01-01", "2025-12-31", "2024-01-01", "2024-12-31"],
    ["this_year", "2026-01-01", "2026-12-25", "2025-01-01", "2025-12-25"],
    ["this_year", "2024-01-01", "2024-02-29", "2023-01-01", "2023-02-28"],
    ["30d", "2026-11-26", "2026-12-25", "2026-10-27", "2026-11-25"],
    ["custom", "2026-12-10", "2026-12-16", "2026-12-03", "2026-12-09"],
  ])("%s %s to %s: %s to %s", (name, from, to, before, until) => {
    expect(comparisonSpan(name, from, to)).toEqual({ from: before, to: until });
  });

  it("has none for the whole ledger", () => expect(comparisonSpan("lifetime", "2026-01-01", "2026-12-25")).toBeNull());
});
