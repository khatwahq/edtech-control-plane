import { renderHook, act } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter, useLocation } from "react-router";

import { PERIOD_NAMES, periodParams, usePeriodParams, validRange } from "./period";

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
    ["2026-02-30", "2026-03-05"], ["2026-02-01", "2026-02-31"], // not real days
  ])("a custom range of %j to %j is not sent", (from, to) => {
    expect(validRange(from, to, TODAY)).toBe(false);
    expect(periodParams({ name: "custom", from, to }, TODAY)).toBeNull();
  });

  it("a range may end after today (the API cuts it) but not start after it", () => {
    expect(validRange("2026-12-01", "2027-01-31", TODAY)).toBe(true);
  });

  describe("in the URL", () => {
    function setup(path: string) {
      let search = "";
      function Probe() { search = useLocation().search; return null; }
      const hook = renderHook(() => usePeriodParams(), {
        wrapper: ({ children }: { children: ReactNode }) => <MemoryRouter initialEntries={[path]}><Probe />{children}</MemoryRouter>,
      });
      return { hook, search: () => search };
    }
    it("reads a named period and a custom range from the URL (a reload keeps it)", () => {
      expect(setup("/x?period=lifetime").hook.result.current.params).toEqual({ period: "lifetime" });
      const custom = setup("/x?period=custom&from=2026-01-01&to=2026-01-31").hook.result.current;
      expect(custom.params).toEqual({ period: "custom", from: "2026-01-01", to: "2026-01-31" });
      expect(custom.choice.name).toBe("custom");
    });

    it.each(["/x", "/x?period=forever", "/x?period=custom", "/x?period=custom&from=2026-01-01", "/x?period=custom&from=2026-02-01&to=2026-01-01", "/x?from=2026-01-01&to=2026-01-02"])(
      "ignores %s: the page's default, nothing sent", (path) => {
        const { result } = setup(path).hook;
        expect(result.current.params).toEqual({});
        expect(result.current.choice.name).toBe("default");
      });

    it("writes the choice, keeps the page's other parameters, and the default clears it", () => {
      const { hook, search } = setup("/x?tab=a&period=7d");
      act(() => hook.result.current.setChoice({ name: "this_year", from: "", to: "" }));
      expect(new URLSearchParams(search()).toString()).toBe("tab=a&period=this_year");
      act(() => hook.result.current.setChoice({ name: "custom", from: "2026-01-01", to: "2026-01-31" }));
      expect(new URLSearchParams(search()).toString()).toBe("tab=a&period=custom&from=2026-01-01&to=2026-01-31");
      act(() => hook.result.current.setChoice({ name: "default", from: "", to: "" }));
      expect(search()).toBe("?tab=a");
      expect(hook.result.current.params).toEqual({});
    });

    it("holds a half chosen custom range without sending or storing it", () => {
      const { hook, search } = setup("/x?period=lifetime");
      act(() => hook.result.current.setChoice({ name: "custom", from: "2026-01-01", to: "" }));
      expect(hook.result.current.choice).toEqual({ name: "custom", from: "2026-01-01", to: "" });
      expect(hook.result.current.params).toEqual({ period: "lifetime" });
      expect(hook.result.current.valid).toBe(false);
      expect(search()).toBe("?period=lifetime");
      act(() => hook.result.current.setChoice({ name: "custom", from: "2026-01-01", to: "2026-01-31" }));
      expect(hook.result.current.valid).toBe(true);
      expect(hook.result.current.params).toEqual({ period: "custom", from: "2026-01-01", to: "2026-01-31" });
    });
  });

  it("a page's own first choice is asked for while the URL holds none, and the URL wins when it does", () => {
    const at = (path: string) => renderHook(() => usePeriodParams({ name: "this_month", from: "", to: "" }), {
      wrapper: ({ children }: { children: ReactNode }) => <MemoryRouter initialEntries={[path]}>{children}</MemoryRouter>,
    }).result;
    expect(at("/x").current.params).toEqual({ period: "this_month" });
    expect(at("/x?period=lifetime").current.params).toEqual({ period: "lifetime" });
    const hook = at("/x");
    act(() => hook.current.setChoice({ name: "last_month", from: "", to: "" }));
    expect(hook.current.choice.name).toBe("last_month");
  });
});
