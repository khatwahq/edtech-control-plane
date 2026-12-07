import { isStale, money, totalsByCurrency, worstSeverity } from "./format";
import { valueRow } from "@/test/fixtures/status";

describe("money", () => {
  it("writes the currency first, thousands separated, always two decimals", () => {
    expect(money("1234.5", "USD")).toBe("USD 1,234.50");
    expect(money("26.99", "EUR")).toBe("EUR 26.99");
    expect(money("1000000", "EGP")).toBe("EGP 1,000,000.00");
    expect(money("-5.10", "USD")).toBe("USD -5.10");
  });

  it("shows a value it cannot read as it came, with its currency", () => {
    expect(money("n/a", "USD")).toBe("USD n/a");
  });
});

describe("totalsByCurrency", () => {
  it("adds per currency, never across currencies, sorted by currency", () => {
    expect(totalsByCurrency([
      { amount: "45.00", currency: "USD" },
      { amount: "26.99", currency: "EUR" },
      { amount: "75.00", currency: "USD" },
    ])).toEqual([{ currency: "EUR", amount: "26.99" }, { currency: "USD", amount: "120.00" }]);
  });

  it("adds decimal strings exactly (no floating-point drift)", () => {
    expect(totalsByCurrency([{ amount: "0.10", currency: "USD" }, { amount: "0.20", currency: "USD" }])).toEqual([{ currency: "USD", amount: "0.30" }]);
    expect(totalsByCurrency(Array.from({ length: 10 }, () => ({ amount: "0.1", currency: "EUR" })))).toEqual([{ currency: "EUR", amount: "1.00" }]);
  });

  it("skips an amount it cannot read, and gives nothing for no amounts", () => {
    expect(totalsByCurrency([{ amount: "oops", currency: "USD" }])).toEqual([]);
    expect(totalsByCurrency([])).toEqual([]);
  });
});

describe("isStale", () => {
  it("is stale when the source is, and for agent values while the server is down or silent", () => {
    expect(isStale(valueRow(), "ok")).toBe(false);
    expect(isStale(valueRow({ fresh: false }), "ok")).toBe(true);
    expect(isStale(valueRow(), "down")).toBe(true);
    expect(isStale(valueRow(), "silent")).toBe(true);
    expect(isStale(valueRow(), "maintenance")).toBe(false);
    // the probe's own result is current while the server is down; panel records are never stale
    expect(isStale(valueRow({ source: "probe" }), "down")).toBe(false);
    expect(isStale(valueRow({ source: "panel", fresh: false }), "down")).toBe(false);
  });
});

describe("worstSeverity", () => {
  it("is the worst open alert", () => {
    expect(worstSeverity({ critical: 1, warning: 3 })).toBe("critical");
    expect(worstSeverity({ critical: 0, warning: 1 })).toBe("warning");
    expect(worstSeverity({ critical: 0, warning: 0 })).toBeNull();
  });
});
