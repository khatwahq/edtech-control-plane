import { describe, expect, it } from "vitest";

import { FINANCE_REFUSAL_TEXT, FX_REFUSAL_TEXT } from "@/features/finance/codes";
import { COUNT_SOURCE_TEXT, MODEL_TEXT } from "@/features/finance/format";

import { BOARD_AR } from "./designBoards";
import { FINANCE_PAGE_AR } from "./designBoardsFinancePage";
import { INVOICE_SETTINGS_AR } from "./designBoardsInvoiceSettings";

const sources = import.meta.glob<string>("../features/finance/{FinanceSettingsPage,FxRatesPage,Terms}.tsx", { query: "?raw", import: "default", eager: true });
const missing = (texts: string[]) => texts.filter((text) => !(text in BOARD_AR) && !(text in FINANCE_PAGE_AR));

describe("the words of the invoice settings and the exchange rates", () => {
  it("has Arabic for every sentence the pages show", () => {
    expect(Object.keys(sources)).toHaveLength(3);
    const used = Object.values(sources).flatMap((source) => [...source.replace(/\/\*\*[\s\S]*?\*\//g, "").matchAll(/(?:tx\((?:[^"()]* \? )?|(?:title|text): |errors(?:\.\w+|\[\w+\]) = |\[?)"([A-Z][^"]* [^"]*|[A-Z][a-z]+)"/g)].map((match) => match[1]!));
    expect(used.length).toBeGreaterThan(60);
    expect(missing(used)).toEqual([]);
    expect(missing(["days · section"])).toEqual([]);
  });

  it("has Arabic for every refusal and choice", () => {
    expect(missing([...Object.values(FINANCE_REFUSAL_TEXT), ...Object.values(FX_REFUSAL_TEXT), ...Object.values(COUNT_SOURCE_TEXT), ...Object.values(MODEL_TEXT)])).toEqual([]);
  });

  it("never gives one English sentence two meanings", () => {
    const clash = Object.keys(INVOICE_SETTINGS_AR).filter((text) => (FINANCE_PAGE_AR[text] ?? BOARD_AR[text]) !== INVOICE_SETTINGS_AR[text]);
    expect(clash).toEqual([]);
  });

  it("never glues «و» to a digit", () => {
    expect(Object.values(INVOICE_SETTINGS_AR).filter((text) => /(^|\s)و\d/.test(text))).toEqual([]);
  });
});
