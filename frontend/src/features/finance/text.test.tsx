import { renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it } from "vitest";

import { PreferencesContext } from "@/i18n/context";

import { FINANCE_REFUSAL_TEXT, INVOICE_REFUSAL_TEXT, INVOICE_STATUS_TEXT, LINE_KIND_TEXT, METHOD_TEXT, PAYMENT_REFUSAL_TEXT, PURPOSE_TEXT, SEND_REFUSAL_TEXT, VOID_REASON_TEXT } from "./codes";
import { MODEL_HINT, MODEL_TEXT, termsLine } from "./format";
import { useFinanceText } from "./text";

const base = renderHook(() => useFinanceText()).result.current;

function arabic() {
  const wrapper = ({ children }: { children: ReactNode }) => (
    <PreferencesContext.Consumer>
      {(context) => <PreferencesContext.Provider value={{ ...context, language: "ar", dir: "rtl" }}>{children}</PreferencesContext.Provider>}
    </PreferencesContext.Consumer>
  );
  return renderHook(() => useFinanceText(), { wrapper }).result.current;
}
/** Without the invisible direction marks. */
const plain = (text: string) => text.replace(/[\u2066-\u2069]/g, "");

describe("The finance page's words", () => {
  it("has an Arabic sentence for every refusal and every fixed word", () => {
    const { tx } = arabic();
    const lists = [FINANCE_REFUSAL_TEXT, INVOICE_REFUSAL_TEXT, SEND_REFUSAL_TEXT, PAYMENT_REFUSAL_TEXT, INVOICE_STATUS_TEXT, LINE_KIND_TEXT, METHOD_TEXT, PURPOSE_TEXT, VOID_REASON_TEXT, MODEL_TEXT, MODEL_HINT];
    const missing = lists.flatMap((list) => Object.values(list)).filter((en) => !/[\u0600-\u06ff]/.test(tx(en)));
    expect(missing).toEqual([]);
  });

  it("writes money, rates, days and months in Arabic, and leaves English as it was", () => {
    const { tx, money, unit, rate, day, month } = arabic();
    expect(plain(money(800000, "EGP"))).toBe("8,000.00 ج.م");
    expect(plain(money(-30000, "EGP"))).toBe("-300.00 ج.م");
    expect(plain(money(150, "XXX"))).toBe("1.50 XXX");
    expect(money(null, "EGP")).toBe("—");
    expect([unit("EGP"), unit("XXX"), base.unit("EGP")]).toEqual(["ج.م", "XXX", "EGP"]);
    expect(plain(rate(750))).toBe("7.5 %");
    expect(day("2026-12-20")).toBe("20 ديسمبر 2026");
    expect(month("2026-11")).toBe("نوفمبر 2026");
    expect([tx("{n} days · state", { n: 7 }), tx("{n} days · state", { n: 14 })]).toEqual(["7 أيام", "14 يوم"]);
    expect(tx("EGP has 2 decimal places at most.")).toBe("EGP بتقبل رقمين عشريين بالكتير.");
    expect([base.money(800000, "EGP"), base.day("2026-12-20"), base.month("2026-11"), base.tx("{n} days · state", { n: 7 })]).toEqual(["EGP 8,000.00", "20 Dec 2026", "Nov 2026", "7 days"]);
  });

  it("puts a contract's terms in one line in either language", () => {
    const terms = { model: "hybrid", rate_bp: 700, minimum_minor: 500000, bands: null };
    expect(termsLine(terms, "EGP")).toBe("Minimum or percent · 7 % · minimum per month EGP 5,000.00");
    expect(plain(termsLine(terms, "EGP", arabic()))).toBe("حد أدنى أو نسبة · 7 % · الحد الأدنى في الشهر 5,000.00 ج.م");
  });
});
