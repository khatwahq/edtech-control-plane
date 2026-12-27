import { describe, expect, it } from "vitest";

import { dueOf } from "./nextStep";

describe("the next step's day and time (Cairo)", () => {
  it("two hours from now goes up to five minutes, over midnight too", () => {
    expect(dueOf("2h", new Date("2026-12-28T09:01:00Z"))).toEqual({ day: "2026-12-28", time: "13:05" });
    expect(dueOf("2h", new Date("2026-12-28T20:30:00Z"))).toEqual({ day: "2026-12-29", time: "00:30" });
  });
  it("a day starts at 11 in the morning, counted from the Cairo day", () => {
    const now = new Date("2026-12-30T22:30:00Z"); // already the 31st in Cairo
    expect(dueOf("tomorrow", now)).toEqual({ day: "2027-01-01", time: "11:00" });
    expect(dueOf("2d", now)).toEqual({ day: "2027-01-02", time: "11:00" });
    expect(dueOf("week", now)).toEqual({ day: "2027-01-07", time: "11:00" });
  });
});
