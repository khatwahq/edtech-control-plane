import { describe, expect, it } from "vitest";

import { REPORTS_AR } from "@/i18n/designBoardsReports";

/** «و» alone (not the end of a word) with a value, a Latin letter, a digit or nothing after it. */
const BARE_AND = /(?<![\p{Script=Arabic}\p{M}])و(?=[\u2066-\u2069\s]*(?:[{$A-Za-z0-9]|$))/u;

describe("the Arabic of the reports", () => {
  it("never puts «و» right before a value: it may be a Latin name or a number", () => {
    expect(["{a} و{b}", "، و{n} بعتوا", "من A وB", "، و", "{a} و {b}", "و3 غيرهم"].filter((text) => !BARE_AND.test(text))).toEqual([]);
    expect(["{a} وكمان {b}", "{a} ومن {b}", "والـ {n}", "هو {a}", "لو {a}"].filter((text) => BARE_AND.test(text))).toEqual([]);
    expect(Object.entries(REPORTS_AR).filter(([, text]) => BARE_AND.test(text))).toEqual([]);
  });
});
