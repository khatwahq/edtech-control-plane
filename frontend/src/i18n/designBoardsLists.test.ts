import { describe, expect, it } from "vitest";

import { PIPELINE_REFUSAL_TEXT } from "@/features/crm/codes";
import { EXPENSE_REFUSAL_TEXT } from "@/features/finance/expenses/codes";

import { BOARD_AR } from "./designBoards";
import { LISTS_AR } from "./designBoardsLists";

const sources = import.meta.glob<string>(["../features/crm/PipelineSettingsPage.tsx", "../features/finance/expenses/ExpenseCategoriesPage.tsx", "../features/settings/ItemRows.tsx"], { query: "?raw", import: "default", eager: true });
const places = (text: string) => (text.match(/\{\w+\}/g) ?? []).sort();

describe("the words of the pipeline and the expense categories", () => {
  it("has Arabic for every sentence the pages show", () => {
    const used = Object.values(sources).flatMap((source) => [...source.replace(/\/\*\*[\s\S]*?\*\//g, "").matchAll(/"([A-Z{][^"/]*)"/g)].map((match) => match[1]!));
    expect(used.length).toBeGreaterThan(70);
    expect(used.filter((text) => !(text in BOARD_AR))).toEqual([]);
  });

  it("has Arabic for every refusal", () => {
    expect([...Object.values(PIPELINE_REFUSAL_TEXT), ...Object.values(EXPENSE_REFUSAL_TEXT)].filter((text) => !(text in BOARD_AR))).toEqual([]);
  });

  it("keeps the filled places, and gives no sentence a second meaning", () => {
    for (const [english, arabic] of Object.entries(LISTS_AR)) {
      expect(places(arabic), english).toEqual(places(english));
      expect(BOARD_AR[english], english).toBe(arabic);
    }
  });

  it("says «ضيف» for Add, and never glues «و» to a digit", () => {
    expect(Object.values(LISTS_AR).filter((text) => text.includes("أضف") || /(^|\s)و\d/.test(text))).toEqual([]);
    expect(LISTS_AR["Add stage"]).toBe("ضيف مرحلة");
  });
});
