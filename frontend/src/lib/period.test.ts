import { renderHook, act } from "@testing-library/react";

import { PERIOD_NAMES, periodParams, usePeriod, validRange } from "./period";

const TODAY = "2026-12-24";

describe("the period of a report", () => {
  it.each(PERIOD_NAMES.filter((name) => name !== "custom"))("%s is sent as ?period=%s alone", (name) => {
    expect(periodParams({ name, from: "2026-01-01", to: "2026-02-01" }, TODAY)).toEqual({ period: name });
  });

  it("the page's default window sends nothing", () => {
    expect(periodParams({ name: "default", from: "", to: "" }, TODAY)).toEqual({});
  });

  it("a custom range sends period=custom with from and to, both days", () => {
    expect(periodParams({ name: "custom", from: "2026-11-01", to: "2026-11-30" }, TODAY))
      .toEqual({ period: "custom", from: "2026-11-01", to: "2026-11-30" });
  });

  it.each([
    ["", ""], ["2026-11-01", ""], ["", "2026-11-30"], ["2026-12-02", "2026-12-01"], ["2027-01-01", "2027-01-05"],
  ])("a custom range of %j to %j is not sent", (from, to) => {
    expect(validRange(from, to, TODAY)).toBe(false);
    expect(periodParams({ name: "custom", from, to }, TODAY)).toBeNull();
  });

  it("a range may end after today (the API cuts it) but not start after it", () => {
    expect(validRange("2026-12-01", "2027-01-31", TODAY)).toBe(true);
  });

  it("the hook keeps the last valid parameters while a custom range is half chosen", () => {
    const { result } = renderHook(() => usePeriod());
    expect(result.current.params).toEqual({});
    act(() => result.current.setChoice({ name: "lifetime", from: "", to: "" }));
    expect(result.current.params).toEqual({ period: "lifetime" });
    act(() => result.current.setChoice({ name: "custom", from: "2026-01-01", to: "" }));
    expect(result.current.params).toEqual({ period: "lifetime" });
    expect(result.current.valid).toBe(false);
    act(() => result.current.setChoice({ name: "custom", from: "2026-01-01", to: "2026-01-31" }));
    expect(result.current.params).toEqual({ period: "custom", from: "2026-01-01", to: "2026-01-31" });
    expect(result.current.valid).toBe(true);
  });
});
