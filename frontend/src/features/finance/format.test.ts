import { amountText, exponent, decimalMinor, formatAxis, formatMinor, formatRate, parseAmount, parseRate, rateText, termsLine } from "./format";

describe("finance numbers", () => {
  it("writes minor units in the currency's decimals, never through a float", () => {
    expect(formatMinor(150_000, "XXX")).toBe("XXX 1,500.00");
    expect(formatMinor(5, "XXX")).toBe("XXX 0.05");
    expect(formatMinor(1234, "JPY")).toBe("JPY 1,234");
    expect(formatMinor(1_234_567, "KWD")).toBe("KWD 1,234.567");
    expect(formatMinor(null, "XXX")).toBe("—");
    expect(exponent("EGP")).toBe(2);
    expect(amountText(150_000, "XXX")).toBe("1500.00");
    expect(amountText(null, "XXX")).toBe("");
  });

  it("parses an amount typed in the main unit, refusing too many decimals", () => {
    expect(parseAmount("1,500.5", "XXX")).toEqual({ minor: 150_050 });
    expect(parseAmount("0.1", "XXX")).toEqual({ minor: 10 }); // 0.1 + 0.2 never meets a float here
    expect(parseAmount("", "XXX")).toEqual({ minor: null });
    expect(parseAmount("1.5", "JPY").error).toBe("JPY has no decimal places.");
    expect(parseAmount("1.0001", "KWD").error).toBe("KWD has 3 decimal places at most.");
    expect(parseAmount("-5", "XXX").error).toBeDefined();
    expect(parseAmount("99999999999999", "XXX").error).toBe("This amount is too large.");
  });

  it("takes a comma only between thousands: one typed as a decimal point is refused, never dropped", () => {
    expect(parseAmount("12,000", "EGP")).toEqual({ minor: 1_200_000 });
    expect(parseAmount("1,234,567.89", "EGP")).toEqual({ minor: 123_456_789 });
    for (const typed of ["48,5", "48,50", "1,23", "0,500", "1234,567", "12,00,000", "1,500,5", "1.500,50", ",500", "500,"]) {
      expect(parseAmount(typed, "EGP"), typed).toEqual({ minor: null, error: "Write an amount in digits, with a dot before any decimals." });
    }
  });

  it("turns rates and basis points into each other with integers only", () => {
    expect(parseRate("7.5")).toEqual({ bp: 750 });
    expect(parseRate("7.25 %")).toEqual({ bp: 725 });
    expect(parseRate("0")).toEqual({ bp: 0 }); // a rate of 0 is a rate
    expect(parseRate("")).toEqual({ bp: null }); // empty is not set, never a default
    expect(parseRate("100.01").error).toBe("A rate is at most 100 %.");
    expect(parseRate("7.555").error).toBeDefined();
    expect(rateText(750)).toBe("7.5");
    expect(rateText(1)).toBe("0.01");
    expect(rateText(null)).toBe("");
    expect(formatRate(725)).toBe("7.25 %");
  });

  it("says commission terms in one line", () => {
    expect(termsLine(null, "XXX")).toBe("No commission terms");
    expect(termsLine({ model: "per_order", rate_bp: null, minimum_minor: null, bands: null, per_order_minor: 2000 }, "XXX")).toBe("Fixed amount per order · XXX 20.00");
    expect(termsLine({ model: "per_order", rate_bp: null, minimum_minor: 5000, bands: null, per_order_minor: null }, "XXX")).toBe("Fixed amount per order · amount not set · minimum per month XXX 50.00");
    expect(termsLine({ model: "hybrid", rate_bp: null, minimum_minor: 5000, bands: null }, "XXX")).toBe("Minimum or percent · rate not set · minimum per month XXX 50.00");
    expect(termsLine({ model: "student_band", rate_bp: 100, minimum_minor: null, bands: [{}] }, "XXX")).toBe("Student bands · 1 band");
  });

  it("labels a chart axis without an all-zero fraction, and keeps any other", () => {
    expect(formatAxis(1_800_000, "EGP")).toBe("EGP 18,000");
    expect(formatAxis(0, "EGP")).toBe("EGP 0");
    expect(formatAxis(250, "EUR")).toBe("EUR 2.50");
    expect(formatAxis(1_234, "JPY")).toBe("JPY 1,234");
    expect(formatAxis(-500_000, "XXX")).toBe("XXX -5,000");
    expect(formatAxis(1_000, "KWD")).toBe("KWD 1");
  });

  it("turns an API decimal string into whole minor units without a float", () => {
    expect(decimalMinor("21.00", "EUR")).toBe(2_100);
    expect(decimalMinor("1075.1", "USD")).toBe(107_510);
    expect(decimalMinor("540.00", "JPY")).toBe(540);
    expect(decimalMinor("0.125", "KWD")).toBe(125);
    expect(decimalMinor("1.005", "EUR")).toBeNull();
    expect(decimalMinor("-3.00", "EUR")).toBeNull();
    expect(decimalMinor("abc", "EUR")).toBeNull();
  });
});
