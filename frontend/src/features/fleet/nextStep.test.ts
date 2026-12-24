import { BOARD_AR } from "@/i18n/designBoards";

import { isBehind, nextStepOf, nextStepText, type NextStepInput } from "./nextStep";

const en = (text: string) => text.replace(/ · (control|state|rule|section)$/, "");
const ar = (text: string) => BOARD_AR[text] ?? text;
const BASE: NextStepInput = { status: "active", stage: "live" };

describe("the client's next step, in priority order", () => {
  it.each([
    ["stopped beats everything", { ...BASE, status: "suspended", overdue: 3, version: "v1.0.0", latest: "v1.3.1" }, "Resume after payment", "شغّله بعد الدفع"],
    ["overdue invoices", { ...BASE, overdue: 7, version: "v1.0.0", latest: "v1.3.1" }, "Send reminder · 7 late invoices", "ابعت تذكير · 7 فواتير متأخرة"],
    ["one overdue invoice", { ...BASE, overdue: 1 }, "Send reminder · 1 late invoice", "ابعت تذكير · 1 فاتورة متأخرة"],
    ["behind the latest release", { ...BASE, version: "v1.3.0", latest: "v1.3.1", money: { upfront: 100, paid: 0 } }, "Update to v1.3.1", "حدّث لـ v1.3.1"],
    ["no first payment", { ...BASE, money: { upfront: 100, paid: 0 }, onboarding: { step: "brand", index: 10, total: 12 } }, "Collect the first payment", "حصّل أول دفعة"],
    ["UAT with onboarding unfinished", { ...BASE, stage: "uat", money: { upfront: 100, paid: 100 }, onboarding: { step: "brand", index: 10, total: 12 } }, "Brand · step 11 of 12", "البراند · خطوة 11 من 12"],
    ["paid but not live", { ...BASE, stage: "uat", money: { upfront: 100, paid: 100 } }, "Go live after payment", "اطلع لايف بعد الدفع"],
  ] as [string, NextStepInput, string, string][])("%s", (_name, input, english, arabic) => {
    const step = nextStepOf(input);
    expect(step).not.toBeNull();
    expect(nextStepText(step!, en)).toBe(english);
    expect(nextStepText(step!, ar)).toBe(arabic);
  });

  it("is empty when nothing is due, for an archived client, and when the data is not readable", () => {
    expect(nextStepOf(BASE)).toBeNull();
    expect(nextStepOf({ ...BASE, status: "archived", overdue: 4 })).toBeNull();
    expect(nextStepOf({ status: "active", stage: "uat" })).toBeNull(); // no finance and no onboarding fields: those rules are skipped
    expect(nextStepOf({ ...BASE, money: { upfront: 100, paid: 100 } })).toBeNull(); // live and paid
  });

  it("compares versions as numbers", () => {
    expect(isBehind("v1.9.0", "v1.10.0")).toBe(true);
    expect(isBehind("v1.3.1", "v1.3.1")).toBe(false);
    expect(isBehind("v2.0", "v1.9.9")).toBe(false);
    expect(isBehind(null, "v1.0.0")).toBe(false);
    expect(isBehind("dev", "v1.0.0")).toBe(false);
  });
});
